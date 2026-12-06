"""Удалённый движок узбекской озвучки (`TTS_UZ_ENGINE=remote`, рекомендация стенда V): тяжёлая модель (torch, 4–6 ГБ
памяти) живёт в отдельном внутреннем сервисе синтеза `tts-uz`, tts перенаправляет ему варианты `uz-*`. Сбой или
перезапуск `tts-uz` не трогает английский, китайский и распознавание.

Контракт вызова (подробно — README tts, раздел «Узбекский»):
- `POST <TTS_UZ_ENGINE_URL>/internal/v1/synthesize`, внутренний JWT (издатель `tts`, aud `tts-uz`) — как у всех
  внутренних вызовов (`tilhero_common.http_client`), тело `{"text": <канон апострофов>, "voice": <id> | null,
  "speed": <число>}`, `Accept: audio/wav, audio/mpeg`;
- 200 `audio/wav` (PCM 16 бит, 1–2 канала, 16/22,05/24/44,1/48 кГц…) или `audio/mpeg`; заголовок `X-TTS-Model` — модель,
  которой синтезировано: не совпала с `TTS_UZ_MODEL` — звук не отдаётся и не кешируется (иначе звук другой модели лёг
  бы под ключ этой);
- 503 — модель ещё грузится или недоступна (`VOICE_UNAVAILABLE`), 422 и прочее — сбой синтеза (`SPEECH_UNAVAILABLE`);
- `GET <TTS_UZ_ENGINE_URL>/health/ready` — 200, когда модель готова (JSON с `model` — сверяется с `TTS_UZ_MODEL`).
Таймаут HTTP — `TTS_UZ_PREPARE_TIMEOUT_SECONDS` (живой лимит 4 с держит вызывающий: досчитанный звук ложится в
Redis), повторов нет (синтез не идемпотентен по цене), после 5 сбоев подряд — пауза 30 с (circuit breaker клиента).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Final

from tilhero_common.http_client import ServiceClient, UpstreamError
from tilhero_tts.settings import Settings
from tilhero_tts.uz.base import MAX_AUDIO_BYTES, EngineError, EngineUnavailable, UzAudio, wav_to_audio

log = logging.getLogger("tilhero.tts.uz.remote")

ENGINE_SERVICE: Final = "tts-uz"
SYNTH_PATH: Final = "/internal/v1/synthesize"
HEALTH_PATH: Final = "/health/ready"
MODEL_HEADER: Final = "x-tts-model"
WAV_TYPES: Final = frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"})
PROBE_TIMEOUT_S: Final = 3.0
PROBE_TTL_S: Final = 15.0


class RemoteUzSynthesizer:
    name = "remote"

    def __init__(self, settings: Settings, client: Callable[[], ServiceClient] | None = None) -> None:
        """client — фабрика клиента сервиса синтеза (Runtime.client("tts-uz") создаётся при старте Runtime)."""
        self.settings = settings
        self._client = client
        self._configured = False
        self._probe: tuple[float, bool] | None = None

    def load(self) -> None:
        """Проверка настроек (сам сервис может стартовать позже tts: его готовность — probe())."""
        if not self.settings.tts_uz_engine_url:
            raise RuntimeError("TTS_UZ_ENGINE_URL is required for TTS_UZ_ENGINE=remote")
        if not self.settings.tts_uz_model:
            raise RuntimeError("TTS_UZ_MODEL is required for TTS_UZ_ENGINE=remote (cache key)")
        if self._client is None:
            raise RuntimeError("tts-uz client is not registered")
        self._configured = True

    def ready(self) -> bool:
        return self._configured

    def _check_model(self, model: Any) -> None:
        if isinstance(model, str) and model and model != self.settings.tts_uz_model:
            raise EngineError(f"engine model {model!r} != TTS_UZ_MODEL")

    async def synthesize(self, text: str, voice: str, speed: float) -> UzAudio:
        if not self._configured or self._client is None:
            raise EngineUnavailable(self.name)
        body = {"text": text, "voice": voice or None, "speed": speed}
        try:
            resp = await self._client().post(SYNTH_PATH, json=body, raw=True,
                                             headers={"accept": "audio/wav, audio/mpeg"})
        except UpstreamError as exc:
            # 503 сервиса (модель грузится), сеть, таймаут, открытый circuit breaker — голос недоступен
            if exc.status == 503 or exc.code == "UPSTREAM_UNAVAILABLE":
                raise EngineUnavailable(f"{exc.status} {exc.code}") from exc
            raise EngineError(f"{exc.status} {exc.code}") from exc
        self._check_model(resp.headers.get(MODEL_HEADER))
        data = resp.content
        if not data or len(data) > MAX_AUDIO_BYTES:
            raise EngineError("engine audio is empty or too large")
        ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype in WAV_TYPES:
            return wav_to_audio(data)
        if ctype == "audio/mpeg":
            return UzAudio(data, "mp3")
        raise EngineError(f"unexpected content type {ctype!r}")

    async def probe(self) -> bool:
        """Готов ли сервис синтеза (для /health/voices и прогрева); ответ держится PROBE_TTL_S."""
        if not self._configured or self._client is None:
            return False
        now = time.monotonic()
        if self._probe is not None and now - self._probe[0] < PROBE_TTL_S:
            return self._probe[1]
        ok = False
        try:
            resp = await asyncio.wait_for(self._client().get(HEALTH_PATH, raw=True), PROBE_TIMEOUT_S)
            payload: Any = None
            if resp.headers.get("content-type", "").startswith("application/json"):
                payload = resp.json()
            if isinstance(payload, dict):
                self._check_model(payload.get("model"))
            ok = True
        except (UpstreamError, EngineError, TimeoutError, ValueError) as exc:
            log.warning("tts-uz probe failed", extra={"error_type": type(exc).__name__,
                                                      "code": getattr(exc, "code", None)})
        self._probe = (now, ok)
        return ok

    async def aclose(self) -> None:
        return None  # клиент закрывает Runtime
