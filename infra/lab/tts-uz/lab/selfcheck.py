"""Проверка образа без запуска модели: python -m lab.selfcheck <кандидат>... — импорты, версии, файлы весов.

Запускается последним шагом сборки (лог сборки Railway) и годится для `railway run`. Код выхода 1 — есть ошибки.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import os
import sys
from pathlib import Path

from lab.candidates import CANDIDATES

CHECKS: dict[str, dict[str, object]] = {
    "navoiy": {
        "paths": ("navoiy-tts/emotion_600h_joint.pt", "CosyVoice2-0.5B/cosyvoice2.yaml", "ref/zero_shot_prompt.wav"),
        "sys_path": (),
        "prepare": "lab.runners.navoiy:prepare_imports",
        "modules": (
            "torch",
            "torchaudio",
            "onnxruntime",
            "whisper",
            "transformers",
            "cosyvoice.cli.cosyvoice",
            "cosyvoice.dataset.processor",
            "matcha.hifigan.models",
        ),
        "packages": ("torch", "torchaudio", "transformers", "onnxruntime", "numpy", "diffusers", "openai-whisper"),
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
        "sys_path": (),
        "modules": ("torch", "sentencepiece", "transformers.models.speecht5"),
        "packages": ("torch", "transformers", "sentencepiece"),
    },
    "tone": {"paths": (), "sys_path": (), "modules": ("numpy",), "packages": ("numpy",)},
}


def check(name: str) -> dict[str, object]:
    spec = CHECKS[name]
    model_dir = CANDIDATES[name].model_dir
    report: dict[str, object] = {"candidate": name, "errors": []}
    errors: list[str] = report["errors"]  # type: ignore[assignment]
    for marker in sorted(model_dir.glob("*FETCH_*.txt")):
        errors.append(f"{marker.name}: {marker.read_text().strip()[:300]}")
    for rel in spec["paths"]:  # type: ignore[attr-defined]
        if not (model_dir / rel).exists():
            errors.append(f"нет файла {model_dir / rel}")
    sys.path[:0] = list(spec["sys_path"])  # type: ignore[arg-type]
    if spec.get("prepare"):
        module_name, _, func = str(spec["prepare"]).partition(":")
        try:
            report["stubs"] = getattr(importlib.import_module(module_name), func)()
        except Exception as exc:
            errors.append(f"{spec['prepare']}: {type(exc).__name__}: {exc}"[:400])
    for module in spec["modules"]:  # type: ignore[attr-defined]
        try:
            importlib.import_module(module)
        except Exception as exc:
            errors.append(f"import {module}: {type(exc).__name__}: {exc}"[:400])
    versions = {}
    for package in spec["packages"]:  # type: ignore[attr-defined]
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    report["versions"] = versions
    sizes = {}
    for path in sorted(p for p in model_dir.rglob("*") if p.is_file() and p.stat().st_size > 50_000_000):
        sizes[str(path.relative_to(model_dir))] = f"{path.stat().st_size / 1e6:.0f} МБ"
    report["large_files"] = sizes
    return report


def main(names: list[str]) -> int:
    names = names or os.environ.get("LAB_CANDIDATES", "tone").split(",")
    failed = False
    for name in names:
        name = name.strip()
        if name not in CHECKS:
            print(f"SELFCHECK неизвестный кандидат {name}")
            return 2
        report = check(name)
        failed |= bool(report["errors"])
        status = "ok" if not report["errors"] else "ОШИБКИ"
        print(f"SELFCHECK {name}: {status} " + json.dumps(report, ensure_ascii=False), flush=True)
    print(
        f"SELFCHECK python {sys.version.split()[0]}, каталог моделей {Path(os.environ.get('LAB_MODELS_DIR', '/models'))}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
