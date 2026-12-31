# ruff: noqa: S608 — QA-скрипт dev-стенда: psql (SQL только из ключей/UUID сценария, проверенных регуляркой, и констант)
"""Сквозной сценарий спринта 11 TilHero «Узбекский язык» (пара ru-uz, курс uz-core A0–B1, три языка) через публичные
API — как Mini App (telegram-bff) и браузер admin-web (admin-bff).

Предусловие: `infra/e2e/run_local.sh uz` (сброс учёток admin-identity + up + этот сценарий; ИИ, речь и озвучка — fake:
tts на стенде — движок uz fake с TTS_UZ_ENABLED=true и временным постоянным хранилищем, проверка текста — настоящая).
Отдельно, на уже поднятом стенде со свежим bootstrap-сотрудником:
    uv run python infra/e2e/scenario_uz.py [--admin-bff http://127.0.0.1:8002] [--bff http://127.0.0.1:8001] [-v]
    uv run python infra/e2e/scenario_uz.py --cleanup   # только уборка остатков прерванного прогона

Что проверяется (docs/sprint11/PLAN.md, INTERNAL_API §13): «Мои языки» с тремя парами взрослого и ребёнка (AT-131),
онбординг → узбекский «С нуля» → план с «Alifbo va tovushlar» (AT-131), короткий урок узбекского без шагов «на слух»
(голоса пары нет, К7) с вводом и разными апострофами (AT-133, AT-134), UZ-интерфейс + ru-uz — контент по-русски
(AT-135), кириллица в свободном ответе — 422, переключение английский ↔ китайский ↔ узбекский (AT-132), наборы A0–B1,
«Учить 5» и «Повторение» с вводом и «почти» без апострофа (AT-137, AT-134), «Проверить уровень» и диагностика ru-uz
(AT-138), ИИ: агенты *_uz и без опубликованного агента — варианты (AT-139), голос включается рычагом «Языки» →
шаги «на слух» и озвучка uz-UZ (AT-136, К7), дуэли / уроки вдвоём / медиа / чтение недоступны, дети узбекский не видят,
«Что нового» s11-uz (AT-143), админка: язык uz, пара ru-uz, проверки UZ_APOSTROPHE / UZ_SCRIPT / LOCALE_NOT_ALLOWED,
защита ui_locales пары с курсом (AT-140, AT-141).
Число уроков, наборов, слов и сценариев не зашито — сверяется с каталогом в БД.

Доменные сервисы напрямую не вызываются; прямой доступ к БД (psql) — только чтение того, чего нет в API (сид catalog,
ключи заданий и тела версий контента сессии, банк теста диагностики с ключами, outbox, usage ai-gateway, версии агентов,
план сессии урока — есть ли шаги «на слух»).
ТЕСТОВЫЕ ИЗМЕНЕНИЯ БД (только dev-стенд, только свои ученики, как в scenario_zh):
  * «прошло 4 дня» — сроки карточек своего ученика и его прошлые сессии повторения сдвигаются в прошлое;
  * AT-139 «без агента — варианты»: на время шага у `conversation_partner_uz` снимается опубликованная версия
    (стенд публикует черновики сида после золотых тестов на fake) и в finally возвращается;
  * рычаг голоса (шаг U15): справочник пар memory (`memory.catalog_pairs`) помечается устаревшим, чтобы новый голос
    дошёл до «Повторения» без ожидания 5 мин (WORD_SETS_MAX_AGE_SECONDS) — так же, как это делает публикация курса.
Что сценарий меняет в общем стенде и как возвращает: версия агента (см. выше); голос языка uz в «Языках» (через
admin-bff на время шага, в finally — прежнее значение); черновик урока узбекского (сухая проверка с ошибками) — тело
черновика в finally возвращается к опубликованному. Остатки прерванного прогона — U00 / `--cleanup` по
`.dev/e2e/uz-restore.json`.

Печатает PASS/FAIL/SKIP по шагам и «Итого: N/M PASS»; код выхода 1, если хоть один шаг упал. Шаги после сбоя
критичного шага — SKIP.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import secrets
import string
import sys
import time
import traceback
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenario as s1  # ученики (telegram-bff), онбординг, psql
import scenario_admin as s2  # браузер admin-web, TOTP, step-up
import scenario_content as s3  # прогрев admin-identity, psql-помощники, банк диагностики
import scenario_lessons as s4  # шаги урока, ролевая ситуация, ответы ученику (LEARNER_BODIES)
import scenario_memory as s5  # «Повторение», словарь, сдвиг времени
import scenario_words as s9  # «Все уроки», ключи контрольных заданий, «Проверить уровень»
import scenario_zh as s10  # «Мои языки», смена пары, наборы, outbox, usage ИИ

from tilhero_common import uz as uzt  # канон апострофов, ключ сравнения, письмо — тот же модуль, что у сервисов

try:  # тот же классификатор, что у провайдера fake для conversation_partner_uz — сценарий предсказывает намерение
    from tilhero_ai_gateway.providers.fake import classify_intent_uz as fake_intent_uz
except ImportError:  # pragma: no cover — только вне workspace
    fake_intent_uz = None

check, expect, wait_for = s1.check, s1.expect, s1.wait_for
StepFailed, StepSkipped = s1.StepFailed, s1.StepSkipped
Staff = s2.Staff
idem = s2.idem
need, pj, safe_key = s3.need, s3.pj, s3.safe_key
languages, set_pair, catalog_pairs = s10.languages, s10.set_pair, s10.catalog_pairs
published_word_sets, word_set_payload, course_lessons = s10.published_word_sets, s10.word_set_payload, s10.course_lessons
leaks, overview, cards_by_pair, outbox_rows = s10.leaks, s10.overview, s10.cards_by_pair, s10.outbox_rows

TG_BFF = s2.TG_BFF
LESSONS, MEMORY = s4.LESSONS, s5.MEMORY
TTS = os.environ.get("E2E_TTS", "http://127.0.0.1:8115")
EN, ZH, UZ = "ru-en", "ru-zh", "ru-uz"
EN_COURSE, ZH_COURSE, UZ_COURSE = "en-core", "zh-core", "uz-core"
UZ_FIRST_MODULE = "uz-m0-alifbo"
EN_SET = s9.VERBS  # «Глаголы: первые слова» (A0, все аудитории)
UZ_BANDS = ("A0", "A1", "A2", "B1")
PARTS = ["words", "phrases", "dialogue"]
UZ_VOICES = {"uz-UZ", "uz-UZ-m"}
UZ_AGENTS = ("teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz")
SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"  # ai-gateway SEED_ACTOR_ID (автор сида, системный)
# задания «Повторения» узбекского — английский путь (К4): + сборка фразы у карточек-фраз; hanzi / pinyin — нет
UZ_REVIEW_TYPES = {"intro", "meaning_choice", "listen_choice", "typed", "cloze", "error_fix", "assemble"}
TYPED = {"typed", "cloze", "error_fix"}
FEATURES = ("duels", "pair_lessons", "media", "reading", "pronunciation")
RESTORE_FILE = s1.E2E_DIR / "uz-restore.json"
# «Что нового» s11 (experience-config 0014): id — uuid5 сида experience-config
SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")
NOTE_UZ = str(uuid.uuid5(SEED_NS, "release_note:s11-uz"))
# вторая заметка релиза 11 — проверка урока (по запросу ученика): 14+ и детская, иллюстрация одна
NOTE_CHECK = str(uuid.uuid5(SEED_NS, "release_note:s11-check"))
NOTE_CHECK_KIDS = str(uuid.uuid5(SEED_NS, "release_note:s11-check-kids"))
# релиз 11.1 (experience-config 0015): узбекский зазвучал — только 14+, переход «Уроки»
NOTE_VOICE = str(uuid.uuid5(SEED_NS, "release_note:s11-voice"))
# 31.12.2026 (experience-config 0016): «Итоги 2026 года» — 14+ и детская, переход «Итоги года»
NOTE_YEAR = str(uuid.uuid5(SEED_NS, "release_note:y2026"))
NOTE_YEAR_KIDS = str(uuid.uuid5(SEED_NS, "release_note:y2026-kids"))
# миграции спринта 11, релиза 11.1 и итогов года (голова alembic каждого сервиса; новые миграции — только новые номера)
HEADS = {"catalog": "0010", "diagnostics": "0005", "ai_gateway": "0011", "memory": "0003", "learning_plan": "0009",
         "gamification": "0005", "lessons": "0005", "experience_config": "0016"}
# сбой ИИ / без агента — реплики персонажа по-узбекски (lessons domain/flow.py, INTERNAL_API §4.1)
LETS_CHOOSE_UZ = "Keling, javoblardan birini tanlaymiz."

CYR = re.compile(r"[А-Яа-яЁё]")
APOS = re.compile("[ʻʼ]")


# =============================================================================================== помощники


def is_uz(text: Any) -> bool:
    """Текст изучаемого языка: узбекская латиница (есть латинская буква, нет кириллицы, иероглифов и чужих букв)."""
    return (isinstance(text, str) and bool(text.strip()) and re.search(r"[A-Za-z]", text) is not None
            and uzt.script_issue(text) is None)


def is_canon(text: Any) -> bool:
    """В каноне апострофов (К2): ʻ — только после o/g, нет ' ‘ ’ ` ´ (ʼ после o/g — предупреждение, не ошибка)."""
    return isinstance(text, str) and not uzt.apostrophe_issues(text).errors


def variant(text: str) -> str:
    """Как набрал бы ученик на «чужой» клавиатуре: ʻ → ASCII ', ʼ → ’, ВЕРХНИЙ регистр (AT-134)."""
    return text.replace("ʻ", "'").replace("ʼ", "’").upper()


def no_apostrophes(text: str) -> str:
    return text.replace("ʻ", "").replace("ʼ", "")


def speak(u: s1.U, text: str, variant_: str = "uz-UZ", status: int = 200) -> httpx.Response:
    sp = u.req("POST", "/v1/speech", json={"text": text, "variant": variant_})
    if status == 200:
        check(sp.status_code == 200 and sp.headers.get("content-type", "").startswith("audio/mpeg") and sp.content,
              f"озвучка «{text}» ({variant_}): {sp.status_code} {sp.headers.get('content-type')} {sp.text[:200]}")
    else:
        check(sp.status_code == status and sp.json().get("code") == "TEXT_INVALID",
              f"озвучка «{text}» ({variant_}) — ожидали {status} TEXT_INVALID: {sp.status_code} {sp.text[:200]}")
    return sp


def tts_voices() -> dict[str, Any]:
    r = httpx.get(f"{TTS}/health/voices", timeout=5)
    check(r.status_code == 200, f"tts /health/voices: {r.status_code} {r.text[:200]}")
    return r.json()


def rollout(agent: str) -> int | None:
    check(agent in UZ_AGENTS, agent)
    v = s1._psql(f"SELECT published_version FROM ai_gateway.agent_rollout WHERE agent_id = '{agent}'")
    return int(v) if v else None


def uz_language_tts() -> Any:
    return pj("SELECT tts FROM catalog.languages WHERE code = 'uz'")


def save_restore(**values: Any) -> None:
    data = json.loads(RESTORE_FILE.read_text()) if RESTORE_FILE.exists() else {}
    for k, v in values.items():
        data.setdefault(k, {}).update(v)
    RESTORE_FILE.write_text(json.dumps(data))


def restore(reason: str) -> list[str]:
    """Остаток прерванного шага: опубликованная версия агента *_uz, голос языка uz (по .dev/e2e/uz-restore.json)."""
    done: list[str] = []
    if not RESTORE_FILE.exists():
        return done
    data = json.loads(RESTORE_FILE.read_text())
    for agent, v in (data.get("agent_rollout") or {}).items():
        check(agent in UZ_AGENTS and isinstance(v, int), f"файл восстановления: {agent} {v}")
        if rollout(agent) is None:
            s1._psql(f"UPDATE ai_gateway.agent_rollout SET published_version = {int(v)} "
                     f"WHERE agent_id = '{agent}' AND published_version IS NULL RETURNING agent_id")
            done.append(f"{agent}: снова опубликована v{v} ({reason})")
    lang = data.get("language_uz") or {}
    if "tts" in lang and uz_language_tts() != lang["tts"]:
        orig = lang["tts"]
        value = "NULL" if orig is None else f"'{json.dumps(orig)}'::jsonb"
        check(orig is None or (isinstance(orig, dict) and set(orig) == {"provider", "voices"}), f"tts: {orig}")
        s1._psql(f"UPDATE catalog.languages SET tts = {value} WHERE code = 'uz' RETURNING code")
        done.append(f"голос языка uz возвращён: {orig} ({reason})")
    RESTORE_FILE.unlink(missing_ok=True)
    return done


