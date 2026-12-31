"""31.12.2026 «Итоги года»: «Что нового» о личных итогах 2026 года публикуется при выкладке (system:release)

CONVENTIONS «Что нового в каждом релизе», образец — 0014_release_11 (требование владельца: каждое изменение — с заметкой
и иллюстрацией). Две заметки, audience existing, RU и UZ, переход `year_review` (экран «Итоги года» — страницы-история
личных итогов ученика):

* `y2026` — подростки и взрослые (сегмент age [teens, adults]), на «вы», иллюстрация y2026: дни и серия, занятия,
  слова года, XP / уровень / значки / герой; последний пункт — где найти итоги снова («Профиль» → «Итоги 2026 года»).
* `y2026-kids` — дети 6–13 (age [kids]), на «ты», проще и короче, без дуэлей (у детей их нет), иллюстрация y2026-kids.

Числа в заметке не называются (у каждого свои); деньги не упоминаются. Названия экранов — как в Mini App («Профиль» —
tab.profile, «Итоги 2026 года» — yr.row).

Выкладка: experience-config — последним, когда lessons, memory, gamification, telegram-bff и Mini App с экраном
«Итоги года» уже выложены (иначе кнопка «Подробнее» вела бы на экран, которого ещё нет).

Публикация, проверка и откат — как в 0014/0015: та же схема `NoteContent`, outbox той же транзакции
(experience.release_note.published.v1 и admin.audit.recorded.v1), метка занята действующей заметкой — миграция падает.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-31
"""
import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from tilhero_common.errors import ApiError
from tilhero_common.messaging import make_envelope
from tilhero_experience.domain import release_notes as rn

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")  # пространство id сида experience-config (0004)
ACTOR = rn.RELEASE_ACTOR
RELEASE = "y2026"
YEAR_ID = uuid.uuid5(SEED_NS, "release_note:y2026")
YEAR_KIDS_ID = uuid.uuid5(SEED_NS, "release_note:y2026-kids")
PUBLISH_REASON = "Итоги 2026 года: публикация при выкладке"


def _item(icon: str, link: str, title: tuple[str, str], text: tuple[str, str]) -> dict[str, Any]:
    return {"title": {"ru": title[0], "uz": title[1]}, "text": {"ru": text[0], "uz": text[1]}, "link": link,
            "icon": icon}


# узбекский текст — латиница, oʻ / gʻ — U+02BB (канон К2)
YEAR_TITLE = {"ru": "Ваш 2026 год в TilHero", "uz": "TilHero bilan 2026-yilingiz"}
YEAR_ITEMS = [
    _item("calendar", "year_review",
          ("Итоги года готовы", "Yil yakunlari tayyor"),
          ("Сколько дней вы занимались, сколько занятий завершили и какой была лучшая серия — на нескольких "
           "страницах.",
           "Necha kun shugʻullanganingiz, nechta mashgʻulotni yakunlaganingiz va eng yaxshi seriyangiz — bir necha "
           "sahifada.")),
    _item("book", "year_review",
          ("Слова года", "Yil soʻzlari"),
          ("Сколько слов и фраз вы добавили, сколько уже знаете твёрдо и какие повторяли чаще всего.",
           "Qancha soʻz va ibora qoʻshganingiz, qanchasini puxta bilishingiz va qaysilarini eng koʻp "
           "takrorlaganingiz.")),
    _item("trophy", "year_review",
          ("Достижения и герой", "Yutuqlar va qahramon"),
          ("XP за год, уровень, значки и ваш герой. Числа — только ваши, без сравнения с другими.",
           "Yil davomidagi XP, daraja, nishonlar va qahramoningiz. Raqamlar — faqat sizniki, boshqalar bilan "
           "solishtirilmaydi.")),
    _item("star", "profile",
          ("Итоги — в «Профиле»", "Yakunlar — «Profil» boʻlimida"),
          ("Открыть итоги снова можно в любой момент: «Профиль» → «Итоги 2026 года».",
           "Yakunlarni istalgan vaqtda qayta ochish mumkin: «Profil» → «2026-yil yakunlari».")),
]

YEAR_KIDS_TITLE = {"ru": "Твой 2026 год в TilHero", "uz": "TilHero bilan 2026-yiling"}
YEAR_KIDS_ITEMS = [
    _item("calendar", "year_review",
          ("Смотри, что у тебя получилось", "Qara, nimalarga erishding"),
          ("Дни занятий, уроки и новые слова за год — на нескольких страницах.",
           "Yil davomidagi mashgʻulot kunlari, darslar va yangi soʻzlar — bir necha sahifada.")),
    _item("star", "year_review",
          ("Твой герой и значки", "Qahramoning va nishonlaring"),
          ("Посмотри, каким стал твой герой и какие значки появились у тебя за год.",
           "Qahramoning qanday boʻlganini va yil davomida qanday nishonlar olganingni koʻr.")),
]

