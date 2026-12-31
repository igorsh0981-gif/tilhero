"""Релиз 9: «Что нового» об уровне и словах публикуется при выкладке (миграция 0012, PLAN спринта 9 К14, AT-115):
s9-words (подростки и взрослые, на «вы») и s9-words-kids (дети, на «ты»); иллюстрации s9-words / s9-words-kids и
переходы all_lessons («Все уроки») и word_sets («Наборы слов») из каталога; без упоминаний оплаты; событие публикации
и аудит — как у публикации сотрудником; ученик видит заметку своего сегмента один раз; обратимость; метка, занятая
сотрудником."""

from __future__ import annotations

import importlib.util
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import SERVICE_DIR
from exp_actors import WN_PUBLISHER
from sqlalchemy import text
from test_release_8 import STEERING
from test_release_notes import (
    CATALOG,
    CYRILLIC,
    WELCOME,
    WHATSNEW_DIR,
    _alembic,
    feed,
    ids_for_me,
    published,
    webp_size,
)
from test_release_notes import staff_note as active_note

from tilhero_common.testing import assert_event_conforms
from tilhero_experience.domain import release_notes as rn

ADULT, KIDS = "s9-words", "s9-words-kids"
BEFORE_RELEASE = "2026-11-22T07:00:00Z"  # занимается с 22.11: после выкладки 7 и 8, до выкладки 9
PUBLISHED = "experience.release_note.published.v1"
AUDIT = "admin.audit.recorded.v1"
# узбекская латиница: oʻ / gʻ — U+02BB, тутуқ белгиси (feʼl) — U+02BC; ASCII-апостроф, ` и ‘ ’ — ошибка
WRONG_APOSTROPHES = re.compile("['`‘’]")
OKINA_NOT_AFTER_O_G = re.compile("(?<![oOgG])ʻ")  # ʻ — только в oʻ / gʻ
TUTUQ_AFTER_O_G = re.compile("[oOgG]ʼ")  # oʼ / gʼ — перепутаны знаки (нужен U+02BB)
# об оплате заметка релиза 9 не говорит (короткие уроки и наборы слов бесплатны, К13): ни подписки, ни Stars, ни тилов,
# ни цен, ни ИИ-минут; анти-стиринг релиза 8 (STEERING) — тоже
PAYMENT_RU = re.compile(r"(?<![а-яё])(подписк|оплат|плат|бесплат|stars|звёзд|звезд|тил|купи|покуп|цен|стоим|ии-мин|"
                        r"плюс)|⭐", re.I)
