"""Проверка образа: python -m lab.selfcheck [--deep] <кандидат>... — импорты, ссылки yaml, файлы весов, версии.

Запускается при сборке (лог сборки Railway), годится и для `railway run`. Уровни:
1. импорт модулей пути инференса и обход пакетов целиком (cosyvoice, matcha…) — кроме обучения и GPU;
2. ссылки `!new:` / `!name:` / `!apply:` из yaml модели — тем же pydoc.locate, что у hyperpyyaml (так грузится модель);
3. --deep: обёртка модели целиком — загрузка весов и синтез одного слова (как при старте стенда).
Код выхода 1 — есть ошибки.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import pkgutil
import pydoc
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from lab.candidates import CANDIDATES

COSYVOICE_DIR = os.environ.get("NAVOIY_COSYVOICE_DIR", "/opt/CosyVoice")

CHECKS: dict[str, dict[str, Any]] = {
    "navoiy": {
        "paths": ("navoiy-tts/emotion_600h_joint.pt", "CosyVoice2-0.5B/cosyvoice2.yaml", "ref/zero_shot_prompt.wav"),
        "prepare": "lab.runners.navoiy:prepare_imports",
        # путь инференса CosyVoice2 явно (порядок — как при загрузке), затем обход пакетов целиком
        "modules": (
            "torch",
            "torchaudio",
            "onnxruntime",
            "whisper",
            "transformers",
            "hyperpyyaml",
            "matcha.utils",
            "matcha.utils.audio",
            "matcha.models.components.flow_matching",
            "matcha.models.components.decoder",
            "matcha.models.components.transformer",
            "matcha.hifigan.models",
            "cosyvoice.cli.cosyvoice",
            "cosyvoice.cli.frontend",
            "cosyvoice.cli.model",
            "cosyvoice.llm.llm",
            "cosyvoice.flow.flow",
            "cosyvoice.flow.flow_matching",
            "cosyvoice.flow.decoder",
            "cosyvoice.flow.length_regulator",
            "cosyvoice.hifigan.generator",
            "cosyvoice.hifigan.f0_predictor",
            "cosyvoice.hifigan.hifigan",
            "cosyvoice.hifigan.discriminator",
            "cosyvoice.transformer.upsample_encoder",
            "cosyvoice.tokenizer.tokenizer",
            "cosyvoice.dataset.processor",
            "cosyvoice.utils.class_utils",
            "cosyvoice.utils.common",
            "cosyvoice.utils.file_utils",
            "cosyvoice.utils.frontend_utils",
            "cosyvoice.utils.onnx",
            "wetext",
        ),
        "walk": ("cosyvoice", "matcha.models", "matcha.hifigan", "matcha.utils"),
        # обучение, GPU и сервинг — их зависимости (deepspeed, tensorboard, vllm, tensorrt, gradio) в образ не ставятся
        "walk_skip": (
            "cosyvoice.bin",
            "cosyvoice.vllm",
            "cosyvoice.utils.train_utils",
            "cosyvoice.utils.executor",
            "matcha.utils.generate_data_statistics",
            "matcha.utils.monotonic_align",  # Cython-расширение выравнивания для обучения Matcha
            "matcha.models.matcha_tts",
            "matcha.models.baselightningmodule",
        ),
        "yaml": ("CosyVoice2-0.5B/cosyvoice2.yaml", f"{COSYVOICE_DIR}/reference-cosyvoice2.yaml"),
        "packages": (
            "torch",
            "torchaudio",
            "transformers",
            "onnxruntime",
            "numpy",
            "diffusers",
            "openai-whisper",
            "hydra-core",
            "lightning",
            "HyperPyYAML",
            "modelscope",
            "wetext",
            "x-transformers",
            "pyworld",
        ),
    },
    "chatterbox-uz": {
        "paths": (
            "base/t3_cfg.safetensors",
            "base/tokenizer.json",
            "base/conds.pt",
            "adapter/adapter_model.safetensors",
        ),
        "sys_path": (os.environ.get("CHATTERBOX_TOOLKIT_DIR", "/opt/chatterbox-finetuning"),),
        "modules": ("torch", "peft", "perth", "s3tokenizer", "src.chatterbox_.tts"),
        "packages": ("torch", "torchaudio", "transformers", "peft", "chatterbox-tts", "s3tokenizer", "numpy"),
    },
    "speecht5-uz": {
        "paths": ("model/model.safetensors", "model/spm_char.model", "hifigan/config.json"),
        "modules": ("torch", "sentencepiece", "transformers.models.speecht5"),
        "packages": ("torch", "transformers", "sentencepiece"),
    },
    "tone": {"modules": ("numpy",), "packages": ("numpy",)},
}

YAML_REF = re.compile(r"!(?:new|name|apply|module):([A-Za-z_][\w.]*)")


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:500]


def walk_modules(roots: tuple[str, ...], skip: tuple[str, ...]) -> tuple[int, list[str]]:
    """Импортировать все модули пакетов roots (кроме skip и их подмодулей); вернуть (число, ошибки)."""
    count, errors = 0, []
    for root in roots:
        try:
            package = importlib.import_module(root)
        except Exception as exc:  # ошибка самого пакета — в список, обход дальше
            errors.append(f"import {root}: {_err(exc)}")
            continue
        paths = getattr(package, "__path__", None)
        if not paths:
            continue
        for info in pkgutil.walk_packages(paths, prefix=f"{root}.", onerror=lambda name: None):
            name = info.name
            if any(name == s or name.startswith(s + ".") for s in skip):
                continue
            count += 1
            try:
                importlib.import_module(name)
            except Exception as exc:
                errors.append(f"import {name}: {_err(exc)}")
    return count, errors


def yaml_references(paths: list[Path]) -> tuple[Path | None, list[str], list[str]]:
    """Ссылки на классы и функции из первого найденного yaml; каждую — через pydoc.locate, как hyperpyyaml."""
    for path in paths:
        if path.exists():
            refs = sorted(set(YAML_REF.findall(path.read_text())))
            errors = []
            for ref in refs:
                try:
                    if pydoc.locate(ref) is None:
                        errors.append(f"yaml {ref}: не найдено")
                except Exception as exc:  # pydoc.ErrorDuringImport — как в логе Railway
                    errors.append(f"yaml {ref}: {_err(exc)}")
            return path, refs, errors
    return None, [], [f"yaml не найден: {[str(p) for p in paths]}"]


def deep(name: str) -> tuple[dict[str, Any], list[str]]:
    """Загрузка модели и синтез одного слова — тем же кодом, что на стенде."""
    from lab import env
    from lab.phrases import WARMUP_TEXT

    candidate = CANDIDATES[name]
    module_name, _, class_name = candidate.runner.partition(":")
    report: dict[str, Any] = {}
    try:
        t0 = time.perf_counter()
        runner = getattr(importlib.import_module(module_name), class_name)(candidate, env.default_threads())
        report["runner"] = runner.load()
        report["load_seconds"] = round(time.perf_counter() - t0, 1)
        text = runner.normalize(WARMUP_TEXT)
        t1 = time.perf_counter()
        audio = runner.synth(text)
        seconds = time.perf_counter() - t1
        length = float(len(audio)) / runner.sample_rate
        report.update(
            text=text,
            synth_seconds=round(seconds, 2),
            audio_seconds=round(length, 2),
            peak_rss_mb=round(env.peak_rss_bytes() / 1024 / 1024),
        )
        if length < 0.2:
            return report, [f"deep: звук слишком короткий ({length:.2f} с)"]
        return report, []
    except BaseException as exc:  # любой сбой — в отчёт сборки
        report["traceback"] = traceback.format_exc()[-3000:]
        return report, [f"deep: {_err(exc)}"]


def check(name: str, with_deep: bool) -> dict[str, Any]:
    spec = CHECKS[name]
    model_dir = CANDIDATES[name].model_dir
    errors: list[str] = []
    report: dict[str, Any] = {"candidate": name, "errors": errors}
    for marker in sorted(model_dir.glob("*FETCH_*.txt")):
        errors.append(f"{marker.name}: {marker.read_text().strip()[:300]}")
    for rel in spec.get("paths", ()):
        if not (model_dir / rel).exists():
            errors.append(f"нет файла {model_dir / rel}")
    sys.path[:0] = list(spec.get("sys_path", ()))
    if spec.get("prepare"):
        module_name, _, func = str(spec["prepare"]).partition(":")
        try:
            report["stubs"] = getattr(importlib.import_module(module_name), func)()
        except Exception as exc:
            errors.append(f"{spec['prepare']}: {_err(exc)}")
    for module in spec.get("modules", ()):
        try:
            importlib.import_module(module)
        except Exception as exc:
            errors.append(f"import {module}: {_err(exc)}")
    if spec.get("walk"):
        count, walk_errors = walk_modules(spec["walk"], spec.get("walk_skip", ()))
        report["walked_modules"] = count
        errors.extend(walk_errors)
    if spec.get("yaml"):
        yaml_paths = [p if p.is_absolute() else model_dir / p for p in map(Path, spec["yaml"])]
        used, refs, yaml_errors = yaml_references(yaml_paths)
        report["yaml"] = {"file": str(used) if used else None, "references": len(refs)}
        errors.extend(yaml_errors)
    versions = {}
    for package in spec.get("packages", ()):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    report["versions"] = versions
    report["large_files"] = {
        str(p.relative_to(model_dir)): f"{p.stat().st_size / 1e6:.0f} МБ"
        for p in sorted(model_dir.rglob("*"))
        if p.is_file() and p.stat().st_size > 50_000_000
    }
    if with_deep and not errors:
        report["deep"], deep_errors = deep(name)
        errors.extend(deep_errors)
    elif with_deep:
        report["deep"] = "пропущено: сначала исправить ошибки выше"
    return report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deep", action="store_true", help="загрузить модель и синтезировать одно слово")
    parser.add_argument("candidates", nargs="*")
    args = parser.parse_args(argv)
    names = args.candidates or os.environ.get("LAB_CANDIDATES", "tone").split(",")
    failed = False
    for name in (n.strip() for n in names):
        if name not in CHECKS:
            print(f"SELFCHECK неизвестный кандидат {name}")
            return 2
        report = check(name, args.deep)
        failed |= bool(report["errors"])
        status = "ok" if not report["errors"] else f"ОШИБКИ ({len(report['errors'])})"
        trace = report["deep"].pop("traceback", None) if isinstance(report.get("deep"), dict) else None
        print(f"SELFCHECK {name}: {status} " + json.dumps(report, ensure_ascii=False, default=str), flush=True)
        for error in report["errors"]:
            print(f"SELFCHECK {name} ошибка: {error}", flush=True)
        if trace:
            print(trace, flush=True)
    models_dir = os.environ.get("LAB_MODELS_DIR", "/models")
    print(f"SELFCHECK python {sys.version.split()[0]}, каталог моделей {models_dir}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
