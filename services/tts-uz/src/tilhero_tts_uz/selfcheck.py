"""Проверка образа при сборке: `python -m tilhero_tts_uz.selfcheck` (Dockerfile, после установки torch и весов).

Грузит модель тем же кодом, что сервис, и синтезирует фразу прогрева обоими голосами на обычной и медленной скорости
(так при сборке видно, что веса, токенизатор, x-vector и torch совместимы — а не при первом старте в Railway). Печатает
в лог сборки идентификатор модели (`TTS_UZ_MODEL=…` — то же значение нужно tts), голоса (файлы x-vector), стиль
апострофа, время загрузки и синтеза. Код выхода: 0 — образ рабочий, 1 — нет (сборка падает).
"""

from __future__ import annotations

import json
import sys
import time

from tilhero_tts_uz.engine import create_engine
from tilhero_tts_uz.settings import VOICES, Settings
from tilhero_tts_uz.synth import WARMUP_TEXT, Synthesizer


def main() -> int:
    settings = Settings()
    synth = Synthesizer(settings, create_engine(settings))
    synth.load()
    if synth.state != "ready":
        print(f"SELFCHECK tts-uz: FAILED ({synth.error})", flush=True)
        return 1
    timings: dict[str, float] = {}
    for voice in VOICES:
        for speed in (1.0, 0.85):
            started = time.monotonic()
            result = synth.render(WARMUP_TEXT, voice, speed)
            timings[f"{voice}@{speed}"] = round(time.monotonic() - started, 2)
            if len(result.wav) < 1000:
                print(f"SELFCHECK tts-uz: FAILED (empty audio {voice} {speed})", flush=True)
                return 1
    print("SELFCHECK tts-uz: ok " + json.dumps({**synth.info, "synth_seconds": timings}, ensure_ascii=False),
          flush=True)
    print(f"TTS_UZ_MODEL={settings.model_id}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