def cleanup_leftovers() -> list[str]:
    if s1._psql("SELECT to_regclass('ai_gateway.agent_rollout') IS NOT NULL") != "t":
        return []
    return restore("уборка после прерванного прогона")


def note_of(u: s1.U, note_id: str) -> dict[str, Any] | None:
    return next((x for x in u.ok("GET", "/v1/news", params={"limit": 50})["items"] if x["release_note_id"] == note_id),
                None)


def plan_has_listen(sid: str) -> bool:
    """Шаги «на слух» в плане сессии урока (lessons.sessions.plan, без ключей) — К7: только при голосе пары server."""
    return s1._psql(f"SELECT plan::text LIKE '%listen_choice%' FROM lessons.sessions "
                    f"WHERE session_id = '{s1.uid(sid)}'") == "t"


def uz_voice_of(u: s1.U) -> Any:
    return next(x for x in languages(u)["pairs"] if x["pair_id"] == UZ).get("voice")


def wait_no_voice(u: s1.U) -> None:
    """Кеши справочника пар (telegram-bff PAIRS_CACHE_SECONDS, lessons PAIRS_CACHE_TTL_SECONDS — 60 с) после возврата
    голоса uz (шаг U14 этого или прерванного прошлого прогона) — до `voice: null` в «Мои языки»."""
    wait_for(lambda: uz_voice_of(u) is None or None, 90, interval=3.0, what="«Мои языки»: голос ru-uz снова null")


def lesson_session(u: s1.U, lid: str, *, listen: bool) -> str:
    """Сессия урока узбекского с шагами «на слух» (listen) или без них: кеш справочника пар lessons (≤ 60 с) после
    смены голоса — сессия с другим планом отменяется и создаётся снова."""
    def attempt() -> str | None:
        s = u.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
        if plan_has_listen(s["session_id"]) == listen:
            return str(s["session_id"])
        u.ok("POST", f"/v1/sessions/{s['session_id']}/cancel")
        return None
    return str(wait_for(attempt, 90, interval=5.0, what=f"урок узбекского {'с шагами' if listen else 'без шагов'} "
                                                       "«на слух»"))


def check_uz_item(item: dict[str, Any], *, voice: bool) -> None:
    """Задание узбекского (bff.ts «Спринт 11 · поток C»): lang uz, текст изучаемого языка — латиница в каноне, ключа
    ответа нет, полей пиньиня нет; без голоса пары — ни одного задания «на слух» (К7)."""
    typ = item["item_type"]
    check(item.get("lang") == "uz", f"{item['item_id']} ({typ}): lang {item.get('lang')!r}")
    check(not set(item) & {"answer", "correct", "tokens", "ref"}, f"{item['item_id']}: ключ ответа в задании {set(item)}")
    check(not any(k in item for k in ("prompt_pinyin", "options_pinyin")) or (item.get("prompt_pinyin") is None
                                                                             and item.get("options_pinyin") is None),
          f"{item['item_id']}: пиньинь у узбекского {item}")
    check(voice or typ != "listen_choice", f"«на слух» без голоса пары (К7): {item['item_id']}")
    if typ in ("en_choice", "listen_choice", "assemble"):
        check(all(is_uz(o) and is_canon(o) for o in item["options"]), f"{typ}: варианты {item['options']}")
    if typ in ("meaning_choice", "gap_fill") and item.get("prompt_en"):
        check(is_uz(item["prompt_en"].replace("___", "x")) and is_canon(item["prompt_en"]),
              f"{typ}: текст задания «{item['prompt_en']}»")
    if typ == "listen_choice":
        check(is_uz(item.get("speech_text")), f"listen_choice: {item}")


def gap_text(item: dict[str, Any], lesson: dict[str, Any]) -> str:
    """Слово пропуска короткого урока — по примеру урока (точное слово, Уточнение 3)."""
    m = s4.MICRO_ITEM_ID.fullmatch(str(item["item_id"]))
    check(m is not None and m.group(4), f"пропуск: {item['item_id']}")
    assert m is not None
    en = str((lesson.get("examples") or [])[int(m.group(4)) - 1]["en"])
    pre, _, suf = str(item["prompt_en"]).partition("___")
    check(en.startswith(pre) and en.endswith(suf), f"пропуск «{item['prompt_en']}» не из примера «{en}»")
    return en[len(pre):len(en) - len(suf)]


