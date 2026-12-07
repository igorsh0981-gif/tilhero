"""Контракт удалённого движка узбекской озвучки (services/tts/README.md, «Контракт удалённого движка»).

`POST /internal/v1/synthesize` — вызывающий только **tts** (внутренний JWT, издатель `tts`, адресат `tts-uz`):
```json
{"text": "Oʻqituvchi keldi.", "voice": "uz-UZ" | "uz-UZ-m" | null, "speed": 0.85}
```
- `text` — в каноне апострофов (сервис ещё раз приводит к канону), ≤ `TTS_UZ_MAX_TEXT_CHARS`; латинская буква
  обязательна, кириллица и иероглифы — **422 TEXT_INVALID** (tts → SPEECH_UNAVAILABLE);
- `voice` — `uz-UZ` (или `null` — голос по умолчанию) и `uz-UZ-m`; иной — **422 VOICE_UNKNOWN**;
- `speed` — 0,5…2 (< 1 — медленнее без смены высоты тона);
- **200 `audio/wav`** — PCM 16 бит моно 16 кГц, заголовок `X-TTS-Model` (идентификатор весов и голосов, должен
  совпасть с `TTS_UZ_MODEL` tts);
- **503 MODEL_NOT_READY** — модель грузится или не загрузилась (tts → VOICE_UNAVAILABLE), **503 ENGINE_BUSY** —
  очередь синтеза занята; **500 SYNTHESIS_FAILED** — сбой модели.

`GET /health/ready` (без авторизации, `main.ModelRuntime`) — 200 `{"status": "ok", "model": …, "voices": {…}}`, когда
модель загружена и тестовый синтез прошёл, иначе 503 (`state`: loading | failed, `error` — класс ошибки). Текст в лог
не пишется — длина, голос, скорость, число частей, длительность звука и время синтеза.
"""

from __future__ import annotations

import logging
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from tilhero_common.errors import ApiError, unavailable, unprocessable
from tilhero_common.internal_auth import InternalAuth, Principal
from tilhero_tts_uz.settings import VOICES, Settings, Voice
from tilhero_tts_uz.synth import Busy, EmptyText, NotReady, Synthesizer
from tilhero_tts_uz.textnorm import request_text

log = logging.getLogger("tilhero.tts_uz.api")

router = APIRouter(prefix="/internal/v1", tags=["synthesize"])
tts_auth = InternalAuth({"tts"})


class SynthesizeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(min_length=1, max_length=2000)]
    voice: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


def synth_of(request: Request) -> Synthesizer:
    return cast(Synthesizer, request.app.state.synth)


def voice_of(value: str | None) -> Voice:
    if value in (None, "", "uz-UZ"):
        return "uz-UZ"
    if value == "uz-UZ-m":
        return "uz-UZ-m"
    raise unprocessable("VOICE_UNKNOWN", "Неизвестный голос", {"voice": value, "voices": list(VOICES)})


@router.post("/synthesize", response_class=Response,
             responses={200: {"content": {"audio/wav": {}}, "description": "WAV PCM 16 бит моно 16 кГц"},
                        422: {"description": "TEXT_INVALID | VOICE_UNKNOWN"},
                        503: {"description": "MODEL_NOT_READY | ENGINE_BUSY"}})
async def synthesize(body: SynthesizeIn, request: Request, _: Principal = Depends(tts_auth)) -> Response:
    settings = cast(Settings, request.app.state.runtime.settings)
    synth = synth_of(request)
    voice = voice_of(body.voice)
    text = request_text(body.text, settings.tts_uz_max_text_chars)
    if text is None:
        raise unprocessable("TEXT_INVALID", "Текст пуст, слишком длинный или не узбекская латиница",
                            {"field": "text", "max_chars": settings.tts_uz_max_text_chars})
    try:
        result = await synth.synthesize(text, voice, body.speed)
    except NotReady as exc:
        raise unavailable("MODEL_NOT_READY", "Модель озвучки ещё не готова", {"state": synth.state}) from exc
    except Busy as exc:
        raise unavailable("ENGINE_BUSY", "Синтез занят, повторите позже") from exc
    except EmptyText as exc:
        raise unprocessable("TEXT_INVALID", "В тексте нет символов, которые читает модель", {"field": "text"}) from exc
    except Exception as exc:  # сбой модели — tts ответит SPEECH_UNAVAILABLE
        log.warning("synthesis failed", extra={"error_type": type(exc).__name__, "chars": len(text), "voice": voice})
        raise ApiError(500, "SYNTHESIS_FAILED", "Синтез не удался") from exc
    log.info("synthesize", extra={"chars": len(text), "voice": voice, "speed": body.speed,
                                  "segments": result.segments, "audio_ms": result.audio_ms,
                                  "synth_ms": result.synth_ms, "dropped_chars": result.dropped,
                                  "rtf": round(result.synth_ms / max(result.audio_ms, 1), 3)})
    return Response(content=result.wav, media_type="audio/wav",
                    headers={"X-TTS-Model": settings.model_id, "Cache-Control": "no-store"})