PAYMENT_UZ = re.compile(r"\b(obuna|toʻlov|pullik|bepul|stars|yulduz|til|sotib|narx|plus|si daqiqa)|⭐", re.I)
LEVEL_IN_CYRILLIC = re.compile("[АВС][0-9]")  # уровни A0–A2 — латиницей, как в Mini App и каталоге


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0012_release_9.py"
    spec = importlib.util.spec_from_file_location("exp_migration_0012", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def texts(n: dict[str, Any], lang: str) -> list[str]:
    return [n["title"][lang], *(i[p][lang] for i in n["items"] for p in ("title", "text"))]


# (иконка, переход, заголовок RU, заголовок UZ) — по PLAN К14: короткие уроки, наборы слов, «Все уроки»
ADULT_ITEMS = [
    ("book", "lessons", "Короткие уроки", "Qisqa darslar"),
    ("spark", "lessons", "Подстраивается под вас", "Sizga moslashadi"),
    ("star", "word_sets", "Наборы слов", "Soʻzlar toʻplamlari"),
    ("trophy", "all_lessons", "Все уроки и свой уровень", "Barcha darslar va oʻz darajangiz"),
    ("hero", "lessons", "Начать с нуля", "Noldan boshlash"),
]
KIDS_ITEMS = [
    ("book", "lessons", "Короткие уроки", "Qisqa darslar"),
    ("spark", "lessons", "Если трудно", "Qiyin boʻlsa"),
    ("star", "word_sets", "Наборы слов", "Soʻzlar toʻplamlari"),
    ("hero", "all_lessons", "Первые шаги", "Birinchi qadamlar"),
]


async def scalar(env, sql: str, **params: Any) -> Any:
    async with env.runtime.transaction() as s:
        return (await s.execute(text(sql), params)).scalar()


async def outbox_unsent(env, event_type: str) -> int:
    """Неотправленные события заметок релиза 9: публикация (payload.slug) или аудит (payload.after.slug)."""
    async with env.runtime.transaction() as s:
        return (await s.execute(text(
            "SELECT count(*) FROM outbox WHERE published_at IS NULL AND event_type = :t AND COALESCE("
            "envelope -> 'payload' ->> 'slug', envelope -> 'payload' -> 'after' ->> 'slug') "
            "IN ('s9-words', 's9-words-kids')"), {"t": event_type})).scalar_one()


# ---------------------------------------------------------------- каталог


def test_catalog_release_9_keys() -> None:
    """Иллюстрации и переходы релиза 9 — в основных списках каталога, после ключей спринта 8; файлы — WebP 1200×675
    (весь список сверяет test_release_notes::test_catalog_matches_contract)."""
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    main = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    assert main[ADULT] == main[KIDS] == rn.ILLUSTRATIONS[ADULT] == rn.ILLUSTRATIONS[KIDS] == (1200, 675)
    keys = list(rn.ILLUSTRATIONS)
    assert keys.index(ADULT) == keys.index("s8-plus-kids") + 1 and keys.index(KIDS) == keys.index(ADULT) + 1
    assert {ADULT, KIDS} <= set(rn.Illustration.__args__)  # type: ignore[attr-defined]
    for key in (ADULT, KIDS):
        assert webp_size(WHATSNEW_DIR / f"{key}.webp") == (1200, 675), key
    routes = list(rn.ROUTES)
    assert routes.index("all_lessons") == routes.index("til_shop") + 1  # после переходов спринта 8
    assert routes.index("word_sets") == routes.index("all_lessons") + 1 and tuple(cat["routes"]) == rn.ROUTES
    assert {"all_lessons", "word_sets"} <= set(rn.Route.__args__)  # type: ignore[attr-defined]


# ---------------------------------------------------------------- заметки опубликованы при выкладке


async def test_release_notes_published_at_deploy(env) -> None:
    m = migration()
    adult, kids = await active_note(env, ADULT), await active_note(env, KIDS)
    assert (adult["release_note_id"], kids["release_note_id"]) == (str(m.ADULT_ID), str(m.KIDS_ID))
    for n, age, expected in ((adult, ["teens", "adults"], ADULT_ITEMS), (kids, ["kids"], KIDS_ITEMS)):
        assert (n["status"], n["audience"], n["segments"], n["illustration"], n["version"]) == (
            "published", "existing", {"age": age}, n["slug"], 2)
        assert n["published_by"] == n["created_by"] == n["updated_by"] == "system:release"
        published_at = datetime.fromisoformat(n["published_at"].replace("Z", "+00:00"))
        assert published_at <= env.ready_at and (env.ready_at - published_at).total_seconds() < 60
        assert [(i["icon"], i["link"], i["title"]["ru"], i["title"]["uz"]) for i in n["items"]] == expected
        # AT-115: и взрослый, и детский профиль — с переходами в «Все уроки» и «Наборы слов»
        assert {"all_lessons", "word_sets"} <= {i["link"] for i in n["items"]}
        # та же проверка, что у заметки из админки (переводы, лимиты длины, каталог)
        content = rn.NoteContent.model_validate(
            {k: n[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")})
        assert rn.dump_content(content)["items"] == n["items"]
        assert rn.missing_translations(n["title"], n["items"]) == []
        assert rn.ITEMS_MIN <= len(n["items"]) <= rn.ITEMS_MAX
        assert all(len(n["title"][lang]) <= rn.TITLE_MAX for lang in rn.LOCALES)
        assert all(len(i["title"][lang]) <= rn.ITEM_TITLE_MAX and len(i["text"][lang]) <= rn.ITEM_TEXT_MAX
                   for i in n["items"] for lang in rn.LOCALES)
        uz = texts(n, "uz")
        assert not any(CYRILLIC.search(t) for t in uz), uz
        assert not any(WRONG_APOSTROPHES.search(t) for t in uz), uz
        assert not any(OKINA_NOT_AFTER_O_G.search(t) or TUTUQ_AFTER_O_G.search(t) for t in uz), uz
        assert any("oʻ" in t for t in uz)
        assert not any(LEVEL_IN_CYRILLIC.search(t) for t in texts(n, "ru")), texts(n, "ru")
    assert adult["title"] == {"ru": "Уроки короче, слова — на выбор",
                              "uz": "Darslar qisqaroq, soʻzlar — tanlovingizga"}
    assert kids["title"] == {"ru": "Уроки стали короче и понятнее",
                             "uz": "Darslar qisqaroq va tushunarliroq boʻldi"}
    by_title = {i["title"]["ru"]: i["text"] for i in adult["items"]}
    short = by_title["Короткие уроки"]["ru"]
    assert "трёх частей" in short and "5–7 минут" in short and "слова, фразы, диалог" in short
    adapt = by_title["Подстраивается под вас"]["ru"]
    assert "Две ошибки подряд" in adapt and "«Слишком сложно»" in adapt and "план" in adapt
    sets = by_title["Наборы слов"]
    assert "27 наборов от A0 до A2" in sets["ru"] and "неправильные глаголы" in sets["ru"]
    assert "по 5 или 10 слов" in sets["ru"] and "«Повторение дня»" in sets["ru"]
    # названия экранов — как в Mini App: «Повторение дня» / «Kunlik takrorlash» (mem.card.cap), тутуқ — U+02BC
    assert "«Kunlik takrorlash»" in sets["uz"] and "27 ta toʻplam" in sets["uz"] and sets["uz"].startswith("Feʼllar")
    free = by_title["Все уроки и свой уровень"]
    assert "Любой урок можно открыть самому" in free["ru"] and "«Все уроки»" in free["ru"]
    assert "«Проверить уровень» — 10 заданий" in free["ru"]
    assert "«Barcha darslar»" in free["uz"] and "«Darajani tekshirish»" in free["uz"]
    zero = by_title["Начать с нуля"]
    assert "«Первые шаги»" in zero["ru"] and "«Birinchi qadamlar»" in zero["uz"]


async def test_notes_say_nothing_about_payment() -> None:
    """Короткие уроки, наборы слов и «Все уроки» — бесплатное ядро (К13, пэйвол не расширяется): ни подписки, ни
    Stars, ни тилов, ни цен, ни ИИ-минут — и ни сайта оплаты (анти-стиринг релиза 8)."""
    m = migration()
    for n in m.NOTES:
        ru, uz = " ".join(texts(n, "ru")), " ".join(texts(n, "uz"))
        assert not PAYMENT_RU.search(ru), (n["slug"], PAYMENT_RU.search(ru))
        assert not PAYMENT_UZ.search(uz), (n["slug"], PAYMENT_UZ.search(uz))
        for lang, joined in (("ru", ru), ("uz", uz)):
            assert not STEERING.search(joined), (n["slug"], lang, STEERING.search(joined))
    # проверка регулярок: на тексте заметки релиза 8 они срабатывают
    assert PAYMENT_RU.search("Появилась подписка «Плюс» с оплатой звёздами Telegram")
    assert PAYMENT_UZ.search("«Plus» obunasi paydo boʻldi — Telegram yulduzlari bilan toʻlanadi")


async def test_kids_note_soft_on_ty() -> None:
    """Детская версия: на «ты», мягко, без давления и соревнования, без друзей и приглашений; детские темы наборов."""
    m = migration()
    kids = next(n for n in m.NOTES if n["slug"] == KIDS)
    ru, uz = " ".join(texts(kids, "ru")), " ".join(texts(kids, "uz"))
    assert not re.search(r"\b(вы|вас|вам|ваш\w*|выберите|нажмите|учите|откройте)\b", ru, re.IGNORECASE), ru
    assert not re.search(r"\bsiz\w*|\w+ingiz\b", uz, re.IGNORECASE), uz
    assert "Нажми «Слишком сложно»" in ru and "«Juda qiyin»ni bos" in uz
    assert "выбирай набор и учи по 5 слов" in ru and "toʻplamni tanla va 5 tadan oʻrgan" in uz
    for absent in (r"друз", r"друг(?:а|у|ом|е)?\b", r"приглас", r"лиг", r"рейтинг", r"соревн", r"голос"):
        assert not re.search(rf"(?<![а-яё]){absent}", ru.lower()), absent
    for absent in ("doʻst", "taklif", "liga", "reyting", "ovoz bilan"):
        assert absent not in uz.lower(), absent
    for pressure in ("потер", "теря", "провал", "штраф", "сгор", "проигр", "yoʻqot", "muvaffaqiyatsiz", "jarima"):
        assert pressure not in ru.lower() and pressure not in uz.lower(), pressure
    sets = next(i for i in kids["items"] if i["link"] == "word_sets")
    assert sets["text"]["ru"].startswith("Числа, цвета, семья, еда")  # темы детских наборов (К11)
    assert kids["illustration"] == KIDS
    assert next(n for n in m.NOTES if n["slug"] == ADULT)["illustration"] == ADULT
    assert [n["id"] for n in m.NOTES] == [m.ADULT_ID, m.KIDS_ID] and m.ACTOR == rn.RELEASE_ACTOR


async def test_events_like_staff_publication(env) -> None:
    """В outbox миграции — событие публикации той же формы, что у сотрудника, и аудит system:release без текстов."""
    adult, kids = await active_note(env, ADULT), await active_note(env, KIDS)
    events = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] in (ADULT, KIDS)]
    assert len(events) == 2
    by_slug = {e.payload["slug"]: e for e in events}
    for n in (adult, kids):
        e = by_slug[n["slug"]]
        assert e.producer == "experience-config"
        assert e.payload == {"release_note_id": n["release_note_id"], "slug": n["slug"], "audience": "existing",
                             "segments": n["segments"], "published_at": n["published_at"]}
        assert e.payload == rn.published_payload(uuid.UUID(n["release_note_id"]), n["slug"], n["audience"],
                                                 n["segments"], datetime.fromisoformat(
                                                     n["published_at"].replace("Z", "+00:00")))
        assert_event_conforms(e)
    audits = [e for e in env.migration_events if e.event_type == AUDIT and e.payload["object_type"] == "release_note"
              and e.payload["after"]["slug"] in (ADULT, KIDS)]
    assert sorted((e.payload["after"]["slug"], e.payload["action"]) for e in audits) == [
        (ADULT, "release_note.publish"), (KIDS, "release_note.publish")]
    for e in audits:
        assert_event_conforms(e)
        assert (e.payload["actor_type"], e.payload["actor_id"], e.payload["actor_role"]) == (
            "system", "system:release", None)
        assert e.payload["reason"] == "Релиз 9: публикация при выкладке"
    adult_audit = next(e for e in audits if e.payload["after"]["slug"] == ADULT)
    assert adult_audit.payload["object_id"] == adult["release_note_id"]
    assert adult_audit.payload["after"] == {"slug": ADULT, "status": "published", "items": 5, "audience": "existing",
                                            "segments": {"age": ["teens", "adults"]}, "illustration": ADULT,
                                            "published_at": adult["published_at"]}
    kids_audit = next(e for e in audits if e.payload["after"]["slug"] == KIDS)
    assert kids_audit.payload["after"] == {"slug": KIDS, "status": "published", "items": 4, "audience": "existing",
                                           "segments": {"age": ["kids"]}, "illustration": KIDS,
                                           "published_at": kids["published_at"]}
    dumped = json.dumps([e.payload for e in audits], ensure_ascii=False)
    assert "Короткие уроки" not in dumped and "Qisqa darslar" not in dumped  # без текстов заметки


# ---------------------------------------------------------------- AT-115: кто что видит при следующем входе


async def test_learners_see_release_note_once_at_next_login(env) -> None:
    welcome = (await active_note(env, WELCOME))["release_note_id"]
    adult = await existing_after_s7(env, welcome, "ru", "adults")
    assert (adult["slug"], adult["illustration"]) == (ADULT, "s9-words")
    assert adult["title"] == "Уроки короче, слова — на выбор"
    assert [i["link"] for i in adult["items"]] == ["lessons", "lessons", "word_sets", "all_lessons", "lessons"]
    teen = await existing_after_s7(env, welcome, "uz", "teens")
    assert teen["slug"] == ADULT and teen["items"][0]["title"] == "Qisqa darslar"
    assert teen["title"] == "Darslar qisqaroq, soʻzlar — tanlovingizga"
    kid = await existing_after_s7(env, welcome, "ru", "kids")
    assert (kid["slug"], kid["illustration"]) == (KIDS, "s9-words-kids")
    assert kid["title"] == "Уроки стали короче и понятнее" and kid["items"][1]["title"] == "Если трудно"
    assert [i["link"] for i in kid["items"]] == ["lessons", "lessons", "word_sets", "all_lessons"]
    kid_uz = await existing_after_s7(env, welcome, "uz", "kids")
    assert kid_uz["slug"] == KIDS and kid_uz["items"][3]["title"] == "Birinchi qadamlar"
    # в ленте «Что нового» у каждого сегмента своя заметка: у 14+ — сразу после заметок итогов 2026 года и релизов
    # 11.1, 11 и 10, у детей — после детских заметок итогов года и релиза 11
    assert [n["slug"] for n in (await feed(env, "ru", "adults")).json()["items"][:6]] == [
        "y2026", "s11-voice", "s11-uz", "s11-check", "s10-zh", ADULT]
    assert [n["slug"] for n in (await feed(env, "uz", "kids")).json()["items"][:3]] == [
        "y2026-kids", "s11-check-kids", KIDS]
    # новичок после выкладки: знакомство; заметки релизов — не «новое» для него
    newbie = uuid.uuid4()
    r = (await env.for_me(newbie)).json()
    assert r["mode"] == "welcome" and [n["slug"] for n in r["notes"]] == [WELCOME]


async def existing_after_s7(env, welcome: str, lang: str, age: str) -> dict:
    """Ученик занимается давно и уже видел знакомство и заметки 6.1 и 7 своего сегмента (заметки релиза 8 —
    черновики): при следующем входе — заметка релиза 9 с иллюстрацией (у 14+ — после более новых заметок итогов 2026
    года и релизов 11.1, 11 и 10, у детей — после детских заметок итогов года и релиза 11), один раз; у 14+ заметок 6 —
    больше CLIENT_MAX_NOTES (5): заметка 9 придёт при следующем входе."""
    user = uuid.uuid4()
    kids = "-kids" if age == "kids" else ""
    s10 = ["y2026-kids", "s11-check-kids"] if age == "kids" else ["y2026", "s11-voice", "s11-uz", "s11-check",
                                                                   "s10-zh"]
    s6, s7 = await active_note(env, f"s6-heroes{kids}"), await active_note(env, f"s7-social{kids}")
    await env.seen(user, [welcome, s6["release_note_id"], s7["release_note_id"]])
    r = await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "updates", body
    want = [*s10, f"s9-words{kids}"]
    assert [x["slug"] for x in body["notes"]] == want[:rn.CLIENT_MAX_NOTES], body
    notes = list(body["notes"])
    assert (await env.seen(user, [x["release_note_id"] for x in body["notes"]])).status_code == 204
    if len(want) > rn.CLIENT_MAX_NOTES:
        rest = (await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)).json()
        assert [x["slug"] for x in rest["notes"]] == want[rn.CLIENT_MAX_NOTES:], rest
        notes += rest["notes"]
        assert (await env.seen(user, [x["release_note_id"] for x in rest["notes"]])).status_code == 204
    # иллюстрация — по метке; у детской заметки проверки урока — та же, что у взрослой
    assert all(x["illustration"] == x["slug"].removesuffix("-kids" if x["slug"] == "s11-check-kids" else "")
               for x in notes)
    n = notes[-1]
    assert await ids_for_me(env, user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age) == ("none", [])
    return n


# ---------------------------------------------------------------- обратимость и повторная выкладка


async def test_downgrade_removes_release_notes(env) -> None:
    adult, kids = await active_note(env, ADULT), await active_note(env, KIDS)
    viewer = uuid.uuid4()
    await env.seen(viewer, [adult["release_note_id"]])
    kid = uuid.uuid4()
    await env.seen(kid, [kids["release_note_id"]])
    assert env.runtime.relay is not None
    await env.runtime.relay.stop()  # события новой выкладки остаются в outbox неотправленными
    try:
        await _alembic(env, "downgrade", "0011")
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's9-%'") == 0
        assert await scalar(env, "SELECT count(*) FROM release_note_views WHERE user_id IN (:a, :b)",
                            a=viewer, b=kid) == 0
        # прошлые релизы не тронуты: 6.1 и 7 опубликованы, 8 — черновики
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's6-%' "
                                 "AND status = 'published'") == 2
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's7-%' "
                                 "AND status = 'published'") == 2
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's8-%' AND status = 'draft'") == 2
        await _alembic(env, "upgrade", "head")
        assert await outbox_unsent(env, PUBLISHED) == 2
        # откат до отправки — события публикации удалённых заметок не уходят, аудит остаётся
        await _alembic(env, "downgrade", "0011")
        assert await outbox_unsent(env, PUBLISHED) == 0
        assert await outbox_unsent(env, AUDIT) == 2
        await _alembic(env, "upgrade", "head")
    finally:
        env.runtime.relay.start()
    again = await active_note(env, ADULT)
    assert again["status"] == "published" and again["release_note_id"] == adult["release_note_id"]  # тот же id
    # отметки удалены вместе с заметкой — после повторной выкладки ученик видит её снова (один раз), после более
    # новых заметок релизов 11.1, 11 и 10 (откат до 0011 снимает и 0013–0016, подъём возвращает все; итоги 2026 года
    # ученик уже видел — его отметка удалена вместе с заметкой, поэтому отмечаем снова)
    s6, s7 = await active_note(env, "s6-heroes"), await active_note(env, "s7-social")
    await env.seen(viewer, [(await active_note(env, WELCOME))["release_note_id"], s6["release_note_id"],
                            s7["release_note_id"], (await active_note(env, "y2026"))["release_note_id"]])
    assert await ids_for_me(env, viewer, onboarded_at=BEFORE_RELEASE) == (
        "updates", ["s11-voice", "s11-uz", "s11-check", "s10-zh", ADULT])
    # опубликованная заметка неизменна: триггер вернулся после отката
    with pytest.raises(Exception, match="release note"):
        async with env.runtime.transaction() as s:
            await s.execute(text("UPDATE release_notes SET illustration = NULL WHERE slug = 's9-words'"))


