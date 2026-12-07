from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from tilhero_common.internal_auth import HEADER, issue_token
from tilhero_tts_uz.engine import FakeEngine
from tilhero_tts_uz.main import build_app
from tilhero_tts_uz.settings import Settings

SECRET = "t" * 40


def make_settings(**kw: Any) -> Settings:
    base: dict[str, Any] = {"env": "test", "internal_jwt_secret": SECRET, "tts_uz_engine": "fake"}
    base.update(kw)
    return Settings(**base)


class Env:
    def __init__(self, c: httpx.AsyncClient, settings: Settings, engine: FakeEngine, app: Any) -> None:
        self.c, self.settings, self.engine, self.app = c, settings, engine, app

    def h(self, issuer: str = "tts", audience: str | None = None) -> dict[str, str]:
        token = issue_token(SECRET, issuer=issuer, audience=audience or self.settings.service_name,
                            subject=str(uuid.uuid4()))
        return {HEADER: token}

    async def synth(self, text: str, voice: str | None = "uz-UZ", speed: float | None = None,
                    issuer: str = "tts", **extra: Any) -> httpx.Response:
        body: dict[str, Any] = {"text": text, "voice": voice, **extra}
        if speed is not None:
            body["speed"] = speed
        return await self.c.post("/internal/v1/synthesize", json=body, headers=self.h(issuer))

    async def ready(self, limit_s: float = 5.0) -> None:
        """Дождаться фоновой загрузки модели (state ready | failed)."""
        synth = self.app.state.synth
        for _ in range(int(limit_s / 0.01)):
            if synth.state != "loading":
                return
            await asyncio.sleep(0.01)
        raise AssertionError("model did not load")


async def make_env(engine: FakeEngine | None = None, *, wait: bool = True, **kw: Any) -> AsyncIterator[Env]:
    settings = make_settings(**kw)
    engine = engine if engine is not None else FakeEngine(settings)
    if engine.settings is None:
        engine.settings = settings
    app = build_app(settings, engine=engine)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tts-uz") as c:
            env = Env(c, settings, engine, app)
            if wait:
                await env.ready()
            yield env


@pytest.fixture
async def env() -> AsyncIterator[Env]:
    async for e in make_env():
        yield e