def uz_walk(u: s1.U, sid: str, step: dict[str, Any], content: dict[str, Any], keys: dict[str, list[dict[str, Any]]],
            *, stop: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Урок «как ученик» до stop(шаг): задания — верно, ролевая игра — вариантами к успеху, открытое — «не знаю»."""
    return s9.walk(u, sid, step, content, keys, stop=stop)


def first_uz_lesson_with_scenario(c: s2.Ctx, exclude: set[str]) -> str:
    lessons = c.data["uz_lessons"]
    for lid in c.data["uz_order"]:
        if lid not in exclude and lessons[lid].get("scenario_id") and lessons[lid]["level"] in ("A0", "A1"):
            return lid
    raise StepFailed("в курсе uz-core нет урока A0–A1 со сценарием")


# =============================================================================================== шаги


def s_stand(c: s2.Ctx) -> None:
    for name, url in [("lessons", f"{LESSONS}/health/ready"), ("memory", f"{MEMORY}/health/ready"),
                      ("catalog", f"{s3.CATALOG}/health/ready"), ("learning-plan", f"{s1.LEARNING_PLAN}/health/ready"),
                      ("assessment", f"{s4.ASSESSMENT}/health/ready"), ("ai-gateway", f"{s4.AI_GATEWAY}/health/ready"),
                      ("tts", f"{TTS}/health/ready"), ("diagnostics", "http://127.0.0.1:8111/health/ready"),
                      ("experience-config", f"{s1.EXPERIENCE}/health/ready"), ("admin-bff", f"{c.bff}/health/ready"),
                      ("telegram-bff", f"{TG_BFF}/health/ready")]:
        r = httpx.get(url, timeout=5)
        check(r.status_code == 200, f"{name} не ready: {r.status_code} {r.text[:200]}")
    heads = {s: s1._psql(f"SELECT version_num FROM {s}.alembic_version") for s in HEADS}
    check(heads == HEADS, f"миграции спринта 11: {heads} (ожидали {HEADS})")
    for line in cleanup_leftovers():
        print(f"      уборка: {line}", flush=True)
    # tts на стенде: движок uz fake, включён, постоянное хранилище — временный каталог (окружение процесса стенда)
    try:
        pid = int((s1.ROOT / ".dev" / "run" / "tts.pid").read_text().strip())
        raw = Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace")
        env = dict(kv.split("=", 1) for kv in raw.split("\x00") if "=" in kv)
        check(env.get("TTS_UZ_ENABLED") == "true" and env.get("TTS_UZ_ENGINE") == "fake"
              and env.get("TTS_UZ_STORE_DIR"), f"tts: TTS_UZ_ENABLED={env.get('TTS_UZ_ENABLED')!r} "
              f"TTS_UZ_ENGINE={env.get('TTS_UZ_ENGINE')!r} TTS_UZ_STORE_DIR={env.get('TTS_UZ_STORE_DIR')!r}")
    except (OSError, ValueError):
        print("      окружение tts не читается (/proc) — TTS_UZ_* не сверены", flush=True)
    hv = tts_voices()
    check(hv.get("en") == "ok" and hv.get("uz") == "ok" and (hv.get("uz_store") or {}).get("state") == "ok",
          f"tts /health/voices: {hv}")
    # маршруты спринтов 10–11 есть (без сессии — 401, а не 404)
    missing = []
    for method, path in (("GET", "/v1/languages"), ("PUT", "/v1/languages/active"), ("POST", "/v1/speech")):
        r = httpx.request(method, f"{TG_BFF}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"telegram-bff {method} {path} → {r.status_code}")
    for path in ("/admin/v1/languages", "/admin/v1/language-pairs"):
        r = httpx.get(f"{c.bff}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"admin-bff GET {path} → {r.status_code}")
    check(not missing, f"маршруты не готовы: {missing}")
    # сид узбекского (catalog 0009–0010): пара ru-uz опубликована с курсом, аудиториями и локалью контента RU (К5)
    pairs = pj("SELECT coalesce(json_object_agg(pair_id, json_build_object('status', status, 'course_id', course_id, "
               "'audiences', audiences, 'target', target, 'ui_locales', ui_locales)), '{}') "
               "FROM catalog.language_pairs") or {}
    uz = pairs.get(UZ) or {}
    check(uz.get("status") == "published" and uz.get("course_id") == UZ_COURSE and uz.get("target") == "uz"
          and uz.get("audiences") == ["teens", "adults"] and uz.get("ui_locales") == ["ru"], f"пара ru-uz: {uz}")
    check((pairs.get(EN) or {}).get("ui_locales") == ["ru", "uz"] and (pairs.get(ZH) or {}).get("status") == "published",
          f"пары ru-en / ru-zh: {pairs.get(EN)} {pairs.get(ZH)}")
    check(uz_language_tts() is None, f"голос языка uz по умолчанию должен быть не задан (К7): {uz_language_tts()}")
    course = s3.published("course").get(UZ_COURSE) or {}
    modules = s3.published("module")
    lessons = s3.published("lesson")
    check(course.get("pair_id") == UZ and course.get("level_start") == "A0" and course.get("level_end") == "B1"
          and (course.get("module_ids") or [None])[0] == UZ_FIRST_MODULE and not course.get("level_labels"),
          f"курс uz-core: {json.dumps({k: course.get(k) for k in ('pair_id', 'level_start', 'level_end', 'level_labels')}, ensure_ascii=False)}")
    m0 = modules.get(UZ_FIRST_MODULE) or {}
    check("Alifbo va tovushlar" in str((m0.get("title") or {}).get("ru")), f"модуль A0: {m0.get('title')}")
    order = course_lessons(course, modules)
    uz_lessons = {lid: lessons[lid] for lid in order if lid in lessons}
    check(order and len(uz_lessons) == len(order) and all(lid.startswith("uz-l-") for lid in order)
          and all(les["audience"] == ["teens", "adults"] and les["level"] in UZ_BANDS for les in uz_lessons.values()),
          f"уроки uz-core: {len(uz_lessons)} из {len(order)}")
    m0_ids = m0.get("lesson_ids") or []
    check(m0_ids and all(uz_lessons[x]["level"] == "A0" for x in m0_ids), f"модуль «Alifbo va tovushlar»: {m0_ids}")
    sets = published_word_sets(UZ_COURSE)
    check(sets and all(k.startswith("uz-ws-") and v["level"] in UZ_BANDS and v["audience"] == ["teens", "adults"]
                       for k, v in sets.items()) and {v["category"] for v in sets.values()} == {"pos", "topic"},
          f"наборы uz-core: {len(sets)}")
    uz_scen = {k: v for k, v in s3.published("scenario").items() if v.get("pair_id") == UZ}
    check(uz_scen and all(k.startswith("uz-sc-") for k in uz_scen), f"сценарии ru-uz: {sorted(uz_scen)[:5]}")
    dx = pj("SELECT coalesce(json_agg(json_build_object('test_id', test_id, 'version', version, 'audience', audience, "
            "'status', status)), '[]') FROM diagnostics.tests WHERE pair_id = 'ru-uz'") or []
    c.data["uz_dx"] = any(t["test_id"] == "dx-uz-adult" and t["status"] == "published" for t in dx)
    if not c.data["uz_dx"]:
        print(f"      тест dx-uz-adult не опубликован (банк U4?): {dx} — шаг диагностики будет SKIP", flush=True)
    c.data.update(uz_course=course, uz_lessons=uz_lessons, uz_order=order, uz_m0=m0_ids, uz_sets=sets,
                  uz_scenarios=uz_scen)
    c.data["dlq_before"] = s1.dlq_counts()
    c.data["policy"] = expect(httpx.get(f"{TG_BFF}/v1/legal/policy", params={"lang": "ru"}), 200)
    c.lc.data["policy"] = c.data["policy"]
    words = sum(int(v["words"]) for v in sets.values())
    print(f"      курс {UZ_COURSE}: модулей {len(course['module_ids'])}, уроков {len(order)} "
          f"({dict(Counter(v['level'] for v in uz_lessons.values()))}); наборов {len(sets)} ({words} слов); "
          f"сценариев {len(uz_scen)}; тесты ru-uz {[t['test_id'] for t in dx]}; tts {hv.get('uz_store')}", flush=True)


def s_staff(c: s2.Ctx) -> None:
    s3.warm_admin_identity(c)
    root = Staff(c.browser("root"), s2.BOOT_EMAIL, s2.BOOT_PASSWORD, display_name="Администратор")
    c.staff["root"] = root
    c.remember("пароль bootstrap", s2.BOOT_PASSWORD)
    r = root.browser.post("/admin/v1/auth/login", {"email": s2.BOOT_EMAIL, "password": s2.BOOT_PASSWORD})
    if r.status_code == 401:
        raise StepFailed("bootstrap-учётка уже использована — запускайте `run_local.sh uz` (сбрасывает учётки "
                         "admin-identity)")
    me = s2.login(c, root, expect_next=["password_change", "mfa_enroll", "done"])
    check(me["staff"]["role"] == "super_admin"
          and {"content.read", "content.edit", "ai.read", "lang.manage"} <= set(me["permissions"]), me["staff"])


def s_learners(c: s2.Ctx) -> None:
    lc = c.lc
    z = lc.data["zone_day"]
    # A — онбординг с узбекским «С нуля»; E — английский ↔ китайский ↔ узбекский; L — «Проверить уровень»;
    # D — диагностика ru-uz; R — ИИ в ролевой игре; K — UZ-интерфейс (К5); V — голос пары; P — родитель + ребёнок 10–13
    a = lc.user("A", "Азиз")
    s1.onboard(a, zone=z, complete=False)
    for role, name in (("E", "Эльдор"), ("L", "Лола"), ("D", "Дильноза"), ("R", "Рустам"), ("K", "Камола"),
                       ("V", "Восит"), ("P", "Парвина")):
        s1.onboard(lc.user(role, name), zone=z)
    k = lc.users["K"]
    check(k.ok("PATCH", "/v1/profile/settings", json={"locale": "uz"})["account"]["locale"] == "uz", "K: локаль uz")
    p = lc.users["P"]
    kid = p.ok("POST", "/v1/learners", 201, json={"display_name": f"Камрон {c.tag}K", "age_band": "10-13"}, idem=True)
    c.data["kid"] = kid["learner_id"]
    c.data["marker"] = f"Uz{c.tag}x"
    p.switch(kid["learner_id"])
    try:
        check(p.session["learner"]["kind"] == "child", p.session["learner"])
        s1.plan_patch(p, {"goal": "study", "level_self": "zero", "schedule": {
            "preset": "daily", "preferred_time": "17:00", "duration_min": 15, "reminders_enabled": False,
            "timezone": z}})
        p.ok("POST", "/v1/plan/onboarding/complete")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-131 «Мои языки»: три пары у взрослого, ребёнок


def s_languages(c: s2.Ctx) -> None:
    e, p = c.lc.users["E"], c.lc.users["P"]
    pairs = catalog_pairs()
    wait_no_voice(e)
    ml = languages(e)
    got = {x["pair_id"]: x for x in ml["pairs"]}
    want = {k for k, v in pairs.items() if v["status"] != "archived" and (v["audiences"] is None or "adults" in v["audiences"])}
    check(ml["active_pair_id"] == EN and set(got) == want, f"«Мои языки» взрослого: active {ml['active_pair_id']}, "
          f"пары {sorted(got)} (ожидали {sorted(want)})")
    live = sorted(k for k, x in got.items() if x["available"])
    check(live == sorted([EN, ZH, UZ]) and ml["pairs"][0]["pair_id"] == EN,
          f"доступные пары: {live}; порядок {[x['pair_id'] for x in ml['pairs']]}")
    uz, en = got[UZ], got[EN]
    check(uz["status"] == "published" and uz["target"] == "uz" and uz["title"]["ru"] and uz["title"]["uz"]
          and not uz.get("level_labels") and all(uz["features"][f] is False for f in FEATURES)
          and uz.get("voice") is None, f"ru-uz в «Мои языки» (голоса нет — К7): {json.dumps(uz, ensure_ascii=False)[:400]}")
    check(en.get("voice") in ("server", None) and all(en["features"][f] is True for f in FEATURES),
          f"ru-en в «Мои языки»: {json.dumps(en, ensure_ascii=False)[:300]}")
    check(en.get("voice") == "server", f"голос ru-en — server (catalog 0009: en.tts.provider device → server): {en.get('voice')}")
    check(all(x["available"] is False for k, x in got.items() if pairs[k]["status"] != "published"), "«скоро» доступны")
    # ребёнок 10–13: ru-uz не видит, сменить на неё нельзя (ни из «Мои языки», ни правкой плана)
    p.switch(c.data["kid"])
    try:
        mk = languages(p)
        kp = {x["pair_id"] for x in mk["pairs"]}
        check(mk["active_pair_id"] == EN and UZ not in kp and ZH not in kp and EN in kp, f"«Мои языки» ребёнка: {sorted(kp)}")
        body = p.ok("PUT", "/v1/languages/active", 409, "PAIR_NOT_AVAILABLE", json={"pair_id": UZ})
        check((body.get("details") or {}).get("pair_id") == UZ, f"PAIR_NOT_AVAILABLE ребёнку: {body}")
        s1.plan_patch(p, {"course_pair": UZ}, 409, "PAIR_NOT_AVAILABLE")
        check(p.ok("GET", "/v1/plan")["course_pair"] == EN, "план ребёнка сменил пару")
        check(not any(str(x["set_id"]).startswith("uz-ws-") for x in s9.ws_list(p)), "ребёнку видны наборы узбекского")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-131 онбординг → узбекский «С нуля»


def s_onboarding_uz(c: s2.Ctx) -> None:
    a = c.lc.users["A"]
    m0, lessons, order = c.data["uz_m0"], c.data["uz_lessons"], c.data["uz_order"]
    check(a.ok("GET", "/v1/plan")["course_pair"] == EN, "план до выбора языка — не ru-en")
    plan = s1.plan_patch(a, {"course_pair": UZ})
    check(plan["course_pair"] == UZ, f"«Какой язык учим?» → узбекский: {plan['course_pair']}")
    s1.plan_patch(a, {"level_self": "zero"})
    done = a.ok("POST", "/v1/plan/onboarding/complete")
    check(done["onboarding_completed_at"] and done["course_pair"] == UZ, f"онбординг: {done.get('course_pair')}")
    check(languages(a)["active_pair_id"] == UZ, "активная пара после онбординга")
    t = a.ok("GET", "/v1/plan/trajectory")
    nxt = t["next"]
    check(nxt and nxt["lesson_id"] == m0[0] and nxt["module_id"] == UZ_FIRST_MODULE and nxt["level"] == "A0"
          and nxt["explanation"]["ru"] and t["basis"]["diagnostic_result_id"] is None,
          f"план узбекского «С нуля»: next {nxt and (nxt['lesson_id'], nxt['module_id'], nxt['level'])}")
    check([x["lesson_id"] for x in t["mandatory"][:len(m0)]] == m0,
          f"план начинается с «Alifbo va tovushlar»: {[x['lesson_id'] for x in t['mandatory'][:len(m0)]]}")
    check(all(x["lesson_id"] in lessons for x in t["mandatory"] + t.get("optional", [])), "в плане — уроки не из uz-core")
    tr = s9.tree(a)
    check(tr["pair_id"] == UZ and tr["course_id"] == UZ_COURSE and tr["working_band"] == "A0"
          and tr["working_source"] == "onboarding" and not tr.get("level_labels"),
          f"«Все уроки» узбекского: {tr['pair_id']} {tr['course_id']} {tr['working_band']} {tr['working_source']}")
    bands = [lv["band"] for lv in tr["levels"]]
    les = s9.tree_lessons(tr)
    check(bands == list(UZ_BANDS), f"уровни узбекского: {bands}")
    check({x["lesson_id"] for x in les} == set(order) and sum(1 for x in les if x["status"] == "next") == 1,
          f"«Все уроки» узбекского: {len(les)} уроков (в курсе {len(order)})")
    check(s9.level_of(tr, "B1")["level_check"] == {"available": False, "next_attempt_at": None},
          f"«Проверить уровень» на B1: {s9.level_of(tr, 'B1')['level_check']}")
    card = a.ok("GET", f"/v1/lessons/{m0[0]}")
    check(card.get("format") == "micro" and [x["part"] for x in card.get("parts") or []] == PARTS,
          f"карточка урока узбекского (К13 — всегда micro): {card.get('format')} {card.get('parts')}")
    c.data["a_first"] = m0[0]


# ---------------------------------------------------------------- AT-133 короткий урок: «Слова» без «на слух» (К7)


def s_uz_words(c: s2.Ctx) -> None:
    need(c, "a_first")
    a = c.lc.users["A"]
    lid = c.data["a_first"]
    mark = len(s4.LEARNER_BODIES)
    sid = lesson_session(a, lid, listen=False)  # голоса пары нет (К7) — шагов «на слух» нет
    s = s4.sess(a, sid)
    check(s["kind"] == "lesson" and s.get("lang") == "uz" and s["format"] == "micro"
          and s["part"] == {"code": "words", "index": 1, "total": 3}, f"сессия урока узбекского: {str(s)[:400]}")
    content = s4.content_of(sid)
    lesson = content["lesson"]
    keys = s9.control_keys(sid)
    kws = lesson.get("key_words") or []
    step = s4.cur(a, sid)
    intros: list[str] = []
    seen: list[str] = []
    wrong_types: dict[str, str] = {}
    last_wrong = False
    spoke = False
    for _ in range(100):
        t = step["type"]
        if t == "part_done":
            break
        check(step["stage"] in ("retrieval", "words"), f"часть «Слова»: шаг {t} этапа {step['stage']}")
        if t == "word_intro":
            check(step.get("lang") == "uz", f"знакомство без lang uz: {str(step)[:200]}")
            for w in step["words"]:
                # К5: перевод — по-русски, узбекского «перевода» нет (выдал бы ответ); текст — латиница в каноне
                check(is_uz(w["en"]) and is_canon(w["en"]) and w["gloss"]["ru"] and not w["gloss"].get("uz")
                      and is_uz(w["speech_text"]) and not w.get("pinyin") and not w.get("strokes")
                      and (not w.get("example_en") or (is_uz(w["example_en"]) and is_canon(w["example_en"]))),
                      f"знакомство (латиница, перевод RU): {json.dumps(w, ensure_ascii=False)[:400]}")
                intros.append(w["en"])
            if not spoke:  # озвучка uz-UZ: на стенде fake-движок; проверка текста tts — настоящая
                w0 = step["words"][0]
                speak(a, w0["speech_text"], "uz-UZ")
                speak(a, w0["speech_text"], "uz-UZ-m")
                speak(a, w0["speech_text"], "uz-UZ")  # повтор — из кеша tts
                speak(a, "Салом", "uz-UZ", status=422)  # кириллица — не узбекская латиница
                speak(a, "你好", "uz-UZ", status=422)
                spoke = True
            step = s4.post_step(a, sid, step, {})["next"]
            continue
        check(t == "item", f"в части «Слова» шаг {t}")
        item = step["item"]
        typ = item["item_type"]
        if s4.is_micro_item(item):
            check_uz_item(item, voice=False)
        wrong = s4.is_micro_item(item) and typ not in wrong_types and not last_wrong and typ != "match_pairs"
        r = s4.post_step(a, sid, step, s9.answer_body(step, lesson, keys, right=not wrong))
        if wrong:
            fb = r["feedback"] or {}
            check(fb.get("correct") is False and fb.get("correct_answer"), f"{typ}: ошибка без верного ответа: {fb}")
            wrong_types[typ] = str(fb["correct_answer"])
        else:
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: {r['feedback']}")
        last_wrong = wrong
        seen.append(typ)
        step = r["next"]
    else:
        raise StepFailed("часть «Слова» не закончилась за 100 шагов")
    heads = [str(w["en"]) for w in kws]
    check(sorted(intros) == sorted(heads), f"знакомство не со всеми словами урока: {intros} / {heads}")
    check("listen_choice" not in seen and {"meaning_choice", "en_choice"} & set(seen),
          f"шаги узбекского в части «Слова» (без «на слух», К7): {dict(Counter(seen))}")
    check(step["part"] == "words" and step["next_part"] == "phrases", f"«Часть 1 из 3 готова»: {step}")
    check(not leaks(mark), f"ключи ответов в ответах ученику: {leaks(mark)[:5]}")
    c.data["a_lesson"] = {"sid": sid, "lesson_id": lid, "content": content, "keys": keys, "step": step, "mark": mark}
    print(f"      знакомство со словами {len(intros)}; задания {dict(Counter(seen))}; ошибки — верный ответ "
          f"{wrong_types}", flush=True)


# ---------------------------------------------------------------- AT-133/134 «Фразы»: сборка, пропуск вводом с апострофами


def s_uz_phrases(c: s2.Ctx) -> None:
    need(c, "a_lesson")
    a = c.lc.users["A"]
    m = c.data["a_lesson"]
    sid, lesson, keys = m["sid"], m["content"]["lesson"], m["keys"]
    step = s4.post_step(a, sid, m["step"], {})["next"]
    check(step["type"] == "tip" and step.get("lang") == "uz" and step["text"]["ru"] and not step["text"].get("uz")
          and step["examples"] and all(is_uz(x["en"]) and x["gloss"]["ru"] for x in step["examples"]),
          f"подсказка части «Фразы» (RU, К5): {json.dumps(step, ensure_ascii=False)[:400]}")
    step = s4.post_step(a, sid, step, {})["next"]
    seen: list[str] = []
    typed: list[str] = []
    for _ in range(40):
        if step["type"] == "part_done":
            break
        check(step["type"] == "item" and step["stage"] == "phrases", f"часть «Фразы»: {str(step)[:200]}")
        item = step["item"]
        typ = item["item_type"]
        if s4.is_micro_item(item):
            check_uz_item(item, voice=False)
        if typ == "gap_fill" and s4.is_micro_item(item):
            # AT-134: пропуск вводом — другой апостроф и ВЕРХНИЙ регистр засчитываются (uz_key); без апострофа — нет
            word = gap_text(item, lesson)
            if APOS.search(word) and not any(APOS.search(x) for x in typed):
                bad = s4.post_step(a, sid, step, {"answer": no_apostrophes(word)})
                fb = bad["feedback"] or {}
                check(fb.get("correct") is False and fb.get("correct_answer") == word,
                      f"пропуск без апострофа «{no_apostrophes(word)}» (верно «{word}»): {fb}")
                step = bad["next"]
                typed.append(f"{no_apostrophes(word)} → неверно")
                continue
            r = s4.post_step(a, sid, step, {"answer": variant(word)})
            check(r["feedback"] == {"correct": True, "correct_answer": None},
                  f"пропуск вводом «{variant(word)}» (в каноне «{word}»): {r['feedback']}")
            typed.append(f"{variant(word)} = {word}")
        else:
            r = s4.post_step(a, sid, step, s9.answer_body(step, lesson, keys))
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: {r['feedback']}")
        seen.append(typ)
        step = r["next"]
    else:
        raise StepFailed("часть «Фразы» не закончилась за 40 шагов")
    check("assemble" in seen, f"нет сборки фразы: {seen}")
    check(step["part"] == "phrases" and step["next_part"] == "dialogue", f"«Часть 2 из 3 готова»: {step}")
    m["step"] = step
    m["typed"] = typed
    print(f"      задания «Фраз»: {dict(Counter(seen))}; ввод пропуска: {typed or 'нет пропуска в уроке'}", flush=True)


# ---------------------------------------------------------------- AT-133/134 «Диалог и проверка», итоги


def s_uz_dialogue(c: s2.Ctx) -> None:
    need(c, "a_lesson")
    a = c.lc.users["A"]
    m = c.data["a_lesson"]
    sid, content, keys = m["sid"], m["content"], m["keys"]
    scn = content["scenario"]
    step = s4.post_step(a, sid, m["step"], {})["next"]
    graded = 0
    typed_ctrl: list[tuple[str, str]] = []
    if scn is not None:
        check(step["type"] == "roleplay", f"часть 3 начинается не с ролевой игры: {step['type']}")
        node = scn["nodes"][step["node_id"]]
        voices = {ch["id"]: ch["voice"] for ch in scn["characters"]}
        check(step.get("lang") == "uz" and step["line_en"] == node["line_en"] and is_uz(step["line_en"])
              and step["character"]["voice"] in UZ_VOICES and step["character"]["voice"] == voices[node["speaker"]]
              and step["choices"] and all(is_uz(ch["text_en"]) and is_canon(ch["text_en"]) for ch in step["choices"])
              and not step.get("line_pinyin"), f"ролевая игра узбекского: {json.dumps(step, ensure_ascii=False)[:500]}")
        speak(a, step["line_en"], step["character"]["voice"])
        # К8: свободный ответ кириллицей — 422 ANSWER_INVALID {field: text, reason: script}, шаг не меняется
        if step.get("free_text_allowed"):
            body = a.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}", 422, "ANSWER_INVALID",
                        json={"text": "Салом, раҳмат!"})
            d = body.get("details") or {}
            check(d.get("field") == "text" and d.get("reason") == "script", f"кириллица в ответе: {body}")
            check(s4.cur(a, sid)["step_id"] == step["step_id"], "после 422 шаг сменился")
        step = s4.play(a, sid, step, scn, "success")
        check(step["type"] == "roleplay_end" and step["outcome"] == "success", f"исход ролевой игры: {step}")
    while step["type"] != "done":
        if step["type"] == "item" and step["graded_later"]:
            item = step["item"]
            check(item.get("lang") == "uz" and step["hint_available"] is False and not set(item) & {"answer", "correct"},
                  f"контрольное задание узбекского: {str(item)[:300]}")
            if item["item_type"] == "order_words":
                check(all(is_uz(o) for o in item["options"]), f"порядок слов: {item['options']}")
            if item["item_type"] == "gap_fill":  # AT-134 через assessment: другой апостроф и регистр — верно
                key = s9.control_item(keys, item)
                ans = str(key["answer"][0] if isinstance(key["answer"], list) else key["answer"])
                typed_ctrl.append((item["item_id"], variant(ans)))
                r = s4.post_step(a, sid, step, {"answer": variant(ans)})
            else:
                r = s4.post_step(a, sid, step, s9.answer_body(step, content["lesson"], keys))
            check(r["feedback"] is None, f"правильность контрольного задания показана: {r['feedback']}")
            graded += 1
            step = r["next"]
        else:
            step = uz_walk(a, sid, step, content, keys, stop=lambda x: x["type"] == "item" and x["graded_later"])
    check(graded >= 1, "в уроке нет контрольных заданий")
    summ = s4.finish(a, sid)
    if summ["evaluation"] is None:
        summ = wait_for(lambda: (x := a.ok("GET", f"/v1/sessions/{sid}/summary"))["evaluation"] and x, 40,
                        interval=1.0, what="оценка урока узбекского")
    ev = summ["evaluation"]
    kw = summ["key_words"]
    check(ev["passed"] is True and kw and all(is_uz(x["en"]) for x in kw),
          f"итоги урока узбекского: passed {ev and ev['passed']}, слова {kw[:3]}")
    by_id = {x["item_id"]: x for x in ev.get("items") or []}
    for item_id, said in typed_ctrl:
        x = by_id.get(item_id) or {}
        check(x.get("correct") is True, f"контрольный пропуск «{said}» не засчитан: {x}")
    check(not leaks(m["mark"]), f"ключи ответов в ответах ученику: {leaks(m['mark'])[:5]}")
    rows = wait_for(lambda: outbox_rows("lessons", "lesson.session.completed.v1",
                                        f"envelope->'payload'->>'session_id' = '{s1.uid(sid)}'") or None, 20,
                    what="lesson.session.completed.v1")
    check(len(rows) == 1 and rows[0]["pair_id"] == UZ and rows[0]["lesson_id"] == m["lesson_id"], f"событие урока: {rows}")

    def lesson_status() -> str:
        return next(x for x in s9.tree_lessons(s9.tree(a)) if x["lesson_id"] == m["lesson_id"])["status"]

    deadline = time.monotonic() + 20
    while (status := lesson_status()) != "passed" and time.monotonic() < deadline:
        time.sleep(0.5)
    check(status == "passed", f"пройденный урок в «Все уроки»: {status}")
    print(f"      ролевая игра — {'вариантами к успеху' if scn else 'нет'}; контрольных заданий {graded}, пропуски "
          f"вводом {[s for _, s in typed_ctrl] or 'нет'}; итоги passed={ev['passed']}, слов {len(kw)}", flush=True)


# ---------------------------------------------------------------- AT-135 UZ-интерфейс + ru-uz: контент по-русски


def s_uz_interface(c: s2.Ctx) -> None:
    k = c.lc.users["K"]
    ml = languages(k)
    uz = next(x for x in ml["pairs"] if x["pair_id"] == UZ)
    check(uz["available"] is True and uz["title"]["uz"], f"ru-uz при UZ-интерфейсе: {uz}")
    set_pair(k, UZ)
    lid = c.data["uz_m0"][0]
    s = k.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    step = s4.cur(k, sid)
    lesson = s4.content_of(sid)["lesson"]
    keys = s9.control_keys(sid)
    checked: Counter[str] = Counter()
    for _ in range(60):
        if step["type"] == "part_done":
            break
        if step["type"] == "word_intro":
            for w in step["words"]:
                check(w["gloss"]["ru"] and CYR.search(w["gloss"]["ru"]) and not w["gloss"].get("uz"),
                      f"UZ-интерфейс: перевод слова не RU или есть узбекский «перевод»: {w['gloss']}")
            checked["word_intro"] += 1
        elif step["type"] == "item":
            item = step["item"]
            typ = item["item_type"]
            instr = item.get("instruction") or {}
            check(instr.get("uz") and instr.get("ru"), f"{typ}: инструкция интерфейса RU/UZ пустая: {instr}")
            if typ == "meaning_choice":  # варианты — переводы контента: только RU, ни одной пустой строки
                check(all(o.strip() and CYR.search(o) for o in item["options"]),
                      f"meaning_choice при UZ-интерфейсе — варианты не по-русски: {item['options']}")
            if typ == "en_choice":  # «Выберите слово: «<перевод>»» — перевод контента подставлен по-русски
                check(CYR.search(instr["uz"]) and "«»" not in instr["uz"], f"en_choice: {instr}")
            if typ == "match_pairs":
                check(all(x.strip() and CYR.search(x) for x in item["pairs"]["right"]), f"пары: {item['pairs']}")
            checked[typ] += 1
            step = s4.post_step(k, sid, step, s9.answer_body(step, lesson, keys))["next"]
            continue
        step = s4.post_step(k, sid, step, {})["next"]
    check(checked["word_intro"] and checked["meaning_choice"], f"UZ-интерфейс: проверено {dict(checked)}")
    check(k.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
    print(f"      UZ-интерфейс, ru-uz: {dict(checked)} — переводы и варианты по-русски, инструкции RU/UZ", flush=True)


# ---------------------------------------------------------------- AT-132 три языка: английский ↔ китайский ↔ узбекский


def s_switch(c: s2.Ctx) -> None:
    e = c.lc.users["E"]
    m0 = c.data["uz_m0"]
    t_en = e.ok("PUT", "/v1/plan/level", json={"band": "A1"})
    en_next = t_en["next"]["lesson_id"]
    ses = e.ok("POST", f"/v1/memory/word-sets/{EN_SET}/learn", 201, json={"batch": 5}, idem=True)
    log: list[dict[str, Any]] = []
    s5.run_review(c, e, ses["session_id"], lambda _t, _n: "right", log, {})
    e.ok("POST", f"{s5.rs(ses['session_id'])}/finish")
    en_cards = {x["card_id"] for x in s5.dictionary(e)}
    check(len(en_cards) == 5, f"словарь английского: {len(en_cards)}")
    g_en = e.ok("GET", "/v1/game/summary")
    # → китайский (план с A0), → узбекский (свой план с «Alifbo va tovushlar»)
    set_pair(e, ZH)
    check(s9.tree(e)["course_id"] == ZH_COURSE, "китайский: дерево не zh-core")
    set_pair(e, UZ)
    t_uz = e.ok("GET", "/v1/plan/trajectory")
    check(t_uz["next"]["lesson_id"] == m0[0] and t_uz["next"]["level"] == "A0", f"план узбекского: {t_uz['next']}")
    tr_uz = s9.tree(e)
    check(tr_uz["course_id"] == UZ_COURSE and tr_uz["working_band"] == "A0", f"«Все уроки» узбекского: {tr_uz['course_id']}")
    g_uz = e.ok("GET", "/v1/game/summary")
    check(all(g_uz[k] == g_en[k] for k in ("til_balance", "freeze_stock", "level")),
          f"игра в узбекском ≠ английскому: { {k: (g_en[k], g_uz[k]) for k in ('til_balance', 'freeze_stock', 'level')} }")
    check(s5.dictionary(e) == [] and overview(e)["total_cards"] == 0, "словарь узбекского — не пустой")
    e.ok("GET", f"/v1/memory/word-sets/{EN_SET}", 404, "WORD_SET_NOT_FOUND")
    # начатый урок узбекского → смена языка — 409 SESSION_ACTIVE (одна активная сессия)
    s = e.ok("POST", f"/v1/lessons/{m0[0]}/sessions", 201, idem=True)
    check(s.get("lang") == "uz", f"урок узбекского: {str(s)[:200]}")
    s4.cur(e, s["session_id"])
    for other in (EN, ZH):
        body = e.ok("PUT", "/v1/languages/active", 409, "SESSION_ACTIVE", json={"pair_id": other})
        d = body.get("details") or {}
        check(d.get("session_id") == s["session_id"] and d.get("pair_id") == UZ and d.get("kind") == "lesson",
              f"SESSION_ACTIVE ({other}): {body}")
    check(e.ok("POST", f"/v1/sessions/{s['session_id']}/cancel")["status"] == "cancelled", "отмена урока узбекского")
    # ← английский: прежний план, уровень, словарь
    set_pair(e, EN)
    tr_back = s9.tree(e)
    check(e.ok("GET", "/v1/plan/trajectory")["next"]["lesson_id"] == en_next and tr_back["working_band"] == "A1"
          and tr_back["working_source"] == "learner", f"английский после узбекского: {tr_back['working_band']}")
    check({x["card_id"] for x in s5.dictionary(e)} == en_cards, "словарь английского изменился")
    set_pair(e, UZ)
    check(s9.tree(e)["working_band"] == "A0", "узбекский снова: уровень не сохранился")
    ev = outbox_rows("learning_plan", "learning.plan.updated.v1",
                     f"envelope->'payload'->>'user_id' = '{s1.uid(e.learner_id)}' "
                     "AND envelope->'payload'->'changed_fields' ? 'course_pair'")
    check([x["course_pair"] for x in ev] == [ZH, UZ, EN, UZ], f"события смены пары: {[x['course_pair'] for x in ev]}")
    c.data["e_en_cards"] = en_cards
    print(f"      английский A1 (next {en_next}) → китайский → узбекский A0 (next {m0[0]}) → английский → узбекский; "
          "SESSION_ACTIVE на начатом уроке", flush=True)


# ---------------------------------------------------------------- AT-137/134 наборы A0–B1, «Учить 5», «Повторение» с вводом


def review_body(u: s1.U, task: dict[str, Any], cache: dict[str, dict[str, Any]], seen: dict[str, Any]) -> dict[str, Any]:
    """Ответ на задание «Повторения» узбекского: выбор — верный; ввод — с другим апострофом и регистром (AT-134),
    первое слово с апострофом — без апострофа («почти», Уточнение 2)."""
    t = task["type"]
    if t == "intro":
        return {}
    card = s5.card_info(u, task["card_id"], cache)
    if t in TYPED:
        text = s5.answer_text_of(card)
        if APOS.search(text) and not seen.get("almost"):
            seen["almost"] = (text, no_apostrophes(text))
            return {"text": no_apostrophes(text)}
        return {"text": variant(text)}
    if t == "assemble":  # порядок плиток фразы — как у английского
        return s5.right_answer(u, None, task, cache)  # type: ignore[arg-type]
    if t == "meaning_choice":
        want = {card["gloss"]["ru"]}
    else:  # listen_choice
        want = {card["text_en"]}
    idx = [i for i, o in enumerate(task["options"]) if o in want]
    check(len(idx) == 1, f"{t}: верный вариант {want} среди {task['options']}")
    return {"choice": idx[0]}


def run_uz_review(u: s1.U, sid: str, cache: dict[str, dict[str, Any]], seen: dict[str, Any], *,
                  voice: bool = False) -> list[dict[str, Any]]:
    log: list[dict[str, Any]] = []
    task = s5.current(u, sid)
    while task is not None:
        check(len(log) < 120, "повторение не закончилось за 120 заданий")
        check(task["type"] in UZ_REVIEW_TYPES and task.get("lang") == "uz" and task["voice"] in UZ_VOICES
              and (voice or task["type"] != "listen_choice"),
              f"задание узбекского: {json.dumps(task, ensure_ascii=False)[:400]}")
        p = task["prompt"]
        if task["type"] == "intro":
            check(is_uz(p["text_en"]) and is_canon(p["text_en"]) and "pinyin" not in {k for k, v in p.items() if v},
                  f"знакомство: {p}")
        if task["type"] == "meaning_choice":
            check(all(o.strip() and CYR.search(o) for o in task["options"]), f"meaning_choice: {task['options']}")
        body = review_body(u, task, cache, seen)
        r = s5.post_answer(u, sid, task, body)
        if task["type"] in TYPED:
            res = r  # ReviewAnswerResult: result correct | almost | incorrect, correct_answer
            if seen.get("almost") and body["text"] == seen["almost"][1] and "almost_result" not in seen:
                seen["almost_result"] = res
                check(res["result"] == "almost" and res["correct_answer"] and APOS.search(res["correct_answer"]),
                      f"ввод без апострофа «{body['text']}» — ожидали «почти» с верным написанием: {res}")
            else:
                check(res["result"] == "correct", f"ввод «{body['text']}» (другой апостроф, регистр) не засчитан: {res}")
                seen.setdefault("typed_ok", []).append(body["text"])
        log.append({"task": task, "result": r})
        task = r["next"]
    return log


def s_word_sets(c: s2.Ctx) -> None:
    need(c, "e_en_cards")
    e = c.lc.users["E"]
    sets = c.data["uz_sets"]
    check(e.ok("GET", "/v1/plan")["course_pair"] == UZ, "E не на узбекском")
    items = s9.ws_list(e)
    ids = {x["set_id"] for x in items}
    check(ids == set(sets), f"наборы узбекского: {len(ids)} из {len(sets)}; лишние {sorted(ids - set(sets))[:3]}")
    check(all(x["total"] == sets[x["set_id"]]["words"] and x["new"] == x["total"] for x in items),
          "число слов наборов ≠ каталогу")
    for band in UZ_BANDS:
        got = {x["set_id"] for x in s9.ws_list(e, level=band)}
        check(got == {k for k, v in sets.items() if v["level"] == band}, f"фильтр уровня {band}: {sorted(got)[:5]}")
    # набор A0–A1, где среди первых пяти слов больше всего слов с апострофом (AT-134 на вводе)
    cands = sorted(k for k, v in sets.items() if v["level"] in ("A0", "A1"))
    payloads = {k: word_set_payload(k) for k in cands}
    set_id = max(cands, key=lambda k: (sum(1 for w in payloads[k]["words"][:5] if APOS.search(w["en"])), k))
    d = e.ok("GET", f"/v1/memory/word-sets/{set_id}")
    check(len(d["words"]) == len(payloads[set_id]["words"]) == d["total"], f"набор {set_id}: слов {len(d['words'])}")
    for w in d["words"]:
        check(is_uz(w["en"]) and is_canon(w["en"]) and w["status"] == "new" and "pinyin" not in {k for k, v in w.items() if v},
              f"слово набора узбекского: {json.dumps(w, ensure_ascii=False)[:300]}")
    ses = e.ok("POST", f"/v1/memory/word-sets/{set_id}/learn", 201, json={"batch": 5}, idem=True)
    sid = ses["session_id"]
    check(ses["mode"] == "learn" and ses["new_cards"] == 5 and ses.get("pair_id") == UZ, f"«Учить 5»: {ses}")
    cache: dict[str, dict[str, Any]] = {}
    seen: dict[str, Any] = {}
    try:
        log = run_uz_review(e, sid, cache, seen)
    except Exception:
        e.req("POST", f"{s5.rs(sid)}/finish")  # незавершённое «Учить» держало бы SESSION_ACTIVE в следующих шагах
        raise
    types = Counter(x["task"]["type"] for x in log)
    check(types["intro"] == 5 and set(types) <= UZ_REVIEW_TYPES - {"listen_choice"}, f"«Учить 5» узбекского: {dict(types)}")
    e.ok("POST", f"{s5.rs(sid)}/finish")
    uz_cards = s5.dictionary(e)
    check(len(uz_cards) == 5 and all(is_uz(x["text_en"]) and is_canon(x["text_en"]) for x in uz_cards),
          f"словарь узбекского: {[x['text_en'] for x in uz_cards]}")
    uz_ids = {x["card_id"] for x in uz_cards}
    check(overview(e)["total_cards"] == 5 and cards_by_pair(e.learner_id) == {EN: 5, UZ: 5},
          f"карточки по парам: {cards_by_pair(e.learner_id)}")
    check(overview(e).get("pronunciation") in ("unavailable", None), f"произношение uz: {overview(e).get('pronunciation')}")
    # «прошло 4 дня»: ТЕСТОВОЕ ИЗМЕНЕНИЕ БД — сроки карточек своего ученика
    s5.shift_cards(e.learner_id, 4)
    s5.shift_sessions(e.learner_id, 1)
    rv = e.ok("POST", "/v1/memory/review-sessions", 201, idem=True)
    check(rv["mode"] == "review" and rv.get("pair_id") == UZ, f"«Повторение дня» узбекского: {rv}")
    rlog = run_uz_review(e, rv["session_id"], cache, seen)
    met = {x["task"]["card_id"] for x in rlog if x["task"]["card_id"]}
    check(met and met <= uz_ids, f"в «Повторении дня» узбекского — чужие карточки: {met - uz_ids}")
    e.ok("POST", f"{s5.rs(rv['session_id'])}/finish")
    rtypes = Counter(x["task"]["type"] for x in rlog)
    check(TYPED & (set(types) | set(rtypes)), f"ввода (typed / cloze) нет ни в «Учить», ни в «Повторении» (К4): "
          f"{dict(types)} {dict(rtypes)}")
    check(seen.get("typed_ok"), "ни один ответ вводом не засчитан")
    if any(APOS.search(w["en"]) for w in payloads[set_id]["words"][:5]) and not seen.get("almost"):
        print("      слова с апострофом в задания с вводом не попали — «почти» не проверено", flush=True)
    # английский: свой словарь и своё повторение
    set_pair(e, EN)
    en_dict = s5.dictionary(e)
    check({x["card_id"] for x in en_dict} == c.data["e_en_cards"], f"словарь английского: {[x['text_en'] for x in en_dict]}")
    e.ok("GET", f"/v1/memory/word-sets/{set_id}", 404, "WORD_SET_NOT_FOUND")
    set_pair(e, UZ)
    c.data["uz_set"] = set_id
    print(f"      наборов узбекского {len(items)}; «Учить 5» ({set_id}): {dict(types)}; повторение {dict(rtypes)}; "
          f"ввод засчитан: {seen.get('typed_ok', [])[:4]}; «почти»: {seen.get('almost')} → "
          f"{(seen.get('almost_result') or {}).get('result')} ({(seen.get('almost_result') or {}).get('correct_answer')})",
          flush=True)


# ---------------------------------------------------------------- AT-138 «Проверить уровень» узбекского


def s_level_check(c: s2.Ctx) -> None:
    lu = c.lc.users["L"]
    set_pair(lu, UZ)
    tr = s9.tree(lu)
    check(tr["working_band"] == "A0" and all(lv["level_check"]["available"] is True for lv in tr["levels"]
                                             if lv["band"] in ("A1", "A2"))
          and s9.level_of(tr, "B1")["level_check"] == {"available": False, "next_attempt_at": None},
          f"«Проверить уровень» узбекского: {[(lv['band'], lv['level_check']) for lv in tr['levels']]}")
    body = lu.ok("POST", "/v1/level-checks", 409, "LEVEL_CHECK_NOT_AVAILABLE", json={"band": "B1"}, idem=True)
    check((body.get("details") or {}).get("band") == "B1", f"проверка B1: {body}")
    # AT-134 через assessment: пропуски вводом — с другим апострофом и в верхнем регистре, остальное — верно
    s = lu.ok("POST", "/v1/level-checks", 201, json={"band": "A1"}, idem=True)
    sid = s["session_id"]
    check(s["kind"] == "level_check" and s["level_band"] == "A1", f"сессия проверки уровня: {str(s)[:300]}")
    keys = s9.control_keys(sid)
    step = s4.cur(lu, sid)
    n, typed = 0, []
    for _ in range(20):
        if step["type"] == "done":
            break
        item = step["item"]
        check(step["type"] == "item" and item.get("lang") == "uz" and step["graded_later"] is True,
              f"задание проверки: {str(step)[:300]}")
        if item["item_type"] == "gap_fill":
            key = s9.control_item(keys, item)
            ans = str(key["answer"][0] if isinstance(key["answer"], list) else key["answer"])
            typed.append(variant(ans))
            r = s4.post_step(lu, sid, step, {"answer": variant(ans)})
        else:
            r = s4.post_step(lu, sid, step, s9.answer_body(step, None, keys, right=True))
        n += 1
        step = r["next"]
    res = lu.ok("POST", f"/v1/sessions/{sid}/finish")
    check(res["passed"] is True and res["band"] == "A1" and res["correct"] == res["total"] == n,
          f"итог проверки A1 (пропуски вводом {typed}): {str(res)[:300]}")
    uz_lessons = c.data["uz_lessons"]
    refs = s4.session_row(sid)["cv"].get("level_check") or []
    check(refs and all(r["key"] in uz_lessons and uz_lessons[r["key"]]["level"] == "A1" for r in refs),
          f"задания проверки — не из уроков A1 uz-core: {[r['key'] for r in refs][:5]}")
    check(s4.sess(lu, sid).get("lang") == "uz", "сессия проверки уровня без lang uz")

    def lifted() -> dict[str, Any] | None:
        t = s9.tree(lu)
        return t if t["working_band"] == "A2" and t["working_source"] == "level_check" else None

    wait_for(lifted, 40, interval=1.0, what="рабочий уровень узбекского A2 (lesson.level_check.completed.v1)")
    ev = s9.outbox("lessons", "lesson.level_check.completed.v1", sid)
    check(len(ev) == 1 and ev[0]["pair_id"] == UZ and ev[0]["passed"] is True, f"событие проверки уровня: {ev}")
    set_pair(lu, EN)
    check(s9.tree(lu)["working_source"] != "level_check", "английский уровень — по проверке узбекского")
    print(f"      B1 не предлагается; A1: {n} заданий из уроков uz-core (пропуски вводом {typed or 'не выпали'}) → "
          "рабочий уровень A2", flush=True)


# ---------------------------------------------------------------- AT-138 диагностика ru-uz (банк U4)


def s_diagnostics(c: s2.Ctx) -> None:
    if not c.data.get("uz_dx"):
        raise StepSkipped("тест dx-uz-adult не опубликован (diagnostics 0005 без банка U4)")
    d = c.lc.users["D"]
    set_pair(d, UZ)
    st = d.ok("GET", "/v1/diagnostics/state")
    check(st["pair_id"] == UZ and st["status"] == "none" and st["audience"] == "adults" and st["session"] is None,
          f"диагностика узбекского: {st}")
    s = d.ok("POST", "/v1/diagnostics/sessions", 201, json={}, idem=True)
    sid = s["session_id"]
    check(s["pair_id"] == UZ and s["test_version"].startswith("dx-uz-adult@") and s["status"] == "in_progress",
          f"сессия диагностики ru-uz: {s}")
    items, _row = s3.dx_test(s["test_version"])
    cur = d.ok("GET", f"/v1/diagnostics/sessions/{sid}/next")
    per_band: Counter[str] = Counter()
    spoke = False
    for n in range(80):
        check(isinstance(cur, dict) and s3.ITEM_KEYS <= set(cur) and "answer" not in cur
              and not cur.get("prompt_pinyin"), f"задание диагностики: {sorted(cur) if isinstance(cur, dict) else cur}")
        meta = items[cur["item_id"]]
        check(cur["instruction"]["ru"] and not cur["instruction"].get("uz"), f"инструкция — только RU (К5): {cur['instruction']}")
        for f in ("prompt_en", "passage_en", "audio_text_en"):
            if cur.get(f) and "___" not in cur[f]:
                check(is_uz(cur[f]) and is_canon(cur[f]), f"{f}: «{cur[f]}» — не узбекская латиница в каноне")
        if cur["audio_text_en"] and not spoke:
            speak(d, cur["audio_text_en"], "uz-UZ")
            spoke = True
        ok = meta["band"] in ("A0", "A1")
        res = d.ok("POST", f"/v1/diagnostics/sessions/{sid}/answers",
                   json={"item_id": cur["item_id"], "answer": s3.answer_value(meta, ok), "dont_know": False,
                         "time_ms": 3000 + n})
        per_band[meta["band"]] += 1
        if res["done"]:
            break
        cur = res["next"]
    else:
        raise StepFailed("диагностика узбекского не завершилась")
    result = d.ok("POST", f"/v1/diagnostics/sessions/{sid}/finish")
    check(result["pair_id"] == UZ and '"answer"' not in json.dumps(result) and result["provisional_level"] in UZ_BANDS,
          f"результат диагностики ru-uz: {json.dumps(result)[:400]}")
    level = result["provisional_level"]

    def applied() -> dict[str, Any] | None:
        t = s9.tree(d)
        return t if t["working_band"] == level and t["working_source"] == "diagnostic" else None

    tr = wait_for(applied, 40, interval=1.0, what=f"рабочий уровень узбекского {level} по диагностике")
    check(tr["course_id"] == UZ_COURSE, f"дерево: {tr['course_id']}")
    set_pair(d, EN)
    st_en = d.ok("GET", "/v1/diagnostics/state")
    check(st_en["pair_id"] == EN and st_en["last_result"] is None, f"диагностика английского: {st_en['status']}")
    print(f"      {s['test_version']}: заданий {sum(per_band.values())} ({dict(per_band)}), аудирование "
          f"{'озвучено uz-UZ' if spoke else 'не встретилось'}; уровень {level} → рабочий уровень узбекского", flush=True)


# ---------------------------------------------------------------- AT-139 ИИ на узбекском


def to_roleplay(u: s1.U, lid: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    s = u.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    check(s.get("lang") == "uz" and s["ai_mode"] == "full", f"урок узбекского с ИИ: {str(s)[:300]}")
    content = s4.content_of(sid)
    check(content["scenario"] is not None, f"у урока {lid} нет сценария")
    step = uz_walk(u, sid, s4.cur(u, sid), content, s9.control_keys(sid), stop=lambda x: x["type"] == "roleplay")
    check(step["type"] == "roleplay", f"урок {lid} без ролевой игры: {step['type']}")
    return sid, step, content


def free_text(scn: dict[str, Any], node_id: str) -> tuple[str, str] | None:
    """Свободная реплика, которую fake отнесёт к переходу к успеху: (текст с ASCII-апострофами, намерение)."""
    node = scn["nodes"][node_id]
    path = s4.route(scn, node_id, "success") or []
    for intent in path[:1]:
        t = s4.transition(scn, node_id, intent)
        for ex in t.get("examples_en") or []:
            if fake_intent_uz is None or fake_intent_uz(str(ex), node.get("transitions") or []) == intent:
                return variant(str(ex)).lower(), intent
    return None


def s_ai(c: s2.Ctx) -> None:
    ru = c.lc.users["R"]
    b = c.staff["root"].browser
    rows = {x["agent_id"]: x for x in expect(b.get("/admin/v1/ai/agents"), 200)["items"]}
    for agent in UZ_AGENTS:
        row = rows.get(agent)
        check(row and row["implementation"] == "llm", f"агент {agent}: {str(row)[:200]}")
        v1 = pj("SELECT json_build_object('author', author_id, 'status', status) FROM ai_gateway.agent_versions "
                f"WHERE agent_id = '{agent}' AND version = 1")
        check(v1 and v1["author"] == SEED_ACTOR, f"{agent} v1: {v1} — не из сида")
        golden = expect(b.get(f"/admin/v1/ai/agents/{agent}/golden-cases"), 200)["items"]
        check(len(golden) >= 10, f"{agent}: эталонных тестов {len(golden)} (нужно ≥ 10)")
    published = {a: rollout(a) for a in UZ_AGENTS}
    print(f"      агенты *_uz: опубликованы на стенде {published} (сид — черновики)", flush=True)
    set_pair(ru, UZ)
    lid = first_uz_lesson_with_scenario(c, set())
    said: list[str] = []
    agent = "conversation_partner_uz"
    if published[agent] is not None:  # агент опубликован: свободный ответ латиницей с ASCII-апострофами → ИИ
        sid, step, content = to_roleplay(ru, lid)
        scn = content["scenario"]
        check(step["free_text_allowed"] is True, f"свободный ответ недоступен при опубликованном агенте: {str(step)[:300]}")
        ru.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}", 422, "ANSWER_INVALID", json={"text": "Салом!"})
        found = free_text(scn, step["node_id"])
        check(found is not None, f"узел {step['node_id']}: нет образца ответа")
        assert found is not None
        text, intent = found
        to = s4.transition(scn, step["node_id"], intent)["to"]
        r = s4.post_step(ru, sid, step, {"text": text})
        rep = r["reply"] or {}
        check(rep.get("clarification") is False and is_uz(rep.get("text_en")) and is_canon(rep["text_en"])
              and "text_pinyin" not in {k for k, v in rep.items() if v}, f"ответ персонажа ИИ: {rep}")
        nxt = r["next"]
        check((nxt["type"] == "roleplay" and nxt["node_id"] == to) or nxt["type"] == "roleplay_end",
              f"после свободного ответа ожидали узел {to}: {nxt.get('type')} {nxt.get('node_id')}")
        used = s10.usage_of(sid)
        check(any(x["agent_id"] == agent and x["status"] == "ok" for x in used)
              and not any(x["agent_id"] in ("conversation_partner", "conversation_partner_zh") for x in used),
              f"вызовы ИИ урока узбекского: {used}")
        said.append(f"«{text}» → «{rep['text_en']}»")
        check(ru.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
    # агент не опубликован (черновик): ТЕСТОВОЕ ИЗМЕНЕНИЕ БД — снять опубликованную версию на время шага
    v = published[agent]
    if v is not None:
        save_restore(agent_rollout={agent: v})
        s1._psql(f"UPDATE ai_gateway.agent_rollout SET published_version = NULL WHERE agent_id = '{agent}' "
                 f"AND published_version = {int(v)} RETURNING agent_id")
    try:
        check(rollout(agent) is None, f"{agent}: опубликованная версия не снята")
        sid, step, content = to_roleplay(ru, lid)
        scn = content["scenario"]
        found = free_text(scn, step["node_id"])
        check(step["free_text_allowed"] is True and found, f"ролевая игра без агента: {str(step)[:300]}")
        assert found is not None
        # К8: кириллица — 422 до любого вызова ИИ (и без агента)
        bad = ru.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}", 422, "ANSWER_INVALID", json={"text": "Салом!"})
        check((bad.get("details") or {}).get("reason") == "script", f"кириллица в ответе: {bad}")
        r = s4.post_step(ru, sid, step, {"text": found[0]})
        rep = r["reply"] or {}
        check(rep.get("clarification") is True and rep.get("text_en") == LETS_CHOOSE_UZ,
              f"без агента — «{LETS_CHOOSE_UZ}»: {rep}")
        nxt = r["next"]
        check(nxt["type"] == "roleplay" and nxt["node_id"] == step["node_id"] and nxt["free_text_allowed"] is False
              and nxt["choices"], f"дальше — только варианты: {str(nxt)[:300]}")
        used = s10.usage_of(sid)
        check(any(x["agent_id"] == agent and x["status"] == "refused" and x["reason"] == "agent_not_active" for x in used),
              f"вызов ИИ без опубликованного агента: {used}")
        end = s4.play(ru, sid, nxt, scn, "success")
        check(end["type"] == "roleplay_end" and end["outcome"] == "success", f"варианты до успеха: {end}")
        check(ru.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
        said.append(f"без агента «{found[0]}» → «{rep['text_en']}», дальше варианты")
    finally:
        for line in restore("конец шага U14"):
            print(f"      {line}", flush=True)
    check(rollout(agent) == v, f"{agent}: версия не возвращена ({rollout(agent)} ≠ {v})")
    print(f"      урок {lid}: " + "; ".join(said), flush=True)


# ---------------------------------------------------------------- AT-136 / К7 голос пары — рычаг «Языки»


def put_uz_tts(c: s2.Ctx, tts: dict[str, Any] | None, reason: str) -> dict[str, Any]:
    root = c.staff["root"]
    b = root.browser
    lang = {x["code"]: x for x in expect(b.get("/admin/v1/languages"), 200)["items"]}["uz"]
    body = {k: lang[k] for k in ("code", "name", "script", "variants", "asr", "tts", "limitations", "status")}
    body["tts"] = tts
    s2.ensure_step_up(root)
    out = expect(b.request("PUT", "/admin/v1/languages/uz", json_body=body), 200)
    check(out.get("tts") == tts, f"язык uz после правки ({reason}): {out.get('tts')}")
    return out


def s_voice(c: s2.Ctx) -> None:
    vu = c.lc.users["V"]
    set_pair(vu, UZ)
    orig = uz_language_tts()
    save_restore(language_uz={"tts": orig})
    lid = c.data["uz_m0"][1] if len(c.data["uz_m0"]) > 1 else c.data["uz_m0"][0]
    try:
        put_uz_tts(c, {"provider": "server", "voices": ["uz-UZ", "uz-UZ-m"]}, "голос включён")
        # BFF, lessons — кеш справочника пар до 60 с; memory — ТЕСТОВОЕ ИЗМЕНЕНИЕ БД: кеш справочника устарел
        s1._psql("UPDATE memory.catalog_pairs SET stale_since = now() RETURNING id")
        wait_for(lambda: uz_voice_of(vu) == "server" or None, 90, interval=3.0,
                 what="«Мои языки»: голос ru-uz — server")
        sid = lesson_session(vu, lid, listen=True)
        content = s4.content_of(sid)
        keys = s9.control_keys(sid)
        step = s4.cur(vu, sid)
        heard = 0
        for _ in range(100):
            if step["type"] == "part_done":
                break
            if step["type"] == "item":
                item = step["item"]
                if s4.is_micro_item(item):
                    check_uz_item(item, voice=True)
                if item["item_type"] == "listen_choice":
                    speak(vu, item["speech_text"], "uz-UZ")
                    heard += 1
                step = s4.post_step(vu, sid, step, s9.answer_body(step, content["lesson"], keys))["next"]
            else:
                step = s4.post_step(vu, sid, step, {})["next"]
        check(heard >= 1, "в части «Слова» нет задания «на слух» при голосе пары server")
        check(vu.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
        # «Учить» с голосом: «на слух» по карточкам набора
        sets = sorted(k for k, v in c.data["uz_sets"].items() if v["level"] == "A0")
        ses = vu.ok("POST", f"/v1/memory/word-sets/{sets[0]}/learn", 201, json={"batch": 5}, idem=True)
        try:
            log = run_uz_review(vu, ses["session_id"], {}, {}, voice=True)
        finally:
            vu.req("POST", f"{s5.rs(ses['session_id'])}/finish")
        listen = [x["task"] for x in log if x["task"]["type"] == "listen_choice"]
        if listen:
            speak(vu, listen[0]["prompt"]["speech_text"], listen[0]["voice"])
        print(f"      голос server: урок {lid} — заданий «на слух» {heard}; «Учить» ({sets[0]}) — "
              f"{dict(Counter(x['task']['type'] for x in log))}", flush=True)
    finally:
        try:
            put_uz_tts(c, orig, "голос возвращён")
            s1._psql("UPDATE memory.catalog_pairs SET stale_since = now() RETURNING id")
        finally:
            for line in restore("конец шага U14"):
                print(f"      {line}", flush=True)
    check(uz_language_tts() == orig, f"голос языка uz не возвращён: {uz_language_tts()}")
    # стенд — как до шага: кеши BFF и lessons забыли голос (следующий прогон начинается с К7)
    wait_no_voice(vu)
    vu.ok("POST", f"/v1/sessions/{lesson_session(vu, lid, listen=False)}/cancel")


# ---------------------------------------------------------------- дуэли, уроки вдвоём, медиа, чтение, сценарии практики


def s_features(c: s2.Ctx) -> None:
    a = c.lc.users["A"]
    check(languages(a)["active_pair_id"] == UZ, "A не на узбекском")
    member = "mb_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(22))
    body = a.ok("POST", "/v1/game/duels", 409, "DUELS_NOT_AVAILABLE", json={"opponent_member_id": member}, idem=True)
    check((body.get("details") or {}).get("pair_id") == UZ, f"дуэль на узбекском: {body}")
    sc = sorted(c.data["uz_scenarios"])[0]
    body = a.ok("POST", "/v1/pair-rooms", 409, "PAIR_NOT_AVAILABLE", idem=True,
                json={"partner_member_id": member, "pair_id": UZ, "scenario_id": sc, "start": "now"})
    check((body.get("details") or {}).get("pair_id") == UZ, f"урок вдвоём на узбекском: {body}")
    check(a.ok("GET", "/v1/media")["items"] == [], "медиатека у узбекского не пуста")
    check(a.ok("GET", "/v1/practice/readings")["items"] == [], "тексты для чтения у узбекского")
    cards = a.ok("GET", "/v1/scenarios", params={"limit": 50})["items"]
    check(cards and all(x["scenario_id"] in c.data["uz_scenarios"] for x in cards),
          f"сценарии узбекского: {[x['scenario_id'] for x in cards][:5]}")
    det = a.ok("GET", f"/v1/scenarios/{cards[0]['scenario_id']}")
    op = det["opening"]
    check(is_uz(op["line_en"]) and all(is_uz(r["example_en"]) for r in op["replies"]) and "nodes" not in det
          and "line_pinyin" not in {k for k, v in op.items() if v}, f"превью сценария: {json.dumps(op, ensure_ascii=False)[:400]}")
    # английский — как раньше: дуэли доступны (409 не DUELS_NOT_AVAILABLE)
    e = c.lc.users["E"]
    set_pair(e, EN)
    r = e.req("POST", "/v1/game/duels", json={"opponent_member_id": member}, idem=True)
    check(r.status_code != 409 or r.json().get("code") != "DUELS_NOT_AVAILABLE", f"дуэль на английском: {r.text[:200]}")


# ---------------------------------------------------------------- AT-143 «Что нового» s11


def s_whats_new(c: s2.Ctx) -> None:
    a, p = c.lc.users["A"], c.lc.users["P"]
    note = note_of(a, NOTE_UZ)
    check(note and note["slug"] == "s11-uz" and note["illustration"] == "s11-uz" and note["audience"] == "existing"
          and "узбек" in note["title"].lower(), f"«Что нового» s11-uz взрослому: {str(note)[:300]}")
    assert note is not None
    links = {i["link"] for i in note["items"]}
    check("languages" in links and all(i["title"] and i["text"] for i in note["items"]), f"s11-uz: переходы {links}")
    check(note_of(p, NOTE_UZ) is not None, "s11-uz нет у взрослого с английским")
    k = c.lc.users["K"]
    nk = note_of(k, NOTE_UZ)
    check(nk is not None and nk["title"] == "Yangi til — oʻzbek tili", f"s11-uz на UZ-интерфейсе: {nk and nk['title']}")
    # проверка урока: 14+ — s11-check (переход «Уроки», своя иллюстрация), сразу после заметки о языке
    nc = note_of(a, NOTE_CHECK)
    check(nc is not None and nc["slug"] == "s11-check" and nc["illustration"] == "s11-check"
          and {i["link"] for i in nc["items"]} == {"lessons"} and note_of(a, NOTE_CHECK_KIDS) is None,
          f"«Что нового» s11-check взрослому: {str(nc)[:300]}")
    news = [x["slug"] for x in a.ok("GET", "/v1/news", params={"limit": 50})["items"]]
    # релиз 11.1: над заметками релиза 11 — s11-voice (14+, «Уроки»); над ней — итоги 2026 года
    check(news[:4] == ["y2026", "s11-voice", "s11-uz", "s11-check"], f"лента 14+: {news[:5]}")
    ny = note_of(a, NOTE_YEAR)
    check(ny is not None and ny["illustration"] == "y2026" and ny["items"][0]["link"] == "year_review"
          and note_of(a, NOTE_YEAR_KIDS) is None, f"«Что нового» y2026 взрослому: {str(ny)[:300]}")
    # страницы итогов: только счётчики самого ученика, разделы — по доменам
    yr = a.ok("GET", "/v1/year-review/2026")
    check(yr["year"] == 2026 and set(yr) >= {"has_activity", "days", "learning", "words", "game", "duels"},
          f"итоги 2026 года: {str(yr)[:300]}")
    nv = note_of(a, NOTE_VOICE)
    check(nv is not None and nv["illustration"] == "s11-voice" and {i["link"] for i in nv["items"]} == {"lessons"},
          f"«Что нового» s11-voice взрослому: {str(nv)[:300]}")
    p.switch(c.data["kid"])
    try:
        check(note_of(p, NOTE_UZ) is None and note_of(p, NOTE_CHECK) is None,
              "детскому профилю показана заметка об узбекском или взрослая о проверке урока")
        kn = note_of(p, NOTE_CHECK_KIDS)
        check(kn is not None and kn["illustration"] == "s11-check" and {i["link"] for i in kn["items"]} == {"lessons"},
              f"детская заметка s11-check-kids: {str(kn)[:300]}")
        s11 = [x["slug"] for x in p.ok("GET", "/v1/news", params={"limit": 50})["items"]
               if str(x.get("slug", "")).startswith("s11")]
        check(s11 == ["s11-check-kids"], f"детские заметки s11 (s11-voice детям нет): {s11}")
        ky = note_of(p, NOTE_YEAR_KIDS)
        check(ky is not None and ky["illustration"] == "y2026-kids" and note_of(p, NOTE_YEAR) is None,
              f"детская заметка y2026-kids: {str(ky)[:300]}")
        check(p.ok("GET", "/v1/year-review/2026")["duels"] is None, "итоги года ребёнка — с дуэлями")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-140/141 админка: язык uz, пара ru-uz, проверки


def s_admin(c: s2.Ctx) -> None:
    root = c.staff["root"]
    b = root.browser
    langs = {x["code"]: x for x in expect(b.get("/admin/v1/languages"), 200)["items"]}
    uz = langs.get("uz") or {}
    check(uz.get("script") == "Latn" and uz.get("status") == "active" and uz.get("variants") == ["uz-UZ"]
          and uz.get("tts") is None and uz.get("asr") is None, f"язык uz: {uz}")
    check(((langs.get("en") or {}).get("tts") or {}).get("provider") == "server", f"en.tts: {(langs.get('en') or {}).get('tts')}")
    pairs = {x["pair_id"]: x for x in expect(b.get("/admin/v1/language-pairs"), 200)["items"]}
    pu = pairs.get(UZ) or {}
    rd = pu.get("readiness") or {}
    check(pu.get("status") == "published" and pu.get("course_id") == UZ_COURSE and pu.get("audiences") == ["teens", "adults"]
          and pu.get("ui_locales") == ["ru"] and rd.get("lessons_published") == len(c.data["uz_order"])
          and (not c.data.get("uz_dx") or str(rd.get("diagnostic_test") or "").startswith("dx-uz-adult@")),
          f"пара ru-uz в «Языках»: {json.dumps(pu, ensure_ascii=False)[:400]}")
    # К5: ui_locales пары с курсом не меняется (локали — только вместе с контентом)
    body = {k: pu[k] for k in ("pair_id", "source", "target", "explanation_locales", "ui_locales", "title", "status",
                               "release_at", "course_id", "audiences")}
    body.update(ui_locales=["ru", "uz"], reason="e2e: попытка сменить локали контента пары с курсом")
    s2.ensure_step_up(root)
    r = expect(b.request("PUT", f"/admin/v1/language-pairs/{UZ}", json_body=body), 422, "PAIR_INVALID")
    check((r.get("details") or {}).get("field") == "ui_locales", f"PAIR_INVALID: {r}")
    # сухая проверка урока узбекского с ошибками (последний урок курса — не в путях учеников прогона)
    key = safe_key(c.data["uz_order"][-1])
    d = s3.detail(b, "lesson", key)
    pub = d["row"]["published_version"]
    check(isinstance(pub, int), f"урок {key}: нет опубликованной версии")
    base = expect(b.get(s3.content_path("lesson", key, pub)), 200)["payload"]
    opened = [x for x in d["versions"] if x["status"] in ("draft", "in_review")]
    if opened:
        check(opened[0]["status"] == "draft", f"урок {key}: открыта версия на проверке {opened[0]}")
        v = int(opened[0]["version"])
        print(f"      черновик v{v} прошлого прогона — взят снова", flush=True)
    else:
        v = expect(b.post(s3.content_path("lesson", key, tail="/versions"), {"from_version": pub}, headers=idem()), 201)["version"]
    cur = expect(b.get(s3.content_path("lesson", key, v)), 200)
    try:
        bad = copy.deepcopy(base)
        bad["examples"][0]["en"] = f"{bad['examples'][0]['en']} Yo'q."  # ASCII-апостроф — не канон (К2)
        bad["examples"][1]["en"] = f"{bad['examples'][1]['en']} Салом."  # кириллица в тексте изучаемого языка
        bad["title"] = {"ru": bad["title"]["ru"], "uz": "Dars"}  # перевод на узбекский выдал бы ответ (К5)
        upd = s3.put_version(b, "lesson", key, v, bad, cur["payload_hash"])
        val = expect(b.post(s3.content_path("lesson", key, v, "/validate")), 200)
        errs = {(e["path"], e["code"]) for e in val["errors"]}
        codes = {code for _, code in errs}
        check(val["ok"] is False and {"UZ_APOSTROPHE", "UZ_SCRIPT", "LOCALE_NOT_ALLOWED"} <= codes
              and any(p.startswith("payload.examples[0]") and code == "UZ_APOSTROPHE" for p, code in errs)
              and any(p.startswith("payload.examples[1]") and code == "UZ_SCRIPT" for p, code in errs)
              and any(p.startswith("payload.title") and code == "LOCALE_NOT_ALLOWED" for p, code in errs)
              and all(e.get("message") for e in val["errors"]), f"сухая проверка: {sorted(errs)}")
        expect(b.post(s3.content_path("lesson", key, v, "/submit")), 422, "CONTENT_INVALID")
    finally:
        now = expect(b.get(s3.content_path("lesson", key, v)), 200)
        s3.put_version(b, "lesson", key, v, base, now["payload_hash"])
    ok = expect(b.post(s3.content_path("lesson", key, v, "/validate")), 200)
    left = {e["code"] for e in ok["errors"]}
    check(left <= {"LOCALE_NOT_CHECKED"}, f"черновик с телом опубликованной версии: {ok['errors'][:3]}")
    check(s3.detail(b, "lesson", key)["row"]["published_version"] == pub, "опубликованная версия урока изменилась")
    print(f"      урок {key}: UZ_APOSTROPHE, UZ_SCRIPT, LOCALE_NOT_ALLOWED в сухой проверке, отправка — 422; черновик "
          f"v{v} возвращён к телу v{pub}; предупреждений {len(ok.get('warnings') or [])}; хеш {upd['payload_hash'][:8]}; "
          "ui_locales пары с курсом — 422 PAIR_INVALID", flush=True)


# ---------------------------------------------------------------- события и DLQ


def s_events(c: s2.Ctx) -> None:
    since = int(c.data["started_at"])
    unsent = {s: int(s1._psql(f"SELECT count(*) FROM {s}.outbox WHERE published_at IS NULL "
                              f"AND created_at >= to_timestamp({since}) AND created_at < now() - interval '30 seconds'"))
              for s in ("lessons", "learning_plan", "memory", "diagnostics")}
    check(not any(unsent.values()), f"outbox не опубликован: {unsent}")
    pairs = pj("SELECT coalesce(json_object_agg(p, n), '{}') FROM (SELECT envelope->'payload'->>'pair_id' p, count(*) n "
               "FROM lessons.outbox WHERE envelope->>'event_type' = 'lesson.session.started.v1' "
               f"AND created_at >= to_timestamp({since}) GROUP BY 1) x") or {}
    check(pairs.get(UZ, 0) >= 1, f"lesson.session.started.v1 по парам: {pairs}")
    after, before = s1.dlq_counts(), c.data.get("dlq_before", {})
    grown = {k: v - before.get(k, 0) for k, v in after.items() if v > before.get(k, 0)}
    check(not grown, f"новые сообщения в DLQ: {grown}")
    print(f"      занятия по парам: {pairs}", flush=True)


STEPS: list[tuple[str, Callable[[s2.Ctx], None], bool]] = [
    ("U00 стенд спринта 11: миграции, tts uz (fake, хранилище), маршруты, сид uz-core и пара ru-uz (RU, 14+), тест "
     "ru-uz; уборка", s_stand, True),
    ("U01 super_admin (bootstrap): вход с TOTP", s_staff, True),
    ("U02 ученики через telegram-bff: A (онбординг), E, L, D, R, K (UZ-интерфейс), V, родитель + ребёнок 10–13",
     s_learners, True),
    ("U03 AT-131 «Мои языки»: взрослому ru-en, ru-zh, ru-uz (голоса uz нет — К7, без дуэлей и медиа); ребёнку — "
     "без ru-uz, смена — 409 PAIR_NOT_AVAILABLE", s_languages, False),
    ("U04 AT-131 онбординг → узбекский «С нуля» → план с «Alifbo va tovushlar», A0, «Все уроки» A0–B1, всегда micro",
     s_onboarding_uz, False),
    ("U05 AT-133 урок узбекского, «Слова»: латиница в каноне, перевод RU, озвучка uz-UZ (fake), без «на слух» (К7), "
     "кириллица в озвучке — 422", s_uz_words, False),
    ("U06 AT-133/134 «Фразы»: подсказка RU, сборка, пропуск вводом — другой апостроф и регистр засчитаны, без "
     "апострофа — нет", s_uz_phrases, False),
    ("U07 AT-133/134 «Диалог и проверка»: голоса uz-UZ, кириллица в свободном ответе — 422, контрольный пропуск с "
     "другим апострофом засчитан, итоги", s_uz_dialogue, False),
    ("U08 AT-135 UZ-интерфейс + ru-uz: переводы и варианты по-русски, без пустых строк, инструкции RU/UZ",
     s_uz_interface, False),
    ("U09 AT-132 английский ↔ китайский ↔ узбекский: свои план, уровень, словарь; игра общая; SESSION_ACTIVE",
     s_switch, False),
    ("U10 AT-137/134 наборы A0–B1 → «Учить 5» и «Повторение дня» с вводом (апострофы, «почти»), словари не "
     "смешиваются", s_word_sets, False),
    ("U11 AT-138 «Проверить уровень» узбекского: A1 → рабочий уровень A2; на B1 не предлагается", s_level_check, False),
    ("U12 AT-138 диагностика ru-uz (банк U4): латиница, инструкции RU, аудирование uz-UZ, результат → рабочий "
     "уровень", s_diagnostics, False),
    ("U13 AT-139 ИИ: агенты *_uz из сида; свободный ответ с ASCII-апострофами; без опубликованного агента — варианты",
     s_ai, False),
    ("U14 AT-136/К7 голос пары — рычаг «Языки» (admin-bff): server → «на слух» в уроке и «Учить», озвучка; возврат",
     s_voice, False),
    ("U15 ru-uz: дуэли и уроки вдвоём — 409, медиа и чтение пусты; сценарии практики своей пары", s_features, False),
    ("U16 AT-143 «Что нового» s11-uz: взрослым (RU и UZ) — есть, ребёнку — нет; проверка урока — s11-check 14+ и "
     "s11-check-kids детям", s_whats_new, False),
    ("U17 AT-140/141 админка: язык uz, пара ru-uz (ui_locales [ru] защищены); сухая проверка — UZ_APOSTROPHE, "
     "UZ_SCRIPT, LOCALE_NOT_ALLOWED", s_admin, False),
    ("U18 события по паре, outbox опубликован, DLQ", s_events, False),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--admin-bff", default=os.environ.get("E2E_ADMIN_BFF", "http://127.0.0.1:8002"))
    ap.add_argument("--bff", default=TG_BFF)
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--cleanup", action="store_true", help="только уборка остатков прерванного прогона")
    args = ap.parse_args()
    if args.cleanup:
        done = cleanup_leftovers()
        print("уборка стенда (агенты *_uz, голос uz): " + ("; ".join(done) if done else "остатков прерванных прогонов нет"),
              flush=True)
        return 0
    tag = "U" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    base_tg = 9_300_000_000 + secrets.randbelow(40_000_000) * 10
    results: list[tuple[str, str, str]] = []
    with httpx.Client(base_url=args.bff, timeout=45) as tg:
        lc = s1.Ctx(bff=tg, tag=tag, base_tg=base_tg)
        lc.data["zone_day"] = s1.pick_zone(datetime.now(UTC), 10 * 60, 16 * 60, 13 * 60)
        c = s2.Ctx(bff=args.admin_bff, lc=lc, tag=tag)
        c.data["started_at"] = int(time.time()) - 1
        print(f"TilHero e2e (спринт 11, узбекский язык): admin-bff {args.admin_bff}, telegram-bff {args.bff}, "
              f"метка {tag}, Telegram ID от {base_tg + 1}, зона учеников {lc.data['zone_day']}\n", flush=True)
        blocked: str | None = None
        try:
            for name, fn, critical in STEPS:
                if blocked:
                    results.append((name, "SKIP", f"после сбоя «{blocked}»"))
                    print(f"SKIP  {name}", flush=True)
                    continue
                t0 = time.monotonic()
                try:
                    fn(c)
                    status, det = "PASS", ""
                except StepSkipped as exc:
                    status, det = "SKIP", str(exc)
                except Exception as exc:
                    status = "FAIL"
                    det = str(exc) if isinstance(exc, StepFailed) else f"{type(exc).__name__}: {exc}"
                    if args.verbose and not isinstance(exc, StepFailed):
                        traceback.print_exc()
                    if critical:
                        blocked = name
                dt = time.monotonic() - t0
                results.append((name, status, det))
                print(f"{status}  {name}  ({dt:.1f} c){'  — ' + det[:900] if det else ''}", flush=True)
        finally:
            try:  # агент *_uz и голос uz — всегда в исходном состоянии
                for line in cleanup_leftovers():
                    print(f"      уборка в конце прогона: {line}", flush=True)
            except Exception as exc:
                print(f"      уборка в конце прогона не удалась: {exc} — запустите --cleanup", flush=True)
    passed = sum(1 for r in results if r[1] == "PASS")
    failed = [r for r in results if r[1] == "FAIL"]
    skipped = [r for r in results if r[1] == "SKIP"]
    print(f"\nИтого: {passed}/{len(results)} PASS" + (f", {len(skipped)} SKIP" if skipped else "")
          + f" (выполнено проверок: {s1.CHECKS[0]})")
    (s1.E2E_DIR / "last-run-uz.json").write_text(json.dumps(
        {"tag": tag, "checks": s1.CHECKS[0], "results": [{"step": n, "status": s, "detail": d} for n, s, d in results]},
        ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
