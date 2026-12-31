"""Релиз 10: «Что нового» о китайском языке публикуется при выкладке (миграция 0013, PLAN спринта 10 К17, AT-129):
s10-zh — подростки и взрослые (на «вы»); детской заметки нет — курс китайского только 14+ (К15), детям изменений нет;
иллюстрация s10-zh из каталога, переходы languages («Мои языки»), lessons и word_sets; деньги без изменений (К14) —
ни подписки, ни цен; событие публикации и аудит — как у публикации сотрудником; ученик 14+ видит заметку один раз,
ребёнок — не видит; откат снимает только s10-zh; повторный подъём не дублирует; метка, занятая сотрудником."""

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
from test_release_9 import OKINA_NOT_AFTER_O_G, TUTUQ_AFTER_O_G, WRONG_APOSTROPHES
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

ADULT = "s10-zh"
BEFORE_RELEASE = "2026-11-30T07:00:00Z"  # занимается с 30.11: после выкладки 9 (29.11), до выкладки 10
PUBLISHED = "experience.release_note.published.v1"
AUDIT = "admin.audit.recorded.v1"
I18N = Path(SERVICE_DIR).parents[1] / "apps" / "telegram-miniapp" / "src" / "i18n"
# деньги без изменений (К14, пэйвол не расширяется): ни подписки, ни Stars, ни цен, ни покупок, ни ИИ-минут; тилы
# упоминаются только как общий для языков баланс (AT-117)
PAYMENT_RU = re.compile(r"(?<![а-яё])(подписк|оплат|плат|бесплат|stars|звёзд|звезд|купи|покуп|цен|стоим|ии-мин|"
                        r"плюс)|⭐", re.I)
