"""Релиз 11.1 «Голос узбекского»: «Что нового» публикуется при выкладке (миграция 0015, требование владельца — каждый
релиз с заметкой и иллюстрацией). Заметка s11-voice — подростки и взрослые (на «вы»); детской нет — курс узбекского
только 14+ (К11). Узбекский теперь звучит: слова, фразы и диалоги озвучены (сервис синтеза tts-uz), появились задания
на слух; у китайского — новый женский голос (zf_040); переход «Уроки», иллюстрация s11-voice из каталога;
узбекский текст — в каноне апострофов (oʻ gʻ — U+02BB,
К2); названия экранов — как в Mini App; деньги не упоминаются; событие публикации и аудит — как у публикации
сотрудником; ученик 14+ видит заметку один раз, ребёнок — не видит; откат снимает только s11-voice; повторный подъём
не дублирует; метка, занятая сотрудником, — выкладка падает до «В архив». Выкладка — последней, когда голос включён
(DEPLOYMENT §18)."""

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

VOICE = "s11-voice"
BEFORE_RELEASE = "2026-12-01T07:00:00Z"  # занимается с 01.12: после выкладки 9 (29.11), до выкладки 11 и 11.1
PUBLISHED = "experience.release_note.published.v1"
AUDIT = "admin.audit.recorded.v1"
TITLE = {"ru": "Узбекский зазвучал, у китайского — новый голос", "uz": "Oʻzbek tili ovozli, xitoy tilida — yangi ovoz"}
# (иконка, переход, заголовок RU, заголовок UZ): озвучка слов и фраз, диалоги на два голоса, задания на слух,
# новый голос китайского (zf_040, выбор владельца 07.12.2026)
ITEMS = [
    ("mic", "lessons", "Слова и фразы звучат", "Soʻz va iboralar ovozli"),
    ("chat", "lessons", "Диалоги на два голоса", "Ikki ovozli suhbatlar"),
    ("book", "lessons", "Задания на слух", "Tinglab bajariladigan topshiriqlar"),
    ("star", "lessons", "Новый голос китайского", "Xitoy tilining yangi ovozi"),
]
# заметка — именно об озвучке (в заметке релиза 11 эти слова были запрещены — голос тогда не был выбран)
VOICE_RU = re.compile(r"озвуч|голос|на слух|послушай", re.I)
VOICE_UZ = re.compile(r"ovoz|tingla", re.I)
YOU_POLITE_RU = re.compile(r"\b(ты|тебя|тебе|твой|твоя|твои|выбери|нажми|послушай|учи|пиши)\b", re.I)


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0015_release_11_1.py"
    spec = importlib.util.spec_from_file_location("exp_migration_0015", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def scalar(env, sql: str, **params: Any) -> Any:
    async with env.runtime.transaction() as s:
        return (await s.execute(text(sql), params)).scalar()


async def outbox(env, event_type: str, unsent_only: bool = True) -> int:
    """События заметки релиза 11.1 в outbox: публикация (payload.slug) или аудит (payload.after.slug)."""
    unsent = "published_at IS NULL AND " if unsent_only else ""
    async with env.runtime.transaction() as s:
        return (await s.execute(text(
            f"SELECT count(*) FROM outbox WHERE {unsent}event_type = :t AND COALESCE("  # noqa: S608
            "envelope -> 'payload' ->> 'slug', envelope -> 'payload' -> 'after' ->> 'slug') = 's11-voice'"),
            {"t": event_type})).scalar_one()


# ---------------------------------------------------------------- каталог и иллюстрация


def test_catalog_release_11_1_key() -> None:
    """Иллюстрация s11-voice — в основном списке каталога сразу после s11-check (за ней — только иллюстрации итогов
    2026 года); файл — WebP 1200×675 и весом как
    соседние (≤ 80 КБ); детской иллюстрации нет (курс узбекского — 14+). Каталог одинаков у experience-config, BFF,
    Mini App и админки (контрактные тесты)."""
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    main = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    keys = list(rn.ILLUSTRATIONS)
    assert keys[-3:] == [VOICE, "y2026", "y2026-kids"] and keys.index(VOICE) == keys.index("s11-check") + 1
    assert [i["key"] for i in cat["illustrations"]] == keys
    assert main[VOICE] == rn.ILLUSTRATIONS[VOICE] == (1200, 675)
    assert VOICE in rn.Illustration.__args__  # type: ignore[attr-defined]
    path = WHATSNEW_DIR / f"{VOICE}.webp"
    assert webp_size(path) == (1200, 675)
    assert 20_000 <= path.stat().st_size <= 80_000, path.stat().st_size
    assert f"{VOICE}-kids" not in main and not (WHATSNEW_DIR / f"{VOICE}-kids.webp").exists()
    assert "lessons" in rn.ROUTES and "mic" in rn.ICONS


# ---------------------------------------------------------------- заметка опубликована при выкладке


async def test_release_note_published_at_deploy(env) -> None:
    m = migration()
    n = await active_note(env, VOICE)
    assert n["release_note_id"] == str(m.VOICE_ID)
    assert (n["status"], n["audience"], n["segments"], n["illustration"], n["version"]) == (
        "published", "existing", {"age": ["teens", "adults"]}, VOICE, 2)
    assert n["published_by"] == n["created_by"] == n["updated_by"] == "system:release"
    published_at = datetime.fromisoformat(n["published_at"].replace("Z", "+00:00"))
    assert published_at <= env.ready_at and (env.ready_at - published_at).total_seconds() < 60
    assert n["title"] == TITLE
    assert [(i["icon"], i["link"], i["title"]["ru"], i["title"]["uz"]) for i in n["items"]] == ITEMS
    # та же проверка, что у заметки из админки (переводы, лимиты длины, каталог)
    content = rn.NoteContent.model_validate(
        {k: n[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")})
    assert rn.dump_content(content)["items"] == n["items"]
    assert rn.missing_translations(n["title"], n["items"]) == []
    assert all(len(n["title"][lang]) <= rn.TITLE_MAX for lang in rn.LOCALES)
    assert all(len(i["title"][lang]) <= rn.ITEM_TITLE_MAX and len(i["text"][lang]) <= rn.ITEM_TEXT_MAX
               for i in n["items"] for lang in rn.LOCALES)
    # узбекский — латиница в каноне (К2): oʻ / gʻ — U+02BB; без ' ` ‘ ’ и без кириллицы
    uz, ru = texts(n, "uz"), texts(n, "ru")
    assert not any(CYRILLIC.search(t) for t in uz), uz
    assert not any(WRONG_APOSTROPHES.search(t) for t in uz + ru), uz + ru
    assert not any(OKINA_NOT_AFTER_O_G.search(t) or TUTUQ_AFTER_O_G.search(t) for t in uz + ru), uz + ru
    assert any("oʻ" in t for t in uz) and not any(MIXED_SCRIPT.search(t) for t in ru + uz)
    # на «вы» (подростки и взрослые)
    assert not YOU_POLITE_RU.search(" ".join(ru)), ru
    assert not re.search(r"\bsen(ing)?\b", " ".join(uz), re.I), uz
    # заметка — об озвучке (в отличие от s11-uz)
    assert VOICE_RU.search(" ".join(ru)) and VOICE_UZ.search(" ".join(uz))
    # названия экранов и подсказки — как в Mini App
    by_title = {i["title"]["ru"]: i["text"] for i in n["items"]}
    words = by_title["Слова и фразы звучат"]
    sets = (miniapp("ru", "words", "ws.title"), miniapp("uz", "words", "ws.title"))
    assert f"«{sets[0]}»" in words["ru"] and f"«{sets[1]}»" in words["uz"]
    assert "Озвучены слова, примеры и фразы" in words["ru"] and "ovoz belgisini bosing" in words["uz"]
    dialogs = by_title["Диалоги на два голоса"]
    assert "женским и мужским" in dialogs["ru"] and "ayol va erkak ovozida" in dialogs["uz"]
    listen = by_title["Задания на слух"]
    review = (miniapp("ru", "memory", "rv.title"), miniapp("uz", "memory", "rv.title"))
    instr = (miniapp("ru", "memory", "rv.listen.instr"), miniapp("uz", "memory", "rv.listen.instr"))
    assert f"«{review[0]}»" in listen["ru"] and f"«{review[1]}»" in listen["uz"]
    assert instr[0].lower() in listen["ru"].lower() and instr[1].lower() in listen["uz"].lower()
    zh = by_title["Новый голос китайского"]
    assert "уроках китайского" in zh["ru"] and "Xitoy tili darslari" in zh["uz"]


async def test_segments_and_no_kids_note() -> None:
    """Курс узбекского — только 14+ (К11): детской заметки нет; сегменты — без ui_lang (и RU, и UZ); переход —
    «Уроки» у всех пунктов."""
    m = migration()
    assert [n["slug"] for n in m.NOTES] == [VOICE] and [n["id"] for n in m.NOTES] == [m.VOICE_ID]
    assert m.ACTOR == rn.RELEASE_ACTOR and not hasattr(m, "KIDS_ID")
    [voice] = m.NOTES
    assert voice["segments"] == {"age": ["teens", "adults"]} and voice["illustration"] == VOICE
    assert {i["link"] for i in voice["items"]} == {"lessons"}


async def test_note_says_nothing_about_payment() -> None:
    """Деньги без изменений: ни подписки, ни Stars, ни цен — и ни сайта оплаты (анти-стиринг релиза 8)."""
    for n in migration().NOTES:
        ru, uz = " ".join(texts(n, "ru")), " ".join(texts(n, "uz"))
        assert not PAYMENT_RU.search(ru) and not PAYMENT_UZ.search(uz), (PAYMENT_RU.search(ru), PAYMENT_UZ.search(uz))
        assert not STEERING.search(ru) and not STEERING.search(uz)


async def test_events_like_staff_publication(env) -> None:
    n = await active_note(env, VOICE)
    [e] = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] == VOICE]
    assert (e.producer, e.correlation_id) == ("experience-config", "release-11.1:s11-voice")
    assert e.payload == {"release_note_id": n["release_note_id"], "slug": VOICE, "audience": "existing",
                         "segments": {"age": ["teens", "adults"]}, "published_at": n["published_at"]}
    assert_event_conforms(e)
    [audit] = [a for a in env.migration_events if a.event_type == AUDIT and a.payload["object_type"] == "release_note"
               and a.payload["after"]["slug"] == VOICE]
    assert_event_conforms(audit)
    assert (audit.payload["action"], audit.payload["actor_type"], audit.payload["actor_id"]) == (
        "release_note.publish", "system", "system:release")
    assert audit.payload["reason"] == "Релиз 11.1: публикация при выкладке" and audit.payload["before"] is None
    assert audit.payload["after"] == {"slug": VOICE, "status": "published", "items": 4, "audience": "existing",
                                      "segments": {"age": ["teens", "adults"]}, "illustration": VOICE,
                                      "published_at": n["published_at"]}
    assert "звучит" not in json.dumps(audit.payload, ensure_ascii=False)  # без текстов заметки


# ---------------------------------------------------------------- кто что видит при следующем входе


async def test_teens_and_adults_see_note_once_kids_do_not(env) -> None:
    welcome = (await active_note(env, WELCOME))["release_note_id"]
    for lang, age in (("ru", "adults"), ("uz", "teens")):
        user = uuid.uuid4()
        # уже видел всё до релиза 11.1 (в том числе обе заметки релиза 11) — при следующем входе s11-voice (над ней —
        # более новые итоги 2026 года)
        before = [(await active_note(env, slug))["release_note_id"]
                  for slug in ("s6-heroes", "s7-social", "s9-words", "s10-zh", "s11-uz", "s11-check")]
        await env.seen(user, [welcome, *before])
        r = await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)
        body = r.json()
        assert body["mode"] == "updates" and [x["slug"] for x in body["notes"]] == ["y2026", VOICE], body
        note = body["notes"][1]
        assert note["title"] == TITLE[lang] and note["illustration"] == VOICE
        assert [i["link"] for i in note["items"]] == ["lessons"] * 4
        assert (await env.seen(user, [x["release_note_id"] for x in body["notes"]])).status_code == 204
        assert await ids_for_me(env, user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age) == ("none", [])
        # в ленте «Что нового» 14+ — сразу после итогов 2026 года
        assert [x["slug"] for x in (await feed(env, lang, age)).json()["items"]][:3] == ["y2026", VOICE, "s11-uz"]
    # дети: заметки нет ни в «Что нового», ни в ленте
    for lang in ("ru", "uz"):
        kid = uuid.uuid4()
        seen = [(await active_note(env, slug))["release_note_id"]
                for slug in ("s6-heroes-kids", "s7-social-kids", "s9-words-kids", "s11-check-kids")]
        await env.seen(kid, [welcome, *seen])
        # у детей — только своя заметка итогов 2026 года
        assert await ids_for_me(env, kid, onboarded_at=BEFORE_RELEASE, lang=lang, age="kids") == (
            "updates", ["y2026-kids"])
        assert VOICE not in [x["slug"] for x in (await feed(env, lang, "kids")).json()["items"]], lang
    # начал заниматься после выкладки: заметка — не «новое» для него
    newbie = uuid.uuid4()
    r = (await env.for_me(newbie)).json()
    assert r["mode"] == "welcome" and [x["slug"] for x in r["notes"]] == [WELCOME]


# ---------------------------------------------------------------- обратимость и повторная выкладка


async def test_downgrade_removes_only_release_11_1_note(env) -> None:
    note, uz = await active_note(env, VOICE), await active_note(env, "s11-uz")
    total = await scalar(env, "SELECT count(*) FROM release_notes")
    viewer = uuid.uuid4()
    await env.seen(viewer, [note["release_note_id"], uz["release_note_id"]])
    assert env.runtime.relay is not None
    await env.runtime.relay.stop()  # события новой выкладки остаются в outbox неотправленными
    try:
        await _alembic(env, "downgrade", "0014")  # снимает и итоги 2026 года (0016)
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's11-voice'") == 0
        assert await scalar(env, "SELECT count(*) FROM release_notes") == total - 3
        # отметка s11-voice удалена вместе с заметкой, отметка s11-uz — нет; заметки релиза 11 на месте
        assert await scalar(env, "SELECT count(*) FROM release_note_views WHERE user_id = :u", u=viewer) == 1
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 's11-%' "
                                 "AND status = 'published'") == 3
        await _alembic(env, "upgrade", "head")
        assert await outbox(env, PUBLISHED) == 1
        # откат до отправки — событие публикации удалённой заметки не уходит, аудит остаётся
        await _alembic(env, "downgrade", "0014")
        assert await outbox(env, PUBLISHED) == 0 and await outbox(env, AUDIT) == 1
        await _alembic(env, "upgrade", "head")
    finally:
        env.runtime.relay.start()
    again = await active_note(env, VOICE)
    assert again["status"] == "published" and again["release_note_id"] == note["release_note_id"]  # тот же id
    with pytest.raises(Exception, match="release note"):  # опубликованная заметка неизменна
        async with env.runtime.transaction() as s:
            await s.execute(text("UPDATE release_notes SET illustration = NULL WHERE slug = 's11-voice'"))


