"""SpeechT5-uz (`Beehzod/Uzbek_tts_model`, MIT) + вокодер HiFi-GAN (`microsoft/speecht5_hifigan`, MIT), 16 кГц —
код обёртки пробного стенда (`infra/lab/tts-uz/lab/runners/speecht5_uz.py`, ветка `lab/tts-uz`), проверенный в Railway
05.12.2026: загрузка 7–19 с, RTF ≈ 0,9–1,4 на 2 vCPU, пик RSS ≈ 1,5–1,6 ГБ.

Отличия от стенда: голосов два (x-vector по имени диктора, а не по индексу: `slt` стенда — тот же файл
`cmu_us_slt_arctic-wav-arctic_a0508`, что индекс 7306), вокодер вызывается отдельно после модели — между ними
мел-спектрограмма растягивается по времени для медленной скорости (`audio.stretch_frames`; при speed = 1 вызов тот же,
что `generate_speech(..., vocoder=…)` стенда). torch и transformers импортируются при загрузке: в workspace их нет
(колёса CPU — из индекса PyTorch при сборке образа, requirements-model.txt).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from tilhero_tts_uz.audio import RATE, stretch_frames
from tilhero_tts_uz.settings import VOICES, Settings, Voice
from tilhero_tts_uz.textnorm import ApostropheStyle
from tilhero_tts_uz.xvectors import load_xvector

log = logging.getLogger("tilhero.tts_uz.speecht5")


class SpeechT5Engine:
    name = "speecht5"
    sample_rate = RATE
    style: ApostropheStyle = "ascii"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = Path(settings.tts_uz_model_dir)
        self._torch: Any = None
        self._processor: Any = None
        self._model: Any = None
        self._vocoder: Any = None
        self._tokenizer: Any = None
        self._unk: int | None = None
        self._speakers: dict[Voice, Any] = {}

    def load(self) -> dict[str, object]:
        import torch
        from transformers import SpeechT5ForTextToSpeech, SpeechT5HifiGan, SpeechT5Processor

        threads = self.settings.threads
        torch.set_num_threads(threads)
        torch.set_grad_enabled(False)
        model_dir, vocoder_dir = self.root / "speecht5", self.root / "hifigan"
        self._processor = SpeechT5Processor.from_pretrained(str(model_dir), local_files_only=True)
        self._model = SpeechT5ForTextToSpeech.from_pretrained(str(model_dir), local_files_only=True).eval()
        self._vocoder = SpeechT5HifiGan.from_pretrained(str(vocoder_dir), local_files_only=True).eval()
        archive = self.root / "xvectors" / "spkrec-xvect.zip"
        voices: dict[str, str] = {}
        for voice in VOICES:
            xv = load_xvector(archive, self.settings.xvectors[voice])
            self._speakers[voice] = torch.from_numpy(xv.vector.copy()).reshape(1, -1)
            voices[voice] = xv.name + (" (фраза по умолчанию не найдена — первая фраза диктора)" if xv.fallback else "")
        self._tokenizer = self._processor.tokenizer
        self._unk = self._tokenizer.unk_token_id
        # словарь символов SentencePiece без «ʻ ʼ»: апостроф канона → ASCII «'»; нет и его — апостроф убирается
        self.style = "ascii" if self.known_char("'") else "drop"
        self._torch = torch
        return {"voices": voices, "apostrophe": self.style, "vocab": int(self._tokenizer.vocab_size),
                "torch": torch.__version__, "torch_threads": torch.get_num_threads()}

    def known_char(self, ch: str) -> bool:
        assert self._tokenizer is not None
        return bool(self._tokenizer.convert_tokens_to_ids(ch) != self._unk)

    def synth(self, text: str, voice: Voice, speed: float) -> np.ndarray:
        torch = self._torch
        assert torch is not None and self._model is not None
        inputs = self._processor(text=text, return_tensors="pt")
        with torch.inference_mode():
            spectrogram = self._model.generate_speech(inputs["input_ids"], self._speakers[voice])
            if speed != 1.0:
                spectrogram = torch.from_numpy(stretch_frames(spectrogram.cpu().numpy(), speed))
            waveform = self._vocoder(spectrogram)
        return np.asarray(waveform.cpu().numpy(), dtype=np.float32).reshape(-1)