PAYMENT_UZ = re.compile(r"\b(obuna|toʻlov|pullik|bepul|stars|yulduz|sotib|narx|plus|si daqiqa)|⭐", re.I)
# латиница и кириллица в одном слове (НSК вместо HSK и т. п.)
MIXED_SCRIPT = re.compile(r"[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z]")


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0013_release_10.py"
    spec = importlib.util.spec_from_file_location("exp_migration_0013", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def texts(n: dict[str, Any], lang: str) -> list[str]:
    return [n["title"][lang], *(i[p][lang] for i in n["items"] for p in ("title", "text"))]


def miniapp(lang: str, module: str, key: str) -> str:
    """Строка интерфейса Mini App: названия экранов в заметке — как в приложении."""
    src = (I18N / f"{lang}.{module}.ts").read_text(encoding="utf-8")
    found = re.search(rf'^\s*"{re.escape(key)}":\s*"([^"]*)"', src, re.M)
    assert found is not None, (lang, module, key)
    return found.group(1)


# (иконка, переход, заголовок RU, заголовок UZ) — по PLAN К17 и AT-117/AT-118: курс до HSK 3, иероглифы и пиньинь,
# тоны, наборы HSK, переключение языков
ADULT_ITEMS = [
    ("globe", "languages", "Китайский с нуля до HSK 3", "Xitoy tili noldan HSK 3 gacha"),
    ("book", "lessons", "Иероглифы и пиньинь", "Ierogliflar va pinyin"),
    ("mic", "lessons", "Тоны на слух", "Tonlarni eshitib"),
    ("star", "word_sets", "Слова HSK 1–3", "HSK 1–3 soʻzlari"),
    ("spark", "languages", "Два языка сразу", "Ikki til birdaniga"),
]
TITLE = {"ru": "Новый язык — китайский", "uz": "Yangi til — xitoy tili"}


async def scalar(env, sql: str, **params: Any) -> Any:
    async with env.runtime.transaction() as s:
        return (await s.execute(text(sql), params)).scalar()


async def outbox(env, event_type: str, unsent_only: bool = True) -> int:
    """События заметки релиза 10 в outbox: публикация (payload.slug) или аудит (payload.after.slug)."""
    unsent = "published_at IS NULL AND " if unsent_only else ""
    async with env.runtime.transaction() as s:
        return (await s.execute(text(
            f"SELECT count(*) FROM outbox WHERE {unsent}event_type = :t AND COALESCE("  # noqa: S608
            "envelope -> 'payload' ->> 'slug', envelope -> 'payload' -> 'after' ->> 'slug') = 's10-zh'"),
            {"t": event_type})).scalar_one()


# ---------------------------------------------------------------- каталог


def test_catalog_release_10_keys() -> None:
    """Иллюстрация s10-zh — в основном списке каталога, после ключей спринта 9; файл — WebP 1200×675; детской
    иллюстрации нет. Переходы заметки — из каталога (новых в спринте 10 нет: languages — с спринта 3)."""
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    main = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    assert main[ADULT] == rn.ILLUSTRATIONS[ADULT] == (1200, 675)
    keys = list(rn.ILLUSTRATIONS)
    assert keys.index(ADULT) == keys.index("s9-words-kids") + 1
    assert ADULT in rn.Illustration.__args__  # type: ignore[attr-defined]
    assert webp_size(WHATSNEW_DIR / f"{ADULT}.webp") == (1200, 675)
    assert f"{ADULT}-kids" not in main and not (WHATSNEW_DIR / f"{ADULT}-kids.webp").exists()
    assert {"languages", "lessons", "word_sets"} <= set(rn.ROUTES) and tuple(cat["routes"]) == rn.ROUTES


# ---------------------------------------------------------------- заметка опубликована при выкладке


async def test_release_note_published_at_deploy(env) -> None:
    m = migration()
    n = await active_note(env, ADULT)
    assert n["release_note_id"] == str(m.ADULT_ID)
    assert (n["status"], n["audience"], n["segments"], n["illustration"], n["version"]) == (
        "published", "existing", {"age": ["teens", "adults"]}, ADULT, 2)
    assert n["published_by"] == n["created_by"] == n["updated_by"] == "system:release"
    published_at = datetime.fromisoformat(n["published_at"].replace("Z", "+00:00"))
    assert published_at <= env.ready_at and (env.ready_at - published_at).total_seconds() < 60
    assert n["title"] == TITLE
    assert [(i["icon"], i["link"], i["title"]["ru"], i["title"]["uz"]) for i in n["items"]] == ADULT_ITEMS
    assert {i["link"] for i in n["items"]} == {"languages", "lessons", "word_sets"}
    # та же проверка, что у заметки из админки (переводы, лимиты длины, каталог)
    content = rn.NoteContent.model_validate(
        {k: n[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")})
    assert rn.dump_content(content)["items"] == n["items"]
    assert rn.missing_translations(n["title"], n["items"]) == []
    assert rn.ITEMS_MIN <= len(n["items"]) <= rn.ITEMS_MAX
    assert all(len(n["title"][lang]) <= rn.TITLE_MAX for lang in rn.LOCALES)
    assert all(len(i["title"][lang]) <= rn.ITEM_TITLE_MAX and len(i["text"][lang]) <= rn.ITEM_TEXT_MAX
               for i in n["items"] for lang in rn.LOCALES)
    # узбекский — латиница: oʻ / gʻ — U+02BB, тутуқ — U+02BC, без ASCII-апострофа и ‘ ’
    uz, ru = texts(n, "uz"), texts(n, "ru")
    assert not any(CYRILLIC.search(t) for t in uz), uz
    assert not any(WRONG_APOSTROPHES.search(t) for t in uz), uz
    assert not any(OKINA_NOT_AFTER_O_G.search(t) or TUTUQ_AFTER_O_G.search(t) for t in uz), uz
    assert any("oʻ" in t for t in uz) and any("gʻ" in t for t in uz)
    assert not any(MIXED_SCRIPT.search(t) for t in ru + uz), [t for t in ru + uz if MIXED_SCRIPT.search(t)]
    # на «вы» (подростки и взрослые)
    assert not re.search(r"\b(ты|тебя|тебе|твой|твоя|твои|выбери|нажми|учи)\b", " ".join(ru), re.I), ru
    assert not re.search(r"\bsen(ing)?\b", " ".join(uz), re.I), uz
    by_title = {i["title"]["ru"]: i["text"] for i in n["items"]}
    langs = (miniapp("ru", "content", "langs.title"), miniapp("uz", "content", "langs.title"))
    start = by_title["Китайский с нуля до HSK 3"]
    assert "72 коротких урока" in start["ru"] and "от пиньиня и тонов до HSK 3" in start["ru"]
    assert "72 ta qisqa dars" in start["uz"] and "HSK 3 gacha" in start["uz"]
    # язык — как в каталоге (INTERNAL_API спринта 10: zh — «Китайский» / «Xitoy tili»), экран — как в Mini App
    assert f"Выберите «Китайский» в разделе «{langs[0]}»" in start["ru"]
    assert f"«{langs[1]}» boʻlimida «Xitoy tili»ni tanlang" in start["uz"]
    hanzi = by_title["Иероглифы и пиньинь"]
    assert "пиньинь с тонами и озвучка" in hanzi["ru"] and "«Как пишется» покажет порядок черт" in hanzi["ru"]
    assert "tonli pinyin va ovoz" in hanzi["uz"] and "«Qanday yoziladi» chiziqlar tartibini" in hanzi["uz"]
    tones = by_title["Тоны на слух"]
    assert "Слушайте слово и выбирайте тон" in tones["ru"] and "Soʻzni tinglang va tonni tanlang" in tones["uz"]
    words = by_title["Слова HSK 1–3"]
    assert "Около 600 слов" in words["ru"] and "по 5 или 10" in words["ru"] and "600 ga yaqin soʻz" in words["uz"]
    review = (miniapp("ru", "memory", "rv.title"), miniapp("uz", "memory", "rv.title"))
    assert f"«{review[0]}»" in words["ru"] and f"«{review[1]}»ga" in words["uz"]
    both = by_title["Два языка сразу"]
    assert "у каждого свой план и словарь, а серия и тилы — общие" in both["ru"]
    # «тилы» в Mini App — «tillar», но рядом с «ingliz va xitoy tillari» читалось бы как «языки»: валюта — баланс
    assert "oʻz rejasi va lugʻati" in both["uz"] and both["uz"].endswith("seriya va tillar balansi esa umumiy.")


async def test_no_kids_note() -> None:
    """Курс китайского — только 14+ (К15): детской заметки нет, детям изменений нет (К17); сегмент — без ui_lang
    (и RU, и UZ)."""
    m = migration()
    assert [n["slug"] for n in m.NOTES] == [ADULT] and [n["id"] for n in m.NOTES] == [m.ADULT_ID]
    assert not hasattr(m, "KIDS_ID") and m.ACTOR == rn.RELEASE_ACTOR
    assert m.NOTES[0]["segments"] == {"age": ["teens", "adults"]} and m.NOTES[0]["illustration"] == ADULT
    assert all("kids" not in n["segments"].get("age", ["kids"]) for n in m.NOTES)


async def test_note_says_nothing_about_payment() -> None:
    """Деньги без изменений (К14): ни подписки, ни Stars, ни цен и покупок, ни ИИ-минут — и ни сайта оплаты
    (анти-стиринг релиза 8)."""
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


async def test_events_like_staff_publication(env) -> None:
    """В outbox миграции — событие публикации той же формы, что у сотрудника, и аудит system:release без текстов."""
    n = await active_note(env, ADULT)
    [e] = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] == ADULT]
    assert (e.producer, e.correlation_id) == ("experience-config", "release-10:s10-zh")
    assert e.payload == {"release_note_id": n["release_note_id"], "slug": ADULT, "audience": "existing",
                         "segments": {"age": ["teens", "adults"]}, "published_at": n["published_at"]}
    assert e.payload == rn.published_payload(uuid.UUID(n["release_note_id"]), ADULT, n["audience"], n["segments"],
                                             datetime.fromisoformat(n["published_at"].replace("Z", "+00:00")))
    assert_event_conforms(e)
    audits = [a for a in env.migration_events if a.event_type == AUDIT and a.payload["object_type"] == "release_note"
              and a.payload["after"]["slug"] == ADULT]
    assert [a.payload["action"] for a in audits] == ["release_note.publish"]
    [audit] = audits
    assert_event_conforms(audit)
    assert (audit.payload["actor_type"], audit.payload["actor_id"], audit.payload["actor_role"]) == (
        "system", "system:release", None)
    assert audit.payload["reason"] == "Релиз 10: публикация при выкладке"
    assert audit.payload["object_id"] == n["release_note_id"] and audit.payload["before"] is None
    assert audit.payload["after"] == {"slug": ADULT, "status": "published", "items": 5, "audience": "existing",
                                      "segments": {"age": ["teens", "adults"]}, "illustration": ADULT,
                                      "published_at": n["published_at"]}
    dumped = json.dumps(audit.payload, ensure_ascii=False)
    assert "китайский" not in dumped and "xitoy" not in dumped  # без текстов заметки


# ---------------------------------------------------------------- AT-129: кто что видит при следующем входе


async def test_teens_and_adults_see_release_note_once_kids_do_not(env) -> None:
    welcome = (await active_note(env, WELCOME))["release_note_id"]
    adult = await existing_after_s9(env, welcome, "ru", "adults")
    assert adult["slug"] == ADULT and adult["title"] == TITLE["ru"]
    assert [i["link"] for i in adult["items"]] == ["languages", "lessons", "lessons", "word_sets", "languages"]
    teen = await existing_after_s9(env, welcome, "uz", "teens")
    assert teen["slug"] == ADULT and teen["title"] == TITLE["uz"]
    assert teen["items"][0]["title"] == "Xitoy tili noldan HSK 3 gacha"
    # дети: заметки релиза 10 нет ни в «Что нового», ни в ленте — ни на RU, ни на UZ (у них — только детская заметка
    # проверки урока релиза 11)
    for lang in ("ru", "uz"):
        assert await existing_after_s9(env, welcome, lang, "kids") is None
        assert ADULT not in [x["slug"] for x in (await feed(env, lang, "kids")).json()["items"]], lang
    # в ленте «Что нового» 14+ заметка — сразу после более новых заметок итогов 2026 года и релизов 11.1 и 11
    for lang, age in (("ru", "adults"), ("uz", "teens"), ("uz", "adults"), ("ru", "teens")):
        assert [x["slug"] for x in (await feed(env, lang, age)).json()["items"][:5]] == [
            "y2026", "s11-voice", "s11-uz", "s11-check", ADULT], (lang, age)
    # начал заниматься после выкладки: заметка — не «новое» для него (ни знакомство, ни обновление)
    newbie = uuid.uuid4()
    r = (await env.for_me(newbie)).json()
    assert r["mode"] == "welcome" and [x["slug"] for x in r["notes"]] == [WELCOME]
    await env.seen(newbie, [welcome])
    assert await ids_for_me(env, newbie) == ("none", [])


async def existing_after_s9(env, welcome: str, lang: str, age: str) -> dict | None:
    """Ученик занимается давно и уже видел знакомство и заметки 6.1, 7 и 9 своего сегмента (заметки релиза 8 —
    черновики): при следующем входе 14+ получает заметку релиза 10 с иллюстрацией (после более новых заметок итогов
    2026 года и релизов 11.1 и 11), один раз; ребёнок — только детские заметки итогов года и проверки урока
    релиза 11."""
    user = uuid.uuid4()
    kids = "-kids" if age == "kids" else ""
    seen = [welcome, *[(await active_note(env, f"{slug}{kids}"))["release_note_id"]
                       for slug in ("s6-heroes", "s7-social", "s9-words")]]
    await env.seen(user, seen)
    r = await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)
    assert r.status_code == 200, r.text
    body = r.json()
    if age == "kids":
        assert body["mode"] == "updates" and [x["slug"] for x in body["notes"]] == [
            "y2026-kids", "s11-check-kids"], body
        return None
    assert body["mode"] == "updates" and [x["slug"] for x in body["notes"]] == [
        "y2026", "s11-voice", "s11-uz", "s11-check", ADULT], body
    n = body["notes"][-1]
    assert n["illustration"] == ADULT
    assert (await env.seen(user, [x["release_note_id"] for x in body["notes"]])).status_code == 204
    assert await ids_for_me(env, user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age) == ("none", [])
    return n


# ---------------------------------------------------------------- обратимость и повторная выкладка


async def test_downgrade_removes_only_release_10_note(env) -> None:
    note, s9 = await active_note(env, ADULT), await active_note(env, "s9-words")
    total = await scalar(env, "SELECT count(*) FROM release_notes")
    viewer = uuid.uuid4()
    await env.seen(viewer, [note["release_note_id"], s9["release_note_id"]])
    assert env.runtime.relay is not None
    await env.runtime.relay.stop()  # события новой выкладки остаются в outbox неотправленными
    try:
        # снимает и три заметки релиза 11 (0014), заметку 11.1 (0015) и две заметки итогов 2026 года (0016)
        await _alembic(env, "downgrade", "0012")
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's10-zh'") == 0
        assert await scalar(env, "SELECT count(*) FROM release_notes") == total - 7
        # отметка s10-zh удалена вместе с заметкой, отметка s9-words — нет
        assert await scalar(env, "SELECT count(*) FROM release_note_views WHERE user_id = :u", u=viewer) == 1
        # прошлые релизы не тронуты: 6.1, 7 и 9 опубликованы, 8 — черновики
        for prefix, status in (("s6-", "published"), ("s7-", "published"), ("s8-", "draft"), ("s9-", "published")):
            assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE :p AND status = :s",
                                p=f"{prefix}%", s=status) == 2, prefix
        await _alembic(env, "upgrade", "head")
        assert await outbox(env, PUBLISHED) == 1
        # откат до отправки — событие публикации удалённой заметки не уходит, аудит остаётся
        await _alembic(env, "downgrade", "0012")
        assert await outbox(env, PUBLISHED) == 0
        assert await outbox(env, AUDIT) == 1
        await _alembic(env, "upgrade", "head")
    finally:
        env.runtime.relay.start()
    again = await active_note(env, ADULT)
    assert again["status"] == "published" and again["release_note_id"] == note["release_note_id"]  # тот же id
    # отметка удалена вместе с заметкой — после повторной выкладки ученик видит её снова (один раз)
    s6, s7 = await active_note(env, "s6-heroes"), await active_note(env, "s7-social")
    await env.seen(viewer, [(await active_note(env, WELCOME))["release_note_id"], s6["release_note_id"],
                            s7["release_note_id"]])
    assert await ids_for_me(env, viewer, onboarded_at=BEFORE_RELEASE) == (
        "updates", ["y2026", "s11-voice", "s11-uz", "s11-check", ADULT])
    # опубликованная заметка неизменна: триггер вернулся после отката
    with pytest.raises(Exception, match="release note"):
        async with env.runtime.transaction() as s:
            await s.execute(text("UPDATE release_notes SET illustration = NULL WHERE slug = 's10-zh'"))


