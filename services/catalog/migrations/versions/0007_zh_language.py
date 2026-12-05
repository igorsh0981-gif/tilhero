"""спринт 10: китайский язык — письменность Hans, аудитории пары, язык zh и пара ru-zh (planned), пиньинь статей словаря

INTERNAL_API спринта 10 §1.1:
- `languages.script` — CHECK дополняется `Hans` (упрощённые иероглифы);
- `language_pairs.audiences` — JSONB-массив аудиторий (kids | teens | adults), NULL — всем (существующие пары — NULL);
- язык `zh` (Китайский, Hans, вариант zh-CN, озвучка — сервер tts: zh-CN, zh-CN-m; распознавания речи нет) и пара
  `ru-zh` — planned, без курса, аудитории teens и adults (К15: детям недоступна). Публикуются курс и пара миграцией
  сида 0008;
- `glossary_entries.pinyin` — пиньинь леммы статьи (статьи пары с изучаемым zh, из ключевых слов уроков и наборов).

Данные самодостаточны (не импортируют код сервиса), как 0002. Откат: пара и язык удаляются (если на язык не ссылаются
другие пары), столбцы — тоже, CHECK — прежний.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"

LANGUAGE = {
    "code": "zh", "name": {"ru": "Китайский", "uz": "Xitoy tili", "en": "Chinese"}, "script": "Hans",
    "variants": ["zh-CN"], "asr": None, "tts": {"provider": "server", "voices": ["zh-CN", "zh-CN-m"]},
    "limitations": "Проверка произношения — позже", "status": "active",
}
PAIR = {
    "pair_id": "ru-zh", "source": "ru", "target": "zh", "explanation_locales": ["ru"], "ui_locales": ["ru", "uz"],
    "title": {"ru": "Китайский (объяснения на русском)", "uz": "Xitoy tili (izohlar rus tilida)"},
    "status": "planned", "release_at": None, "course_id": None, "audiences": ["teens", "adults"],
}


def upgrade() -> None:
    op.drop_constraint("ck_languages_script", "languages", type_="check")
    op.create_check_constraint("ck_languages_script", "languages", "script IN ('Latn', 'Cyrl', 'Hans')")
    op.add_column("language_pairs", sa.Column("audiences", pg.JSONB(none_as_null=True)))
    op.create_check_constraint("ck_language_pairs_audiences", "language_pairs",
                               "audiences IS NULL OR jsonb_typeof(audiences) = 'array'")
    op.add_column("glossary_entries", sa.Column("pinyin", sa.String(240)))
    languages = sa.table(
        "languages",
        sa.column("code", sa.String), sa.column("name", pg.JSONB), sa.column("script", sa.String),
        sa.column("variants", pg.JSONB), sa.column("asr", pg.JSONB(none_as_null=True)),
        sa.column("tts", pg.JSONB(none_as_null=True)), sa.column("limitations", sa.Text),
        sa.column("status", sa.String), sa.column("updated_by", sa.String),
    )
    pairs = sa.table(
        "language_pairs",
        sa.column("pair_id", sa.String), sa.column("source", sa.String), sa.column("target", sa.String),
        sa.column("explanation_locales", pg.JSONB), sa.column("ui_locales", pg.JSONB), sa.column("title", pg.JSONB),
        sa.column("status", sa.String), sa.column("release_at", sa.String), sa.column("course_id", sa.String),
        sa.column("audiences", pg.JSONB(none_as_null=True)), sa.column("updated_by", sa.String),
    )
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM languages WHERE code = 'zh'")).first() is None:
        op.bulk_insert(languages, [{**LANGUAGE, "updated_by": SEED_ACTOR}])
    if conn.execute(sa.text("SELECT 1 FROM language_pairs WHERE pair_id = 'ru-zh'")).first() is None:
        op.bulk_insert(pairs, [{**PAIR, "updated_by": SEED_ACTOR}])
    else:  # пару могли завести в админке раньше миграции: аудитории — по контракту, статус и курс не трогаем
        conn.execute(sa.text("UPDATE language_pairs SET audiences = CAST(:a AS jsonb) WHERE pair_id = 'ru-zh'"),
                     {"a": '["teens", "adults"]'})


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM language_pairs WHERE pair_id = 'ru-zh'"))
    op.execute(sa.text("DELETE FROM languages WHERE code = 'zh' AND NOT EXISTS "
                       "(SELECT 1 FROM language_pairs WHERE source = 'zh' OR target = 'zh')"))
    op.drop_column("glossary_entries", "pinyin")
    op.drop_constraint("ck_language_pairs_audiences", "language_pairs", type_="check")
    op.drop_column("language_pairs", "audiences")
    op.drop_constraint("ck_languages_script", "languages", type_="check")
    op.create_check_constraint("ck_languages_script", "languages", "script IN ('Latn', 'Cyrl')")
