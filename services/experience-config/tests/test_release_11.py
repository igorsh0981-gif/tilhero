"""Релиз 11: «Что нового» публикуется при выкладке (миграция 0014, PLAN спринта 11 К12, AT-143).
Заметка об узбекском языке s11-uz — подростки и взрослые (на «вы»); детской нет — курс узбекского только 14+ (К11);
вторая заметка — проверка урока по запросу ученика: s11-check (14+, на «вы») и s11-check-kids (6–13, на «ты», проще
и короче), переход «Уроки», одна иллюстрация s11-check на обе.
У s11-uz:
иллюстрация s11-uz из каталога, переходы languages («Мои языки»), lessons, review и word_sets; узбекский текст — в
каноне апострофов (oʻ gʻ — U+02BB, тутук — U+02BC, К2); пункта про озвучку нет — голос включается отдельным шагом
(К6, К7); деньги без изменений (К14) — ни подписки, ни цен; событие публикации и аудит — как у публикации сотрудником;
ученик 14+ видит заметку один раз, ребёнок — не видит; откат снимает только s11-uz; повторный подъём не дублирует;
метка, занятая сотрудником."""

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
from test_release_10 import MIXED_SCRIPT, PAYMENT_RU, PAYMENT_UZ, miniapp, texts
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

ADULT = "s11-uz"
CHECK, CHECK_KIDS = "s11-check", "s11-check-kids"
BEFORE_RELEASE = "2026-12-01T07:00:00Z"  # занимается с 01.12: после выкладки 9 (29.11), до выкладки 11
PUBLISHED = "experience.release_note.published.v1"
AUDIT = "admin.audit.recorded.v1"
# тутук (U+02BC) — только как знак кнопки («oʻ, gʻ и ʼ»): отдельно стоящий, не внутри слова после o/g
TUTUQ_IN_WORD = re.compile(r"\wʼ\w")
# озвучка узбекского — отдельным шагом после выбора модели владельцем (К6, К7): заметка о ней не говорит
VOICE_RU = re.compile(r"озвуч|голос|произнош|на слух|слушайте", re.I)
VOICE_UZ = re.compile(r"ovoz|talaffuz|eshit|tingla", re.I)


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0014_release_11.py"
    spec = importlib.util.spec_from_file_location("exp_migration_0014", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# (иконка, переход, заголовок RU, заголовок UZ) — по INTERNAL_API §11 и AT-131/132/134/137: курс до B1, алфавит и
# звуки, ввод с кнопками oʻ gʻ ʼ, наборы слов, переключение трёх языков
ADULT_ITEMS = [
    ("globe", "languages", "Узбекский с нуля до B1", "Oʻzbek tili noldan B1 gacha"),
    ("book", "lessons", "Алфавит и звуки", "Alifbo va tovushlar"),
    ("chat", "review", "Кнопки oʻ, gʻ и ʼ", "oʻ, gʻ va ʼ tugmalari"),
    ("star", "word_sets", "Слова A0–B1", "A0–B1 soʻzlari"),
    ("spark", "languages", "Три языка", "Uchta til"),
]
TITLE = {"ru": "Новый язык — узбекский", "uz": "Yangi til — oʻzbek tili"}
# проверка урока: (иконка, переход, заголовок RU, заголовок UZ); все пункты ведут в «Уроки»
CHECK_ITEMS = [
    ("book", "lessons", "Каждое задание и счёт", "Har bir topshiriq va hisob"),
    ("star", "lessons", "Разбор ошибки", "Xato tahlili"),
    ("spark", "lessons", "Исправить ошибки", "Xatolarni tuzatish"),
]
CHECK_KIDS_ITEMS = [
    ("book", "lessons", "Видно каждое задание", "Har bir topshiriq koʻrinadi"),
    ("star", "lessons", "Подсказка к ошибке", "Xatoga yordam"),
    ("spark", "lessons", "Исправить ошибки", "Xatolarni tuzatish"),
]
CHECK_TITLES = {CHECK: {"ru": "Проверка урока стала понятнее", "uz": "Dars tekshiruvi tushunarliroq boʻldi"},
                CHECK_KIDS: {"ru": "Проверка урока — понятнее", "uz": "Dars tekshiruvi — tushunarliroq"}}
YOU_POLITE_RU = re.compile(r"\b(ты|тебя|тебе|твой|твоя|твои|выбери|нажми|учи|пиши|попробуй)\b", re.I)
PRESSURE_RU = ("потеряешь", "потеряете", "провал", "серия сгорит", "плохо", "стыдно")


async def scalar(env, sql: str, **params: Any) -> Any:
    async with env.runtime.transaction() as s:
        return (await s.execute(text(sql), params)).scalar()


async def outbox(env, event_type: str, unsent_only: bool = True) -> int:
    """События заметки релиза 11 в outbox: публикация (payload.slug) или аудит (payload.after.slug)."""
    unsent = "published_at IS NULL AND " if unsent_only else ""
    async with env.runtime.transaction() as s:
        return (await s.execute(text(
            f"SELECT count(*) FROM outbox WHERE {unsent}event_type = :t AND COALESCE("  # noqa: S608
            "envelope -> 'payload' ->> 'slug', envelope -> 'payload' -> 'after' ->> 'slug') = 's11-uz'"),
            {"t": event_type})).scalar_one()


# ---------------------------------------------------------------- каталог


def test_catalog_release_11_keys() -> None:
    """Иллюстрации s11-uz и s11-check — в основном списке каталога, сразу после s10-zh (за ними — s11-voice релиза
    11.1 и иллюстрации итогов 2026 года); файлы — WebP 1200×675 и
    весом как соседние (≤ 80 КБ); у узбекского детской иллюстрации нет, у проверки урока детская заметка берёт ту же
    s11-check. Переходы заметок — из каталога (новых в спринте 11 нет)."""
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    main = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    keys = list(rn.ILLUSTRATIONS)
    assert keys[keys.index("s10-zh") + 1:] == [ADULT, CHECK, "s11-voice", "y2026", "y2026-kids"]
    for key in (ADULT, CHECK):
        assert main[key] == rn.ILLUSTRATIONS[key] == (1200, 675)
        assert key in rn.Illustration.__args__  # type: ignore[attr-defined]
        path = WHATSNEW_DIR / f"{key}.webp"
        assert webp_size(path) == (1200, 675)
        assert 20_000 <= path.stat().st_size <= 80_000, (key, path.stat().st_size)
    for kids in (f"{ADULT}-kids", CHECK_KIDS):
        assert kids not in main and not (WHATSNEW_DIR / f"{kids}.webp").exists()
    assert {"languages", "lessons", "review", "word_sets"} <= set(rn.ROUTES) and tuple(cat["routes"]) == rn.ROUTES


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
    # та же проверка, что у заметки из админки (переводы, лимиты длины, каталог)
    content = rn.NoteContent.model_validate(
        {k: n[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")})
    assert rn.dump_content(content)["items"] == n["items"]
    assert rn.missing_translations(n["title"], n["items"]) == []
    assert rn.ITEMS_MIN <= len(n["items"]) <= rn.ITEMS_MAX
    assert all(len(n["title"][lang]) <= rn.TITLE_MAX for lang in rn.LOCALES)
    assert all(len(i["title"][lang]) <= rn.ITEM_TITLE_MAX and len(i["text"][lang]) <= rn.ITEM_TEXT_MAX
               for i in n["items"] for lang in rn.LOCALES)
    # узбекский — латиница в каноне (К2): oʻ / gʻ — U+02BB, тутук — U+02BC и только как знак кнопки; без ' ` ‘ ’
    uz, ru = texts(n, "uz"), texts(n, "ru")
    assert not any(CYRILLIC.search(t) for t in uz), uz
    assert not any(WRONG_APOSTROPHES.search(t) for t in uz + ru), uz + ru
    assert not any(OKINA_NOT_AFTER_O_G.search(t) or TUTUQ_AFTER_O_G.search(t) for t in uz + ru), uz + ru
    assert not any(TUTUQ_IN_WORD.search(t) for t in uz + ru), uz + ru
    assert any("oʻ" in t for t in uz) and any("gʻ" in t for t in uz) and any("ʼ" in t for t in uz)
    assert not any(MIXED_SCRIPT.search(t) for t in ru + uz), [t for t in ru + uz if MIXED_SCRIPT.search(t)]
    # на «вы» (подростки и взрослые)
    assert not re.search(r"\b(ты|тебя|тебе|твой|твоя|твои|выбери|нажми|учи|пиши)\b", " ".join(ru), re.I), ru
    assert not re.search(r"\bsen(ing)?\b", " ".join(uz), re.I), uz
    by_title = {i["title"]["ru"]: i["text"] for i in n["items"]}
    langs = (miniapp("ru", "content", "langs.title"), miniapp("uz", "content", "langs.title"))
    uzbek = (miniapp("ru", "uz", "lang.uz"), miniapp("uz", "uz", "lang.uz"))
    start = by_title["Узбекский с нуля до B1"]
    # число уроков — как в сиде uz-core (INTERNAL_API §12.2: 6 + 18 + 18 + 24)
    assert "66 коротких уроков" in start["ru"] and "от алфавита и звуков до уровня B1" in start["ru"]
    assert "66 ta qisqa dars" in start["uz"] and "B1 darajasigacha" in start["uz"]
    # язык — как в Mini App (lang.uz), экран — как в Mini App (langs.title)
    assert f"Выберите «{uzbek[0]}» в разделе «{langs[0]}»" in start["ru"]
    assert f"«{langs[1]}» boʻlimida «{uzbek[1]}»ni tanlang" in start["uz"]
    abc = by_title["Алфавит и звуки"]
    # модуль A0 — по названию в курсе (К10), звуки, которых нет в русском
    assert "«Alifbo va tovushlar»" in abc["ru"] and "«Alifbo va tovushlar»" in abc["uz"]
    assert "которых нет в русском" in abc["ru"] and "rus tilida yoʻq tovushlar" in abc["uz"]
    assert all(ch in abc["ru"] and ch in abc["uz"] for ch in ("oʻ", "gʻ", "q", "ng"))
    keys = by_title["Кнопки oʻ, gʻ и ʼ"]
    # К4 и AT-134: латиница, строка кнопок вставляет канон, апостроф с клавиатуры засчитывается
    assert "латиницей" in keys["ru"] and "апостроф с клавиатуры тоже засчитается" in keys["ru"]
    assert "lotin yozuvida" in keys["uz"] and "apostrof ham qabul qilinadi" in keys["uz"]
    words = by_title["Слова A0–B1"]
    assert "Больше 700 слов" in words["ru"] and "по 5 или 10" in words["ru"] and "700 dan ortiq soʻz" in words["uz"]
    review = (miniapp("ru", "memory", "rv.title"), miniapp("uz", "memory", "rv.title"))
    assert f"«{review[0]}»" in words["ru"] and f"«{review[1]}»ga" in words["uz"]
    three = by_title["Три языка"]
    assert "Английский, китайский и узбекский" in three["ru"]
    assert "у каждого свой план и словарь, а серия и тилы — общие" in three["ru"]
    assert three["uz"].startswith("Ingliz, xitoy va oʻzbek tillarini")
    assert "oʻz rejasi va lugʻati" in three["uz"] and three["uz"].endswith("seriya va tillar balansi esa umumiy.")


async def test_check_notes_published_at_deploy(env) -> None:
    """Проверка урока (по запросу ученика): s11-check — 14+, на «вы»; s11-check-kids — 6–13, на «ты», проще и короче,
    без давления (CONVENTIONS §8, §10); переход «Уроки», иллюстрация s11-check у обеих; названия — как в Mini App
    («Итоги урока» — sm.cap.lesson), кнопка «Исправить ошибки» — одна подпись в обеих версиях."""
    m = migration()
    caption = (miniapp("ru", "lessons", "sm.cap.lesson"), miniapp("uz", "lessons", "sm.cap.lesson"))
    notes = {slug: await active_note(env, slug) for slug in (CHECK, CHECK_KIDS)}
    for slug, items, age, note_id in ((CHECK, CHECK_ITEMS, ["teens", "adults"], m.CHECK_ID),
                                      (CHECK_KIDS, CHECK_KIDS_ITEMS, ["kids"], m.CHECK_KIDS_ID)):
        n = notes[slug]
        assert n["release_note_id"] == str(note_id)
        assert (n["status"], n["audience"], n["segments"], n["illustration"], n["version"]) == (
            "published", "existing", {"age": age}, CHECK, 2)
        assert n["published_by"] == "system:release" and n["title"] == CHECK_TITLES[slug]
        assert [(i["icon"], i["link"], i["title"]["ru"], i["title"]["uz"]) for i in n["items"]] == items
        content = rn.NoteContent.model_validate(
            {k: n[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")})
        assert rn.dump_content(content)["items"] == n["items"] and rn.missing_translations(n["title"], n["items"]) == []
        uz, ru = texts(n, "uz"), texts(n, "ru")
        assert not any(CYRILLIC.search(t) for t in uz), uz
        assert not any(WRONG_APOSTROPHES.search(t) or OKINA_NOT_AFTER_O_G.search(t) or TUTUQ_AFTER_O_G.search(t)
                       for t in uz + ru), uz
        assert not any(MIXED_SCRIPT.search(t) for t in ru + uz)
        assert any("toʻgʻri" in t for t in uz)
        first, fix = n["items"][0]["text"], n["items"][2]["text"]
        assert caption[0].lower().replace("итоги", "итогах") in first["ru"].lower()
        assert first["uz"].startswith(caption[1])  # «Dars yakuni» → «Dars yakunida»
        assert "«Исправить ошибки»" in fix["ru"] and "«Xatolarni tuzatish»" in fix["uz"]
        assert "верный ответ и правило урока" in n["items"][1]["text"]["ru"]
        assert "toʻgʻri javob va dars qoidasi" in n["items"][1]["text"]["uz"]
        assert not any(p in " ".join(ru).lower() for p in PRESSURE_RU)
    adult, kids = notes[CHECK], notes[CHECK_KIDS]
    # 14+ — на «вы» и со счётом и вашим ответом; дети — на «ты», короче и без счёта
    adult_ru = " ".join(texts(adult, "ru"))
    assert not YOU_POLITE_RU.search(adult_ru) and not re.search(r"\bsen(ing)?\b", " ".join(texts(adult, "uz")))
    assert "счёт" in adult_ru and "ваш ответ" in adult_ru and "sizning javobingiz" in " ".join(texts(adult, "uz"))
    kids_ru, kids_uz = " ".join(texts(kids, "ru")), " ".join(texts(kids, "uz"))
    assert re.search(r"\b(Нажми|попробуй)\b", kids_ru) and re.search(r"\b(bos|urinib koʻr)\b", kids_uz)
    assert "счёт" not in kids_ru and "hisob" not in kids_uz
    for lang in ("ru", "uz"):
        assert len(" ".join(texts(kids, lang))) < len(" ".join(texts(adult, lang))), lang


async def test_segments_and_no_voice_item() -> None:
    """Курс узбекского — только 14+ (К11): детской заметки о нём нет (К12), детская — только у проверки урока; сегменты
    — без ui_lang (и RU, и UZ). Пункта про озвучку нет: голос узбекского включается после выбора модели владельцем
    (К6, К7), опубликованная заметка неизменна — обещать озвучку в ней нельзя."""
    m = migration()
    assert [n["slug"] for n in m.NOTES] == [CHECK, CHECK_KIDS, ADULT]
    assert [n["id"] for n in m.NOTES] == [m.CHECK_ID, m.CHECK_KIDS_ID, m.ADULT_ID]
    assert not hasattr(m, "KIDS_ID") and m.ACTOR == rn.RELEASE_ACTOR
    by_slug = {n["slug"]: n for n in m.NOTES}
    assert by_slug[ADULT]["segments"] == by_slug[CHECK]["segments"] == {"age": ["teens", "adults"]}
    assert by_slug[CHECK_KIDS]["segments"] == {"age": ["kids"]}
    assert by_slug[ADULT]["illustration"] == ADULT and by_slug[CHECK]["illustration"] == CHECK
    assert by_slug[CHECK_KIDS]["illustration"] == CHECK
    assert [n["slug"] for n in m.NOTES if "kids" in n["segments"]["age"]] == [CHECK_KIDS]
    for n in m.NOTES:
        ru, uz = " ".join(texts(n, "ru")), " ".join(texts(n, "uz"))
        assert not VOICE_RU.search(ru) and not VOICE_UZ.search(uz), (VOICE_RU.search(ru), VOICE_UZ.search(uz))
        assert "mic" not in {i["icon"] for i in n["items"]}
    # проверка регулярок: на тексте заметки релиза 10 о тонах на слух они срабатывают
    assert VOICE_RU.search("Слушайте слово и выбирайте тон") and VOICE_UZ.search("Soʻzni tinglang va tonni tanlang")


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


async def test_events_like_staff_publication(env) -> None:
    """В outbox миграции — события публикации той же формы, что у сотрудника, и аудит system:release без текстов: по
    одному на каждую из трёх заметок релиза."""
    for slug in (CHECK, CHECK_KIDS):
        cn = await active_note(env, slug)
        [ce] = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] == slug]
        assert ce.correlation_id == f"release-11:{slug}" and ce.payload["release_note_id"] == cn["release_note_id"]
        assert_event_conforms(ce)
        [ca] = [a for a in env.migration_events if a.event_type == AUDIT and a.payload["object_type"] == "release_note"
                and a.payload["after"]["slug"] == slug]
        assert ca.payload["action"] == "release_note.publish" and ca.payload["after"]["items"] == 3
        assert ca.payload["after"]["illustration"] == CHECK
        assert "Исправить" not in json.dumps(ca.payload, ensure_ascii=False)  # без текстов заметки
    n = await active_note(env, ADULT)
    [e] = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] == ADULT]
    assert (e.producer, e.correlation_id) == ("experience-config", "release-11:s11-uz")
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
    assert audit.payload["reason"] == "Релиз 11: публикация при выкладке"
    assert audit.payload["object_id"] == n["release_note_id"] and audit.payload["before"] is None
    assert audit.payload["after"] == {"slug": ADULT, "status": "published", "items": 5, "audience": "existing",
                                      "segments": {"age": ["teens", "adults"]}, "illustration": ADULT,
                                      "published_at": n["published_at"]}
    dumped = json.dumps(audit.payload, ensure_ascii=False)
    assert "узбекский" not in dumped and "oʻzbek" not in dumped  # без текстов заметки


# ---------------------------------------------------------------- AT-143: кто что видит при следующем входе


async def test_teens_and_adults_see_release_note_once_kids_do_not(env) -> None:
    welcome = (await active_note(env, WELCOME))["release_note_id"]
    adult = await existing_after_s10(env, welcome, "ru", "adults")
    assert adult is not None and adult["slug"] == ADULT and adult["title"] == TITLE["ru"]
    assert [i["link"] for i in adult["items"]] == ["languages", "lessons", "review", "word_sets", "languages"]
    teen = await existing_after_s10(env, welcome, "uz", "teens")
    assert teen is not None and teen["slug"] == ADULT and teen["title"] == TITLE["uz"]
    assert teen["items"][0]["title"] == "Oʻzbek tili noldan B1 gacha"
    # дети: заметки об узбекском нет ни в «Что нового», ни в ленте — ни на RU, ни на UZ; есть детская о проверке урока
    for lang in ("ru", "uz"):
        kid = await existing_after_s10(env, welcome, lang, "kids")
        assert kid is not None and kid["slug"] == CHECK_KIDS and kid["illustration"] == CHECK
        assert kid["title"] == CHECK_TITLES[CHECK_KIDS][lang]
        kid_feed = [x["slug"] for x in (await feed(env, lang, "kids")).json()["items"]]
        assert ADULT not in kid_feed and CHECK not in kid_feed and kid_feed[:2] == ["y2026-kids", CHECK_KIDS], lang
    # в ленте «Что нового» 14+ — заметка о языке первой из заметок релиза 11 (над ними — итоги 2026 года и заметка
    # релиза 11.1), за ней проверка урока; детской заметки у 14+ нет
    for lang, age in (("ru", "adults"), ("uz", "teens"), ("uz", "adults"), ("ru", "teens")):
        items = [x["slug"] for x in (await feed(env, lang, age)).json()["items"]]
        assert items[:5] == ["y2026", "s11-voice", ADULT, CHECK, "s10-zh"] and CHECK_KIDS not in items, (lang, age)
    # начал заниматься после выкладки: заметка — не «новое» для него (ни знакомство, ни обновление)
    newbie = uuid.uuid4()
    r = (await env.for_me(newbie)).json()
    assert r["mode"] == "welcome" and [x["slug"] for x in r["notes"]] == [WELCOME]
    await env.seen(newbie, [welcome])
    assert await ids_for_me(env, newbie) == ("none", [])


async def existing_after_s10(env, welcome: str, lang: str, age: str) -> dict | None:
    """Ученик занимается давно и уже видел знакомство и заметки 6.1, 7, 9 и 10 своего сегмента (заметки релиза 8 —
    черновики, заметки 10 у детей нет): при следующем входе 14+ получает две заметки релиза 11 (язык, затем проверка
    урока) с иллюстрациями — после более новых заметок итогов 2026 года (y2026) и релиза 11.1 (s11-voice), ребёнок —
    детские заметки итогов года и о проверке урока; один раз. → заметка s11-uz (14+) или детская о проверке урока."""
    user = uuid.uuid4()
    kids = "-kids" if age == "kids" else ""
    slugs = [f"{slug}{kids}" for slug in ("s6-heroes", "s7-social", "s9-words")] + ([] if kids else ["s10-zh"])
    await env.seen(user, [welcome, *[(await active_note(env, slug))["release_note_id"] for slug in slugs]])
    r = await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)
    assert r.status_code == 200, r.text
    body = r.json()
    want = ["y2026-kids", CHECK_KIDS] if kids else ["y2026", "s11-voice", ADULT, CHECK]
    assert body["mode"] == "updates" and [x["slug"] for x in body["notes"]] == want, body
    assert [x["illustration"] for x in body["notes"]] == (
        ["y2026-kids", CHECK] if kids else ["y2026", "s11-voice", ADULT, CHECK])
    assert (await env.seen(user, [x["release_note_id"] for x in body["notes"]])).status_code == 204
    assert await ids_for_me(env, user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age) == ("none", [])
    return body["notes"][1 if kids else 2]


# ---------------------------------------------------------------- обратимость и повторная выкладка


async def test_downgrade_removes_only_release_11_notes(env) -> None:
    note, s10 = await active_note(env, ADULT), await active_note(env, "s10-zh")
    total = await scalar(env, "SELECT count(*) FROM release_notes")
    viewer = uuid.uuid4()
    await env.seen(viewer, [note["release_note_id"], s10["release_note_id"]])
    assert env.runtime.relay is not None
    await env.runtime.relay.stop()  # события новой выкладки остаются в outbox неотправленными
    try:
        await _alembic(env, "downgrade", "0013")  # снимает и заметку релиза 11.1 (0015) и итоги 2026 года (0016)
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's11-%'") == 0
        assert await scalar(env, "SELECT count(*) FROM release_notes") == total - 6
        # отметка s11-uz удалена вместе с заметкой, отметка s10-zh — нет
        assert await scalar(env, "SELECT count(*) FROM release_note_views WHERE user_id = :u", u=viewer) == 1
        # прошлые релизы не тронуты: 6.1, 7, 9 и 10 опубликованы, 8 — черновики
        for prefix, status, count in (("s6-", "published", 2), ("s7-", "published", 2), ("s8-", "draft", 2),
                                      ("s9-", "published", 2), ("s10-", "published", 1)):
            assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE :p AND status = :s",
                                p=f"{prefix}%", s=status) == count, prefix
        await _alembic(env, "upgrade", "head")
        assert await outbox(env, PUBLISHED) == 1
        # откат до отправки — событие публикации удалённой заметки не уходит, аудит остаётся
        await _alembic(env, "downgrade", "0013")
        assert await outbox(env, PUBLISHED) == 0
        assert await outbox(env, AUDIT) == 1
        await _alembic(env, "upgrade", "head")
    finally:
        env.runtime.relay.start()
    again = await active_note(env, ADULT)
    assert again["status"] == "published" and again["release_note_id"] == note["release_note_id"]  # тот же id
    # отметка удалена вместе с заметкой — после повторной выкладки ученик видит её снова (один раз)
    seen = [(await active_note(env, slug))["release_note_id"] for slug in (WELCOME, "s6-heroes", "s7-social",
                                                                            "s9-words")]
    await env.seen(viewer, seen)
    assert await ids_for_me(env, viewer, onboarded_at=BEFORE_RELEASE) == (
        "updates", ["y2026", "s11-voice", ADULT, CHECK])
    # опубликованная заметка неизменна: триггер вернулся после отката
    with pytest.raises(Exception, match="release note"):
        async with env.runtime.transaction() as s:
            await s.execute(text("UPDATE release_notes SET illustration = NULL WHERE slug = 's11-uz'"))


async def test_repeated_upgrade_does_not_duplicate(env) -> None:
    """Повторный подъём 0014 при уже опубликованной заметке (журнал версий отстал — stamp 0013): ни второй строки,
    ни новых событий публикации и аудита; заметка та же."""
    before = await active_note(env, ADULT)
    events = (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False))
    assert events == (1, 1)
    await _alembic(env, "stamp", "0013")
    await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's11-uz'") == 1
    assert (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False)) == events
    after = await active_note(env, ADULT)
    assert (after["release_note_id"], after["published_at"], after["version"]) == (
        before["release_note_id"], before["published_at"], before["version"])


