"""Релиз 9: «Что нового» об уровне и словах публикуется при выкладке (system:release)

CONVENTIONS «Что нового в каждом релизе», образец — 0009_release_7 (спринт 9, PLAN К14):
(а) `s9-words` — опубликована, audience existing, сегмент age [teens, adults], на «вы», иллюстрация s9-words: короткие
    уроки из трёх частей, подстройка сложности и «Слишком сложно», наборы слов, «Все уроки» и свой уровень, модуль
    «Первые шаги» для начинающих с нуля;
(б) `s9-words-kids` — age [kids], на «ты», мягко, иллюстрация s9-words-kids: короткие уроки, «Слишком сложно»,
    детские наборы слов, «Первые шаги» (переход в «Все уроки»: AT-115 — оба перехода и у детского профиля).
Переходы `all_lessons` («Все уроки» во вкладке «Уроки») и `word_sets` («Наборы слов» во вкладке «Словарь»), иллюстрации —
каталог packages/contracts/release-notes.json (спринт 9). Названия экранов — как в Mini App (*.lessons, *.memory).

Публикация, проверка и откат — как в 0009: та же схема `NoteContent`, outbox той же транзакции
(experience.release_note.published.v1 и admin.audit.recorded.v1), метка занята действующей заметкой — миграция падает.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-29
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

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")  # пространство id сида experience-config (0004)
ACTOR = rn.RELEASE_ACTOR
RELEASE = "9"
ADULT_ID = uuid.uuid5(SEED_NS, "release_note:s9-words")
KIDS_ID = uuid.uuid5(SEED_NS, "release_note:s9-words-kids")
PUBLISH_REASON = "Релиз 9: публикация при выкладке"


def _item(icon: str, link: str, title: tuple[str, str], text: tuple[str, str]) -> dict[str, Any]:
    return {"title": {"ru": title[0], "uz": title[1]}, "text": {"ru": text[0], "uz": text[1]}, "link": link,
            "icon": icon}


TITLE = {"ru": "Уроки короче, слова — на выбор",
         "uz": "Darslar qisqaroq, soʻzlar — tanlovingizga"}

ADULT_ITEMS = [
    _item("book", "lessons",
          ("Короткие уроки", "Qisqa darslar"),
          ("Урок теперь из трёх частей по 5–7 минут: слова, фразы, диалог. Сначала узнаёте слова — выбираете "
           "перевод, слушаете, собираете пары, — а говорите потом.",
           "Dars endi 5–7 daqiqalik uch qismdan iborat: soʻzlar, iboralar, dialog. Avval soʻzlarni tanib olasiz — "
           "tarjimani tanlaysiz, tinglaysiz, juftlarni topasiz, — keyin gapirasiz.")),
    _item("spark", "lessons",
          ("Подстраивается под вас", "Sizga moslashadi"),
          ("Две ошибки подряд — задания станут проще и с подсказкой. Всё верно — лёгкое пропустим. Кнопка «Слишком "
           "сложно» перестроит план попроще.",
           "Ketma-ket ikki xato — vazifalar osonroq va yordam bilan boʻladi. Hammasi toʻgʻri — osonini oʻtkazib "
           "yuboramiz. «Juda qiyin» tugmasi rejani osonroq qilib qayta tuzadi.")),
    _item("star", "word_sets",
          ("Наборы слов", "Soʻzlar toʻplamlari"),
          ("Глаголы, прилагательные, неправильные глаголы и слова по темам — 27 наборов от A0 до A2. Учите по 5 или "
           "10 слов, дальше они придут в «Повторение дня».",
           "Feʼllar, sifatlar, notoʻgʻri feʼllar va mavzular boʻyicha soʻzlar — A0 dan A2 gacha 27 ta toʻplam. 5 yoki "
           "10 tadan oʻrganing, keyin ular «Kunlik takrorlash»ga keladi.")),
    _item("trophy", "all_lessons",
          ("Все уроки и свой уровень", "Barcha darslar va oʻz darajangiz"),
          ("Любой урок можно открыть самому. Уровень меняется в разделе «Все уроки», а «Проверить уровень» — 10 заданий — "
           "поможет перейти выше.",
           "Istalgan darsni oʻzingiz ochishingiz mumkin. Daraja «Barcha darslar»da oʻzgaradi, «Darajani tekshirish» "
           "esa — 10 ta vazifa — yuqoriga oʻtishga yordam beradi.")),
    _item("hero", "lessons",
          ("Начать с нуля", "Noldan boshlash"),
          ("Новый модуль «Первые шаги»: буквы и звуки, числа, цвета, «я, ты, он, она» — для тех, кто только "
           "начинает.",
           "Yangi «Birinchi qadamlar» moduli: harflar va tovushlar, sonlar, ranglar, «men, sen, u» — endi "
           "boshlayotganlar uchun.")),
]

# Детям 6–13: на «ты», мягко, без давления и соревнования.
KIDS_TITLE = {"ru": "Уроки стали короче и понятнее",
              "uz": "Darslar qisqaroq va tushunarliroq boʻldi"}

KIDS_ITEMS = [
    _item("book", "lessons",
          ("Короткие уроки", "Qisqa darslar"),
          ("Урок — это три части по 5 минут: сначала слова с озвучкой, потом фразы и диалог. Между частями можно "
           "отдохнуть.",
           "Dars — har biri 5 daqiqalik uch qism: avval ovozli soʻzlar, keyin iboralar va dialog. Qismlar orasida "
           "dam olsang boʻladi.")),
    _item("spark", "lessons",
          ("Если трудно", "Qiyin boʻlsa"),
          ("Нажми «Слишком сложно» — задания станут проще и появится подсказка.",
           "«Juda qiyin»ni bos — vazifalar osonroq boʻladi va yordam paydo boʻladi.")),
    _item("star", "word_sets",
          ("Наборы слов", "Soʻzlar toʻplamlari"),
          ("Числа, цвета, семья, еда и другие слова — выбирай набор и учи по 5 слов.",
           "Sonlar, ranglar, oila, ovqat va boshqa soʻzlar — toʻplamni tanla va 5 tadan oʻrgan.")),
    _item("hero", "all_lessons",  # модуль «Первые шаги» — в «Все уроки» (у детей — только детские уроки)
          ("Первые шаги", "Birinchi qadamlar"),
          ("Новый модуль для тех, кто только начинает: буквы, числа и цвета.",
           "Endi boshlayotganlar uchun yangi modul: harflar, sonlar va ranglar.")),
]

NOTES: list[dict[str, Any]] = [
    {"id": ADULT_ID, "slug": "s9-words", "title": TITLE, "items": ADULT_ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "s9-words"},
    {"id": KIDS_ID, "slug": "s9-words-kids", "title": KIDS_TITLE, "items": KIDS_ITEMS, "audience": "existing",
     "segments": {"age": ["kids"]}, "illustration": "s9-words-kids"},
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
    a, b = ADULT_ID, KIDS_ID
    # события публикации, которые ещё не ушли в шину, не отправляются (заметок больше нет)
    op.execute(sa.text(
        "DELETE FROM outbox WHERE published_at IS NULL AND event_type = :t "
        "AND envelope -> 'payload' ->> 'release_note_id' IN (:a, :b)"
    ).bindparams(t=rn.PUBLISHED_EVENT, a=str(a), b=str(b)))
    op.execute("ALTER TABLE release_notes DISABLE TRIGGER release_notes_guard")
    op.execute(sa.text("DELETE FROM release_note_views WHERE release_note_id IN (:a, :b)").bindparams(a=a, b=b))
    op.execute(sa.text("DELETE FROM release_notes WHERE id IN (:a, :b)").bindparams(a=a, b=b))
    op.execute("ALTER TABLE release_notes ENABLE TRIGGER release_notes_guard")
