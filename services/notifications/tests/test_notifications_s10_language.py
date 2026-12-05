"""Спринт 10 (INTERNAL_API спринта 10 §10, AT-130): напоминание и возврат к занятиям называют изучаемый язык активной
пары (RU/UZ, в нужном падеже). Пара — `course_pair` в событиях learning-plan (есть только у не-английской пары);
без неё — английский, как раньше. Тексты сотрудника написаны для английского — у другого языка текст из кода."""

from __future__ import annotations

import uuid
from typing import Any

from notif_testkit import TZ, at, local_day
from test_notifications_staff_templates import activate, create, texts

from tilhero_notifications.templates import TEMPLATES, language_of_pair


async def zh_reminder(env, user: uuid.UUID, offset: int, *, pair: str | None = "ru-zh",
                      duration: int = 15) -> dict[str, Any]:
    day = local_day(offset)
    payload: dict[str, Any] = {"user_id": str(user), "local_date": day.isoformat(), "slot_time": "10:00",
                               "timezone": TZ, "duration_min": duration, "streak_days": None}
    if pair is not None:
        payload["course_pair"] = pair
    await env.publish("learning.reminder.due.v1", payload, producer="learning-plan")
    before = len(env.gateway.calls)
    await env.dispatch(at(day, "10:01"))
    assert len(env.gateway.calls) == before + 1
    return dict(env.gateway.calls[-1])


async def test_reminder_names_chinese_ru_uz(env) -> None:
    ru, uz = env.add_user(), env.add_user(locale="uz")
    assert (await zh_reminder(env, ru, 1))["text"] == "<b>Время занятия</b>\nПо графику — 15 минут китайского. Начнём?"
    assert (await zh_reminder(env, uz, 1))["text"] == (
        "<b>Mashgʻulot vaqti</b>\nJadval boʻyicha — 15 daqiqa xitoy tili. Boshlaymizmi?")
    rows = await env.rows(ru)
    assert rows[0].template == "lesson.reminder"
    # английский — без course_pair (как до спринта 10) и с явной ru-en
    en = env.add_user()
    assert (await zh_reminder(env, en, 2, pair=None))["text"].endswith("15 минут английского. Начнём?")
    assert (await zh_reminder(env, en, 3, pair="ru-en"))["text"].endswith("15 минут английского. Начнём?")
    [item, *_] = (await env.inbox(ru))["items"]
    assert item["body"] == "По графику — 15 минут китайского. Начнём?"


async def test_comeback_kid_and_reminder_kid_name_language(env) -> None:
    """Детям пара ru-zh недоступна (К15), но шаблоны родителю тоже берут язык из параметров."""
    spec = TEMPLATES["lesson.comeback.kid"]
    r = spec.render("ru", {"local_date": "2026-11-20", "consecutive_missed": 5, "language": "zh"})
    assert r.title == "Вернёмся к китайскому?"
    r = spec.render("uz", {"local_date": "2026-11-20", "consecutive_missed": 5, "language": "zh"})
    assert r.title == "Xitoy tiliga qaytamizmi?"
    r = spec.render("uz", {"local_date": "2026-11-20", "consecutive_missed": 5})
    assert r.title == "Ingliz tiliga qaytamizmi?"
    kid = TEMPLATES["lesson.reminder.kid"].render("ru", {"local_date": "2026-11-20", "slot_time": "17:00",
                                                         "duration_min": 10, "language": "zh"})
    assert kid.body.startswith("По графику — 10 минут китайского.")


async def test_missed_series_comeback_carries_language(env) -> None:
    user = env.add_user()
    for day, consecutive in ((1, 1), (2, 2), (3, 3), (10, 4)):  # возврат — не раньше 7 дней после пропуска
        await env.publish("learning.session.missed.v1", {
            "user_id": str(user), "local_date": local_day(day).isoformat(), "slot_time": "10:00", "timezone": TZ,
            "consecutive_missed": consecutive, "next_slot_date": None, "course_pair": "ru-zh"},
            producer="learning-plan")
    rows = sorted(await env.rows(user), key=lambda r: r.dedup_key)
    comeback = [r for r in rows if r.template == "lesson.comeback"]
    assert len(comeback) == 1 and comeback[0].params["language"] == "zh"
    assert all("language" not in (r.params or {}) for r in rows if r.template == "lesson.missed")


async def test_staff_text_for_english_only(env) -> None:
    """Активная версия сотрудника («… английского») — английским ученикам; китайским — текст кода с языком пары."""
    assert (await create(env, body={"texts": texts(), "note": "Версия"})).status_code == 201
    assert (await activate(env, 1)).status_code == 200
    en, zh_user = env.add_user(), env.add_user()
    assert (await zh_reminder(env, en, 1, pair=None, duration=20))["text"] == (
        "<b>Пора заниматься</b>\nСегодня — 20 минут английского.")
    assert (await zh_reminder(env, zh_user, 1, duration=20))["text"] == (
        "<b>Время занятия</b>\nПо графику — 20 минут китайского. Начнём?")


def test_language_of_pair() -> None:
    assert language_of_pair("ru-zh") == "zh"
    assert language_of_pair("ru-en") is None and language_of_pair(None) is None and language_of_pair("uz-de") is None
    # неизвестный язык в параметрах — ошибка параметров (не текст с чужим названием)
    try:
        TEMPLATES["lesson.reminder"].validate({"local_date": "2026-11-20", "slot_time": "10:00", "duration_min": 15,
                                               "language": "de"})
    except Exception as exc:  # TemplateError
        assert "invalid params" in str(exc)
    else:
        raise AssertionError("language de accepted")