async def test_upgrade_fails_when_staff_note_holds_the_label(env) -> None:
    """Метку s11-uz заняла действующая (опубликованная) заметка сотрудника — выкладка падает, ничего не публикуется;
    после «В архив» выкладка проходит."""
    await _alembic(env, "downgrade", "0013")
    taken = await published(env, ADULT)
    events_sql = ("SELECT count(*) FROM outbox WHERE COALESCE(envelope -> 'payload' ->> 'slug', "
                  "envelope -> 'payload' -> 'after' ->> 'slug') = 's11-uz'")
    events_before = await scalar(env, events_sql)
    with pytest.raises(RuntimeError, match="label is taken"):
        await _alembic(env, "upgrade", "head")
    # релиз публикуется целиком или никак: и заметки проверки урока не опубликованы
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE published_by = 'system:release' "
                             "AND slug LIKE 's11-%'") == 0
    assert await scalar(env, events_sql) == events_before  # ни публикации, ни аудита выкладки
    r = await env.c.post(f"/admin/v1/release-notes/{taken['release_note_id']}/archive",
                         json={"reason": "Освободить метку"}, headers=env.h(WN_PUBLISHER))
    assert r.status_code == 201
    await _alembic(env, "upgrade", "head")
    assert (await active_note(env, ADULT))["published_by"] == "system:release"


