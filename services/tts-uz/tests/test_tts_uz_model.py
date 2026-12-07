"""Код настоящей модели (`SpeechT5Engine`) на «игрушечных» весах той же архитектуры — как обёртку стенда
(`infra/lab/tts-uz/tests/test_runners.py`): символьный SentencePiece, малый SpeechT5 и HiFi-GAN, архив x-vector.
Проверяет загрузку тем же путём, что в образе (каталоги speecht5/, hifigan/, xvectors/), два голоса, апостроф модели,
словарь символов, медленную скорость растяжением спектрограммы (длина × 1/0,85 при том же seed) и тестовый синтез.

Нужны torch, transformers и sentencepiece (стек образа, requirements-model.txt) — в окружении workspace их нет, в CI
тест пропускается. Локально: окружение с `uv pip install torch==2.6.0 transformers==4.46.3 sentencepiece==0.2.3` и
`PYTHONPATH=<его site-packages> uv run --offline pytest services/tts-uz/tests/test_tts_uz_model.py`."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pytest
from conftest import make_settings

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
spm = pytest.importorskip("sentencepiece")

from tilhero_tts_uz.speecht5 import SpeechT5Engine  # noqa: E402
from tilhero_tts_uz.synth import Synthesizer  # noqa: E402


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("tts-uz-model")
    corpus = root / "corpus.txt"
    corpus.write_text("\n".join(["Salom rahmat. Kechirasiz, qayerda? 'Yo'q' - ha! do'stim o'n ikki ming",
                                 "ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz"] * 50))
    spm.SentencePieceTrainer.train(input=str(corpus), model_prefix=str(root / "spm_char"), model_type="char",
                                   vocab_size=70, hard_vocab_limit=False, bos_id=0, pad_id=1, eos_id=2, unk_id=3,
                                   character_coverage=1.0)
    model, vocoder, xvectors = root / "speecht5", root / "hifigan", root / "xvectors"
    tokenizer = transformers.SpeechT5Tokenizer(vocab_file=str(root / "spm_char.model"))
    transformers.SpeechT5Processor(transformers.SpeechT5FeatureExtractor(), tokenizer).save_pretrained(str(model))
    config = transformers.SpeechT5Config(
        vocab_size=len(tokenizer), hidden_size=32, encoder_layers=1, decoder_layers=1, encoder_attention_heads=2,
        decoder_attention_heads=2, encoder_ffn_dim=64, decoder_ffn_dim=64, speech_decoder_prenet_units=32,
        speech_decoder_postnet_units=32, speech_decoder_postnet_layers=2)
    torch.manual_seed(0)
    transformers.SpeechT5ForTextToSpeech(config).save_pretrained(str(model))
    hifigan = transformers.SpeechT5HifiGanConfig(upsample_initial_channel=32, resblock_kernel_sizes=[3])
    hifigan.resblock_dilation_sizes = [[1, 3]]
    toy_vocoder = transformers.SpeechT5HifiGan(hifigan)
    with torch.no_grad():  # случайный вокодер почти беззвучен — громче, чтобы звук прошёл проверку «не тишина»
        toy_vocoder.conv_post.weight.mul_(1000.0)
    toy_vocoder.save_pretrained(str(vocoder))
    xvectors.mkdir()
    with zipfile.ZipFile(xvectors / "spkrec-xvect.zip", "w") as zf:
        for i, name in enumerate(("cmu_us_bdl_arctic-wav-arctic_a0508", "cmu_us_slt_arctic-wav-arctic_a0001",
                                  "cmu_us_slt_arctic-wav-arctic_a0508")):
            buf = io.BytesIO()
            np.save(buf, np.random.default_rng(i).standard_normal(512).astype(np.float32))
            zf.writestr(f"spkrec-xvect/{name}.npy", buf.getvalue())
    return root


def test_speecht5_engine_on_toy_weights(model_dir: Path) -> None:
    settings = make_settings(tts_uz_engine="speecht5", tts_uz_model_dir=str(model_dir), tts_uz_threads=1)
    engine = SpeechT5Engine(settings)
    synth = Synthesizer(settings, engine)
    synth.load()  # модель, голоса и тестовый синтез обоими голосами
    assert synth.state == "ready", synth.error
    assert synth.info["voices"] == {"uz-UZ": "cmu_us_slt_arctic-wav-arctic_a0508",
                                    "uz-UZ-m": "cmu_us_bdl_arctic-wav-arctic_a0508"}
    assert synth.info["apostrophe"] == "ascii" and synth.info["torch_threads"] == 1
    assert engine.known_char("'") and not engine.known_char("ʻ")
    # обычная и медленная скорость при одинаковом seed: та же спектрограмма, растянутая в 1/0,85 раза
    lengths = {}
    for speed in (1.0, 0.85):
        torch.manual_seed(7)
        samples = engine.synth("Salom, do'stim.", "uz-UZ", speed)
        assert samples.dtype == np.float32 and samples.ndim == 1 and np.all(np.isfinite(samples))
        lengths[speed] = samples.size
    frames = lengths[1.0] // 256
    assert lengths[0.85] == round(frames / 0.85) * 256
    # весь путь сервиса: канон → написание модели → WAV
    result = synth.render("Oʻn ikki ming soʻm.", "uz-UZ-m", 1.0)
    assert result.wav[:4] == b"RIFF" and result.segments == 1 and result.audio_ms > 0


def test_missing_weights_fail_load(tmp_path: Path) -> None:
    settings = make_settings(tts_uz_engine="speecht5", tts_uz_model_dir=str(tmp_path))
    synth = Synthesizer(settings, SpeechT5Engine(settings))
    synth.load()
    assert synth.state == "failed" and synth.error
