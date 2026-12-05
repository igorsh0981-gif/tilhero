"""Спринт 10 (К5, INTERNAL_API спринта 10 §3, AT-116, AT-117): активная пара плана.

- PATCH плана с course_pair: пара опубликована, у неё есть курс, аудитория ученика в `audiences` — иначе 409
  PAIR_NOT_AVAILABLE; формат — 422 PLAN_INVALID; повтор — без новой версии и события; смена — learning.plan.updated.v1;
- старт новой пары без диагностики и рабочего уровня — начало курса (A0, источник onboarding); «С нуля» онбординга —
  только у пары онбординга;
- маршруты траектории без pair_id — активная пара плана; траектории, уровни и «Все уроки» пар независимы;
- напоминание и пропуск по плану не-английской пары несут course_pair; английские события не меняются.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from lp_course import COURSE
from lp_zh import ZH_CORE, ZH_COURSE, pair, s10_pairs, zh_course

UPDATED = "learning.plan.updated.v1"
TRAJECTORY = "learning.trajectory.updated.v1"


def setup(env) -> None:
    env.catalog.pairs = s10_pairs()
    env.catalog.courses = {ZH_COURSE: zh_course()}


async def patch(env, user: uuid.UUID, body: dict[str, Any], expect: int = 200, **params: Any) -> dict[str, Any]:
    r = await env.c.patch("/internal/v1/me/plan", json=body, params=params, headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def tree(env, user: uuid.UUID, audience: str = "adults", expect: int = 200, **params: Any) -> dict[str, Any]:
    r = await env.c.get("/internal/v1/plan/course", params={"audience": audience, **params}, headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


# ---------------------------------------------------------------- смена пары: правила и событие


async def test_switch_pair_available_idempotent_event(env, user) -> None:
    setup(env)
    await env.profile(user, age_band="18+")
    before = await patch(env, user, {"goal": "travel"})
    body = await patch(env, user, {"course_pair": "ru-zh"})
    assert body["course_pair"] == "ru-zh" and body["version"] == before["version"] + 1
    [ev] = [e for e in await env.events(UPDATED, user) if "course_pair" in e.payload["changed_fields"]]
    assert ev.payload["changed_fields"] == ["course_pair"] and ev.payload["course_pair"] == "ru-zh"
    # повтор той же пары — та же версия, без события и без обращения к catalog
    calls = len(env.catalog.pair_calls)
    again = await patch(env, user, {"course_pair": "ru-zh"})
    assert again["version"] == body["version"]
    assert len([e for e in await env.events(UPDATED, user) if "course_pair" in e.payload["changed_fields"]]) == 1
    assert len(env.catalog.pair_calls) == calls
    assert (await env.c.get("/internal/v1/me/plan", headers=env.h(user))).json()["course_pair"] == "ru-zh"
    # обратно на английский — новая версия и событие; If-Match работает как для остальных полей
    back = await patch(env, user, {"course_pair": "ru-en"})
    assert back["course_pair"] == "ru-en" and back["version"] == body["version"] + 1
    r = await env.c.patch("/internal/v1/me/plan", json={"course_pair": "ru-zh"},
                          headers={**env.h(user), "If-Match": str(body["version"])})
    assert r.status_code == 409 and r.json()["code"] == "PLAN_VERSION_CONFLICT"


async def test_switch_pair_not_available_409(env, user) -> None:
    setup(env)
    env.catalog.pairs = [*s10_pairs(), pair("ru-kk", None), pair("ru-de", "de-core", status="pilot")]
    await env.profile(user, age_band="18+")
    for bad in ("ru-uz", "ru-kk", "ru-de", "ru-fr"):  # в планах; без курса; не опубликована; нет в справочнике
        body = await patch(env, user, {"course_pair": bad}, 409)
        assert body["code"] == "PAIR_NOT_AVAILABLE" and body["details"] == {"pair_id": bad}, bad
    # формат — 422 раньше проверки пары; ошибка в другом поле — тоже 422 (ничего не сохраняется)
    assert (await patch(env, user, {"course_pair": "ru_zh"}, 422))["details"] == {"field": "course_pair",
                                                                                  "reason": "format"}
    assert (await patch(env, user, {"course_pair": "ru-uz", "goal": "fun"}, 422))["details"]["field"] == "goal"
    assert (await patch(env, user, {"course_pair": None}, 422))["details"] == {"field": "course_pair",
                                                                               "reason": "null_not_allowed"}
    plan = (await env.c.get("/internal/v1/me/plan", headers=env.h(user))).json()
    assert plan["course_pair"] == "ru-en" and plan["version"] == 1
    assert not [e for e in await env.events(UPDATED, user) if "course_pair" in e.payload["changed_fields"]]


async def test_switch_pair_audiences(env) -> None:
    """ru-zh — подросткам и взрослым (К15): ребёнку и ученику с неизвестным сегментом — 409; подсказка BFF важнее
    проекции, детский сегмент «липкий»; пара без поля audiences (catalog до потока B) — всем."""
    setup(env)
    kid, teen, unknown, child = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert (await patch(env, kid, {"course_pair": "ru-zh"}, 409, audience="kids"))["code"] == "PAIR_NOT_AVAILABLE"
    assert (await patch(env, unknown, {"course_pair": "ru-zh"}, 409))["code"] == "PAIR_NOT_AVAILABLE"
    await env.profile(child, kind="child", age_band="10-13")
    assert (await patch(env, child, {"course_pair": "ru-zh"}, 409, audience="adults"))["code"] == "PAIR_NOT_AVAILABLE"
    assert (await patch(env, teen, {"course_pair": "ru-zh"}, audience="teens"))["course_pair"] == "ru-zh"
    # английский — всем, в т. ч. детям
    await patch(env, child, {"course_pair": "ru-en"}, audience="kids")
    # catalog без audiences у пары (до потока B) — пара открыта всем
    env.catalog.pairs = [pair("ru-en", COURSE), pair("ru-zh", ZH_COURSE)]
    await env.sql("DELETE FROM catalog_pairs")
    assert (await patch(env, kid, {"course_pair": "ru-zh"}, audience="kids"))["course_pair"] == "ru-zh"


async def test_catalog_down_only_env_pairs(env, user) -> None:
    """catalog недоступен и кеша нет — сменить можно только на пару PAIR_COURSES (ru-en)."""
    setup(env)
    await env.profile(user, age_band="18+")
    env.catalog.pairs_down = True
    assert (await patch(env, user, {"course_pair": "ru-zh"}, 409))["code"] == "PAIR_NOT_AVAILABLE"
    env.catalog.pairs_down = False
    await patch(env, user, {"course_pair": "ru-zh"})
    env.catalog.pairs_down = True
    await env.sql("UPDATE catalog_pairs SET checked_at = checked_at - interval '1 day'")
    assert (await patch(env, user, {"course_pair": "ru-en"}))["course_pair"] == "ru-en"  # по кешу справочника


# ---------------------------------------------------------------- старт новой пары и самооценка онбординга


async def test_new_pair_starts_at_course_start(env, user) -> None:
    """Английский по онбордингу (beginner, без диагностики) → переключение на китайский: план с первого урока
    «Пиньинь и тоны», рабочий уровень A0 (onboarding); у английского уровня по-прежнему нет."""
    setup(env)
    await env.profile(user, age_band="18+")
    await env.onboard(user, at=env.now)
    en_tree = await tree(env, user)
    assert en_tree["pair_id"] == "ru-en" and en_tree["working_band"] is None
    await patch(env, user, {"course_pair": "ru-zh"})
    t = await env.trajectory(user, audience="adults")  # без pair_id — активная пара плана
    assert t["pair_id"] == "ru-zh" and t["course_id"] == ZH_COURSE
    assert t["next"]["lesson_id"] == ZH_CORE[0] and [x["lesson_id"] for x in t["mandatory"]] == ZH_CORE
    assert t["next"]["reason_codes"][0] == "no_diagnostic"
    zh_tree = await tree(env, user)
    assert (zh_tree["pair_id"], zh_tree["working_band"], zh_tree["working_source"]) == ("ru-zh", "A0", "onboarding")
    assert [lv["band"] for lv in zh_tree["levels"]] == ["A0", "A1", "A2", "B1"]
    # английский не изменился
    again = await tree(env, user, pair_id="ru-en")
    assert again["working_band"] is None and again["levels"] == en_tree["levels"]


async def test_zero_self_level_belongs_to_onboarding_pair(env) -> None:
    """«С нуля» онбординга — у пары онбординга: английский «с нуля» остаётся A0 после переключения на китайский;
    онбординг на китайском — «с нуля» у китайского, английский потом — новая пара (A0 от начала курса)."""
    setup(env)
    en_user, zh_user = uuid.uuid4(), uuid.uuid4()
    for u in (en_user, zh_user):
        await env.profile(u, age_band="18+")
    await patch(env, en_user, {"level_self": "zero"})
    await patch(env, en_user, {"course_pair": "ru-zh"})  # до конца онбординга самооценка следует за парой…
    assert await env.sql("SELECT level_self_pair FROM plans WHERE user_id = :u", u=en_user) == [("ru-zh",)]
    await patch(env, en_user, {"course_pair": "ru-en"})
    await env.onboard(en_user, at=env.now)  # онбординг ставит beginner — снова zero:
    await patch(env, en_user, {"level_self": "zero"})
    await patch(env, en_user, {"course_pair": "ru-zh"})  # …после — нет
    assert (await tree(env, en_user, pair_id="ru-en"))["working_source"] == "onboarding"
    assert (await tree(env, en_user))["working_source"] == "onboarding"  # китайский — новая пара, A0
    [(lsp,)] = await env.sql("SELECT level_self_pair FROM plans WHERE user_id = :u", u=en_user)
    assert lsp == "ru-en"
    # онбординг на китайском: язык → «С нуля» → график → готово
    await patch(env, zh_user, {"course_pair": "ru-zh"})
    await patch(env, zh_user, {"goal": "travel", "level_self": "zero",
                               "schedule": {"preset": "daily", "preferred_time": "19:00"}})
    r = await env.c.post("/internal/v1/me/plan/onboarding/complete", headers=env.h(zh_user))
    assert r.status_code == 200 and r.json()["course_pair"] == "ru-zh"
    [(lsp,)] = await env.sql("SELECT level_self_pair FROM plans WHERE user_id = :u", u=zh_user)
    assert lsp == "ru-zh"
    zh_tree = await tree(env, zh_user)
    assert (zh_tree["working_band"], zh_tree["working_source"]) == ("A0", "onboarding")
    assert (await env.trajectory(zh_user, audience="adults"))["next"]["lesson_id"] == ZH_CORE[0]
    await patch(env, zh_user, {"course_pair": "ru-en"})
    en_tree = await tree(env, zh_user)
    assert (en_tree["pair_id"], en_tree["working_band"], en_tree["working_source"]) == ("ru-en", "A0", "onboarding")


# ---------------------------------------------------------------- независимость пар


async def test_pair_trajectories_independent(env, user) -> None:
    """Диагностика и выбор уровня в одной паре не меняют траекторию другой; возврат на пару — та же ревизия."""
    setup(env)
    await env.profile(user, age_band="18+")
    await env.diagnostic(user, level="A1")  # английский: ru-en
    en1 = await env.trajectory(user, audience="adults")
    assert en1["pair_id"] == "ru-en"
    await patch(env, user, {"course_pair": "ru-zh"})
    zh1 = await env.trajectory(user, audience="adults")
    assert (zh1["pair_id"], zh1["revision"], zh1["next"]["lesson_id"]) == ("ru-zh", 1, ZH_CORE[0])
    # уровень китайского — выбор ученика (без pair_id — активная пара): только китайский
    r = await env.c.put("/internal/v1/plan/level", params={"audience": "adults"}, headers=env.h(user),
                        json={"band": "A2"})
    assert r.status_code == 200, r.text
    zh2 = r.json()
    assert zh2["pair_id"] == "ru-zh" and zh2["next"]["lesson_id"] == "zh-l-a2-01-day"
    rows = await env.sql("SELECT pair_id, band, source FROM working_levels WHERE user_id = :u", u=user)
    assert rows == [("ru-zh", "A2", "learner")]
    # английский: та же ревизия (входы не менялись)
    await patch(env, user, {"course_pair": "ru-en"})
    en2 = await env.trajectory(user, audience="adults")
    assert (en2["revision"], en2["next"]) == (en1["revision"], en1["next"])
    assert (await tree(env, user))["working_source"] == "diagnostic"
    # «Слишком сложно» без pair_id — по активной паре (английский); китайский уровень не тронут
    r = await env.c.post("/internal/v1/plan/level/lower", headers=env.h(user),
                         json={"session_id": str(uuid.uuid4()), "lesson_level": "A1"})
    assert r.status_code == 200 and r.json() == {"previous_band": "A1", "band": "A0", "changed": True}, r.text
    assert await env.sql("SELECT pair_id, band FROM working_levels WHERE user_id = :u ORDER BY pair_id",
                         u=user) == [("ru-en", "A0"), ("ru-zh", "A2")]
    zh3 = await env.trajectory(user, audience="adults", pair_id="ru-zh")
    assert zh3["revision"] == zh2["revision"]


async def test_kids_never_see_zh(env) -> None:
    """Ребёнку траектория и «Все уроки» ru-zh — 409 (пара не для его аудитории), даже по прямому pair_id."""
    setup(env)
    kid = uuid.uuid4()
    await env.profile(kid, kind="child", age_band="6-9")
    body = await env.trajectory(kid, expect=409, pair_id="ru-zh", audience="kids")
    assert body["code"] == "PAIR_NOT_AVAILABLE" and body["details"] == {"pair_id": "ru-zh"}
    assert (await tree(env, kid, audience="kids", expect=409, pair_id="ru-zh"))["code"] == "PAIR_NOT_AVAILABLE"
    assert (await env.trajectory(kid, audience="kids"))["pair_id"] == "ru-en"


# ---------------------------------------------------------------- события tick


async def test_tick_events_carry_non_default_pair(env) -> None:
    setup(env)
    en_user, zh_user = uuid.uuid4(), uuid.uuid4()
    at = datetime(2026, 11, 16, 3, 0, tzinfo=UTC)
    for u in (en_user, zh_user):
        await env.profile(u, age_band="18+")
        await env.onboard(u, at=at)
    await patch(env, zh_user, {"course_pair": "ru-zh"})
    await env.tick(datetime(2026, 11, 16, 14, 5, tzinfo=UTC), since=datetime(2026, 11, 16, 13, 55, tzinfo=UTC))
    reminders = {e.payload["user_id"]: e.payload for e in await env.events("learning.reminder.due.v1")}
    assert "course_pair" not in reminders[str(en_user)]  # английский — без изменений
    assert reminders[str(zh_user)]["course_pair"] == "ru-zh"
    await env.tick(datetime(2026, 11, 16, 19, 5, tzinfo=UTC))
    missed = {e.payload["user_id"]: e.payload for e in await env.events("learning.session.missed.v1")}
    assert "course_pair" not in missed[str(en_user)] and missed[str(zh_user)]["course_pair"] == "ru-zh"


def test_parse_pairs_audiences() -> None:
    from tilhero_learning_plan.domain.pairs import PairsInvalid, parse_pairs

    parsed = parse_pairs({"items": s10_pairs()})
    assert parsed["ru-en"].audiences is None and parsed["ru-en"].open_to("kids")
    assert parsed["ru-zh"].audiences == frozenset({"teens", "adults"}) and not parsed["ru-zh"].open_to("kids")
    assert parse_pairs({"items": [pair("ru-zh", ZH_COURSE)]})["ru-zh"].audiences is None  # поля нет — всем
    for bad in ("teens", [1], ["x" * 40]):
        try:
            parse_pairs({"items": [pair("ru-zh", ZH_COURSE, audiences=bad)]})
        except PairsInvalid:
            continue
        raise AssertionError(bad)