def test_migration_notes_pass_service_checks() -> None:
    m = migration()
    assert [m.checked(n)["slug"] for n in m.NOTES] == [CHECK, CHECK_KIDS, ADULT]
    assert m.ADULT_ID == uuid.uuid5(m.SEED_NS, "release_note:s11-uz")
    assert (m.CHECK_ID, m.CHECK_KIDS_ID) == (uuid.uuid5(m.SEED_NS, "release_note:s11-check"),
                                             uuid.uuid5(m.SEED_NS, "release_note:s11-check-kids"))
    assert (m.revision, m.down_revision) == ("0014", "0013")
    uz_note = m.NOTES[2]
    first = uz_note["items"][0]
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**uz_note, "items": [{**first, "link": "my_languages"}]})  # нет в каталоге
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**m.NOTES[1], "illustration": "s11-check-kids"})  # детской иллюстрации нет — у детской та же
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**uz_note, "items": [{**first, "title": {"ru": "з" * (rn.ITEM_TITLE_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**uz_note, "items": [{**first, "text": {"ru": "д" * (rn.ITEM_TEXT_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**uz_note, "items": uz_note["items"] * 2})  # больше 6 пунктов
    with pytest.raises(RuntimeError, match="RELEASE_NOTE_TRANSLATION_MISSING"):
        m.checked({**m.NOTES[0], "title": {"ru": "Заголовок", "uz": ""}})
    with pytest.raises(RuntimeError, match="not normalized"):
        m.checked({**uz_note, "segments": {"age": ["adults", "teens"]}})
