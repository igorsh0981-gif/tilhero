"""31.12.2026 «Итоги года»: «Что нового» публикуется при выкладке (миграция 0016, требование владельца — каждое
изменение с заметкой и иллюстрацией). Заметка y2026 — подростки и взрослые (на «вы»), y2026-kids — дети 6–13 (на «ты»,
короче, без дуэлей); переход `year_review` (экран «Итоги года»), последний пункт взрослой — «Профиль» (где итоги
найти снова); иллюстрации y2026 / y2026-kids из каталога; узбекский текст — в каноне апострофов (oʻ gʻ — U+02BB, К2);
названия экранов — как в Mini App; ни чисел (у каждого свои), ни денег; событие публикации и аудит — как у публикации
сотрудником; 14+ и дети видят свою заметку один раз; откат снимает только обе заметки итогов; повторный подъём не
дублирует; метка, занятая сотрудником, — выкладка падает до «В архив»."""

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
from test_release_10 import I18N, MIXED_SCRIPT, PAYMENT_RU, PAYMENT_UZ, texts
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

YEAR, YEAR_KIDS = "y2026", "y2026-kids"
BEFORE_RELEASE = "2026-12-01T07:00:00Z"  # занимается с 01.12: до выкладки 11.1 и итогов года
PUBLISHED = "experience.release_note.published.v1"
AUDIT = "admin.audit.recorded.v1"
TITLES = {YEAR: {"ru": "Ваш 2026 год в TilHero", "uz": "TilHero bilan 2026-yilingiz"},
          YEAR_KIDS: {"ru": "Твой 2026 год в TilHero", "uz": "TilHero bilan 2026-yiling"}}
