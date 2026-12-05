"""Chatterbox-uz (UAzimov/Uzbek-tts-chatterbox, MIT) — LoRA-адаптер поверх ResembleAI/chatterbox.

Как в инструментарии дообучения (gokhaneraslan/chatterbox-finetuning, режим Standard, его же код модели в образе):
T3 из t3_cfg.safetensors (Llama 0.5B, словарь 704) → словарь текста расширяется до размера адаптера (2454, графемный
токенизатор Chatterbox Multilingual = tokenizer.json) → PEFT-адаптер (LoRA r=128 на q/k/v/o/gate/up/down и spkr_enc,
text_emb и text_head целиком) → merge_and_unload (LoRA вливается в веса: на CPU без лишних умножений).

Голос — встроенный conds.pt базовой модели (без клонирования). CHATTERBOX_REF_URL (https, скачивается при старте)
или CHATTERBOX_REF_WAV (путь в образе) — референс вместо него, только голос с согласием диктора.
CHATTERBOX_GEN — JSON с параметрами generate (по умолчанию как в карточке: без параметров).
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

from lab.runners.base import Runner, reference_from_env, set_torch_threads
from lab.textnorm import apply_style, canonical, collapse_spaces, normalize

log = logging.getLogger("lab.chatterbox")

TOOLKIT_DIR = Path(os.environ.get("CHATTERBOX_TOOLKIT_DIR", "/opt/chatterbox-finetuning"))


def adapter_text_vocab(adapter_file: Path) -> int:
    """Размер словаря текста адаптера — по форме сохранённого text_emb (modules_to_save)."""
    from safetensors import safe_open

    with safe_open(str(adapter_file), framework="pt") as f:
        for key in f.keys():
            if key.endswith("text_emb.weight"):
                return int(f.get_slice(key).get_shape()[0])
    raise RuntimeError(f"{adapter_file.name}: нет text_emb.weight — это не адаптер Chatterbox-uz")


def resize_text_vocab(t3: Any, vocab: int) -> int:
    """Расширить text_emb / text_head T3 до vocab на месте (старые строки сохраняются, новые — среднее).

    Значения новых строк не важны: адаптер перезаписывает text_emb и text_head целиком. На месте, а не новой T3, —
    чтобы не держать две копии модели в памяти.
    """
    import torch
    from torch import nn

    old_emb, old_head = t3.text_emb, t3.text_head
    old = old_emb.num_embeddings
    if vocab == old:
        return old
    keep = min(old, vocab)
    new_emb = nn.Embedding(vocab, old_emb.embedding_dim)
    new_head = nn.Linear(old_head.in_features, vocab, bias=old_head.bias is not None)
    with torch.no_grad():
        new_emb.weight[:keep] = old_emb.weight[:keep]
        new_head.weight[:keep] = old_head.weight[:keep]
        if vocab > old:
            new_emb.weight[old:] = old_emb.weight.mean(dim=0)
            new_head.weight[old:] = old_head.weight.mean(dim=0)
        if old_head.bias is not None:
            new_head.bias.zero_()
            new_head.bias[:keep] = old_head.bias[:keep]
    t3.text_emb, t3.text_head = new_emb, new_head
    t3.hp.text_tokens_dict_size = vocab
    return old


def verify_adapter_loaded(peft_model: Any, adapter_file: Path) -> int:
    """Все тензоры файла адаптера легли в модель и совпадают по значению.

    PEFT при несовпадении имён модулей лишь предупреждает — синтез шёл бы от базовой английской модели.
    """
    import torch
    from peft import get_peft_model_state_dict
    from safetensors.torch import load_file

    saved = load_file(str(adapter_file))
    current = get_peft_model_state_dict(peft_model)
    missing, extra = sorted(set(saved) - set(current)), sorted(set(current) - set(saved))
    if missing or extra:
        raise RuntimeError(
            f"адаптер не совпал с моделью: нет в модели {len(missing)} ({missing[:3]}), нет в файле {len(extra)} ({extra[:3]})"
        )
    differ = [k for k in saved if not torch.equal(saved[k].to(current[k].dtype), current[k].cpu())]
    if differ:
        raise RuntimeError(f"веса адаптера не загрузились: {len(differ)} тензоров отличаются ({differ[:3]})")
    return len(saved)


class ChatterboxUzRunner(Runner):
    sample_rate = 24000
    apostrophe_style = "ascii"  # карточка: «Apostrophes must be ASCII '»

    def load(self) -> dict[str, Any]:
        info: dict[str, Any] = set_torch_threads(self.threads)
        base_dir = self.model_dir / "base"
        adapter_dir = self.model_dir / "adapter"
        adapter_file = adapter_dir / "adapter_model.safetensors"
        for path in (base_dir / "t3_cfg.safetensors", base_dir / "tokenizer.json", adapter_file):
            if not path.exists():
                raise FileNotFoundError(path)
        sys.path.insert(0, str(TOOLKIT_DIR))
        from peft import PeftModel
        from src.chatterbox_.tts import ChatterboxTTS

        engine = ChatterboxTTS.from_local(base_dir, device="cpu")
        vocab = adapter_text_vocab(adapter_file)
        old_vocab = resize_text_vocab(engine.t3, vocab)
        self.vocab = engine.tokenizer.tokenizer.get_vocab()
        if len(self.vocab) != vocab:
            raise RuntimeError(f"tokenizer.json: {len(self.vocab)} токенов, а адаптер обучен на {vocab}")
        peft_model = PeftModel.from_pretrained(engine.t3, str(adapter_dir), is_trainable=False)
        adapter_keys = verify_adapter_loaded(peft_model, adapter_file)
        engine.t3 = peft_model.merge_and_unload().eval()
        self.engine = engine

        ref = reference_from_env("CHATTERBOX")
        self.gen_kwargs: dict[str, Any] = json.loads(os.environ.get("CHATTERBOX_GEN", "") or "{}")
        if ref:
            engine.prepare_conditionals(str(ref), exaggeration=float(self.gen_kwargs.get("exaggeration", 0.5)))
            voice = f"референс {ref.name} (CHATTERBOX_REF_URL / CHATTERBOX_REF_WAV)"
        elif engine.conds is not None:
            voice = "встроенный conds.pt ResembleAI/chatterbox"
        else:
            raise RuntimeError("нет conds.pt и не задан CHATTERBOX_REF_WAV — голосу неоткуда взяться")
        self._normalize_uz, normalizer = self._find_normalizer(adapter_dir)
        self.sample_rate = int(engine.sr)
        adapter_config = json.loads((adapter_dir / "adapter_config.json").read_text())
        info.update(
            voice=voice,
            text_vocab=f"{old_vocab} → {vocab}",
            adapter_tensors=adapter_keys,
            lora={k: adapter_config.get(k) for k in ("r", "lora_alpha", "target_modules", "modules_to_save")},
            generate=self.gen_kwargs or "по умолчанию (exaggeration 0.5, cfg_weight 0.5, temperature 0.8)",
            normalizer=normalizer,
            toolkit_commit=os.environ.get("CHATTERBOX_TOOLKIT_COMMIT"),
            watermark="Perth (неслышимый, встроен в Chatterbox)",
        )
        return info

    @staticmethod
    def _find_normalizer(adapter_dir: Path) -> tuple[Any, str]:
        """scripts/uz_normalize.py из репозитория адаптера (normalize_uz: числа словами, апострофы → ')."""
        path = adapter_dir / "scripts" / "uz_normalize.py"
        if os.environ.get("CHATTERBOX_NORMALIZER", "auto") != "lab" and path.exists():
            try:
                spec = importlib.util.spec_from_file_location("uz_normalize", path)
                assert spec and spec.loader
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                fn = module.normalize_uz
                fn("1991-yil 31-avgustda soat 9 da")
                return fn, "scripts/uz_normalize.py normalize_uz (репозиторий модели)"
            except Exception as exc:
                log.warning("uz_normalize.py не подошёл: %s", exc)
        return None, "lab.textnorm (ASCII «'», числа словами)"

    def normalize(self, text: str) -> str:
        if self._normalize_uz is not None:
            return collapse_spaces(apply_style(canonical(str(self._normalize_uz(canonical(text)))), "ascii"))
        return normalize(text, self.apostrophe_style)

    def known_char(self, ch: str) -> bool | None:
        return ch in self.vocab

    def synth(self, text: str) -> np.ndarray:
        wav = self.engine.generate(text, **self.gen_kwargs)
        if isinstance(wav, tuple):
            wav = wav[0]
        return wav.squeeze().cpu().numpy()
