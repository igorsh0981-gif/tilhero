"""Нормализация текста (перенос стенда: апострофы канона → ASCII, числа словами), символы вне словаря модели, деление
длинного текста, растяжение кадров для медленной скорости, x-vector голосов из архива, закрепление весов в образе."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest

from tilhero_tts_uz.audio import join, stretch_frames, to_wav
from tilhero_tts_uz.settings import HIFIGAN_COMMIT, SPEECHT5_UZ_COMMIT
from tilhero_tts_uz.textnorm import (
    expand_numbers,
    model_text,
    number_words,
    ordinal_words,
    request_text,
    split_segments,
)
from tilhero_tts_uz.xvectors import XVectorError, load_xvector

SERVICE = Path(__file__).resolve().parents[1]


def ascii_known(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch in "'.,!?-:; ")


# ---------------------------------------------------------------- текст


@pytest.mark.parametrize("n,words", [(0, "nol"), (5, "besh"), (10, "oʻn"), (14, "oʻn toʻrt"), (100, "yuz"),
                                     (250, "ikki yuz ellik"), (12000, "oʻn ikki ming"),
                                     (1991, "bir ming toʻqqiz yuz toʻqson bir"), (2_000_000, "ikki million")])
def test_number_words(n: int, words: str) -> None:
    assert number_words(n) == words


def test_ordinals_time_and_spaced_thousands() -> None:
    assert (ordinal_words(1), ordinal_words(2), ordinal_words(20)) == ("birinchi", "ikkinchi", "yigirmanchi")
    assert expand_numbers("1991-yil") == "bir ming toʻqqiz yuz toʻqson birinchi yil"
    assert expand_numbers("soat 9:00 va 21:45") == "soat toʻqqiz va yigirma bir qirq besh"
    assert expand_numbers("12 000 soʻm, 3 ta") == "oʻn ikki ming soʻm, uch ta"
    assert expand_numbers("1234567890123") == " ".join(["bir", "ikki", "uch", "toʻrt", "besh", "olti", "yetti",
                                                         "sakkiz", "toʻqqiz", "nol", "bir", "ikki", "uch"])


def test_request_text_is_canonical() -> None:
    assert request_text("  O'zbekiston   bayrogʻi ", 200) == "Oʻzbekiston bayrogʻi"
    assert request_text("Moʼjiza", 200) == "Moʼjiza"  # явный тутук после o сохраняется (canon)
    assert request_text("'Salom' dedi", 200) == "Salomʼ dedi"  # кавычка в начале слова убирается
    for bad in ("Салом", "你好", "", "123", "a" * 11):
        assert request_text(bad, 10) is None


def test_model_text_apostrophe_styles_and_unknown_chars() -> None:
    assert model_text("Oʻzbek sanʼati", "ascii", ascii_known) == ("O'zbek san'ati", 0)
    assert model_text("Oʻzbek sanʼati", "drop", ascii_known) == ("Ozbek sanati", 0)
    assert model_text("«Choy» — 2 ta…", "ascii", ascii_known) == ("Choy, ikki ta...", 0)
    text, dropped = model_text("Zoë ♥ keldi ✓", "ascii", ascii_known)
    assert text == "Zoe keldi" and dropped == 2
    assert model_text("ʻʼ", "drop", ascii_known) == ("", 0)


def test_split_segments() -> None:
    assert split_segments("Salom!", 150) == ["Salom!"]
    assert split_segments("", 150) == []
    text = "Bir. Ikki uch. " + "soʻz " * 30
    segments = split_segments(text, 40)
    assert all(len(s) <= 40 for s in segments) and " ".join(segments) == " ".join(text.split())
    assert segments[0] == "Bir. Ikki uch."  # короткие предложения — вместе, длинное — по словам
    assert split_segments("x" * 95, 40) == ["x" * 40, "x" * 40, "x" * 15]


# ---------------------------------------------------------------- звук


def test_stretch_frames_keeps_bands_changes_length() -> None:
    frames = np.stack([np.linspace(0, 1, 100), np.linspace(5, 6, 100)], axis=1).astype(np.float32)
    slow = stretch_frames(frames, 0.85)
    assert slow.shape == (118, 2) and slow.dtype == np.float32
    assert np.allclose(slow[0], frames[0]) and np.allclose(slow[-1], frames[-1])
    assert np.all(np.diff(slow[:, 0]) > 0)  # интерполяция монотонной полосы монотонна
    assert stretch_frames(frames, 1.0) is frames
    assert stretch_frames(frames, 2.0).shape == (50, 2)


def test_join_and_wav() -> None:
    a, b = np.full(100, 0.5, np.float32), np.full(50, -0.5, np.float32)
    joined = join([a, b], pause_ms=10)
    assert joined.size == 100 + 160 + 50 and not joined[100:260].any()
    wav = to_wav(joined)
    assert wav[:4] == b"RIFF" and len(wav) == 44 + 2 * joined.size


# ---------------------------------------------------------------- голоса


def xvector_zip(path: Path, names: dict[str, float], dim: int = 512) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, value in names.items():
            buf = io.BytesIO()
            np.save(buf, np.full(dim, value, dtype=np.float32))
            zf.writestr(f"spkrec-xvect/{name}.npy", buf.getvalue())
    return path


def test_xvector_by_speaker_and_utterance(tmp_path: Path) -> None:
    archive = xvector_zip(tmp_path / "x.zip", {"cmu_us_slt_arctic-wav-arctic_a0001": 1.0,
                                               "cmu_us_slt_arctic-wav-arctic_a0508": 2.0,
                                               "cmu_us_bdl_arctic-wav-arctic_b0002": 3.0,
                                               "cmu_us_bdl_arctic-wav-arctic_a0003": 4.0})
    slt = load_xvector(archive, "slt")  # фраза голоса стенда
    assert (slt.name, float(slt.vector[0]), slt.fallback) == ("cmu_us_slt_arctic-wav-arctic_a0508", 2.0, False)
    assert float(load_xvector(archive, "slt-a0001").vector[0]) == 1.0
    bdl = load_xvector(archive, "bdl")  # нет a0508 — первая фраза диктора по алфавиту
    assert (bdl.name, bdl.fallback) == ("cmu_us_bdl_arctic-wav-arctic_a0003", True)
    with pytest.raises(XVectorError, match="no x-vector"):
        load_xvector(archive, "bdl-a0508")  # явно заданной фразы нет
    with pytest.raises(XVectorError, match="speaker 'rms'"):
        load_xvector(archive, "rms")
    bad = xvector_zip(tmp_path / "bad.zip", {"cmu_us_rms_arctic-wav-arctic_a0508": 1.0}, dim=10)
    with pytest.raises(XVectorError, match="512-dim"):
        load_xvector(bad, "rms")


# ---------------------------------------------------------------- образ: веса закреплены


def test_weights_pinned_by_commit_and_sha256() -> None:
    dockerfile = (SERVICE / "Dockerfile").read_text(encoding="utf-8")
    sums = [line.split("  ") for line in (SERVICE / "weights.sha256").read_text().splitlines() if line]
    assert all(re.fullmatch(r"[0-9a-f]{64}", s) for s, _ in sums) and len({p for _, p in sums}) == len(sums) == 12
    # коммиты ARG = коммиты в идентификаторе модели (settings), ветки вроде main не допускаются
    for arg, commit in (("SPEECHT5_UZ_COMMIT", SPEECHT5_UZ_COMMIT), ("HIFIGAN_COMMIT", HIFIGAN_COMMIT)):
        assert dockerfile.count(f"ARG {arg}={commit}") == 2, arg  # стадия весов и итоговая (ENV модели)
    assert "ARG XVECTORS_COMMIT=5c1297a9eb6c91714ea77c0d4ac5aca9b6a952e5" in dockerfile
    # каждый файл списка скачивается, лишних нет; сверка — sha256sum --strict
    downloaded = {f"speecht5/{f}" for f in re.search(r"for f in (added_tokens\.json.*?); do fetch \"\$m", dockerfile,
                                                     re.S).group(1).replace("\\", " ").split()}
    downloaded |= {"hifigan/config.json", "hifigan/pytorch_model.bin", "xvectors/README.md",
                   "xvectors/spkrec-xvect.zip"}
    assert {p for _, p in sums} == downloaded
    assert "sha256sum --strict -c SHA256SUMS" in dockerfile and "python -m tilhero_tts_uz.selfcheck" in dockerfile
    assert "HF_HUB_OFFLINE=1" in dockerfile and "\nUSER app" in dockerfile
    reqs = (SERVICE / "requirements-model.txt").read_text()
    assert "torch==2.6.0+cpu" in reqs and "transformers==4.46.3" in reqs and "sentencepiece==0.2.3" in reqs
    assert all("==" in line for line in reqs.splitlines() if line and not line.startswith("#"))
    assert "download.pytorch.org/whl/cpu" in dockerfile and "-c /tmp/workspace-constraints.txt" in dockerfile
