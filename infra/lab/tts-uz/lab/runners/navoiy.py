"""Navoiy TTS (aisha-org/navoiy-tts, Apache-2.0) на CosyVoice2-0.5B.

Чекпоинт emotion_600h_joint.pt — LLM-часть CosyVoice2 (Qwen2.5-0.5B), дообученная на узбекском; flow, HiFT, токенизатор
речи и campplus — из базовой FunAudioLLM/CosyVoice2-0.5B. Поэтому llm.pt базы не скачивается: загрузка LLM подменяется
чекпоинтом Navoiy (обёртки 'model' / 'state_dict' и префиксы 'module.' / 'llm.' снимаются, недостающие ключи — ошибка).

Режимы (NAVOIY_MODE):
- auto (по умолчанию): zero_shot, если задан NAVOIY_REF_TEXT (расшифровка референса), иначе cross_lingual;
- cross_lingual — голос (тембр) из референса, LLM без промпта: формат обучения CosyVoice2, расшифровка не нужна;
- zero_shot — промпт «текст + речь» референса (нужен NAVOIY_REF_TEXT на языке референса);
- instruct2 — со стилем NAVOIY_INSTRUCT (например, из emotions_40h.json);
- cli — официальный inference.py модели отдельным процессом на каждую фразу (время включает загрузку модели).
Признаки референса считаются один раз при загрузке (add_zero_shot_spk) — как было бы в сервисе.
Референс: NAVOIY_REF_URL (https, скачивается при старте) или NAVOIY_REF_WAV (путь в образе); по умолчанию —
официальный промпт CosyVoice asset/zero_shot_prompt.wav (только для прослушивания на стенде, см. вопрос владельцу).
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import types
import wave
from pathlib import Path
from typing import Any

import numpy as np

from lab.runners.base import Runner, reference_from_env, set_torch_threads
from lab.textnorm import canonical, collapse_spaces, expand_numbers, normalize

log = logging.getLogger("lab.navoiy")

COSYVOICE_DIR = Path(os.environ.get("NAVOIY_COSYVOICE_DIR", "/opt/CosyVoice"))
SPK_ID = "lab"
WRAPPER_KEYS = ("state_dict", "model", "llm", "module", "model_state_dict")
PREFIXES = ("", "module.", "llm.", "model.", "module.llm.", "model.llm.")


def unwrap_state_dict(obj: Any) -> dict[str, Any]:
    """Снять обёртки чекпоинта обучения: {'model': {...}}, {'state_dict': {...}}; оставить только тензоры."""
    import torch

    for _ in range(3):
        if isinstance(obj, dict) and not any(isinstance(v, torch.Tensor) for v in obj.values()):
            inner = next((obj[k] for k in WRAPPER_KEYS if isinstance(obj.get(k), dict)), None)
            if inner is None:
                break
            obj = inner
    if not isinstance(obj, dict):
        raise TypeError(f"чекпоинт — не словарь тензоров: {type(obj).__name__}")
    return {k: v for k, v in obj.items() if isinstance(v, torch.Tensor)}


def match_prefix(state: dict[str, Any], model_keys: set[str]) -> tuple[dict[str, Any], str]:
    """Подобрать префикс ключей чекпоинта, при котором совпадает больше всего ключей модели."""
    best, best_prefix, best_hits = state, "", -1
    for prefix in PREFIXES:
        mapped = {k[len(prefix) :]: v for k, v in state.items() if k.startswith(prefix)}
        hits = len(model_keys & mapped.keys())
        if hits > best_hits:
            best, best_prefix, best_hits = mapped, prefix, hits
    return best, best_prefix


def _stub_module(name: str, reason: str) -> None:
    """Модуль только для обучения (pyworld) не собрался — заглушка, чтобы импорт cosyvoice прошёл."""
    module = types.ModuleType(name)

    def __getattr__(attr: str) -> Any:
        raise ImportError(f"{name} недоступен на стенде ({reason}); нужен только для обучения")

    module.__getattr__ = __getattr__  # type: ignore[method-assign]
    sys.modules[name] = module


def prepare_imports() -> list[str]:
    """sys.path для CosyVoice и Matcha-TTS; заглушки модулей, которые CosyVoice импортирует, но на CPU-инференсе не
    использует: modelscope (snapshot_download — модели у нас локальные), pyworld (F0 для обучения, если не собрался)."""
    for path in (COSYVOICE_DIR / "third_party" / "Matcha-TTS", COSYVOICE_DIR):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    stubs = []
    try:
        importlib.import_module("pyworld")
    except ImportError as exc:
        _stub_module("pyworld", str(exc))
        stubs.append("pyworld")
    try:
        importlib.import_module("modelscope")
    except ImportError:
        stub = types.ModuleType("modelscope")

        def snapshot_download(*args: Any, **kwargs: Any) -> str:
            raise RuntimeError("modelscope на стенде не используется: модель должна лежать локально")

        stub.snapshot_download = snapshot_download  # type: ignore[attr-defined]
        sys.modules["modelscope"] = stub
        stubs.append("modelscope")
    return stubs


def load_checkpoint(path: Path) -> Any:
    """Безопасно (weights_only: только тензоры и простые типы), с mmap — без лишней копии 2 ГБ в памяти.

    Чекпоинт обучения с объектами (оптимизатор, конфиг) так не читается: NAVOIY_TRUST_PICKLE=1 — полный unpickle
    (исполняет код из файла репозитория модели; только осознанно) или NAVOIY_MODE=cli (официальный inference.py).
    """
    import torch

    errors = []
    for kwargs in ({"weights_only": True, "mmap": True}, {"weights_only": True}):
        try:
            return torch.load(path, map_location="cpu", **kwargs)
        except Exception as exc:  # следующий способ чтения
            errors.append(f"{kwargs}: {type(exc).__name__}: {str(exc)[:300]}")
    if os.environ.get("NAVOIY_TRUST_PICKLE") == "1":
        log.warning("чекпоинт Navoiy загружается полным unpickle (NAVOIY_TRUST_PICKLE=1)")
        return torch.load(path, map_location="cpu", weights_only=False)
    raise RuntimeError(
        f"{path.name} не читается как словарь тензоров ({'; '.join(errors)}). "
        "NAVOIY_TRUST_PICKLE=1 — полный unpickle, или NAVOIY_MODE=cli — официальный inference.py"
    )


def read_wav_mono(path: Path) -> tuple[np.ndarray, int]:
    try:
        import soundfile
    except ImportError:
        soundfile = None
    if soundfile is not None:
        data, sr = soundfile.read(str(path), dtype="float32", always_2d=True)
        return data.mean(axis=1), int(sr)
    with wave.open(str(path), "rb") as wav:
        sr, ch, width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        raw = wav.readframes(wav.getnframes())
    if width != 2:
        raise ValueError(f"{path}: ожидался PCM 16 бит, а не {width * 8}")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return (data.reshape(-1, ch).mean(axis=1) if ch > 1 else data), sr


class NavoiyRunner(Runner):
    sample_rate = 24000
    apostrophe_style = "ascii"  # пример карточки: «baham ko'rmoqchiman»; если есть uztts — решает он

    def load(self) -> dict[str, Any]:
        info: dict[str, Any] = set_torch_threads(self.threads)
        self.base_dir = self.model_dir / "CosyVoice2-0.5B"
        self.repo_dir = self.model_dir / "navoiy-tts"
        self.checkpoint = self.repo_dir / os.environ.get("NAVOIY_CHECKPOINT", "emotion_600h_joint.pt")
        self.ref_wav = reference_from_env("NAVOIY") or self.model_dir / "ref" / "zero_shot_prompt.wav"
        self.ref_text = os.environ.get("NAVOIY_REF_TEXT", "").strip()
        self.instruct = os.environ.get("NAVOIY_INSTRUCT", "").strip()
        mode = os.environ.get("NAVOIY_MODE", "auto").strip() or "auto"
        self.mode = ("zero_shot" if self.ref_text else "cross_lingual") if mode == "auto" else mode
        if self.mode not in ("cross_lingual", "zero_shot", "instruct2", "cli"):
            raise ValueError(f"NAVOIY_MODE={mode}: ожидается auto | cross_lingual | zero_shot | instruct2 | cli")
        if self.mode == "zero_shot" and not self.ref_text:
            raise ValueError("NAVOIY_MODE=zero_shot требует NAVOIY_REF_TEXT — расшифровку референса")
        if self.mode == "instruct2" and not self.instruct:
            raise ValueError("NAVOIY_MODE=instruct2 требует NAVOIY_INSTRUCT")
        for path in (self.checkpoint, self.ref_wav, self.base_dir / "cosyvoice2.yaml"):
            if not path.exists():
                raise FileNotFoundError(path)

        sys.path.insert(0, str(self.repo_dir))  # uztts — нормализатор из репозитория модели
        self.normalizer_name, self._normalizer = self._find_normalizer()
        ref_audio, ref_sr = read_wav_mono(self.ref_wav)
        info.update(
            mode=self.mode,
            voice=f"референс {self.ref_wav.name} ({len(ref_audio) / ref_sr:.1f} с, {ref_sr} Гц)",
            ref_text=self.ref_text or None,
            instruct=self.instruct or None,
            normalizer=self.normalizer_name,
            cosyvoice_commit=os.environ.get("COSYVOICE_COMMIT"),
            emotions=self._emotions(),
        )
        if self.mode == "cli":
            info["note"] = "время синтеза каждой фразы включает загрузку модели (официальный inference.py)"
            self._view_dir = self._make_view_dir()
            return info

        stubs = prepare_imports()
        if stubs:
            info["stubs"] = stubs

        import torch
        from cosyvoice.cli import model as cv_model
        from cosyvoice.cli.cosyvoice import CosyVoice2

        raw = load_checkpoint(self.checkpoint)
        holder = {"state": unwrap_state_dict(raw)}  # освобождается после загрузки
        del raw
        load_report: dict[str, Any] = {"checkpoint_tensors": len(holder["state"])}

        def load_patched(model: Any, llm_model: str, flow_model: str, hift_model: str) -> None:
            mapped, prefix = match_prefix(holder["state"], set(model.llm.state_dict().keys()))
            missing, unexpected = model.llm.load_state_dict(mapped, strict=False)
            load_report.update(prefix=prefix, missing=len(missing), unexpected=len(unexpected))
            if missing:
                raise RuntimeError(
                    f"чекпоинт Navoiy не подходит к LLM CosyVoice2: нет {len(missing)} ключей, {missing[:5]}"
                )
            if unexpected:
                log.warning("лишние ключи чекпоинта Navoiy: %s (%s…)", len(unexpected), unexpected[:5])
            model.llm.to(model.device).eval()
            model.flow.load_state_dict(
                torch.load(flow_model, map_location=model.device, weights_only=True), strict=True
            )
            model.flow.to(model.device).eval()
            hift = torch.load(hift_model, map_location=model.device, weights_only=True)
            model.hift.load_state_dict({k.replace("generator.", ""): v for k, v in hift.items()}, strict=True)
            model.hift.to(model.device).eval()

        cv_model.CosyVoiceModel.load = load_patched  # type: ignore[method-assign]
        self.model = CosyVoice2(str(self.base_dir), load_jit=False, load_trt=False, load_vllm=False, fp16=False)
        holder.clear()
        self.sample_rate = int(self.model.sample_rate)
        info["checkpoint"] = load_report
        info["builtin_speakers"] = list(self.model.list_available_spks())
        if self.mode != "instruct2":  # instruct2 берёт текст инструкции из промпта — без кеша
            self.model.add_zero_shot_spk(self.ref_text, str(self.ref_wav), SPK_ID)
        return info

    # ---- текст ----
    def _find_normalizer(self) -> tuple[str, Any]:
        """uztts из репозитория модели (кириллица → латиница, апострофы, числа, даты); нет — lab.textnorm."""
        if os.environ.get("NAVOIY_NORMALIZER", "auto") == "lab":
            return "lab.textnorm (NAVOIY_NORMALIZER=lab)", None
        for module_name in ("uztts.normalize", "uztts"):
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:
                log.info("нормализатор %s не импортирован: %s", module_name, exc)
                continue
            for attr in ("normalize", "normalize_text", "normalize_uz", "normalize_uzbek"):
                fn = getattr(module, attr, None)
                if callable(fn) and not isinstance(fn, types.ModuleType):
                    try:
                        fn("Salom, 2 ta oʻquvchi.")
                    except Exception as exc:
                        log.info("нормализатор %s.%s не принял строку: %s", module_name, attr, exc)
                        continue
                    return f"{module_name}.{attr} (репозиторий модели)", fn
        return "lab.textnorm (uztts не найден)", None

    def normalize(self, text: str) -> str:
        if self._normalizer is not None:
            # канон апострофов до нормализатора модели — он сам решит, какой символ нужен
            return collapse_spaces(str(self._normalizer(expand_numbers(canonical(text)))))
        return normalize(text, self.apostrophe_style)

    def _emotions(self) -> Any:
        path = self.repo_dir / "emotions_40h.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        return list(data)[:20] if isinstance(data, dict | list) else None

    # ---- синтез ----
    def synth(self, text: str) -> np.ndarray:
        if self.mode == "cli":
            return self._synth_cli(text)
        import torch

        if self.mode == "cross_lingual":
            outputs = self.model.inference_cross_lingual(
                text, str(self.ref_wav), zero_shot_spk_id=SPK_ID, stream=False, text_frontend=False
            )
        elif self.mode == "zero_shot":
            outputs = self.model.inference_zero_shot(
                text, self.ref_text, str(self.ref_wav), zero_shot_spk_id=SPK_ID, stream=False, text_frontend=False
            )
        else:
            outputs = self.model.inference_instruct2(
                text, self.instruct, str(self.ref_wav), stream=False, text_frontend=False
            )
        chunks = [out["tts_speech"] for out in outputs]
        if not chunks:
            raise RuntimeError("модель не вернула звук")
        return torch.cat(chunks, dim=1).squeeze(0).cpu().numpy()

    def _make_view_dir(self) -> Path:
        """Каталог базовой модели для inference.py: файлы базы ссылками, llm.pt — чекпоинт Navoiy."""
        view = Path(tempfile.mkdtemp(prefix="navoiy-base-"))
        for item in self.base_dir.iterdir():
            (view / item.name).symlink_to(item)
        if not (view / "llm.pt").exists():
            (view / "llm.pt").symlink_to(self.checkpoint)
        return view

    def _synth_cli(self, text: str) -> np.ndarray:
        out = Path(tempfile.mkstemp(suffix=".wav")[1])
        cmd = [
            sys.executable,
            str(self.repo_dir / "inference.py"),
            "--cosyvoice-dir",
            str(COSYVOICE_DIR),
            "--base-model-dir",
            str(self._view_dir),
            "--checkpoint",
            str(self.checkpoint),
            "--reference",
            str(self.ref_wav),
            "--text",
            text,
            "--emotion",
            os.environ.get("NAVOIY_EMOTION", "calm"),
            "--output",
            str(out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"inference.py: код {proc.returncode}: {(proc.stderr or proc.stdout)[-800:]}")
        audio, sr = read_wav_mono(out)
        out.unlink(missing_ok=True)
        self.sample_rate = sr
        return audio
