"""`POST /internal/v1/speech` — озвучка фразы для telegram-bff (bff.ts SpeechRequest). Ответ — MP3 (`audio/mpeg`).

Кеш MP3 в Redis по (голос, скорость, sha256 текста): фразы контента одинаковы у всех учеников — синтез один раз.
Текст фразы не пишется в лог (только длина и попадание в кеш).

Спринт 10 (INTERNAL_API §5): варианты `zh-CN` / `zh-CN-m` — китайский голос Kokoro; текст для них — иероглифы (есть
хотя бы один), без латиницы (в т. ч. пиньиня) и кириллицы, иначе 422 TEXT_INVALID; для `en-*` — как раньше. Голос в
ключе кеша китайского — «модель:голос» (Settings.voice_key), английский ключ не изменился.
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError

from tilhero_common.errors import unavailable, unprocessable
from tilhero_common.internal_auth import InternalAuth, Principal
from tilhero_tts.settings import ZH_VARIANTS, Settings, Variant
from tilhero_tts.synth import Speed, Synthesizer

log = logging.getLogger("tilhero.tts.api")

router = APIRouter(prefix="/internal/v1", tags=["speech"])
bff_auth = InternalAuth({"telegram-bff"})

_LATIN = re.compile(r"[A-Za-z]")
_SPACES = re.compile(r"\s+")
# спринт 10: китайский текст — иероглифы CJK; латиница с диакритикой (пиньинь) и кириллица — не китайский текст
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_ANY = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")


class SpeechIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(min_length=1, max_length=2000)]
    variant: Variant
    speed: Speed = "normal"


def normalize(text: str, max_chars: int, variant: Variant = "en-GB") -> str:
    """Пробелы схлопываются, управляющие символы запрещены. Английский голос — нужна хотя бы одна латинская буква;
    китайский (спринт 10) — хотя бы один иероглиф, без латиницы (и пиньиня) и кириллицы."""
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\t\r" for ch in text):
        raise unprocessable("TEXT_INVALID", "Недопустимые символы в тексте", {"field": "text"})
    norm = _SPACES.sub(" ", text).strip()
    if variant in ZH_VARIANTS:
        if not norm or len(norm) > max_chars or not _HAN.search(norm) or _LATIN_ANY.search(norm) \
                or _CYRILLIC.search(norm):
            raise unprocessable("TEXT_INVALID", "Текст для озвучки пуст, слишком длинный или не китайский",
                                {"field": "text", "max_chars": max_chars})
        return norm
    if not norm or len(norm) > max_chars or not _LATIN.search(norm):
        raise unprocessable("TEXT_INVALID", "Текст для озвучки пуст, слишком длинный или не английский",
                            {"field": "text", "max_chars": max_chars})
    return norm


def cache_key(settings: Settings, voice: str, speed: str, text: str) -> str:
    return f"{settings.tts_cache_namespace}:{voice}:{speed}:{hashlib.sha256(text.encode()).hexdigest()}"


def _headers(cache: str) -> dict[str, str]:
    return {"Cache-Control": "private, max-age=86400", "X-TTS-Cache": cache}


@router.post("/speech", response_class=Response,
             responses={200: {"content": {"audio/mpeg": {}}, "description": "MP3, моно"},
                        422: {"description": "TEXT_INVALID"}, 503: {"description": "SPEECH_UNAVAILABLE"}})
async def speech(body: SpeechIn, request: Request, _: Principal = Depends(bff_auth)) -> Response:
    settings = cast(Settings, request.app.state.runtime.settings)
    synth = cast(Synthesizer, request.app.state.synth)
    cache = cast("Redis | None", request.app.state.audio_cache)
    text = normalize(body.text, settings.tts_max_text_chars, body.variant)
    voice = settings.voice_key(body.variant)
    key = cache_key(settings, voice, body.speed, text)
    if cache is not None:
        try:
            hit = await cache.get(key)
        except RedisError as exc:  # кеш необязателен: синтезируем заново
            log.warning("tts cache read failed", extra={"error_type": type(exc).__name__})
            hit = None
        if hit:
            log.info("speech", extra={"chars": len(text), "cache": "hit", "voice": voice})
            return Response(content=hit, media_type="audio/mpeg", headers=_headers("hit"))
    try:
        audio = await synth.mp3(text, body.variant, body.speed)
    except Exception as exc:  # синтез не удался (таймаут, сбой модели) — клиент откатится на синтез устройства
        log.warning("speech synthesis failed", extra={"error_type": type(exc).__name__, "chars": len(text)})
        raise unavailable("SPEECH_UNAVAILABLE", "Озвучка временно недоступна") from exc
    if cache is not None:
        try:
            await cache.set(key, audio, ex=settings.tts_cache_ttl_days * 86400)
        except RedisError as exc:
            log.warning("tts cache write failed", extra={"error_type": type(exc).__name__})
    log.info("speech", extra={"chars": len(text), "cache": "miss", "voice": voice, "bytes": len(audio)})
    return Response(content=audio, media_type="audio/mpeg", headers=_headers("miss"))