async def test_repeated_upgrade_does_not_duplicate(env) -> None:
    """Повторный подъём 0013 при уже опубликованной заметке (журнал версий отстал — stamp 0012): ни второй строки,
    ни новых событий публикации и аудита; заметка та же."""
    before = await active_note(env, ADULT)
    events = (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False))
    assert events == (1, 1)
    await _alembic(env, "stamp", "0012")
    await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's10-zh'") == 1
    assert (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False)) == events
    after = await active_note(env, ADULT)
    assert (after["release_note_id"], after["published_at"], after["version"]) == (
        before["release_note_id"], before["published_at"], before["version"])


async def test_upgrade_fails_when_staff_note_holds_the_label(env) -> None:
    """Метку s10-zh заняла действующая (опубликованная) заметка сотрудника — выкладка падает, ничего не публикуется;
    после «В архив» выкладка проходит."""
    await _alembic(env, "downgrade", "0012")
    taken = await published(env, ADULT)
    events_sql = ("SELECT count(*) FROM outbox WHERE COALESCE(envelope -> 'payload' ->> 'slug', "
                  "envelope -> 'payload' -> 'after' ->> 'slug') = 's10-zh'")
    events_before = await scalar(env, events_sql)
    with pytest.raises(RuntimeError, match="label is taken"):
        await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE published_by = 'system:release' "
                             "AND slug = 's10-zh'") == 0
    assert await scalar(env, events_sql) == events_before  # ни публикации, ни аудита выкладки
    r = await env.c.post(f"/admin/v1/release-notes/{taken['release_note_id']}/archive",
                         json={"reason": "Освободить метку"}, headers=env.h(WN_PUBLISHER))
    assert r.status_code == 201
    await _alembic(env, "upgrade", "head")
    assert (await active_note(env, ADULT))["published_by"] == "system:release"


def test_migration_notes_pass_service_checks() -> None:
    m = migration()
    assert [m.checked(n)["slug"] for n in m.NOTES] == [ADULT]
    assert m.ADULT_ID == uuid.uuid5(m.SEED_NS, "release_note:s10-zh")
    first = m.NOTES[0]["items"][0]
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "items": [{**first, "link": "my_languages"}]})  # нет в каталоге
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "illustration": "s10-zh-kids"})  # детской иллюстрации нет
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "items": [{**first, "title": {"ru": "з" * (rn.ITEM_TITLE_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "items": [{**first, "text": {"ru": "д" * (rn.ITEM_TEXT_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[0], "items": m.NOTES[0]["items"] * 2})  # больше 6 пунктов
    with pytest.raises(RuntimeError, match="RELEASE_NOTE_TRANSLATION_MISSING"):
        m.checked({**m.NOTES[0], "title": {"ru": "Заголовок", "uz": ""}})
    with pytest.raises(RuntimeError, match="not normalized"):
        m.checked({**m.NOTES[0], "segments": {"age": ["adults", "teens"]}})
