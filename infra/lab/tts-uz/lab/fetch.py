"""Скачивание весов при сборке образа: python fetch.py <кандидат>... (без импорта остального стенда — свой слой кеша).

Ревизии — из переменных окружения (ARG Dockerfile): закреплены коммитом Hugging Face (коммит фиксирует и содержимое
LFS-файлов). В лог сборки и в /models/<кандидат>/<источник>.MANIFEST.json пишутся фактический коммит, размеры и SHA-256
файлов — для закрепления сумм при переносе в services/tts. Сбой скачивания не валит сборку (кроме LAB_FETCH_STRICT=1):
пишется <источник>.FETCH_FAILED.txt, страница стенда покажет «не удалось: причина».
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

MODELS_DIR = Path(os.environ.get("LAB_MODELS_DIR", "/models"))


@dataclass(frozen=True)
class Source:
    slug: str
    repo: str
    revision_env: str
    default_revision: str
    target: str  # подкаталог /models/<кандидат>/
    allow: tuple[str, ...]
    repo_type: str = "model"
    optional: bool = False  # сбой — предупреждение, кандидат работает (запасной путь в обёртке)
    renames: tuple[tuple[str, str], ...] = field(default=())  # копии: (из, в) внутри target
    show: tuple[str, ...] = ()  # файлы, чьё содержимое (начало) печатается в лог сборки

    @property
    def revision(self) -> str:
        return os.environ.get(self.revision_env, "").strip() or self.default_revision


SOURCES: dict[str, tuple[Source, ...]] = {
    "navoiy": (
        Source(
            slug="navoiy-tts",
            repo="aisha-org/navoiy-tts",
            revision_env="NAVOIY_REVISION",
            default_revision="9445f41ee5f38bd3a34eb16b0279dc05f9997fc2",
            target="navoiy-tts",
            allow=(
                "emotion_600h_joint.pt",
                "emotions_40h.json",
                "inference.py",
                "requirements.txt",
                "uztts/*",
                "uztts/**",
                "demo/manifest.json",
                "LICENSE",
                "NOTICE",
                "README.md",
            ),
            show=("requirements.txt", "inference.py", "emotions_40h.json"),
        ),
        Source(
            slug="cosyvoice2-base",
            repo="FunAudioLLM/CosyVoice2-0.5B",
            revision_env="COSYVOICE2_REVISION",
            default_revision="eec1ae6c79877dbd9379285cf8789c9e0879293d",
            target="CosyVoice2-0.5B",
            # llm.pt (2 ГБ) не нужен: его заменяет чекпоинт Navoiy; *.zip/*.plan/*.onnx эстиматора — только для GPU
            allow=(
                "cosyvoice2.yaml",
                "flow.pt",
                "hift.pt",
                "campplus.onnx",
                "speech_tokenizer_v2.onnx",
                "spk2info.pt",
                "CosyVoice-BlankEN/*",
                "README.md",
            ),
        ),
    ),
    "chatterbox-uz": (
        Source(
            slug="chatterbox-base",
            repo="ResembleAI/chatterbox",
            revision_env="CHATTERBOX_BASE_REVISION",
            default_revision="5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
            target="base",
            allow=(
                "ve.safetensors",
                "t3_cfg.safetensors",
                "s3gen.safetensors",
                "conds.pt",
                "grapheme_mtl_merged_expanded_v1.json",
            ),
            # режим Standard инструментария: tokenizer.json = графемный словарь Chatterbox Multilingual (2454)
            renames=(("grapheme_mtl_merged_expanded_v1.json", "tokenizer.json"),),
        ),
        Source(
            slug="chatterbox-uz-adapter",
            repo="UAzimov/Uzbek-tts-chatterbox",
            revision_env="CHATTERBOX_UZ_REVISION",
            default_revision="5b0c928a68894bd0c33ea7773d8a30ff191a9ef5",
            target="adapter",
            allow=("adapter_model.safetensors", "adapter_config.json", "scripts/*", "docs/*", "README.md"),
            show=("adapter_config.json", "docs/ADAPTER_RECONSTRUCTION.md", "scripts/uz_normalize.py"),
        ),
    ),
    "speecht5-uz": (
        Source(
            slug="speecht5-uz",
            repo="Beehzod/Uzbek_tts_model",
            revision_env="SPEECHT5_UZ_REVISION",
            default_revision="664ef00152815fd51817b00c5f6072fd14bd1714",
            target="model",
            allow=("*.json", "model.safetensors", "spm_char.model"),
        ),
        Source(
            slug="speecht5-hifigan",
            repo="microsoft/speecht5_hifigan",
            revision_env="SPEECHT5_HIFIGAN_REVISION",
            default_revision="main",
            target="hifigan",
            allow=("config.json", "*.safetensors", "pytorch_model.bin"),
        ),
        Source(
            slug="cmu-arctic-xvectors",
            repo="Matthijs/cmu-arctic-xvectors",
            revision_env="XVECTORS_REVISION",
            default_revision="5c1297a9eb6c91714ea77c0d4ac5aca9b6a952e5",
            target="xvectors",
            allow=("spkrec-xvect.zip", "README.md"),
            repo_type="dataset",
            optional=True,
        ),
    ),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_commit(source: Source) -> str | None:
    from huggingface_hub import HfApi

    try:
        api = HfApi()
        if source.repo_type == "dataset":
            return api.dataset_info(source.repo, revision=source.revision).sha
        return api.model_info(source.repo, revision=source.revision).sha
    except Exception as exc:
        print(f"  коммит не определён: {exc}", flush=True)
        return None


def fetch(candidate: str, source: Source) -> bool:
    from huggingface_hub import snapshot_download

    base = MODELS_DIR / candidate
    target = base / source.target
    target.mkdir(parents=True, exist_ok=True)
    print(f"[fetch] {candidate}/{source.slug}: {source.repo}@{source.revision} → {target}", flush=True)
    t0 = time.monotonic()
    snapshot_download(
        repo_id=source.repo,
        repo_type=source.repo_type,
        revision=source.revision,
        local_dir=str(target),
        allow_patterns=list(source.allow),
    )
    shutil.rmtree(target / ".cache", ignore_errors=True)
    for src, dst in source.renames:
        shutil.copyfile(target / src, target / dst)
    files = []
    for path in sorted(p for p in target.rglob("*") if p.is_file()):
        files.append({"path": str(path.relative_to(target)), "size": path.stat().st_size, "sha256": sha256(path)})
    if not files:
        raise RuntimeError(f"ни одного файла по шаблонам {source.allow}")
    commit = resolve_commit(source)
    manifest = {
        "repo": source.repo,
        "repo_type": source.repo_type,
        "revision": source.revision,
        "commit": commit,
        "target": str(target),
        "seconds": round(time.monotonic() - t0, 1),
        "files": files,
    }
    (base / f"{source.slug}.MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    pinned = "закреплён" if commit and source.revision == commit else "НЕ закреплён — закрепить коммит ниже в ARG"
    print(f"  коммит {commit} ({pinned}); {len(files)} файлов за {manifest['seconds']} с", flush=True)
    for f in files:
        print(f"  {f['sha256']}  {f['size']:>13,}  {f['path']}", flush=True)
    print("LAB_FETCH " + json.dumps({"candidate": candidate, **manifest}, ensure_ascii=False), flush=True)
    for name in source.show:
        path = target / name
        if path.exists():
            text = path.read_text(errors="replace")
            print(f"  --- {name} ({len(text)} симв., начало) ---\n{text[:6000]}\n  --- конец {name} ---", flush=True)
    return True


def main(candidates: list[str]) -> int:
    strict = os.environ.get("LAB_FETCH_STRICT", "0") == "1"
    failed = 0
    for candidate in candidates:
        if candidate not in SOURCES:
            print(f"[fetch] неизвестный кандидат {candidate}; есть {sorted(SOURCES)}", flush=True)
            return 2
        for source in SOURCES[candidate]:
            marker_dir = MODELS_DIR / candidate
            marker_dir.mkdir(parents=True, exist_ok=True)
            try:
                fetch(candidate, source)
            except Exception as exc:  # сбой источника не валит сборку — страница покажет причину
                kind = "FETCH_WARNING" if source.optional else "FETCH_FAILED"
                reason = f"{source.repo}@{source.revision}: {type(exc).__name__}: {exc}"
                (marker_dir / f"{source.slug}.{kind}.txt").write_text(reason)
                print(f"[fetch] {kind} {reason}\n{traceback.format_exc()[-2000:]}", flush=True)
                failed += 0 if source.optional else 1
    if failed and strict:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
