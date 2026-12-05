"""SpeechT5-uz (Beehzod/Uzbek_tts_model, MIT) + вокодер microsoft/speecht5_hifigan (MIT), 16 кГц.

Голос SpeechT5 задаёт x-vector диктора (512 чисел). Берётся из Matthijs/cmu-arctic-xvectors (MIT; корпус CMU ARCTIC —
свободная лицензия): индекс SPEECHT5_XVECTOR_INDEX в отсортированном списке (7306 — пример из документации transformers,
диктор slt). Это эмбеддинг, а не запись голоса. Файла нет — фиксированный псевдослучайный вектор (голос «ничей»).
"""

from __future__ import annotations

import io
import logging
import os
import zipfile
from typing import Any

import numpy as np

from lab.runners.base import Runner, set_torch_threads
from lab.textnorm import TUTUQ, normalize

log = logging.getLogger("lab.speecht5")


class SpeechT5UzRunner(Runner):
    sample_rate = 16000
    apostrophe_style = "ascii"

    def load(self) -> dict[str, Any]:
        info: dict[str, Any] = set_torch_threads(self.threads)
        import torch
        from transformers import SpeechT5ForTextToSpeech, SpeechT5HifiGan, SpeechT5Processor

        model_dir = self.model_dir / "model"
        self.processor = SpeechT5Processor.from_pretrained(str(model_dir))
        self.model = SpeechT5ForTextToSpeech.from_pretrained(str(model_dir)).eval()
        self.vocoder = SpeechT5HifiGan.from_pretrained(str(self.model_dir / "hifigan")).eval()
        self.speaker, voice = self._xvector(torch)
        tokenizer = self.processor.tokenizer
        self.unk_id = tokenizer.unk_token_id
        self.tokenizer = tokenizer
        if self.tokenizer.convert_tokens_to_ids("'") == self.unk_id:
            self.apostrophe_style = "drop"
        info.update(voice=voice, apostrophe=self.apostrophe_style, vocab=tokenizer.vocab_size)
        return info

    def _xvector(self, torch: Any) -> tuple[Any, str]:
        index = int(os.environ.get("SPEECHT5_XVECTOR_INDEX", "7306"))
        archive = self.model_dir / "xvectors" / "spkrec-xvect.zip"
        if archive.exists():
            with zipfile.ZipFile(archive) as zf:
                names = sorted(n for n in zf.namelist() if n.endswith(".npy"))
                name = names[index % len(names)]
                vector = np.load(io.BytesIO(zf.read(name)))
            return torch.tensor(vector, dtype=torch.float32).reshape(1, -1), f"x-vector CMU ARCTIC {name}"
        rng = np.random.default_rng(20261205)
        vector = rng.standard_normal(512).astype(np.float32)
        vector /= np.linalg.norm(vector)
        return torch.tensor(vector).reshape(1, -1), "псевдослучайный x-vector (архив CMU ARCTIC не скачан)"

    def normalize(self, text: str) -> str:
        if self.apostrophe_style == "drop":
            return normalize(text, "canon").replace("ʻ", "").replace(TUTUQ, "")
        return normalize(text, self.apostrophe_style)

    def known_char(self, ch: str) -> bool | None:
        return self.tokenizer.convert_tokens_to_ids(ch) != self.unk_id

    def synth(self, text: str) -> np.ndarray:
        import torch

        inputs = self.processor(text=text, return_tensors="pt")
        with torch.inference_mode():
            speech = self.model.generate_speech(inputs["input_ids"], self.speaker, vocoder=self.vocoder)
        return speech.cpu().numpy()
