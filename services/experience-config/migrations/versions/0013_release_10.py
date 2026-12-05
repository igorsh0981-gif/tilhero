"""Релиз 10: «Что нового» о китайском языке публикуется при выкладке (system:release)

CONVENTIONS «Что нового в каждом релизе», образец — 0012_release_9 (спринт 10, PLAN К17):
`s10-zh` — опубликована, audience existing, сегмент age [teens, adults], на «вы», иллюстрация s10-zh: курс китайского
с нуля до HSK 3 короткими уроками, иероглифы с пиньинем и порядком черт, тоны на слух, наборы слов HSK, переключение
языков без потери прогресса. Детской заметки нет: курс китайского — для 14+ (К15), детям изменений нет.
Переход `languages` («Мои языки» в профиле, спринт 3) — переключение на китайский; иллюстрация — каталог
packages/contracts/release-notes.json (спринт 10).

Публикация, проверка и откат — как в 0009: та же схема `NoteContent`, outbox той же транзакции
(experience.release_note.published.v1 и admin.audit.recorded.v1), метка занята действующей заметкой — миграция падает.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-04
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

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")  # пространство id сида experience-config (0004)
ACTOR = rn.RELEASE_ACTOR
RELEASE = "10"
ADULT_ID = uuid.uuid5(SEED_NS, "release_note:s10-zh")
PUBLISH_REASON = "Релиз 10: публикация при выкладке"


def _item(icon: str, link: str, title: tuple[str, str], text: tuple[str, str]) -> dict[str, Any]:
    return {"title": {"ru": title[0], "uz": title[1]}, "text": {"ru": text[0], "uz": text[1]}, "link": link,
            "icon": icon}


TITLE = {"ru": "Новый язык — китайский", "uz": "Yangi til — xitoy tili"}

ADULT_ITEMS = [
    _item("globe", "languages",
          ("Китайский с нуля до HSK 3", "Xitoy tili noldan HSK 3 gacha"),
          ("72 коротких урока: от пиньиня и тонов до HSK 3. Выберите «Китайский» в разделе «Мои языки».",
           "72 ta qisqa dars: pinyin va tonlardan HSK 3 gacha. «Mening tillarim» boʻlimida «Xitoy tili»ni tanlang.")),
    _item("book", "lessons",
          ("Иероглифы и пиньинь", "Ierogliflar va pinyin"),
          ("У каждого слова — пиньинь с тонами и озвучка. «Как пишется» покажет порядок черт.",
           "Har bir soʻzda — tonli pinyin va ovoz. «Qanday yoziladi» chiziqlar tartibini koʻrsatadi.")),
    _item("mic", "lessons",
          ("Тоны на слух", "Tonlarni eshitib"),
          ("Слушайте слово и выбирайте тон — так тоны запоминаются быстрее.",
           "Soʻzni tinglang va tonni tanlang — shunda tonlar tezroq yodda qoladi.")),
    _item("star", "word_sets",
          ("Слова HSK 1–3", "HSK 1–3 soʻzlari"),
          ("Около 600 слов в наборах по уровням и темам. Учите по 5 или 10 — дальше они придут в «Повторение дня».",
           "Daraja va mavzular boʻyicha toʻplamlarda 600 ga yaqin soʻz. 5 yoki 10 tadan oʻrganing — keyin ular "
           "«Kunlik takrorlash»ga keladi.")),
    # «тилы» в Mini App — «tillar» (game.hist.til), но рядом с «ingliz va xitoy tillari» это читается как «языки»:
    # валюта — через баланс («tillar balansi», ср. game.hist.note «Balans»)
    _item("spark", "languages",
          ("Два языка сразу", "Ikki til birdaniga"),
          ("Английский и китайский можно учить вместе: у каждого свой план и словарь, а серия и тилы — общие.",
           "Ingliz va xitoy tillarini birga oʻrganish mumkin: har birining oʻz rejasi va lugʻati bor, seriya va "
           "tillar balansi esa umumiy.")),
]

NOTES: list[dict[str, Any]] = [
    {"id": ADULT_ID, "slug": "s10-zh", "title": TITLE, "items": ADULT_ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "s10-zh"},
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
    """Содержимое заметки релиза через ту же проверку, что и заметка из админки → поля строки release_notes."""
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

    for note, data in rows:
        if bind.execute(sa.select(notes_table.c.id).where(notes_table.c.id == note["id"])).first() is not None:
            continue  # уже опубликована (повторный подъём)
        taken = bind.execute(sa.select(notes_table.c.id).where(
            notes_table.c.slug == data["slug"], notes_table.c.status != "archived")).first()
        if taken is not None:
            raise RuntimeError(f"release note {data['slug']}: the label is taken by note {taken[0]} — archive it in the "
                               "admin panel and deploy again")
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
    a = ADULT_ID
    # события публикации, которые ещё не ушли в шину, не отправляются (заметки больше нет)
    op.execute(sa.text(
        "DELETE FROM outbox WHERE published_at IS NULL AND event_type = :t "
        "AND envelope -> 'payload' ->> 'release_note_id' = :a"
    ).bindparams(t=rn.PUBLISHED_EVENT, a=str(a)))
    op.execute("ALTER TABLE release_notes DISABLE TRIGGER release_notes_guard")
    op.execute(sa.text("DELETE FROM release_note_views WHERE release_note_id = :a").bindparams(a=a))
    op.execute(sa.text("DELETE FROM release_notes WHERE id = :a").bindparams(a=a))
    op.execute("ALTER TABLE release_notes ENABLE TRIGGER release_notes_guard")
