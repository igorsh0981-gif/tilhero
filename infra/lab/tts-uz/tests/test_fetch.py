"""Сборочный загрузчик весов на подменённом huggingface_hub: MANIFEST, копии файлов, маркеры сбоя, строгий режим."""

from __future__ import annotations

import fnmatch
import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

FETCH = Path(__file__).resolve().parent.parent / "lab" / "fetch.py"


def load_fetch(models: Path, monkeypatch: pytest.MonkeyPatch, fail: set[str]) -> Any:
    calls: list[dict[str, Any]] = []

    def snapshot_download(**kwargs: Any) -> str:
        calls.append(kwargs)
        if kwargs["repo_id"] in fail:
            raise OSError(f"404 {kwargs['repo_id']}")
        target = Path(kwargs["local_dir"])
        names = ("a.bin", "config.json", "grapheme_mtl_merged_expanded_v1.json", "sub/c.json", "spkrec-xvect.zip")
        for name in (*names, "adapter_model.safetensors", "skip.txt"):
            if any(fnmatch.fnmatch(name, p) for p in kwargs["allow_patterns"]):
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                (target / name).write_text(f"{kwargs['repo_id']}:{name}")
        (target / ".cache" / "huggingface").mkdir(parents=True, exist_ok=True)
        return str(target)

    class HfApi:
        def model_info(self, repo: str, revision: str) -> Any:
            return types.SimpleNamespace(sha="c0ffee" if revision == "main" else revision)

        dataset_info = model_info

    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = snapshot_download  # type: ignore[attr-defined]
    hub.HfApi = HfApi  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setenv("LAB_MODELS_DIR", str(models))
    spec = importlib.util.spec_from_file_location("lab_fetch_under_test", FETCH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # dataclass ищет свой модуль в sys.modules
    spec.loader.exec_module(module)
    module.calls = calls
    return module


def test_fetch_writes_manifest_and_tokenizer_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHATTERBOX_BASE_REVISION", raising=False)
    fetch = load_fetch(tmp_path, monkeypatch, fail=set())
    assert fetch.main(["chatterbox-uz"]) == 0
    base = tmp_path / "chatterbox-uz" / "base"
    assert (base / "tokenizer.json").read_text() == (base / "grapheme_mtl_merged_expanded_v1.json").read_text()
    assert not (base / ".cache").exists()
    manifest = json.loads((tmp_path / "chatterbox-uz" / "chatterbox-base.MANIFEST.json").read_text())
    assert manifest["repo"] == "ResembleAI/chatterbox"
    assert manifest["commit"] == manifest["revision"] == "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18"
    assert {f["path"] for f in manifest["files"]} == {"grapheme_mtl_merged_expanded_v1.json", "tokenizer.json"}
    assert all(len(f["sha256"]) == 64 for f in manifest["files"])
    assert fetch.calls[0]["revision"] == "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18"


def test_revision_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPEECHT5_HIFIGAN_REVISION", "deadbeef")
    fetch = load_fetch(tmp_path, monkeypatch, fail=set())
    assert fetch.main(["speecht5-uz"]) == 0
    hifigan = next(c for c in fetch.calls if c["repo_id"] == "microsoft/speecht5_hifigan")
    assert hifigan["revision"] == "deadbeef"
    xvec = next(c for c in fetch.calls if c["repo_id"] == "Matthijs/cmu-arctic-xvectors")
    assert xvec["repo_type"] == "dataset"


def test_failures_leave_markers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetch = load_fetch(tmp_path, monkeypatch, fail={"Beehzod/Uzbek_tts_model", "Matthijs/cmu-arctic-xvectors"})
    monkeypatch.delenv("LAB_FETCH_STRICT", raising=False)
    assert fetch.main(["speecht5-uz"]) == 0  # сборка не падает — страница покажет причину
    root = tmp_path / "speecht5-uz"
    assert "404 Beehzod/Uzbek_tts_model" in (root / "speecht5-uz.FETCH_FAILED.txt").read_text()
    assert (root / "cmu-arctic-xvectors.FETCH_WARNING.txt").exists()  # x-vector не обязателен
    assert (root / "speecht5-hifigan.MANIFEST.json").exists()
    monkeypatch.setenv("LAB_FETCH_STRICT", "1")
    assert fetch.main(["speecht5-uz"]) == 1
    assert fetch.main(["nope"]) == 2
