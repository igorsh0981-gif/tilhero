"""Спринт 10 (PLAN «Не входит»: дуэли на китайском; INTERNAL_API спринта 10 §7): у пары без дуэльных наборов
(NO_DUEL_PAIRS, по умолчанию ru-zh) вызов — 409 DUELS_NOT_AVAILABLE {pair_id}: и когда BFF передал активную пару плана
ru-zh, и когда пара последней диагностики — ru-zh. Английские дуэли и лиги не меняются."""

from __future__ import annotations

import uuid

from conftest import Env
from test_social_duels import pair


async def test_duel_for_chinese_pair_not_available(env: Env) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    out = await env.challenge(a, b, 409, pair_id="ru-zh")
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    assert await env.sql("SELECT count(*) FROM duels") == [(0,)]
    # английская пара — как раньше
    d = await env.challenge(a, b, pair_id="ru-en")
    assert d["pair_id"] == "ru-en" and d["status"] == "challenged"


async def test_duel_after_chinese_diagnostic_not_available(env: Env) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    await env.diag(a, "A1", pair="ru-zh")  # пара последней диагностики — китайский
    out = await env.challenge(a, b, 409)
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    # настройка: пара с дуэльными наборами — вызов проходит (полосы — по этой паре)
    env.settings.no_duel_pairs = []
    d = await env.challenge(a, b)
    assert d["pair_id"] == "ru-zh"
