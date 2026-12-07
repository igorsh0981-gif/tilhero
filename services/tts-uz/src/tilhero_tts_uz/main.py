"""tts-uz: сервис синтеза узбекской речи для tts (релиз 11.1, решение владельца 07.12.2026: SpeechT5-uz + HiFi-GAN,
голос — x-vector CMU ARCTIC). Внутренний, без публичного домена, без БД, Redis и шины; никого не вызывает — только
принимает внутренний JWT издателя `tts` (его открытый ключ — в INTERNAL_JWT_PUBLIC_KEYS или `_EXTRA`).

Тяжёлая модель (torch, ≈ 1,5 ГБ памяти, синтез ≈ реального времени на 2 vCPU) живёт отдельно от tts, чтобы не отнимать
CPU и память у английского, китайского и распознавания: свой лимит памяти и перезапуск, сбой узбекского не трогает
остальные голоса (рекомендация стенда, docs/sprint11/VOICE-DECISION.md).

Готовность (`/health/ready`, общая из tilhero_common): проверка `model` — ok, только когда модель загружена и тестовый
синтез прошёл (`loading` / `failed` — 503); в ответе ещё `model` (сверяет tts с `TTS_UZ_MODEL`), `state`, голоса и
класс ошибки загрузки.
"""

from __future__ import annotations

import asyncio

from fastapi import FastAPI

from tilhero_common.app import Runtime, create_app
from tilhero_tts_uz.api import router
from tilhero_tts_uz.engine import Engine, create_engine
from tilhero_tts_uz.settings import Settings, get_settings, xvector_tag
from tilhero_tts_uz.synth import Synthesizer


class ModelRuntime(Runtime):
    """Runtime сервиса с моделью: готовность — по состоянию загрузки, в ответе /health/ready — модель и голоса."""

    def __init__(self, settings: Settings, synth: Synthesizer) -> None:
        super().__init__(settings)
        self.synth = synth

    async def readiness(self) -> dict[str, str]:
        checks = await super().readiness()
        checks["model"] = "ok" if self.synth.state == "ready" else self.synth.state
        return checks

    def ready_details(self) -> dict[str, object]:
        settings = self.synth.settings
        details: dict[str, object] = {
            "state": self.synth.state, "model": settings.model_id,
            "voices": {voice: xvector_tag(spec) for voice, spec in settings.xvectors.items()}}
        if self.synth.error:
            details["error"] = self.synth.error
        return details


def build_app(settings: Settings | None = None, *, engine: Engine | None = None) -> FastAPI:
    """engine — готовая модель (тесты: FakeEngine с задержкой и сбоями); иначе по TTS_UZ_ENGINE."""
    settings = settings or get_settings()
    synth = Synthesizer(settings, engine if engine is not None else create_engine(settings))
    runtime = ModelRuntime(settings, synth)
    app = create_app(settings, routers=[router], runtime=runtime, title="TilHero tts-uz")
    app.state.synth = synth

    async def startup(rt: Runtime) -> None:
        # модель грузится в фоне: /health/live отвечает сразу, готовность — после загрузки и тестового синтеза
        rt.spawn(asyncio.to_thread(synth.load), "tts-uz-load")

    runtime.on_startup(startup)
    return app


app = build_app()