async def test_upgrade_fails_when_staff_note_holds_the_label(env) -> None:
    """Метку s9-words заняла действующая (опубликованная) заметка сотрудника — выкладка падает, ничего не публикуется
    (и s9-words-kids тоже: одна транзакция); после «В архив» выкладка проходит."""
    await _alembic(env, "downgrade", "0011")
    taken = await published(env, ADULT)
    events_sql = ("SELECT count(*) FROM outbox WHERE COALESCE(envelope -> 'payload' ->> 'slug', "
                  "envelope -> 'payload' -> 'after' ->> 'slug') IN ('s9-words', 's9-words-kids')")
    events_before = await scalar(env, events_sql)
    with pytest.raises(RuntimeError, match="label is taken"):
        await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE published_by = 'system:release' "
                             "AND slug LIKE 's9-%'") == 0
    assert await scalar(env, events_sql) == events_before  # ни публикации, ни аудита выкладки
    r = await env.c.post(f"/admin/v1/release-notes/{taken['release_note_id']}/archive",
                         json={"reason": "Освободить метку"}, headers=env.h(WN_PUBLISHER))
    assert r.status_code == 201
    await _alembic(env, "upgrade", "head")
    assert (await active_note(env, ADULT))["published_by"] == "system:release"
    assert (await active_note(env, KIDS))["published_by"] == "system:release"