async def test_repeated_upgrade_does_not_duplicate(env) -> None:
    before = await active_note(env, VOICE)
    events = (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False))
    assert events == (1, 1)
    await _alembic(env, "stamp", "0014")
    await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's11-voice'") == 1
    assert (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False)) == events
    after = await active_note(env, VOICE)
    assert (after["release_note_id"], after["published_at"]) == (before["release_note_id"], before["published_at"])


async def test_upgrade_fails_when_staff_note_holds_the_label(env) -> None:
    await _alembic(env, "downgrade", "0014")
    taken = await published(env, VOICE)
    with pytest.raises(RuntimeError, match="label is taken"):
        await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE published_by = 'system:release' "
                             "AND slug = 's11-voice'") == 0
    r = await env.c.post(f"/admin/v1/release-notes/{taken['release_note_id']}/archive",
                         json={"reason": "Освободить метку"}, headers=env.h(WN_PUBLISHER))
    assert r.status_code == 201
    await _alembic(env, "upgrade", "head")
    assert (await active_note(env, VOICE))["published_by"] == "system:release"


def test_migration_note_passes_service_checks() -> None:
    m = migration()
    assert [m.checked(n)["slug"] for n in m.NOTES] == [VOICE]
    assert m.VOICE_ID == uuid.uuid5(m.SEED_NS, "release_note:s11-voice")
    assert (m.revision, m.down_revision) == ("0015", "0014")
    [voice] = m.NOTES
    first = voice["items"][0]
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**voice, "illustration": "s11-voice-kids"})  # нет в каталоге
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**voice, "items": [{**first, "text": {"ru": "д" * (rn.ITEM_TEXT_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="RELEASE_NOTE_TRANSLATION_MISSING"):
        m.checked({**voice, "title": {"ru": "Заголовок", "uz": ""}})
    with pytest.raises(RuntimeError, match="not normalized"):
        m.checked({**voice, "segments": {"age": ["adults", "teens"]}})