# (иконка, переход, заголовок RU, заголовок UZ)
ITEMS = {
    YEAR: [
        ("calendar", "year_review", "Итоги года готовы", "Yil yakunlari tayyor"),
        ("book", "year_review", "Слова года", "Yil soʻzlari"),
        ("trophy", "year_review", "Достижения и герой", "Yutuqlar va qahramon"),
        ("star", "profile", "Итоги — в «Профиле»", "Yakunlar — «Profil» boʻlimida"),
    ],
    YEAR_KIDS: [
        ("calendar", "year_review", "Смотри, что у тебя получилось", "Qara, nimalarga erishding"),
        ("star", "year_review", "Твой герой и значки", "Qahramoning va nishonlaring"),
    ],
}
SEGMENTS = {YEAR: {"age": ["teens", "adults"]}, YEAR_KIDS: {"age": ["kids"]}}
YOU_INFORMAL_RU = re.compile(r"\b(ты|тебя|тебе|твой|твоя|твои|выбери|нажми|посмотри|смотри)\b", re.I)
YOU_POLITE_RU = re.compile(r"\b(вы|вас|вам|ваш|ваша|ваши)\b", re.I)
DUELS = re.compile(r"дуэл|duel", re.I)


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0016_year_2026.py"
    spec = importlib.util.spec_from_file_location("exp_migration_0016", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ui(file: str, key: str) -> str:
    """Строка интерфейса Mini App (src/i18n/<file>): названия экранов в заметке — как в приложении."""
    src = (I18N / file).read_text(encoding="utf-8")
    found = re.search(rf'^\s*"{re.escape(key)}":\s*"([^"]*)"', src, re.M)
    assert found is not None, (file, key)
    return found.group(1)


async def scalar(env, sql: str, **params: Any) -> Any:
    async with env.runtime.transaction() as s:
        return (await s.execute(text(sql), params)).scalar()


async def outbox(env, event_type: str, unsent_only: bool = True) -> int:
    """События заметок итогов года в outbox: публикация (payload.slug) или аудит (payload.after.slug)."""
    unsent = "published_at IS NULL AND " if unsent_only else ""
    async with env.runtime.transaction() as s:
        return (await s.execute(text(
            f"SELECT count(*) FROM outbox WHERE {unsent}event_type = :t AND COALESCE("  # noqa: S608
            "envelope -> 'payload' ->> 'slug', envelope -> 'payload' -> 'after' ->> 'slug') "
            "IN ('y2026', 'y2026-kids')"),
            {"t": event_type})).scalar_one()


# ---------------------------------------------------------------- каталог, маршрут и иллюстрации


def test_catalog_year_2026_keys_and_route() -> None:
    """Иллюстрации y2026 и y2026-kids — последними в основном списке каталога; файлы — WebP 1200×675 и весом как
    соседние (≤ 80 КБ); маршрут year_review — в каталоге переходов (экран «Итоги года» Mini App). Каталог одинаков у
    experience-config, BFF, Mini App и админки (контрактные тесты)."""
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    main = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    keys = list(rn.ILLUSTRATIONS)
    assert keys[-2:] == [YEAR, YEAR_KIDS] and [i["key"] for i in cat["illustrations"]] == keys
    for key in (YEAR, YEAR_KIDS):
        assert main[key] == rn.ILLUSTRATIONS[key] == (1200, 675)
        assert key in rn.Illustration.__args__  # type: ignore[attr-defined]
        path = WHATSNEW_DIR / f"{key}.webp"
        assert webp_size(path) == (1200, 675)
        assert 20_000 <= path.stat().st_size <= 80_000, path.stat().st_size
    assert "year_review" in rn.ROUTES and "year_review" in cat["routes"]
    assert {"calendar", "book", "trophy", "star"} <= set(rn.ICONS)


# ---------------------------------------------------------------- заметки опубликованы при выкладке


@pytest.mark.parametrize("slug", [YEAR, YEAR_KIDS])
async def test_release_notes_published_at_deploy(env, slug: str) -> None:
    m = migration()
    n = await active_note(env, slug)
    assert n["release_note_id"] == str({YEAR: m.YEAR_ID, YEAR_KIDS: m.YEAR_KIDS_ID}[slug])
    assert (n["status"], n["audience"], n["segments"], n["illustration"], n["version"]) == (
        "published", "existing", SEGMENTS[slug], slug, 2)
    assert n["published_by"] == n["created_by"] == n["updated_by"] == "system:release"
    published_at = datetime.fromisoformat(n["published_at"].replace("Z", "+00:00"))
    assert published_at <= env.ready_at and (env.ready_at - published_at).total_seconds() < 60
    assert n["title"] == TITLES[slug]
    assert [(i["icon"], i["link"], i["title"]["ru"], i["title"]["uz"]) for i in n["items"]] == ITEMS[slug]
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
    assert any("oʻ" in t or "gʻ" in t for t in uz) and not any(MIXED_SCRIPT.search(t) for t in ru + uz)
    # ни одного числа, кроме года: у каждого ученика свои итоги
    assert set(re.findall(r"\d+", " ".join(ru + uz))) == {"2026"}
    if slug == YEAR:  # 14+ — на «вы»
        assert not YOU_INFORMAL_RU.search(" ".join(ru)), ru
        assert not re.search(r"\bsen(ing)?\b", " ".join(uz), re.I), uz
    else:  # дети — на «ты», без дуэлей (у детей их нет)
        assert YOU_INFORMAL_RU.search(" ".join(ru)) and not YOU_POLITE_RU.search(" ".join(ru)), ru
        assert not re.search(r"\bsiz(ning)?\b", " ".join(uz), re.I), uz
        assert not DUELS.search(" ".join(ru + uz))


def test_screen_names_match_the_mini_app() -> None:
    """«Профиль» → «Итоги 2026 года» — так, как в Mini App (tab.profile, yr.row); заголовки — как на обложке экрана."""
    [year, _kids] = migration().NOTES
    where = year["items"][3]["text"]
    for lang in rn.LOCALES:
        tab = ui(f"{lang}.ts", "tab.profile")
        row = ui(f"{lang}.year.ts", "yr.row").replace("{year}", "2026")
        assert f"«{tab}» → «{row}»" in where[lang], (lang, where[lang])
    assert ui("ru.year.ts", "yr.cover.title").replace("{year}", "2026") == TITLES[YEAR]["ru"]
    assert ui("ru.year.ts", "yr.cover.title.kid").replace("{year}", "2026") == TITLES[YEAR_KIDS]["ru"]
    assert ui("uz.year.ts", "yr.cover.title").replace("{year}", "2026") == TITLES[YEAR]["uz"]
    assert ui("uz.year.ts", "yr.cover.title.kid").replace("{year}", "2026") == TITLES[YEAR_KIDS]["uz"]


async def test_notes_say_nothing_about_payment() -> None:
    """Деньги без изменений: ни подписки, ни Stars, ни цен — и ни сайта оплаты (анти-стиринг релиза 8)."""
    for n in migration().NOTES:
        ru, uz = " ".join(texts(n, "ru")), " ".join(texts(n, "uz"))
        assert not PAYMENT_RU.search(ru) and not PAYMENT_UZ.search(uz), (PAYMENT_RU.search(ru), PAYMENT_UZ.search(uz))
        assert not STEERING.search(ru) and not STEERING.search(uz)


async def test_events_like_staff_publication(env) -> None:
    for slug, items in ((YEAR, 4), (YEAR_KIDS, 2)):
        n = await active_note(env, slug)
        [e] = [e for e in env.migration_events if e.event_type == PUBLISHED and e.payload["slug"] == slug]
        assert (e.producer, e.correlation_id) == ("experience-config", f"release-y2026:{slug}")
        assert e.payload == {"release_note_id": n["release_note_id"], "slug": slug, "audience": "existing",
                             "segments": SEGMENTS[slug], "published_at": n["published_at"]}
        assert_event_conforms(e)
        [audit] = [a for a in env.migration_events if a.event_type == AUDIT
                   and a.payload["object_type"] == "release_note" and a.payload["after"]["slug"] == slug]
        assert_event_conforms(audit)
        assert (audit.payload["action"], audit.payload["actor_type"], audit.payload["actor_id"]) == (
            "release_note.publish", "system", "system:release")
        assert audit.payload["reason"] == "Итоги 2026 года: публикация при выкладке" and audit.payload["before"] is None
        assert audit.payload["after"] == {"slug": slug, "status": "published", "items": items, "audience": "existing",
                                          "segments": SEGMENTS[slug], "illustration": slug,
                                          "published_at": n["published_at"]}
        assert "герой" not in json.dumps(audit.payload, ensure_ascii=False)  # без текстов заметки


# ---------------------------------------------------------------- кто что видит при следующем входе


async def test_each_segment_sees_its_note_once(env) -> None:
    welcome = (await active_note(env, WELCOME))["release_note_id"]
    adult_before = ("s6-heroes", "s7-social", "s9-words", "s10-zh", "s11-uz", "s11-check", "s11-voice")
    kids_before = ("s6-heroes-kids", "s7-social-kids", "s9-words-kids", "s11-check-kids")
    for lang, age, before, slug in (("ru", "adults", adult_before, YEAR), ("uz", "teens", adult_before, YEAR),
                                    ("ru", "kids", kids_before, YEAR_KIDS), ("uz", "kids", kids_before, YEAR_KIDS)):
        user = uuid.uuid4()
        # уже видел всё до итогов года — при следующем входе только своя заметка итогов
        await env.seen(user, [welcome, *[(await active_note(env, s))["release_note_id"] for s in before]])
        body = (await env.for_me(user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age)).json()
        assert body["mode"] == "updates" and [x["slug"] for x in body["notes"]] == [slug], body
        note = body["notes"][0]
        assert note["title"] == TITLES[slug][lang] and note["illustration"] == slug
        assert note["items"][0]["link"] == "year_review"
        assert (await env.seen(user, [note["release_note_id"]])).status_code == 204
        assert await ids_for_me(env, user, onboarded_at=BEFORE_RELEASE, lang=lang, age=age) == ("none", [])
        # в ленте «Что нового» сегмента — первой; чужой заметки итогов нет
        items = [x["slug"] for x in (await feed(env, lang, age)).json()["items"]]
        assert items[0] == slug and ({YEAR, YEAR_KIDS} - {slug}).isdisjoint(items), (lang, age, items)
    # начал заниматься после выкладки: заметка — не «новое» для него
    newbie = uuid.uuid4()
    r = (await env.for_me(newbie)).json()
    assert r["mode"] == "welcome" and [x["slug"] for x in r["notes"]] == [WELCOME]


# ---------------------------------------------------------------- обратимость и повторная выкладка


async def test_downgrade_removes_only_year_notes(env) -> None:
    year, voice = await active_note(env, YEAR), await active_note(env, "s11-voice")
    total = await scalar(env, "SELECT count(*) FROM release_notes")
    viewer = uuid.uuid4()
    await env.seen(viewer, [year["release_note_id"], voice["release_note_id"]])
    assert env.runtime.relay is not None
    await env.runtime.relay.stop()  # события новой выкладки остаются в outbox неотправленными
    try:
        await _alembic(env, "downgrade", "0015")
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 'y2026%'") == 0
        assert await scalar(env, "SELECT count(*) FROM release_notes") == total - 2
        # отметка y2026 удалена вместе с заметкой, отметка s11-voice — нет
        assert await scalar(env, "SELECT count(*) FROM release_note_views WHERE user_id = :u", u=viewer) == 1
        assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug = 's11-voice' "
                                 "AND status = 'published'") == 1
        await _alembic(env, "upgrade", "head")
        assert await outbox(env, PUBLISHED) == 2
        # откат до отправки — события публикации удалённых заметок не уходят, аудит остаётся
        await _alembic(env, "downgrade", "0015")
        assert await outbox(env, PUBLISHED) == 0 and await outbox(env, AUDIT) == 2
        await _alembic(env, "upgrade", "head")
    finally:
        env.runtime.relay.start()
    again = await active_note(env, YEAR)
    assert again["status"] == "published" and again["release_note_id"] == year["release_note_id"]  # тот же id
    with pytest.raises(Exception, match="release note"):  # опубликованная заметка неизменна
        async with env.runtime.transaction() as s:
            await s.execute(text("UPDATE release_notes SET illustration = NULL WHERE slug = 'y2026'"))