def test_migration_notes_pass_service_checks() -> None:
    m = migration()
    assert [m.checked(n)["slug"] for n in m.NOTES] == [ADULT, KIDS]
    assert (m.ADULT_ID, m.KIDS_ID) == (uuid.uuid5(m.SEED_NS, "release_note:s9-words"),
                                       uuid.uuid5(m.SEED_NS, "release_note:s9-words-kids"))
    first = m.NOTES[0]["items"][0]
    broken = {**m.NOTES[0], "items": [{**first, "link": "lessons_all"}]}
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked(broken)
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[1], "illustration": "s9-word"})
    too_long = {**m.NOTES[0], "items": [{**first, "text": {"ru": "д" * (rn.ITEM_TEXT_MAX + 1), "uz": "x"}}]}
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked(too_long)
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "items": m.NOTES[0]["items"] * 2})  # больше 6 пунктов
    empty_uz = {**m.NOTES[1], "title": {"ru": "Заголовок", "uz": ""}}
    with pytest.raises(RuntimeError, match="RELEASE_NOTE_TRANSLATION_MISSING"):
        m.checked(empty_uz)
    with pytest.raises(RuntimeError, match="not normalized"):
        m.checked({**m.NOTES[0], "segments": {"age": ["adults", "teens"]}})
