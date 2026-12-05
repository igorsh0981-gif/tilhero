"""спринт 11: узбекский язык — язык uz (вариант uz-UZ, без голоса), пара ru-uz (локали контента RU, аудитории 14+),
озвучка английского — сервер tts

INTERNAL_API спринта 11 §3.1, Уточнения 1 и 4:
- язык `uz` (строка есть с 0002, `active`): `variants ["uz-UZ"]`, `tts null` (К7 по умолчанию: голос включает
  владелец в «Языках» после проверки модели), `asr null`, `limitations` «Озвучка — после выбора модели; проверки
  произношения нет». Строку, изменённую сотрудником (updated_by не системный сид), миграция не трогает, кроме
  `variants` (uz-UZ дописывается);
- пара `ru-uz`: `ui_locales ["ru"]` (К5: тексты контента курса — только на русском), `audiences ["teens", "adults"]`
  (К11), `explanation_locales ["ru"]`; статус остаётся planned, `course_id` — null (курс и публикацию даёт 0010).
  Пару уже правили в админке — меняются только `ui_locales` и `audiences` (как 0007 с ru-zh);
- язык `en`: `tts.provider` `device` → `server`, только если `tts` равен значению сида 0002 (с релиза 4.1 английский
  озвучивает tts; поле до спринта 11 никто не читал — теперь из него строится голос пары `voice` справочника).

DDL нет. Данные самодостаточны (не импортируют код сервиса), как 0002 и 0007. Откат возвращает значения 0002 там, где
строка равна значению этой миграции (пара ru-uz — `ui_locales ["ru","uz"]` и аудитории null — **только без курса**:
контент ru-uz с пустым UZ перестал бы проходить проверку; язык en — tts device).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"

UZ_LANGUAGE = {"variants": ["uz-UZ"], "tts": None, "asr": None,
               "limitations": "Озвучка — после выбора модели; проверки произношения нет"}
UZ_PAIR = {"pair_id": "ru-uz", "source": "ru", "target": "uz", "explanation_locales": ["ru"], "ui_locales": ["ru"],
           "title": {"ru": "Узбекский (объяснения на русском)", "uz": "Oʻzbek tili (izohlar rus tilida)"},
           "status": "planned", "release_at": None, "course_id": None, "audiences": ["teens", "adults"]}
EN_TTS_0002 = {"provider": "device", "voices": ["en-GB", "en-US"]}
EN_TTS = {"provider": "server", "voices": ["en-GB", "en-US"]}


def _j(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def upgrade() -> None:
    conn = op.get_bind()
    uz = conn.execute(sa.text("SELECT variants, updated_by FROM languages WHERE code = 'uz'")).first()
    if uz is None:
        conn.execute(sa.text(
            "INSERT INTO languages (code, name, script, variants, asr, tts, limitations, status, updated_by) VALUES "
            "('uz', CAST(:name AS jsonb), 'Latn', CAST(:variants AS jsonb), NULL, NULL, :lim, 'active', :by)"),
            {"name": _j({"ru": "Узбекский", "uz": "Oʻzbek tili", "en": "Uzbek"}),
             "variants": _j(UZ_LANGUAGE["variants"]), "lim": UZ_LANGUAGE["limitations"], "by": SEED_ACTOR})
    elif uz.updated_by == SEED_ACTOR:
        conn.execute(sa.text("UPDATE languages SET variants = CAST(:v AS jsonb), tts = NULL, asr = NULL, "
                             "limitations = :lim, updated_at = now() WHERE code = 'uz'"),
                     {"v": _j(UZ_LANGUAGE["variants"]), "lim": UZ_LANGUAGE["limitations"]})
    else:  # строку правил сотрудник: только вариант uz-UZ
        variants = list(uz.variants or [])
        if "uz-UZ" not in variants:
            conn.execute(sa.text("UPDATE languages SET variants = CAST(:v AS jsonb), updated_at = now() "
                                 "WHERE code = 'uz'"), {"v": _j(["uz-UZ", *variants])})

    pair = conn.execute(sa.text("SELECT updated_by FROM language_pairs WHERE pair_id = 'ru-uz'")).first()
    if pair is None:
        conn.execute(sa.text(
            "INSERT INTO language_pairs (pair_id, source, target, explanation_locales, ui_locales, title, status, "
            "release_at, course_id, audiences, updated_by) VALUES ('ru-uz', 'ru', 'uz', CAST(:el AS jsonb), "
            "CAST(:ul AS jsonb), CAST(:title AS jsonb), 'planned', NULL, NULL, CAST(:aud AS jsonb), :by)"),
            {"el": _j(UZ_PAIR["explanation_locales"]), "ul": _j(UZ_PAIR["ui_locales"]), "title": _j(UZ_PAIR["title"]),
             "aud": _j(UZ_PAIR["audiences"]), "by": SEED_ACTOR})
    elif pair.updated_by == SEED_ACTOR:
        conn.execute(sa.text("UPDATE language_pairs SET ui_locales = CAST(:ul AS jsonb), audiences = CAST(:aud AS "
                             "jsonb), explanation_locales = CAST(:el AS jsonb), updated_at = now() "
                             "WHERE pair_id = 'ru-uz'"),
                     {"ul": _j(UZ_PAIR["ui_locales"]), "aud": _j(UZ_PAIR["audiences"]),
                      "el": _j(UZ_PAIR["explanation_locales"])})
    else:  # пару правили в админке: только локали контента и аудитории (как 0007 с ru-zh)
        conn.execute(sa.text("UPDATE language_pairs SET ui_locales = CAST(:ul AS jsonb), audiences = CAST(:aud AS "
                             "jsonb), updated_at = now() WHERE pair_id = 'ru-uz'"),
                     {"ul": _j(UZ_PAIR["ui_locales"]), "aud": _j(UZ_PAIR["audiences"])})

    conn.execute(sa.text("UPDATE languages SET tts = CAST(:new AS jsonb), updated_at = now() "
                         "WHERE code = 'en' AND tts = CAST(:old AS jsonb)"),
                 {"new": _j(EN_TTS), "old": _j(EN_TTS_0002)})


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE languages SET tts = CAST(:old AS jsonb), updated_at = now() "
                         "WHERE code = 'en' AND tts = CAST(:new AS jsonb)"),
                 {"new": _j(EN_TTS), "old": _j(EN_TTS_0002)})
    conn.execute(sa.text("UPDATE language_pairs SET ui_locales = CAST(:ul AS jsonb), audiences = NULL, "
                         "updated_at = now() WHERE pair_id = 'ru-uz' AND course_id IS NULL "
                         "AND ui_locales = CAST(:cur AS jsonb)"),
                 {"ul": _j(["ru", "uz"]), "cur": _j(UZ_PAIR["ui_locales"])})
    conn.execute(sa.text("UPDATE languages SET variants = '[]'::jsonb, limitations = NULL, updated_at = now() "
                         "WHERE code = 'uz' AND updated_by = :by AND (tts IS NULL OR tts = 'null'::jsonb) "
                         "AND limitations = :lim"),
                 {"by": SEED_ACTOR, "lim": UZ_LANGUAGE["limitations"]})
