"""Обёртки моделей на «игрушечных» весах той же архитектуры: проверяют код загрузки и синтеза без скачивания моделей.

Запуск — в окружении образа (зависимости стека): Chatterbox и SpeechT5 — стек chatterbox/requirements.txt и код
инструментария (LAB_TEST_TOOLKIT_DIR, по умолчанию /opt/chatterbox-finetuning); Navoiy — стек navoiy/requirements.txt
(CosyVoice подменяется: проверяется подмена загрузки LLM, кеш промпта и вызовы синтеза). Нет зависимостей — пропуск.
"""

from __future__ import annotations

import io
import os
import sys
import types
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from lab.candidates import CANDIDATES

torch = pytest.importorskip("torch")
TOOLKIT = Path(os.environ.get("LAB_TEST_TOOLKIT_DIR", "/opt/chatterbox-finetuning"))


def runner_for(name: str, model_dir: Path) -> Any:
    candidate = CANDIDATES[name]
    module_name, _, class_name = candidate.runner.partition(":")
    module = __import__(module_name, fromlist=[class_name])
    runner = getattr(module, class_name)(candidate, 1)
    runner.model_dir = model_dir
    return runner


# ---------------------------------------------------------------- Navoiy (CosyVoice2 подменён)


def test_navoiy_unwrap_and_prefix() -> None:
    from lab.runners.navoiy import match_prefix, unwrap_state_dict

    weight = torch.zeros(2)
    raw = {"model": {"module.llm.a": weight, "module.llm.b": weight}, "epoch": 3, "step": 6000}
    state = unwrap_state_dict(raw)
    assert set(state) == {"module.llm.a", "module.llm.b"}
    mapped, prefix = match_prefix(state, {"a", "b", "c"})
    assert prefix == "module.llm." and set(mapped) == {"a", "b"}
    flat, prefix = match_prefix(unwrap_state_dict({"a": weight}), {"a"})
    assert prefix == "" and set(flat) == {"a"}


