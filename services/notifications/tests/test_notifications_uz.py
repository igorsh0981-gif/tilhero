"""Спринт 11 (INTERNAL_API спринта 11 §5.3, AT-132): напоминание и возврат к занятиям называют узбекский язык активной
пары ru-uz — RU «узбекского / узбекскому», UZ «oʻzbek tili / oʻzbek tiliga» (oʻ — U+02BB). Пара — `course_pair`
событий learning-plan; переключение английский ↔ китайский ↔ узбекский — у каждого уведомления свой язык; английский
— без параметра, как раньше. Текст сотрудника (написан для английского) — только английским ученикам."""

from __future__ import annotations

from notif_testkit import TZ, local_day
from test_notifications_s10_language import zh_reminder
from test_notifications_staff_templates import activate, create, texts

from tilhero_notifications.templates import LANGUAGE_FORMS, TEMPLATES, language_of_pair


async def test_reminder_names_uzbek_ru_uz(env) -> None:
    ru, uz = env.add_user(), env.add_user(locale="uz")
    assert (await zh_reminder(env, ru, 1, pair="ru-uz"))["text"] == (
        "<b>Время занятия</b>\nПо графику — 15 минут узбекского. Начнём?")
    assert (await zh_reminder(env, uz, 1, pair="ru-uz"))["text"] == (
        "<b>Mashgʻulot vaqti</b>\nJadval boʻyicha — 15 daqiqa oʻzbek tili. Boshlaymizmi?")
    assert [r.template for r in await env.rows(ru)] == ["lesson.reminder"]
    [item, *_] = (await env.inbox(ru))["items"]
    assert item["body"] == "По графику — 15 минут узбекского. Начнём?"


async def test_switch_en_zh_uz_each_reminder_names_its_language(env) -> None:
    user = env.add_user()
    texts_by_pair = {}
    for offset, pair in enumerate(("ru-en", "ru-zh", "ru-uz", "ru-en"), start=1):
        texts_by_pair.setdefault(pair, []).append((await zh_reminder(env, user, offset, pair=pair))["text"])
    assert all(t.endswith("15 минут английского. Начнём?") for t in texts_by_pair["ru-en"])
    assert texts_by_pair["ru-zh"][0].endswith("15 минут китайского. Начнём?")
    assert texts_by_pair["ru-uz"][0].endswith("15 минут узбекского. Начнём?")


async def test_missed_series_comeback_carries_uzbek(env) -> None:
    user = env.add_user()
    for day, consecutive in ((1, 1), (2, 2), (3, 3), (10, 4)):  # возврат — не раньше 7 дней после пропуска
        await env.publish("learning.session.missed.v1", {
            "user_id": str(user), "local_date": local_day(day).isoformat(), "slot_time": "10:00", "timezone": TZ,
            "consecutive_missed": consecutive, "next_slot_date": None, "course_pair": "ru-uz"},
            producer="learning-plan")
    rows = await env.rows(user)
    comeback = [r for r in rows if r.template == "lesson.comeback"]
    assert len(comeback) == 1 and comeback[0].params["language"] == "uz"
    assert all("language" not in (r.params or {}) for r in rows if r.template == "lesson.missed")


async def test_staff_text_for_english_only_uzbek_gets_code_text(env) -> None:
    assert (await create(env, body={"texts": texts(), "note": "Версия"})).status_code == 201
    assert (await activate(env, 1)).status_code == 200
    uz_user = env.add_user()
    assert (await zh_reminder(env, uz_user, 1, pair="ru-uz", duration=20))["text"] == (
        "<b>Время занятия</b>\nПо графику — 20 минут узбекского. Начнём?")


def test_templates_render_uzbek_forms() -> None:
    kid = TEMPLATES["lesson.comeback.kid"]
    assert kid.render("ru", {"local_date": "2026-12-05", "consecutive_missed": 5, "language": "uz"}).title == (
        "Вернёмся к узбекскому?")
    assert kid.render("uz", {"local_date": "2026-12-05", "consecutive_missed": 5, "language": "uz"}).title == (
        "Oʻzbek tiliga qaytamizmi?")
    reminder_kid = TEMPLATES["lesson.reminder.kid"].render(
        "uz", {"local_date": "2026-12-05", "slot_time": "17:00", "duration_min": 10, "language": "uz"})
    assert reminder_kid.body.startswith("Jadval boʻyicha — 10 daqiqa oʻzbek tili.")
    # канон апострофа UZ-текста — U+02BB, без ASCII-апострофа
    assert all("'" not in v for v in LANGUAGE_FORMS["uz"].values()) and "ʻ" in LANGUAGE_FORMS["uz"]["uz"]


def test_language_of_pair_three_pairs() -> None:
    assert language_of_pair("ru-uz") == "uz" and language_of_pair("ru-zh") == "zh"
    assert language_of_pair("ru-en") is None and language_of_pair(None) is None
    assert language_of_pair("ru-kk") is None and language_of_pair("uz-de") is None  # язык без названия — английский
    TEMPLATES["lesson.reminder"].validate({"local_date": "2026-12-05", "slot_time": "10:00", "duration_min": 15,
                                           "language": "uz"})
    try:
        TEMPLATES["lesson.reminder"].validate({"local_date": "2026-12-05", "slot_time": "10:00", "duration_min": 15,
                                               "language": "kk"})
    except Exception as exc:  # TemplateError
        assert "invalid params" in str(exc)
    else:
        raise AssertionError("language kk accepted")