NOTES: list[dict[str, Any]] = [
    {"id": YEAR_ID, "slug": "y2026", "title": YEAR_TITLE, "items": YEAR_ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "y2026"},
    {"id": YEAR_KIDS_ID, "slug": "y2026-kids", "title": YEAR_KIDS_TITLE, "items": YEAR_KIDS_ITEMS,
     "audience": "existing", "segments": {"age": ["kids"]}, "illustration": "y2026-kids"},
]

notes_table = sa.table(
    "release_notes",
    sa.column("id", pg.UUID(as_uuid=True)), sa.column("slug", sa.String), sa.column("title", pg.JSONB),
    sa.column("items", pg.JSONB), sa.column("audience", sa.String), sa.column("segments", pg.JSONB),
    sa.column("illustration", sa.String), sa.column("status", sa.String), sa.column("version", sa.Integer),
    sa.column("created_by", sa.String), sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_by", sa.String), sa.column("updated_at", sa.DateTime(timezone=True)),
    sa.column("published_by", sa.String), sa.column("published_at", sa.DateTime(timezone=True)),
)
outbox_table = sa.table(
    "outbox",
    sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String), sa.column("envelope", pg.JSONB),
    sa.column("published_at", sa.DateTime(timezone=True)),
)


def checked(note: dict[str, Any]) -> dict[str, Any]:
    """Содержимое заметки через ту же проверку, что и заметка из админки → поля строки release_notes."""
    content = {k: note[k] for k in ("slug", "title", "items", "audience", "segments", "illustration")}
    try:
        data = rn.dump_content(rn.NoteContent.model_validate(content))
        rn.ensure_translations(data["title"], data["items"])
    except ApiError as exc:
        raise RuntimeError(f"release note {note['slug']}: {exc.code} {exc.details}") from None
    except ValueError as exc:  # pydantic.ValidationError
        raise RuntimeError(f"release note {note['slug']}: invalid content: {exc}") from None
    if data != content:
        raise RuntimeError(f"release note {note['slug']}: content is not normalized (spaces, order of segments)")
    return data


def _emit(event_type: str, payload: dict[str, Any], slug: str) -> None:
    env = make_envelope(event_type, payload, producer=rn.PRODUCER, correlation_id=f"release-{RELEASE}:{slug}")
    op.bulk_insert(outbox_table, [{"id": env.event_id, "event_type": env.event_type,
                                   "envelope": env.model_dump(mode="json")}])


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    rows = [(note, checked(note)) for note in NOTES]  # всё проверено до первой записи

    todo = []
    for note, data in rows:
        if bind.execute(sa.select(notes_table.c.id).where(notes_table.c.id == note["id"])).first() is not None:
            continue  # уже опубликована (повторный подъём)
        taken = bind.execute(sa.select(notes_table.c.id).where(
            notes_table.c.slug == data["slug"], notes_table.c.status != "archived")).first()
        if taken is not None:
            raise RuntimeError(f"release note {data['slug']}: the label is taken by note {taken[0]} — archive it in the "
                               "admin panel and deploy again")
        todo.append((note, data))

    for note, data in todo:
        op.execute(notes_table.insert().values(
            id=note["id"], **data, status="published", version=2, created_by=ACTOR, created_at=now,
            updated_by=ACTOR, updated_at=now, published_by=ACTOR, published_at=now))
        _emit(rn.PUBLISHED_EVENT, rn.published_payload(note["id"], data["slug"], data["audience"], data["segments"],
                                                        now), data["slug"])
        _emit(rn.AUDIT_EVENT, rn.audit_record(
            actor_type="system", actor_id=ACTOR, actor_role=None, action="release_note.publish", note_id=note["id"],
            slug=data["slug"], before=None,
            after={"status": "published", "items": len(data["items"]), "audience": data["audience"],
                   "segments": data["segments"], "illustration": data["illustration"], "published_at": rn.iso_z(now)},
            reason=PUBLISH_REASON, trace_id=None, occurred_at=now), data["slug"])


def downgrade() -> None:
    ids = [str(YEAR_ID), str(YEAR_KIDS_ID)]
    # событие публикации, которое ещё не ушло в шину, не отправляется (заметки больше нет)
    for note_id in ids:
        op.execute(sa.text(
            "DELETE FROM outbox WHERE published_at IS NULL AND event_type = :t "
            "AND envelope -> 'payload' ->> 'release_note_id' = :a"
        ).bindparams(t=rn.PUBLISHED_EVENT, a=note_id))
    op.execute("ALTER TABLE release_notes DISABLE TRIGGER release_notes_guard")
    for note_id in (YEAR_ID, YEAR_KIDS_ID):
        op.execute(sa.text("DELETE FROM release_note_views WHERE release_note_id = :a").bindparams(a=note_id))
        op.execute(sa.text("DELETE FROM release_notes WHERE id = :a").bindparams(a=note_id))
    op.execute("ALTER TABLE release_notes ENABLE TRIGGER release_notes_guard")
