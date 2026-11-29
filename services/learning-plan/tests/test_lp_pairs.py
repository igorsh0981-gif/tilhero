"""Спринт 9 (бэклог QA спринта 3, ревью s3 🟡7): «пара → курс» — из справочника пар catalog (`GET /internal/v1/pairs`),
а не из PAIR_COURSES; кеш как у снимка курса (строка в БД, свежесть CATALOG_SNAPSHOT_MAX_AGE_SECONDS, событие
публикации курса — перепроверка); catalog недоступен — по кешу, кеша нет — PAIR_COURSES."""

from __future__ import annotations

import uuid

from lp_course import COURSE

from tilhero_learning_plan.domain.pairs import PairsInvalid, parse_pairs


def _published(pair_id: str, course_id: str | None, status: str = "published") -> dict:
    return {"pair_id": pair_id, "source": "ru", "target": pair_id[-2:], "explanation_locales": ["ru"],
            "ui_locales": ["ru", "uz"], "title": {"ru": "x", "uz": "x"}, "status": status, "release_at": None,
            "course_id": course_id}


async def test_course_of_pair_from_catalog_not_env(env, user) -> None:
    """Пара, которой нет в PAIR_COURSES, но опубликованной в catalog со своим курсом, — доступна; курс — из catalog."""
    env.catalog.pairs = [_published("ru-en", COURSE), _published("ru-uz", "uz-core")]
    calls_before = len(env.catalog.calls)
    env.catalog.snapshot = None  # en-core не нужен: курс ru-uz — uz-core
    body = await env.trajectory(user, expect=409, pair_id="ru-uz")  # catalog знает пару, но курса uz-core нет (404)
    assert body["details"] == {"pair_id": "ru-uz"}
    assert env.catalog.calls[calls_before]["path"] == "/internal/v1/courses/uz-core/snapshot"
    [(payload,)] = await env.sql("SELECT payload FROM catalog_pairs")
    assert [p["pair_id"] for p in payload["items"]] == ["ru-en", "ru-uz"]
    pair_call = env.catalog.pair_calls[0]
    assert (pair_call["iss"], pair_call["aud"], pair_call["sub"]) == ("learning-plan", "catalog", None)


async def test_unpublished_or_courseless_pair_is_409_even_if_env_has_it(env, user) -> None:
    env.settings.pair_courses = {"ru-en": COURSE, "ru-uz": "uz-core"}
    for pair in ([_published("ru-en", COURSE), _published("ru-uz", "uz-core", status="pilot")],
                 [_published("ru-en", COURSE), _published("ru-uz", None)],
                 [_published("ru-en", COURSE)]):
        env.catalog.pairs = pair
        await env.sql("DELETE FROM catalog_pairs")
        body = await env.trajectory(user, expect=409, pair_id="ru-uz")
        assert body["code"] == "PAIR_NOT_AVAILABLE" and body["details"] == {"pair_id": "ru-uz"}
    assert all(c["path"] != "/internal/v1/courses/uz-core/snapshot" for c in env.catalog.calls)


async def test_pairs_cached_like_snapshot_and_revalidated_by_course_event(env, user) -> None:
    await env.trajectory(user, audience="adults")
    await env.trajectory(user, audience="adults")
    assert len(env.catalog.pair_calls) == 1  # свежий кеш — без вызова catalog
    # событие публикации урока — справочник пар не трогает; курса — перепроверка
    await env.catalog_published(kind="lesson")
    await env.trajectory(user, audience="adults")
    assert len(env.catalog.pair_calls) == 1
    await env.catalog_published(kind="course", key=COURSE)
    await env.trajectory(user, audience="adults")
    assert len(env.catalog.pair_calls) == 2
    [(stale,)] = await env.sql("SELECT stale_since FROM catalog_pairs")
    assert stale is None
    # срок кеша (как у снимка курса) истёк — перепроверка
    await env.sql("UPDATE catalog_pairs SET checked_at = checked_at - interval '1 day'")
    await env.trajectory(user, audience="adults")
    assert len(env.catalog.pair_calls) == 3


async def test_catalog_pairs_down_uses_cache_then_env(env, user) -> None:
    # кеша нет, catalog со справочником недоступен — PAIR_COURSES: ru-en → en-core, снимок есть → траектория
    env.catalog.pairs_down = True
    body = await env.trajectory(user, audience="adults")
    assert body["course_id"] == COURSE and await env.sql("SELECT * FROM catalog_pairs") == []
    assert (await env.trajectory(user, expect=409, pair_id="ru-uz"))["code"] == "PAIR_NOT_AVAILABLE"
    # справочник получен — дальше при сбое catalog решает кеш (а не PAIR_COURSES)
    env.catalog.pairs_down = False
    env.catalog.pairs = [_published("ru-en", COURSE), _published("ru-kk", None, status="planned")]
    await env.sql("UPDATE catalog_pairs SET checked_at = checked_at - interval '1 day'")
    await env.trajectory(uuid.uuid4(), audience="adults")
    env.settings.pair_courses = {"ru-en": COURSE, "ru-kk": "kk-core"}
    env.catalog.pairs_down = True
    await env.sql("UPDATE catalog_pairs SET checked_at = checked_at - interval '1 day'")
    assert (await env.trajectory(user, expect=409, pair_id="ru-kk"))["code"] == "PAIR_NOT_AVAILABLE"
    assert (await env.trajectory(user, audience="adults"))["course_id"] == COURSE
    # ответ не по контракту — как недоступный catalog: кеш остаётся
    env.catalog.pairs_down = False
    env.catalog.pairs = {"items": "nope"}
    assert (await env.trajectory(user, audience="adults"))["course_id"] == COURSE
    [(payload,)] = await env.sql("SELECT payload FROM catalog_pairs")
    assert [p["pair_id"] for p in payload["items"]] == ["ru-en", "ru-kk"]


def test_parse_pairs_contract() -> None:
    assert parse_pairs({"items": [_published("ru-en", COURSE)]})["ru-en"].available is True
    assert parse_pairs({"items": [_published("ru-uz", None)]})["ru-uz"].available is False
    assert parse_pairs({"items": [_published("ru-uz", "uz-core", "review")]})["ru-uz"].available is False
    for bad in (None, [], {"items": None}, {"items": [1]}, {"items": [{"pair_id": "", "status": "published"}]},
                {"items": [{**_published("ru-en", COURSE), "course_id": 5}]}):
        try:
            parse_pairs(bad)
        except PairsInvalid:
            continue
        raise AssertionError(bad)
