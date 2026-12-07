"""Релиз 11.1 «Голос узбекского»: «Что нового» об озвучке узбекского публикуется при выкладке (system:release)

CONVENTIONS «Что нового в каждом релизе», образец — 0014_release_11 (требование владельца: каждый релиз — с заметкой и
иллюстрацией). `s11-voice` — опубликована, audience existing, сегмент age [teens, adults] (курс узбекского — только
14+, К11; детской заметки нет), на «вы», RU и UZ, иллюстрация s11-voice, переход `lessons` («Уроки»): узбекский теперь
звучит — слова, фразы и диалоги озвучены (сервис синтеза tts-uz, решение владельца 07.12.2026), в уроках и «Повторении
дня» появились задания на слух. Названия экранов — как в Mini App («Наборы слов» — ws.title, «Повторение дня» —
rv.title, «Послушайте и выберите» — rv.listen.instr). Четвёртый пункт — новый женский голос китайского (`zf_040`
вместо `zf_001`, выбор владельца 07.12.2026 по прослушиванию всех 100 дикторов Kokoro v1.1-zh): заголовок заметки — об
обоих языках.

Выкладка (DEPLOYMENT §18): experience-config — последним, когда голос включён — tts-uz выложен, автопрогрев tts
закончен и владелец выставил в «Языках» `uz` → «Озвучка: сервер». Опубликованная заметка неизменна, поэтому раньше
выкладывать нельзя: заметка обещала бы звук, которого ещё нет.

Публикация, проверка и откат — как в 0014: та же схема `NoteContent`, outbox той же транзакции
(experience.release_note.published.v1 и admin.audit.recorded.v1), метка занята действующей заметкой — миграция падает.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-07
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

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")  # пространство id сида experience-config (0004)
ACTOR = rn.RELEASE_ACTOR
RELEASE = "11.1"
VOICE_ID = uuid.uuid5(SEED_NS, "release_note:s11-voice")
PUBLISH_REASON = "Релиз 11.1: публикация при выкладке"


def _item(icon: str, link: str, title: tuple[str, str], text: tuple[str, str]) -> dict[str, Any]:
    return {"title": {"ru": title[0], "uz": title[1]}, "text": {"ru": text[0], "uz": text[1]}, "link": link,
            "icon": icon}


TITLE = {"ru": "Узбекский зазвучал, у китайского — новый голос", "uz": "Oʻzbek tili ovozli, xitoy tilida — yangi ovoz"}

# узбекский текст — латиница, oʻ / gʻ — U+02BB (канон К2); все пункты ведут в «Уроки»
ITEMS = [
    _item("mic", "lessons",
          ("Слова и фразы звучат", "Soʻz va iboralar ovozli"),
          ("Озвучены слова, примеры и фразы уроков и раздела «Наборы слов»: нажмите на значок звука, чтобы "
           "послушать.",
           "Darslar va «Soʻzlar toʻplamlari» boʻlimidagi soʻz, misol va iboralar ovozli: tinglash uchun ovoz "
           "belgisini bosing.")),
    _item("chat", "lessons",
          ("Диалоги на два голоса", "Ikki ovozli suhbatlar"),
          ("Персонажи диалогов говорят разными голосами — женским и мужским, как в жизни.",
           "Suhbatlardagi qahramonlar turli ovozda gapiradi — ayol va erkak ovozida, xuddi hayotdagidek.")),
    _item("book", "lessons",
          ("Задания на слух", "Tinglab bajariladigan topshiriqlar"),
          ("В уроках и в разделе «Повторение дня» — задания на слух: послушайте и выберите, что прозвучало.",
           "Darslarda va «Kunlik takrorlash» boʻlimida — tinglab bajariladigan topshiriqlar: tinglang va nima "
           "yangraganini tanlang.")),
    # 07.12.2026: владелец выбрал новый женский голос китайского по прослушиванию (zf_040 вместо zf_001)
    _item("star", "lessons",
          ("Новый голос китайского", "Xitoy tilining yangi ovozi"),
          ("Слова, фразы и реплики персонажей-женщин в уроках китайского теперь звучат новым голосом.",
           "Xitoy tili darslaridagi soʻz, ibora va ayol qahramonlarning gaplari endi yangi ovozda yangraydi.")),
]

NOTES: list[dict[str, Any]] = [
    {"id": VOICE_ID, "slug": "s11-voice", "title": TITLE, "items": ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "s11-voice"},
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
    # событие публикации, которое ещё не ушло в шину, не отправляется (заметки больше нет)
    op.execute(sa.text(
        "DELETE FROM outbox WHERE published_at IS NULL AND event_type = :t "
        "AND envelope -> 'payload' ->> 'release_note_id' = :a"
    ).bindparams(t=rn.PUBLISHED_EVENT, a=str(VOICE_ID)))
    op.execute("ALTER TABLE release_notes DISABLE TRIGGER release_notes_guard")
    op.execute(sa.text("DELETE FROM release_note_views WHERE release_note_id = :a").bindparams(a=VOICE_ID))
    op.execute(sa.text("DELETE FROM release_notes WHERE id = :a").bindparams(a=VOICE_ID))
    op.execute("ALTER TABLE release_notes ENABLE TRIGGER release_notes_guard")