async def test_repeated_upgrade_does_not_duplicate(env) -> None:
    before = await active_note(env, YEAR)
    events = (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False))
    assert events == (2, 2)
    await _alembic(env, "stamp", "0015")
    await _alembic(env, "upgrade", "head")
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE slug LIKE 'y2026%'") == 2
    assert (await outbox(env, PUBLISHED, unsent_only=False), await outbox(env, AUDIT, unsent_only=False)) == events
    after = await active_note(env, YEAR)
    assert (after["release_note_id"], after["published_at"]) == (before["release_note_id"], before["published_at"])


async def test_upgrade_fails_when_staff_note_holds_the_label(env) -> None:
    await _alembic(env, "downgrade", "0015")
    taken = await published(env, YEAR_KIDS)
    with pytest.raises(RuntimeError, match="label is taken"):
        await _alembic(env, "upgrade", "head")
    # всё проверено до первой записи: и взрослая заметка не опубликована
    assert await scalar(env, "SELECT count(*) FROM release_notes WHERE published_by = 'system:release' "
                             "AND slug LIKE 'y2026%'") == 0
    r = await env.c.post(f"/admin/v1/release-notes/{taken['release_note_id']}/archive",
                         json={"reason": "Освободить метку"}, headers=env.h(WN_PUBLISHER))
    assert r.status_code == 201
    await _alembic(env, "upgrade", "head")
    assert (await active_note(env, YEAR_KIDS))["published_by"] == "system:release"


