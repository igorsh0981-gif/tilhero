"""Релиз 11: «Что нового» об узбекском языке публикуется при выкладке (system:release)

CONVENTIONS «Что нового в каждом релизе», образец — 0013_release_10 (спринт 11, PLAN К12, INTERNAL_API §11):
`s11-uz` — опубликована, audience existing, сегмент age [teens, adults], на «вы», иллюстрация s11-uz: узбекский с нуля
до B1 короткими уроками, алфавит и звуки, которых нет в русском, ввод с кнопками oʻ gʻ ʼ, наборы слов по уровням и
темам, переключение трёх языков без потери прогресса. Детской заметки нет: курс узбекского — для 14+ (К11), детям
изменений нет (К12). Пункта про озвучку нет: голос узбекского включается отдельным шагом после выбора модели
владельцем (К6, К7, DEPLOYMENT §17), а опубликованная заметка не меняется.
Переход `languages` («Мои языки» в профиле, спринт 3) — переключение на узбекский; иллюстрация — каталог
packages/contracts/release-notes.json (спринт 11).

Вторая заметка релиза — проверка урока (по запросу ученика, поток R): в итогах видно каждое задание проверки — верно
или нет — и счёт; у ошибки — ответ ученика, верный ответ и правило урока; кнопка «Исправить ошибки» сразу повторяет
неверные задания. Изменение для всех языков и возрастов, поэтому две версии (CONVENTIONS §10): `s11-check` — 14+, на
«вы», и `s11-check-kids` — 6–13, на «ты», проще и короче; переход `lessons` («Уроки»), иллюстрация `s11-check` — одна
на обе (без надписей). Порядок вставки: заметки проверки, затем `s11-uz` — у 14+ при одинаковом времени публикации
первой показывается заметка о новом языке (лента — published_at, затем seq по убыванию).

Публикация, проверка и откат — как в 0013: та же схема `NoteContent`, outbox той же транзакции
(experience.release_note.published.v1 и admin.audit.recorded.v1), метка занята действующей заметкой — миграция падает.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-05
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

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")  # пространство id сида experience-config (0004)
ACTOR = rn.RELEASE_ACTOR
RELEASE = "11"
ADULT_ID = uuid.uuid5(SEED_NS, "release_note:s11-uz")
CHECK_ID = uuid.uuid5(SEED_NS, "release_note:s11-check")
CHECK_KIDS_ID = uuid.uuid5(SEED_NS, "release_note:s11-check-kids")
PUBLISH_REASON = "Релиз 11: публикация при выкладке"


def _item(icon: str, link: str, title: tuple[str, str], text: tuple[str, str]) -> dict[str, Any]:
    return {"title": {"ru": title[0], "uz": title[1]}, "text": {"ru": text[0], "uz": text[1]}, "link": link,
            "icon": icon}


TITLE = {"ru": "Новый язык — узбекский", "uz": "Yangi til — oʻzbek tili"}

# узбекский текст — латиница, oʻ / gʻ — U+02BB, тутук — U+02BC (канон К2); названия экранов — как в Mini App
# («Мои языки» — langs.title, «Повторение дня» — rv.title, язык — lang.uz)
ADULT_ITEMS = [
    _item("globe", "languages",
          ("Узбекский с нуля до B1", "Oʻzbek tili noldan B1 gacha"),
          ("66 коротких уроков: от алфавита и звуков до уровня B1. Выберите «Узбекский» в разделе «Мои языки».",
           "66 ta qisqa dars: alifbo va tovushlardan B1 darajasigacha. «Mening tillarim» boʻlimida «Oʻzbek "
           "tili»ni tanlang.")),
    _item("book", "lessons",
          ("Алфавит и звуки", "Alifbo va tovushlar"),
          ("Первый модуль — «Alifbo va tovushlar»: латиница и звуки, которых нет в русском, — oʻ, gʻ, q, x, h, ng.",
           "Birinchi modul — «Alifbo va tovushlar»: lotin yozuvi va rus tilida yoʻq tovushlar — oʻ, gʻ, q, x, h, "
           "ng.")),
    _item("chat", "review",
          ("Кнопки oʻ, gʻ и ʼ", "oʻ, gʻ va ʼ tugmalari"),
          ("Ответы пишите латиницей: кнопки под полем вставят oʻ, gʻ и ʼ, а апостроф с клавиатуры тоже засчитается.",
           "Javoblarni lotin yozuvida yozing: maydon ostidagi tugmalar oʻ, gʻ va ʼ belgilarini qoʻyadi, klaviaturadagi "
           "apostrof ham qabul qilinadi.")),
    _item("star", "word_sets",
          ("Слова A0–B1", "A0–B1 soʻzlari"),
          ("Больше 700 слов в наборах по уровням и темам. Учите по 5 или 10 — дальше они придут в «Повторение дня».",
           "Daraja va mavzular boʻyicha toʻplamlarda 700 dan ortiq soʻz. 5 yoki 10 tadan oʻrganing — keyin ular "
           "«Kunlik takrorlash»ga keladi.")),
    # «тилы» — через баланс, как в s10-zh («tillar» рядом с «tillari» читалось бы как «языки»)
    _item("spark", "languages",
          ("Три языка", "Uchta til"),
          ("Английский, китайский и узбекский можно учить по очереди: у каждого свой план и словарь, а серия и тилы — "
           "общие.",
           "Ingliz, xitoy va oʻzbek tillarini navbatma-navbat oʻrganish mumkin: har birining oʻz rejasi va lugʻati "
           "bor, seriya va tillar balansi esa umumiy.")),
]

# проверка урока (по запросу ученика): названия — как в Mini App («Итоги урока» — sm.cap.lesson; кнопка «Исправить
# ошибки» — поток R, та же подпись RU / UZ)
CHECK_TITLE = {"ru": "Проверка урока стала понятнее", "uz": "Dars tekshiruvi tushunarliroq boʻldi"}
CHECK_ITEMS = [
    _item("book", "lessons",
          ("Каждое задание и счёт", "Har bir topshiriq va hisob"),
          ("В итогах урока видно каждое задание проверки — верно или нет — и общий счёт.",
           "Dars yakunida tekshiruvdagi har bir topshiriq — toʻgʻri yoki notoʻgʻri — va umumiy hisob koʻrinadi.")),
    _item("star", "lessons",
          ("Разбор ошибки", "Xato tahlili"),
          ("У ошибки — ваш ответ, верный ответ и правило урока.",
           "Xato yonida — sizning javobingiz, toʻgʻri javob va dars qoidasi.")),
    _item("spark", "lessons",
          ("Исправить ошибки", "Xatolarni tuzatish"),
          ("Кнопка «Исправить ошибки» сразу повторит задания, где была ошибка.",
           "«Xatolarni tuzatish» tugmasi xato boʻlgan topshiriqlarni darhol takrorlaydi.")),
]
# детская версия (CONVENTIONS §8, §10): на «ты», проще и короче, без давления
CHECK_KIDS_TITLE = {"ru": "Проверка урока — понятнее", "uz": "Dars tekshiruvi — tushunarliroq"}
CHECK_KIDS_ITEMS = [
    _item("book", "lessons",
          ("Видно каждое задание", "Har bir topshiriq koʻrinadi"),
          ("В итогах урока видно, какие задания верно, а какие — нет.",
           "Dars yakunida qaysi topshiriq toʻgʻri, qaysi biri notoʻgʻri ekani koʻrinadi.")),
    _item("star", "lessons",
          ("Подсказка к ошибке", "Xatoga yordam"),
          ("Рядом — верный ответ и правило урока.",
           "Yonida — toʻgʻri javob va dars qoidasi.")),
    _item("spark", "lessons",
          ("Исправить ошибки", "Xatolarni tuzatish"),
          ("Нажми «Исправить ошибки» — и попробуй эти задания ещё раз.",
           "«Xatolarni tuzatish»ni bos — va bu topshiriqlarni yana bir bor urinib koʻr.")),
]

# порядок вставки = порядок seq: s11-uz — последней, у 14+ она первая (то же время публикации)
NOTES: list[dict[str, Any]] = [
    {"id": CHECK_ID, "slug": "s11-check", "title": CHECK_TITLE, "items": CHECK_ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "s11-check"},
    {"id": CHECK_KIDS_ID, "slug": "s11-check-kids", "title": CHECK_KIDS_TITLE, "items": CHECK_KIDS_ITEMS,
     "audience": "existing", "segments": {"age": ["kids"]}, "illustration": "s11-check"},
    {"id": ADULT_ID, "slug": "s11-uz", "title": TITLE, "items": ADULT_ITEMS, "audience": "existing",
     "segments": {"age": ["teens", "adults"]}, "illustration": "s11-uz"},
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
    for note, data in rows:  # метки всех заметок релиза — до первой записи (релиз публикуется целиком или никак)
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
    ids = [str(n["id"]) for n in NOTES]
    # события публикации, которые ещё не ушли в шину, не отправляются (заметок больше нет)
    op.execute(sa.text(
        "DELETE FROM outbox WHERE published_at IS NULL AND event_type = :t "
        "AND envelope -> 'payload' ->> 'release_note_id' IN (:a, :b, :c)"
    ).bindparams(t=rn.PUBLISHED_EVENT, a=ids[0], b=ids[1], c=ids[2]))
    op.execute("ALTER TABLE release_notes DISABLE TRIGGER release_notes_guard")
    for note_id in (n["id"] for n in NOTES):
        op.execute(sa.text("DELETE FROM release_note_views WHERE release_note_id = :a").bindparams(a=note_id))
        op.execute(sa.text("DELETE FROM release_notes WHERE id = :a").bindparams(a=note_id))
    op.execute("ALTER TABLE release_notes ENABLE TRIGGER release_notes_guard")
