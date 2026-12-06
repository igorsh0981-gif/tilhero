"""Спринт 10 (PLAN «Не входит»: дуэли на китайском; INTERNAL_API спринта 10 §7): у пары без дуэльных наборов
(NO_DUEL_PAIRS, по умолчанию ru-zh) вызов — 409 DUELS_NOT_AVAILABLE {pair_id}: и когда BFF передал пару ru-zh, и когда
активная пара плана — ru-zh. Пара дуэли — активная пара плана (проекция learning.plan.updated.v1 `course_pair`), а не
пара последней диагностики (ревью бэкенда 🟡2): диагностика китайского английские дуэли не закрывает. Лиги — как
раньше (пара последней диагностики)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from conftest import Env
from test_social_duels import pair

from tilhero_common.messaging.envelope import make_envelope


async def test_duel_for_chinese_pair_not_available(env: Env) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    out = await env.challenge(a, b, 409, pair_id="ru-zh")
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    assert await env.sql("SELECT count(*) FROM duels") == [(0,)]
    # английская пара — как раньше
    d = await env.challenge(a, b, pair_id="ru-en")
    assert d["pair_id"] == "ru-en" and d["status"] == "challenged"


async def test_english_duel_after_chinese_diagnostic(env: Env) -> None:
    """План ru-en, последняя диагностика ru-zh → дуэль по ru-en создаётся (полоса — по английской диагностике)."""
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    await env.plan(a, pair="ru-en")
    await env.diag(a, "B1", pair="ru-en")
    await env.diag(b, "A2", pair="ru-en")
    await env.diag(a, "A1", pair="ru-zh")  # из любопытства — диагностика китайского, затем снова английский
    d = await env.challenge(a, b, pair_id="ru-en")  # BFF передаёт активную пару плана
    assert d["pair_id"] == "ru-en" and d["level_band"] == "A2" and d["status"] == "challenged"
    [ev] = await env.events("game.duel.challenged.v1")
    assert ev.payload["pair_id"] == "ru-en"


async def test_duel_without_plan_projection_and_pair_switch(env: Env) -> None:
    """Нет события плана — пара по умолчанию (ru-en), даже после диагностики китайского; переключение на ru-zh в плане →
    409, обратно на ru-en → дуэль; запоздавшее событие плана не откатывает пару."""
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    await pair(env, a, c, "Alpha", "Charlie")
    await env.diag(a, "A1", pair="ru-zh")
    d = await env.challenge(a, b)
    assert d["pair_id"] == "ru-en" and d["level_band"] == "A0-A1"
    await env.plan(a, pair="ru-zh")
    assert await env.sql("SELECT course_pair FROM learners WHERE user_id = :u", u=a) == [("ru-zh",)]
    out = await env.challenge(a, c, 409)
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    out = await env.challenge(a, c, 409, pair_id="ru-en")  # английская пара из запроса при плане ru-zh — тоже 409
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    plan_en = {"user_id": str(a), "changed_fields": ["course_pair"], "course_pair": "ru-en",
               "timezone": "Asia/Tashkent"}
    await env.publish("learning.plan.updated.v1", plan_en, "learning-plan")
    assert await env.sql("SELECT course_pair FROM learners WHERE user_id = :u", u=a) == [("ru-en",)]
    # запоздавшее событие (раньше по времени) — пара не откатывается
    stale = make_envelope("learning.plan.updated.v1", {**plan_en, "course_pair": "ru-zh"}, producer="learning-plan")
    stale = stale.model_copy(update={"occurred_at": stale.occurred_at - timedelta(hours=1)})
    await env.publish("learning.plan.updated.v1", dict(stale.payload), "learning-plan", env=stale)
    assert await env.sql("SELECT course_pair FROM learners WHERE user_id = :u", u=a) == [("ru-en",)]
    d2 = await env.challenge(a, c)
    assert d2["pair_id"] == "ru-en"


async def test_chinese_pair_with_duel_sets_setting(env: Env) -> None:
    """Настройка: пара с дуэльными наборами — вызов проходит по паре плана (полосы — по ней). Спринт 11 (Уточнение 8,
    решение координатора): пара открывается списком разрешённых DUEL_PAIRS (раньше — пустым NO_DUEL_PAIRS); ожидание
    то же, меняется только рычаг."""
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    await env.plan(a, pair="ru-zh")
    await env.diag(a, "A2", pair="ru-zh")
    await env.diag(b, "A2", pair="ru-zh")
    out = await env.challenge(a, b, 409)
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-zh"}
    env.settings.duel_pairs = ["ru-en", "ru-zh"]
    d = await env.challenge(a, b)
    assert d["pair_id"] == "ru-zh" and d["level_band"] == "A2"