def test_migration_notes_pass_service_checks() -> None:
    m = migration()
    assert [m.checked(n)["slug"] for n in m.NOTES] == [YEAR, YEAR_KIDS]
    assert m.YEAR_ID == uuid.uuid5(m.SEED_NS, "release_note:y2026")
    assert m.YEAR_KIDS_ID == uuid.uuid5(m.SEED_NS, "release_note:y2026-kids")
    assert (m.revision, m.down_revision) == ("0016", "0015") and m.ACTOR == rn.RELEASE_ACTOR
    [year, _kids] = m.NOTES
    first = year["items"][0]
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**year, "illustration": "y2027"})  # нет в каталоге
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**year, "items": [{**first, "link": "year_in_review"}]})  # нет такого маршрута
    with pytest.raises(RuntimeError, match="invalid content"):
        m.checked({**year, "items": [{**first, "text": {"ru": "д" * (rn.ITEM_TEXT_MAX + 1), "uz": "x"}}]})
    with pytest.raises(RuntimeError, match="RELEASE_NOTE_TRANSLATION_MISSING"):
        m.checked({**year, "title": {"ru": "Заголовок", "uz": ""}})
    with pytest.raises(RuntimeError, match="not normalized"):
        m.checked({**year, "segments": {"age": ["adults", "teens"]}})