@pytest.fixture
def fake_cosyvoice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """Пакет cosyvoice из двух модулей: CosyVoice2 строит малые llm/flow/hift и зовёт CosyVoiceModel.load, как оригинал."""
    calls: dict[str, Any] = {"spk": [], "infer": []}

    class Model:
        def __init__(self) -> None:
            self.device = "cpu"
            self.llm = torch.nn.Linear(4, 4)
            self.flow = torch.nn.Linear(3, 3)
            self.hift = torch.nn.Linear(2, 2)

        def load(self, llm_model: str, flow_model: str, hift_model: str) -> None:
            raise AssertionError("оригинальная загрузка llm.pt не должна вызываться")

    model_module = types.ModuleType("cosyvoice.cli.model")
    model_module.CosyVoiceModel = Model  # type: ignore[attr-defined]

    class CosyVoice2:
        def __init__(self, model_dir: str, **kwargs: Any) -> None:
            self.sample_rate = 24000
            self.model = Model()
            self.model.load(f"{model_dir}/llm.pt", f"{model_dir}/flow.pt", f"{model_dir}/hift.pt")
            calls["kwargs"] = kwargs
            calls["model"] = self.model

        def list_available_spks(self) -> list[str]:
            return []

        def add_zero_shot_spk(self, prompt_text: str, prompt_wav: str, spk_id: str) -> bool:
            calls["spk"].append((prompt_text, Path(prompt_wav).name, spk_id))
            return True

        def inference_cross_lingual(self, text: str, prompt_wav: str, **kwargs: Any) -> Any:
            calls["infer"].append(("cross_lingual", text, kwargs))
            yield {"tts_speech": torch.ones(1, 2400) * 0.1}
            yield {"tts_speech": torch.ones(1, 2400) * 0.2}

    cli_module = types.ModuleType("cosyvoice.cli.cosyvoice")
    cli_module.CosyVoice2 = CosyVoice2  # type: ignore[attr-defined]
    for name, module in {
        "cosyvoice": types.ModuleType("cosyvoice"),
        "cosyvoice.cli": types.ModuleType("cosyvoice.cli"),
        "cosyvoice.cli.model": model_module,
        "cosyvoice.cli.cosyvoice": cli_module,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules["cosyvoice.cli"].model = model_module  # type: ignore[attr-defined]
    sys.modules["cosyvoice.cli"].cosyvoice = cli_module  # type: ignore[attr-defined]

    root = tmp_path / "navoiy"
    (root / "CosyVoice2-0.5B").mkdir(parents=True)
    (root / "CosyVoice2-0.5B" / "cosyvoice2.yaml").write_text("fake: true\n")
    probe = Model()
    torch.save(probe.flow.state_dict(), root / "CosyVoice2-0.5B" / "flow.pt")
    torch.save({f"generator.{k}": v for k, v in probe.hift.state_dict().items()}, root / "CosyVoice2-0.5B" / "hift.pt")
    (root / "navoiy-tts").mkdir()
    llm_state = {f"llm.{k}": torch.full_like(v, 0.5) for k, v in probe.llm.state_dict().items()}
    torch.save({"model": llm_state, "step": 6000}, root / "navoiy-tts" / "emotion_600h_joint.pt")
    (root / "ref").mkdir()
    import wave

    with wave.open(str(root / "ref" / "zero_shot_prompt.wav"), "wb") as wav:
        wav.setnchannels(1), wav.setsampwidth(2), wav.setframerate(16000)
        wav.writeframes(np.zeros(16000, dtype="<i2").tobytes())
    calls["root"] = root
    return calls


def test_navoiy_runner_with_fake_cosyvoice(fake_cosyvoice: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("NAVOIY_MODE", "NAVOIY_REF_TEXT", "NAVOIY_REF_WAV", "NAVOIY_INSTRUCT", "NAVOIY_NORMALIZER"):
        monkeypatch.delenv(key, raising=False)
    runner = runner_for("navoiy", fake_cosyvoice["root"])
    info = runner.load()
    model = fake_cosyvoice["model"]
    assert torch.all(model.llm.weight == 0.5), "LLM должна загрузиться из чекпоинта Navoiy"
    assert info["mode"] == "cross_lingual" and info["checkpoint"]["prefix"] == "llm."
    assert info["checkpoint"]["missing"] == 0
    assert fake_cosyvoice["kwargs"] == {"load_jit": False, "load_trt": False, "load_vllm": False, "fp16": False}
    assert fake_cosyvoice["spk"] == [("", "zero_shot_prompt.wav", "lab")]
    text = runner.normalize("Oʻqituvchi 2 ta")
    assert text == "O'qituvchi ikki ta"  # uztts нет — ASCII-апостроф, числа словами
    audio = runner.synth(text)
    assert audio.shape == (4800,) and runner.sample_rate == 24000
    _mode, sent, kwargs = fake_cosyvoice["infer"][0]
    assert sent == text and kwargs == {"zero_shot_spk_id": "lab", "stream": False, "text_frontend": False}


def test_navoiy_rejects_zero_shot_without_transcript(
    fake_cosyvoice: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NAVOIY_MODE", "zero_shot")
    monkeypatch.delenv("NAVOIY_REF_TEXT", raising=False)
    with pytest.raises(ValueError, match="NAVOIY_REF_TEXT"):
        runner_for("navoiy", fake_cosyvoice["root"]).load()


# ---------------------------------------------------------------- Chatterbox-uz (малый T3, случайный S3Gen)


@pytest.fixture
def toolkit(monkeypatch: pytest.MonkeyPatch) -> Path:
    if not (TOOLKIT / "src" / "chatterbox_" / "tts.py").exists():
        pytest.skip(f"нет кода инструментария в {TOOLKIT} (LAB_TEST_TOOLKIT_DIR)")
    pytest.importorskip("peft")
    monkeypatch.syspath_prepend(str(TOOLKIT))
    monkeypatch.setenv("CHATTERBOX_TOOLKIT_DIR", str(TOOLKIT))
    from src.chatterbox_.models.t3 import llama_configs

    tiny = dict(llama_configs.LLAMA_CONFIGS["Llama_520M"], num_hidden_layers=2, intermediate_size=1024)
    monkeypatch.setitem(llama_configs.LLAMA_CONFIGS, "Llama_520M", tiny)  # perceiver требует hidden 1024
    return TOOLKIT


def make_grapheme_tokenizer(path: Path, size: int) -> None:
    from tokenizers import Tokenizer, models

    vocab = {"[STOP]": 0, "[UNK]": 1, "[SPACE]": 2, "[PAD]": 3}
    for ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'.,?!-":
        vocab[ch] = len(vocab)
    while len(vocab) < size:
        vocab["[START]" if len(vocab) == 255 else f"<g{len(vocab)}>"] = len(vocab)
    tokenizer = Tokenizer(models.BPE(vocab=vocab, merges=[], unk_token="[UNK]"))
    tokenizer.add_special_tokens(["[START]", "[STOP]", "[UNK]", "[SPACE]"])
    tokenizer.save(str(path))


def test_chatterbox_runner_fake_weights(toolkit: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.runners.chatterbox_uz import resize_text_vocab
    from peft import LoraConfig, get_peft_model
    from safetensors.torch import save_file
    from src.chatterbox_.models.s3gen import S3Gen
    from src.chatterbox_.models.t3 import T3
    from src.chatterbox_.models.t3.modules.cond_enc import T3Cond
    from src.chatterbox_.models.voice_encoder import VoiceEncoder
    from src.chatterbox_.tts import Conditionals

    torch.manual_seed(0)
    base, adapter = tmp_path / "base", tmp_path / "adapter"
    base.mkdir(), adapter.mkdir()
    save_file(VoiceEncoder().state_dict(), str(base / "ve.safetensors"))
    t3 = T3()  # словарь 704, как t3_cfg
    save_file({k: v.contiguous() for k, v in t3.state_dict().items()}, str(base / "t3_cfg.safetensors"))
    save_file({}, str(base / "s3gen.safetensors"))  # from_local грузит S3Gen с strict=False — веса случайные
    make_grapheme_tokenizer(base / "tokenizer.json", 2454)
    s3gen = S3Gen().eval()
    ref = (np.sin(np.arange(24000 * 3) / 30.0) * 0.3).astype(np.float32)
    gen = s3gen.embed_ref(torch.from_numpy(ref)[None], 24000)
    cond = T3Cond(
        speaker_emb=torch.randn(1, 256),
        cond_prompt_speech_tokens=torch.randint(0, 6561, (1, 150)),
        emotion_adv=0.5 * torch.ones(1, 1, 1),
    )
    Conditionals(cond, gen).save(base / "conds.pt")
    del s3gen

    resize_text_vocab(t3, 2454)
    targets = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj", "spkr_enc"]
    lora = LoraConfig(r=4, lora_alpha=8, target_modules=targets, modules_to_save=["text_emb", "text_head"])
    peft_t3 = get_peft_model(t3, lora)
    for name, param in peft_t3.named_parameters():
        if "lora_B" in name:
            torch.nn.init.normal_(param, std=0.01)
    peft_t3.save_pretrained(str(adapter))
    (adapter / "scripts").mkdir()
    (adapter / "scripts" / "uz_normalize.py").write_text(
        "def normalize_uz(text):\n    return text.replace('9', 'toʻqqiz')\n"
    )
    del peft_t3, t3

    monkeypatch.delenv("CHATTERBOX_REF_WAV", raising=False)
    monkeypatch.setenv("CHATTERBOX_GEN", '{"temperature": 0.8}')
    runner = runner_for("chatterbox-uz", tmp_path)
    info = runner.load()
    assert info["text_vocab"] == "704 → 2454" and info["adapter_tensors"] > 0
    assert info["voice"].startswith("встроенный conds.pt")
    assert "uz_normalize" in info["normalizer"]
    assert runner.normalize("Soat 9 da oʻqiymiz") == "Soat to'qqiz da o'qiymiz"
    assert runner.known_char("a") and not runner.known_char("ʻ")
    from peft.tuners.lora import LoraLayer

    assert not any(isinstance(m, LoraLayer) for m in runner.engine.t3.modules()), "LoRA должна быть влита в веса"
    audio = runner.synth("Salom")
    assert audio.ndim == 1 and audio.size > 0 and runner.sample_rate == 24000


def test_chatterbox_adapter_mismatch_is_an_error(toolkit: Path, tmp_path: Path) -> None:
    from lab.runners.chatterbox_uz import resize_text_vocab, verify_adapter_loaded
    from peft import LoraConfig, get_peft_model
    from safetensors.torch import load_file, save_file
    from src.chatterbox_.models.t3 import T3

    t3 = T3()
    resize_text_vocab(t3, 2454)
    lora = LoraConfig(r=2, target_modules=["q_proj"], modules_to_save=["text_emb", "text_head"])
    model = get_peft_model(t3, lora)
    model.save_pretrained(str(tmp_path))
    file = tmp_path / "adapter_model.safetensors"
    assert verify_adapter_loaded(model, file) > 0
    state = load_file(str(file))
    state["base_model.model.t3.tfmr.layers.0.self_attn.q_proj.lora_A.weight"] = torch.zeros(2, 1024)  # чужое имя
    save_file(state, str(file))
    with pytest.raises(RuntimeError, match="не совпал"):
        verify_adapter_loaded(model, file)


# ---------------------------------------------------------------- SpeechT5-uz (малая модель)


def test_speecht5_runner_fake_weights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spm = pytest.importorskip("sentencepiece")
    transformers = pytest.importorskip("transformers")
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("\n".join(["Salom rahmat. Kechirasiz, qayerda? 'Yo'q' - ha!", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] * 50))
    spm.SentencePieceTrainer.train(
        input=str(corpus),
        model_prefix=str(tmp_path / "spm_char"),
        model_type="char",
        vocab_size=60,
        hard_vocab_limit=False,
        bos_id=0,
        pad_id=1,
        eos_id=2,
        unk_id=3,
        character_coverage=1.0,
    )
    model_dir, hifigan_dir, xvec_dir = tmp_path / "model", tmp_path / "hifigan", tmp_path / "xvectors"
    tokenizer = transformers.SpeechT5Tokenizer(vocab_file=str(tmp_path / "spm_char.model"))
    processor = transformers.SpeechT5Processor(transformers.SpeechT5FeatureExtractor(), tokenizer)
    processor.save_pretrained(str(model_dir))
    config = transformers.SpeechT5Config(
        vocab_size=len(tokenizer),
        hidden_size=32,
        encoder_layers=1,
        decoder_layers=1,
        encoder_attention_heads=2,
        decoder_attention_heads=2,
        encoder_ffn_dim=64,
        decoder_ffn_dim=64,
        speech_decoder_prenet_units=32,
        speech_decoder_postnet_units=32,
        speech_decoder_postnet_layers=2,
    )
    transformers.SpeechT5ForTextToSpeech(config).save_pretrained(str(model_dir))
    vocoder = transformers.SpeechT5HifiGanConfig(upsample_initial_channel=32, resblock_kernel_sizes=[3])
    vocoder.resblock_dilation_sizes = [[1, 3]]
    transformers.SpeechT5HifiGan(vocoder).save_pretrained(str(hifigan_dir))
    xvec_dir.mkdir()
    with zipfile.ZipFile(xvec_dir / "spkrec-xvect.zip", "w") as zf:
        for i in range(3):
            buf = io.BytesIO()
            np.save(buf, np.full(512, i, dtype=np.float32))
            zf.writestr(f"spkrec-xvect/cmu_us_x{i}.npy", buf.getvalue())
    monkeypatch.setenv("SPEECHT5_XVECTOR_INDEX", "1")
    runner = runner_for("speecht5-uz", tmp_path)
    info = runner.load()
    assert "cmu_us_x1" in info["voice"] and float(runner.speaker[0, 0]) == 1.0
    assert info["apostrophe"] == "ascii"
    text = runner.normalize("Yoʻq, sanʼat")
    assert text == "Yo'q, san'at" and runner.known_char("'") and not runner.known_char("ʻ")
    audio = runner.synth(text)
    assert audio.ndim == 1 and audio.size > 0 and runner.sample_rate == 16000
