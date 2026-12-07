# ruff: noqa: S608 — QA-скрипт dev-стенда: psql (SQL только из ключей/UUID сценария, проверенных регуляркой, и констант)
"""Сквозной сценарий спринта 10 TilHero «Китайский язык» (пара ru-zh, курс zh-core HSK 1–3, переключение языков) через
публичные API — как Mini App (telegram-bff) и браузер admin-web (admin-bff).

Предусловие: `infra/e2e/run_local.sh zh` (сброс учёток admin-identity + up + этот сценарий; ИИ, речь и озвучка — fake:
tts на стенде отвечает fake-синтезом и для zh-CN / zh-CN-m, проверка текста — настоящая). Отдельно, на уже поднятом
стенде со свежим bootstrap-сотрудником:
    uv run python infra/e2e/scenario_zh.py [--admin-bff http://127.0.0.1:8002] [--bff http://127.0.0.1:8001] [-v]
    uv run python infra/e2e/scenario_zh.py --cleanup   # только уборка остатков прерванного прогона

Что проверяется (docs/sprint10/PLAN.md): «Мои языки» и смена пары (AT-116, AT-117), план «Пиньинь и тоны» и подписи
HSK, короткий урок китайского до итогов (AT-118, AT-121), словарь, «Повторение дня» и наборы HSK по паре (AT-122),
«Проверить уровень» китайского (AT-123), диагностика ru-zh (AT-124), ИИ на китайском (AT-125), дуэли / уроки вдвоём /
медиа / чтение для ru-zh недоступны, «Что нового» s10-zh (AT-129), админка: проверка пиньиня и пара ru-zh (AT-126/127).
Число уроков, наборов, слов и сценариев не зашито — сверяется с каталогом в БД (сид дополняется миграциями).

Доменные сервисы напрямую не вызываются; прямой доступ к БД (psql) — только чтение того, чего нет в API: сид catalog
(курс, модули, уроки, наборы, сценарии), ключи заданий и тела версий контента сессии (ученику не отдаются), банк теста
диагностики с ключами, outbox (события), usage ai-gateway (какой агент отвечал), версии агентов ИИ.
ТЕСТОВЫЕ ИЗМЕНЕНИЯ БД (только dev-стенд, только свои ученики, как в scenario_memory / scenario_words):
  * «прошло 4 дня» — сроки карточек своего ученика и его прошлые сессии повторения сдвигаются в прошлое, чтобы слова
    обеих пар пришли в «Повторение дня» без ожидания;
  * AT-125 «без агента — варианты»: на стенде черновики агентов `*_zh` сида публикует сам ai-gateway (прогон золотых
    тестов на fake при старте, AI_ALLOW_FAKE_TEST_PUBLISH — как `teaching_coach` v2), поэтому на время шага у
    `conversation_partner_zh` снимается опубликованная версия (`ai_gateway.agent_rollout.published_version = NULL`) —
    ровно состояние «черновик, владелец ещё не опубликовал»; в finally шага версия возвращается (остаток прерванного
    прогона — Z00 / `--cleanup` по `.dev/e2e/zh-restore.json`).

Что сценарий меняет в общем стенде и как возвращает: версия агента (см. выше); черновик урока китайского в админке
(сухая проверка с ошибкой пиньиня) — тело черновика в finally возвращается к опубликованному (сам черновик остаётся,
как в scenario_content; следующий прогон берёт его же). Планы, уровни, карточки, сессии — у учеников прогона.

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
import unicodedata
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

try:  # тот же классификатор, что у провайдера fake для conversation_partner_zh — сценарий предсказывает намерение
    from tilhero_ai_gateway.providers.fake import classify_intent_zh as fake_intent_zh
except ImportError:  # pragma: no cover — только вне workspace
    fake_intent_zh = None

check, expect, wait_for = s1.check, s1.expect, s1.wait_for
StepFailed, StepSkipped = s1.StepFailed, s1.StepSkipped
Staff = s2.Staff
idem = s2.idem
need, pj, safe_key = s3.need, s3.pj, s3.safe_key

TG_BFF = s2.TG_BFF
LESSONS, MEMORY = s4.LESSONS, s5.MEMORY
EN, ZH = "ru-en", "ru-zh"
EN_COURSE, ZH_COURSE = "en-core", "zh-core"
ZH_FIRST_MODULE = "zh-m0-pinyin"
EN_SET = s9.VERBS  # «Глаголы: первые слова» (A0, все аудитории)
BANDS = ("A0", "A1", "A2", "B1", "B2")
ZH_BANDS = ("A0", "A1", "A2", "B1")
PARTS = ["words", "phrases", "dialogue"]
ZH_VOICES = {"zh-CN", "zh-CN-m"}
ZH_AGENTS = ("teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh")
SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"  # ai-gateway SEED_ACTOR_ID (автор сида, системный)
ZH_REVIEW_TYPES = {"intro", "meaning_choice", "listen_choice", "hanzi_choice", "pinyin_choice"}
FEATURES = ("duels", "pair_lessons", "media", "reading", "pronunciation")
RESTORE_FILE = s1.E2E_DIR / "zh-restore.json"
# «Что нового» s10 (experience-config 0013): id — uuid5 сида experience-config
SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")
NOTE_ZH = str(uuid.uuid5(SEED_NS, "release_note:s10-zh"))
# миграции спринтов 10–11 (голова alembic каждого сервиса — актуальная; новые миграции — только новые номера): спринт 11
# добавил catalog 0009–0010 (язык uz, сид uz-core), diagnostics 0005 (тест ru-uz), ai-gateway 0011 (агенты *_uz),
# experience-config 0014 («Что нового» s11); memory, learning-plan и gamification — без новых миграций
HEADS = {"catalog": "0010", "diagnostics": "0005", "ai_gateway": "0011", "memory": "0003", "learning_plan": "0009",
         "gamification": "0005", "experience_config": "0015"}

HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
LATIN = re.compile(r"[A-Za-z]")
CYR = re.compile(r"[А-Яа-яЁё]")
# учебные задания короткого урока (lessons domain/micro.py): + спринт 10 — tc (тон), pc (пиньинь), hc (иероглиф)
ZH_ITEM_ID = re.compile(r"^(?:(mc|ec|lc|tc|pc|hc)-kw-(\d{1,3})|(pm|as|gf)-ex-(\d{1,3})|mp-1)$")
_ELLIPSIS = re.compile(r"\s*(…|\.\.\.)\s*")
_EDGE = re.compile(r"^[\s«\"'(（“]+|[\s.,!?;:…»\"')）。，！？：；、”]+$")
SENT_END = set("。！？!?.")


# =============================================================================================== помощники


def has_han(text: Any) -> bool:
    return isinstance(text, str) and HAN.search(text) is not None


def is_pinyin(text: Any) -> bool:
    """Пиньинь: латиница с тоновыми знаками, без иероглифов, кириллицы и цифр тонов."""
    return (isinstance(text, str) and bool(text.strip()) and LATIN.search(text) is not None and not has_han(text)
            and not CYR.search(text) and not re.search(r"[a-zü][1-5]\b", text))


def toneless(pin: str) -> str:
    """Пиньинь без тоновых знаков (сравнение «тот же слог, другой тон»)."""
    return "".join(ch for ch in unicodedata.normalize("NFD", pin.lower()) if not unicodedata.combining(ch))


def is_punct(tok: str) -> bool:
    return not any(ch.isalnum() for ch in tok)


def han_only(text: str) -> str:
    return "".join(ch for ch in text if not is_punct(ch) and not ch.isspace())


def zh_forms(word: dict[str, Any]) -> list[str]:
    """Формы ключевого слова (иероглифы): альтернативы через «/», без многоточий и краевой пунктуации."""
    out: list[str] = []
    for part in str(word.get("en") or "").split("/"):
        form = "".join(_EDGE.sub("", _ELLIPSIS.sub("", part)).split())
        if form and has_han(form) and form not in out:
            out.append(form)
    return out


def zh_pinyin(word: dict[str, Any]) -> str | None:
    """Пиньинь первой формы слова (у слова с альтернативами «/» — первая часть)."""
    raw = str(word.get("pinyin") or "").strip()
    parts = [p.strip() for p in raw.split("/")]
    if len(parts) > 1:
        return parts[0] if len(parts) == len(str(word.get("en") or "").split("/")) else None
    return raw or None


def speak(u: s1.U, text: str, variant: str = "zh-CN", status: int = 200) -> None:
    sp = u.req("POST", "/v1/speech", json={"text": text, "variant": variant})
    if status == 200:
        check(sp.status_code == 200 and sp.headers.get("content-type", "").startswith("audio/mpeg") and sp.content,
              f"озвучка «{text}» ({variant}): {sp.status_code} {sp.headers.get('content-type')} {sp.text[:200]}")
    else:
        check(sp.status_code == status and sp.json().get("code") == "TEXT_INVALID",
              f"озвучка «{text}» ({variant}) — ожидали {status} TEXT_INVALID: {sp.status_code} {sp.text[:200]}")


def languages(u: s1.U) -> dict[str, Any]:
    return u.ok("GET", "/v1/languages")


def set_pair(u: s1.U, pair: str) -> dict[str, Any]:
    r = u.ok("PUT", "/v1/languages/active", json={"pair_id": pair})
    check(r["active_pair_id"] == pair and r["plan"]["course_pair"] == pair, f"смена языка на {pair}: {str(r)[:300]}")
    return r


def catalog_pairs() -> dict[str, dict[str, Any]]:
    return pj("SELECT coalesce(json_object_agg(pair_id, json_build_object('status', status, 'course_id', course_id, "
              "'audiences', audiences, 'target', target)), '{}') FROM catalog.language_pairs") or {}


def published_word_sets(course: str) -> dict[str, dict[str, Any]]:
    """Опубликованные наборы слов курса: set_id → {audience, level, category, words}."""
    return {k: v for k, v in (pj(
        "SELECT coalesce(json_object_agg(cv.key, json_build_object('audience', cv.payload->'audience', 'level', "
        "cv.payload->>'level', 'category', cv.payload->>'category', 'course_id', cv.payload->>'course_id', 'words', "
        "jsonb_array_length(cv.payload->'words'))), '{}') FROM catalog.content_versions cv "
        "JOIN catalog.content_pointers p ON p.kind = cv.kind AND p.key = cv.key "
        "AND p.published_version = cv.version WHERE cv.kind = 'word_set'") or {}).items() if v["course_id"] == course}


def word_set_payload(set_id: str) -> dict[str, Any]:
    p = pj("SELECT cv.payload FROM catalog.content_versions cv JOIN catalog.content_pointers p ON p.kind = cv.kind "
           f"AND p.key = cv.key AND p.published_version = cv.version WHERE cv.kind = 'word_set' AND cv.key = '{safe_key(set_id)}'")
    check(isinstance(p, dict), f"набора {set_id} нет в catalog")
    return p


def course_lessons(course: dict[str, Any], modules: dict[str, Any]) -> list[str]:
    return [lid for m in course.get("module_ids") or [] for lid in (modules.get(m) or {}).get("lesson_ids") or []]


def is_zh_micro(item: dict[str, Any]) -> bool:
    return bool(item.get("practice")) and ZH_ITEM_ID.fullmatch(str(item.get("item_id") or "")) is not None


def assemble_tokens(ex: dict[str, Any], opts: list[str]) -> list[str] | None:
    """Слова сборки по `tokens` примера: пример целиком или его первое предложение (как lessons)."""
    toks = list(ex.get("tokens") or [])
    words = [t for t in toks if not is_punct(t)]
    if sorted(words) == sorted(opts):
        return words
    cut = next((k for k, t in enumerate(toks) if is_punct(t) and any(ch in SENT_END for ch in t)), None)
    if cut is not None:
        first = [t for t in toks[:cut + 1] if not is_punct(t)]
        if sorted(first) == sorted(opts):
            return first
    return None


def zh_micro_answer(item: dict[str, Any], lesson: dict[str, Any], *, right: bool = True) -> dict[str, Any]:
    """Ответ «как ученик, который помнит урок» на учебное задание короткого урока китайского (по ключевым словам и
    примерам урока из catalog): верный или заведомо неверный. Верный вариант обязан быть ровно один."""
    m = ZH_ITEM_ID.fullmatch(str(item["item_id"]))
    check(m is not None, f"не учебное задание короткого урока: {item['item_id']}")
    assert m is not None
    typ, opts = item["item_type"], list(item.get("options") or [])
    if typ in ("match_pairs", "meaning_choice"):
        return s4.micro_answer(item, lesson, right=right)
    words = lesson.get("key_words") or []
    examples = lesson.get("examples") or []
    if typ == "assemble":
        j = int(m.group(4)) - 1
        toks = assemble_tokens(examples[j], opts)
        check(toks is not None, f"сборка {item['item_id']}: слова {opts} не из tokens примера «{examples[j]['en']}»")
        assert toks is not None
        rev = list(reversed(toks))
        return {"answer": toks if right else (rev if rev != toks else toks[1:] + toks[:1])}
    if typ == "gap_fill":
        j = int(m.group(4)) - 1
        text = str(examples[j]["en"])
        pre, _, suf = str(item["prompt_en"]).partition("___")
        check(text.startswith(pre) and text.endswith(suf) and len(text) > len(pre) + len(suf),
              f"пропуск {item['item_id']}: «{item['prompt_en']}» не из примера «{text}»")
        ans = text[len(pre):len(text) - len(suf)]
        good = [k for k, o in enumerate(opts) if o == ans]
    else:
        w = words[int(m.group(2)) - 1]
        if typ in ("tone_choice", "pinyin_choice"):
            want = {zh_pinyin(w)}
        else:  # listen_choice, hanzi_choice — иероглифы слова
            want = set(zh_forms(w)) or {str(w["en"])}
        good = [k for k, o in enumerate(opts) if o in want]
    check(len(good) == 1, f"{typ} {item['item_id']}: верных вариантов {len(good)} среди {opts} — варианты неоднозначны")
    if right:
        return {"answer": good[0]}
    return {"answer": next(k for k in range(len(opts)) if k not in good)}


def zh_answer_body(step: dict[str, Any], lesson: dict[str, Any] | None, keys: dict[str, list[dict[str, Any]]], *,
                   right: bool = True) -> dict[str, Any]:
    item = step["item"]
    if is_zh_micro(item):
        check(lesson is not None, "учебное задание без урока в версиях сессии")
        assert lesson is not None
        return zh_micro_answer(item, lesson, right=right)
    return {"answer": s9.control_value(item, s9.control_item(keys, item), right=right)}


def check_zh_item(item: dict[str, Any], lesson: dict[str, Any] | None) -> None:
    """Поля задания китайского (bff.ts «Спринт 10 · поток C»): язык, пиньинь, ключа ответа нет."""
    typ = item["item_type"]
    opts = list(item.get("options") or [])
    check(item.get("lang") == "zh", f"{item['item_id']} ({typ}): lang {item.get('lang')!r}")
    check(not set(item) & {"answer", "correct", "tokens", "ref"}, f"{item['item_id']}: ключ ответа в задании {set(item)}")
    if typ == "tone_choice":
        check(has_han(item["speech_text"]) and not LATIN.search(item["speech_text"]) and has_han(item["prompt_en"])
              and item.get("prompt_pinyin") is None and len(opts) >= 2 and all(is_pinyin(o) for o in opts)
              and len(set(opts)) == len(opts) and len({toneless(o).replace(" ", "") for o in opts}) == 1,
              f"tone_choice: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "pinyin_choice":
        check(has_han(item["prompt_en"]) and item.get("prompt_pinyin") is None and item["speech_text"] is None
              and len(opts) >= 2 and all(is_pinyin(o) for o in opts) and len(set(opts)) == len(opts),
              f"pinyin_choice: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "hanzi_choice":
        check(item["prompt_en"] == "" and is_pinyin(item.get("prompt_pinyin")) and item.get("options_pinyin") is None
              and all(has_han(o) and not LATIN.search(o) for o in opts) and item["instruction"]["ru"],
              f"hanzi_choice: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "listen_choice":
        check(has_han(item["speech_text"]) and not LATIN.search(item["speech_text"])
              and all(has_han(o) for o in opts), f"listen_choice: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "assemble":
        check(item["prompt_en"] == "" and opts and all(has_han(o) and not is_punct(o) and " " not in o for o in opts)
              and (item.get("options_pinyin") is None or len(item["options_pinyin"]) == len(opts)),
              f"assemble: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "gap_fill":
        check("___" in item["prompt_en"] and has_han(item["prompt_en"])
              and (item.get("prompt_pinyin") is None or "___" in item["prompt_pinyin"]),
              f"gap_fill: {json.dumps(item, ensure_ascii=False)[:400]}")
    elif typ == "match_pairs":
        pl = item["pairs"] or {}
        check(all(has_han(x) for x in pl.get("left") or []) and (pl.get("left_pinyin") is None
                                                                  or len(pl["left_pinyin"]) == len(pl["left"])),
              f"match_pairs: {pl}")
    if typ in ("meaning_choice",) and item.get("prompt_pinyin") is not None:
        check(is_pinyin(item["prompt_pinyin"]), f"meaning_choice: пиньинь {item['prompt_pinyin']!r}")


def leaks(since: int) -> list[str]:
    """Ключи ответов в ответах ученику (уроки и сессии) после позиции since в журнале s4.LEARNER_BODIES."""
    out: list[str] = []
    for mt, p, b in s4.LEARNER_BODIES[since:]:
        for name in ("answer", "tokens", "control_items", "ref"):
            out += [f"{mt} {p}: {k}" for k in s4.keys_named(b, name)]
    return out


def zh_walk(u: s1.U, sid: str, step: dict[str, Any], content: dict[str, Any], keys: dict[str, list[dict[str, Any]]],
            *, stop: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Урок китайского «как ученик» до stop(шаг): задания — верно, ролевая игра — вариантами к успеху, открытое
    задание — «не знаю», остальное — «Дальше»."""
    lesson, scn = content.get("lesson"), content.get("scenario")
    for _ in range(150):
        if stop(step) or step["type"] == "done":
            return step
        t = step["type"]
        if t == "roleplay":
            check(scn is not None, "шаг roleplay без сценария в версиях сессии")
            step = s4.play(u, sid, step, scn, "success")
            continue
        if t == "item":
            body = zh_answer_body(step, lesson, keys)
        elif t == "open_answer":
            body = {"dont_know": True}
        else:
            body = {}
        step = s4.post_step(u, sid, step, body)["next"]
    raise StepFailed("урок не дошёл до цели за 150 шагов")


def review_right(u: s1.U, task: dict[str, Any], cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Верный ответ на задание «Повторения» китайского по карточке (иероглифы, перевод, пиньинь)."""
    t = task["type"]
    if t == "intro":
        return {}
    card = s5.card_info(u, task["card_id"], cache)
    opts = task["options"]
    if t == "meaning_choice":
        want = {card["gloss"]["ru"], card["gloss"]["uz"]}
    elif t == "pinyin_choice":
        want = {card.get("pinyin")}
    else:  # listen_choice, hanzi_choice
        want = {card["text_en"]}
    idx = [i for i, o in enumerate(opts) if o in want]
    check(len(idx) == 1, f"{t}: верный вариант {want} среди {opts}")
    return {"choice": idx[0]}


def run_zh_review(u: s1.U, sid: str, cache: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Сессия повторения китайского до конца: все задания — с выбором (К8). → журнал заданий."""
    log: list[dict[str, Any]] = []
    task = s5.current(u, sid)
    while task is not None:
        check(len(log) < 120, "повторение не закончилось за 120 заданий")
        check(task["type"] in ZH_REVIEW_TYPES and task["answer_kind"] in ("none", "choice") and task.get("lang") == "zh"
              and task["voice"] in ZH_VOICES and not task["tiles"] and "first_letter" not in task["hints"],
              f"задание китайского не «с выбором»: {json.dumps(task, ensure_ascii=False)[:400]}")
        p = task["prompt"]
        if task["type"] == "intro":
            check(has_han(p["text_en"]) and is_pinyin(p.get("pinyin")), f"знакомство: {p}")
        if task["type"] == "pinyin_choice":
            check(has_han(p["text_en"] or p.get("prompt_en")) and p.get("pinyin") is None
                  and all(is_pinyin(o) for o in task["options"]), f"pinyin_choice: {task}")
        if task["type"] == "hanzi_choice":
            check(all(has_han(o) for o in task["options"]), f"hanzi_choice: {task}")
        if task["type"] == "listen_choice":
            check(has_han(p["speech_text"]) and not LATIN.search(p["speech_text"]), f"listen_choice: {p}")
            if not any(x["task"]["type"] == "listen_choice" for x in log):
                speak(u, p["speech_text"], task["voice"])
        r = s5.post_answer(u, sid, task, review_right(u, task, cache))
        log.append({"task": task, "result": r})
        task = r["next"]
    return log


def dictionary_texts(u: s1.U) -> list[dict[str, Any]]:
    return s5.dictionary(u)


def overview(u: s1.U) -> dict[str, Any]:
    return u.ok("GET", "/v1/memory/overview")


def cards_by_pair(user_id: str) -> dict[str, int]:
    return pj("SELECT coalesce(json_object_agg(pair_id, n), '{}') FROM (SELECT pair_id, count(*) n FROM memory.cards "
              f"WHERE user_id = '{s1.uid(user_id)}' AND status <> 'archived' GROUP BY pair_id) x") or {}


def outbox_rows(schema: str, event: str, where: str) -> list[dict[str, Any]]:
    check(schema in ("lessons", "learning_plan", "diagnostics") and re.fullmatch(r"[a-z_.]+v\d", event), event)
    return pj("SELECT coalesce(json_agg(envelope->'payload' ORDER BY created_at), '[]') FROM "
              f"{schema}.outbox WHERE envelope->>'event_type' = '{event}' AND {where}") or []


def usage_of(sid: str) -> list[dict[str, Any]]:
    return pj("SELECT coalesce(json_agg(json_build_object('agent_id', agent_id, 'status', status, 'reason', reason, "
              f"'version', version) ORDER BY seq), '[]') FROM ai_gateway.usage WHERE session_id = '{s1.uid(sid)}'") or []


def rollout(agent: str) -> int | None:
    check(agent in ZH_AGENTS, agent)
    v = s1._psql(f"SELECT published_version FROM ai_gateway.agent_rollout WHERE agent_id = '{agent}'")
    return int(v) if v else None


def restore_agents(reason: str) -> list[str]:
    """Остаток прерванного шага Z12: вернуть опубликованную версию агента *_zh (по .dev/e2e/zh-restore.json)."""
    done: list[str] = []
    if not RESTORE_FILE.exists():
        return done
    data = json.loads(RESTORE_FILE.read_text())
    for agent, v in (data.get("agent_rollout") or {}).items():
        check(agent in ZH_AGENTS and isinstance(v, int), f"файл восстановления: {agent} {v}")
        if rollout(agent) is None:
            s1._psql(f"UPDATE ai_gateway.agent_rollout SET published_version = {int(v)} "
                     f"WHERE agent_id = '{agent}' AND published_version IS NULL RETURNING agent_id")
            done.append(f"{agent}: снова опубликована v{v} ({reason})")
    RESTORE_FILE.unlink(missing_ok=True)
    return done


def cleanup_leftovers() -> list[str]:
    if s1._psql("SELECT to_regclass('ai_gateway.agent_rollout') IS NOT NULL") != "t":
        return []
    return restore_agents("уборка после прерванного прогона")


def note_of(u: s1.U, note_id: str) -> dict[str, Any] | None:
    return next((x for x in u.ok("GET", "/v1/news", params={"limit": 50})["items"] if x["release_note_id"] == note_id),
                None)


def first_zh_lesson_with_scenario(c: s2.Ctx, exclude: set[str]) -> str:
    lessons = c.data["zh_lessons"]
    for lid in c.data["zh_order"]:
        if lid not in exclude and lessons[lid].get("scenario_id") and lessons[lid]["level"] in ("A0", "A1"):
            return lid
    raise StepFailed("в курсе zh-core нет урока A0–A1 со сценарием")


# =============================================================================================== шаги


def s_stand(c: s2.Ctx) -> None:
    for name, url in [("lessons", f"{LESSONS}/health/ready"), ("memory", f"{MEMORY}/health/ready"),
                      ("catalog", f"{s3.CATALOG}/health/ready"), ("learning-plan", f"{s1.LEARNING_PLAN}/health/ready"),
                      ("assessment", f"{s4.ASSESSMENT}/health/ready"), ("ai-gateway", f"{s4.AI_GATEWAY}/health/ready"),
                      ("tts", "http://127.0.0.1:8115/health/ready"), ("diagnostics", "http://127.0.0.1:8111/health/ready"),
                      ("experience-config", f"{s1.EXPERIENCE}/health/ready"), ("admin-bff", f"{c.bff}/health/ready"),
                      ("telegram-bff", f"{TG_BFF}/health/ready")]:
        r = httpx.get(url, timeout=5)
        check(r.status_code == 200, f"{name} не ready: {r.status_code} {r.text[:200]}")
    # миграции спринта 10 применены (голова alembic каждой схемы)
    heads = {s: s1._psql(f"SELECT version_num FROM {s}.alembic_version") for s in HEADS}
    check(heads == HEADS, f"миграции спринтов 10–11: {heads} (ожидали {HEADS})")
    # tts на стенде: fake-синтез и для zh-*, китайский включён (окружение процесса стенда)
    try:
        pid = int((s1.ROOT / ".dev" / "run" / "tts.pid").read_text().strip())
        raw = Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace")
        env = dict(kv.split("=", 1) for kv in raw.split("\x00") if "=" in kv)
        check(env.get("TTS_ENGINE") == "fake" and env.get("TTS_ZH_ENABLED") == "true",
              f"tts: TTS_ENGINE={env.get('TTS_ENGINE')!r} TTS_ZH_ENABLED={env.get('TTS_ZH_ENABLED')!r}")
    except (OSError, ValueError):
        print("      окружение tts не читается (/proc) — TTS_ZH_ENABLED не сверен", flush=True)
    # маршруты спринта 10 есть (без сессии — 401, а не 404)
    missing = []
    for method, path in (("GET", "/v1/languages"), ("PUT", "/v1/languages/active")):
        r = httpx.request(method, f"{TG_BFF}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"telegram-bff {method} {path} → {r.status_code}")
    for path in ("/admin/v1/languages", "/admin/v1/language-pairs"):
        r = httpx.get(f"{c.bff}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"admin-bff GET {path} → {r.status_code}")
    check(not missing, f"маршруты спринта 10 не готовы: {missing}")
    for line in cleanup_leftovers():
        print(f"      уборка: {line}", flush=True)
    # сид китайского (catalog 0007–0008): пара ru-zh опубликована с курсом и аудиториями, курс с подписями HSK
    pairs = catalog_pairs()
    zh = pairs.get(ZH) or {}
    check(zh.get("status") == "published" and zh.get("course_id") == ZH_COURSE and zh.get("target") == "zh"
          and zh.get("audiences") == ["teens", "adults"], f"пара ru-zh: {zh}")
    check((pairs.get(EN) or {}).get("status") == "published" and pairs[EN]["audiences"] is None, f"пара ru-en: {pairs.get(EN)}")
    course = s3.published("course").get(ZH_COURSE) or {}
    modules = s3.published("module")
    lessons = s3.published("lesson")
    labels = course.get("level_labels") or {}
    check(course.get("pair_id") == ZH and course.get("level_start") == "A0" and course.get("level_end") == "B1"
          and (course.get("module_ids") or [None])[0] == ZH_FIRST_MODULE
          and labels.get("A1", {}).get("ru") == "HSK 1" and labels.get("B1", {}).get("ru") == "HSK 3",
          f"курс zh-core: {json.dumps({k: course.get(k) for k in ('pair_id', 'level_start', 'level_end', 'level_labels')}, ensure_ascii=False)}")
    order = course_lessons(course, modules)
    zh_lessons = {lid: lessons[lid] for lid in order if lid in lessons}
    check(order and len(zh_lessons) == len(order) and all(lid.startswith("zh-l-") for lid in order)
          and all(les["audience"] == ["teens", "adults"] and les["level"] in ZH_BANDS for les in zh_lessons.values()),
          f"уроки zh-core: {len(zh_lessons)} из {len(order)}")
    m0 = (modules.get(ZH_FIRST_MODULE) or {}).get("lesson_ids") or []
    check(m0 and all(zh_lessons[x]["level"] == "A0" for x in m0), f"модуль «Пиньинь и тоны»: {m0}")
    sets = published_word_sets(ZH_COURSE)
    check(sets and all(k.startswith("zh-ws-") and v["level"] in ZH_BANDS and v["audience"] == ["teens", "adults"]
                       for k, v in sets.items()) and {v["category"] for v in sets.values()} == {"pos", "topic"},
          f"наборы zh-core: {len(sets)}")
    zh_scen = {k: v for k, v in s3.published("scenario").items() if v.get("pair_id") == ZH}
    check(zh_scen and all(k.startswith("zh-sc-") for k in zh_scen), f"сценарии ru-zh: {sorted(zh_scen)[:5]}")
    # тест диагностики ru-zh опубликован (diagnostics 0004)
    dx = pj("SELECT coalesce(json_agg(json_build_object('test_id', test_id, 'version', version, 'audience', audience, "
            "'status', status)), '[]') FROM diagnostics.tests WHERE pair_id = 'ru-zh'") or []
    check(any(t["test_id"] == "dx-zh-adult" and t["status"] == "published" for t in dx), f"тесты ru-zh: {dx}")
    c.data.update(zh_course=course, zh_lessons=zh_lessons, zh_order=order, zh_m0=m0, zh_sets=sets,
                  zh_scenarios=zh_scen, en_sets=published_word_sets(EN_COURSE))
    c.data["dlq_before"] = s1.dlq_counts()
    c.data["policy"] = expect(httpx.get(f"{TG_BFF}/v1/legal/policy", params={"lang": "ru"}), 200)
    c.lc.data["policy"] = c.data["policy"]
    words = sum(int(v["words"]) for v in sets.values())
    print(f"      курс {ZH_COURSE}: модулей {len(course['module_ids'])}, уроков {len(order)} "
          f"({dict(Counter(v['level'] for v in zh_lessons.values()))}); наборов {len(sets)} ({words} слов); "
          f"сценариев {len(zh_scen)}; тесты ru-zh {[t['test_id'] for t in dx]}", flush=True)


def s_staff(c: s2.Ctx) -> None:
    s3.warm_admin_identity(c)
    root = Staff(c.browser("root"), s2.BOOT_EMAIL, s2.BOOT_PASSWORD, display_name="Администратор")
    c.staff["root"] = root
    c.remember("пароль bootstrap", s2.BOOT_PASSWORD)
    r = root.browser.post("/admin/v1/auth/login", {"email": s2.BOOT_EMAIL, "password": s2.BOOT_PASSWORD})
    if r.status_code == 401:
        raise StepFailed("bootstrap-учётка уже использована — запускайте `run_local.sh zh` (сбрасывает учётки "
                         "admin-identity)")
    me = s2.login(c, root, expect_next=["password_change", "mfa_enroll", "done"])
    check(me["staff"]["role"] == "super_admin"
          and {"content.read", "content.edit", "ai.read"} <= set(me["permissions"]), me["staff"])


def s_learners(c: s2.Ctx) -> None:
    lc = c.lc
    z = lc.data["zone_day"]
    # A — онбординг с китайским «С нуля»; E — английский → китайский → английский; L — «Проверить уровень»;
    # D — диагностика ru-zh; R — ИИ в ролевой игре; P — родитель + ребёнок 10–13
    a = lc.user("A", "Азиз")
    s1.onboard(a, zone=z, complete=False)
    for role, name in (("E", "Эльдор"), ("L", "Лола"), ("D", "Дильноза"), ("R", "Рустам"), ("P", "Парвина")):
        s1.onboard(lc.user(role, name), zone=z)
    p = lc.users["P"]
    kid = p.ok("POST", "/v1/learners", 201, json={"display_name": f"Камрон {c.tag}K", "age_band": "10-13"}, idem=True)
    c.data["kid"] = kid["learner_id"]
    c.data["marker"] = f"Zh{c.tag}x"
    p.switch(kid["learner_id"])
    try:
        check(p.session["learner"]["kind"] == "child", p.session["learner"])
        s1.plan_patch(p, {"goal": "study", "level_self": "zero", "schedule": {
            "preset": "daily", "preferred_time": "17:00", "duration_min": 15, "reminders_enabled": False,
            "timezone": z}})
        p.ok("POST", "/v1/plan/onboarding/complete")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-116 «Мои языки»: взрослый и ребёнок


def s_languages(c: s2.Ctx) -> None:
    e, p = c.lc.users["E"], c.lc.users["P"]
    pairs = catalog_pairs()
    labels = c.data["zh_course"]["level_labels"]
    ml = languages(e)
    got = {x["pair_id"]: x for x in ml["pairs"]}
    want = {k for k, v in pairs.items() if v["status"] != "archived" and (v["audiences"] is None or "adults" in v["audiences"])}
    check(ml["active_pair_id"] == EN and set(got) == want, f"«Мои языки» взрослого: active {ml['active_pair_id']}, "
          f"пары {sorted(got)} (ожидали {sorted(want)})")
    check(ml["pairs"][0]["pair_id"] == EN, f"порядок пар: {[x['pair_id'] for x in ml['pairs']]}")
    zh, en = got[ZH], got[EN]
    check(zh["available"] is True and zh["status"] == "published" and zh["target"] == "zh" and zh["title"]["ru"]
          and zh["title"]["uz"] and zh["level_labels"] == labels and all(zh["features"][f] is False for f in FEATURES),
          f"ru-zh в «Мои языки»: {json.dumps(zh, ensure_ascii=False)[:400]}")
    check(en["available"] is True and en["level_labels"] is None and all(en["features"][f] is True for f in FEATURES),
          f"ru-en в «Мои языки»: {json.dumps(en, ensure_ascii=False)[:300]}")
    check(all(x["available"] is False for k, x in got.items() if pairs[k]["status"] != "published"), "«скоро» доступны")
    # неверный формат пары — 422; неопубликованная пара — 409
    e.ok("PUT", "/v1/languages/active", 422, json={"pair_id": "ru_zh"})
    planned = sorted(k for k in got if pairs[k]["status"] == "planned")
    if planned:
        body = e.ok("PUT", "/v1/languages/active", 409, "PAIR_NOT_AVAILABLE", json={"pair_id": planned[0]})
        check((body.get("details") or {}).get("pair_id") == planned[0], f"PAIR_NOT_AVAILABLE: {body}")
    # та же пара — 200 без изменений плана
    v0 = e.ok("GET", "/v1/plan")["version"]
    same = set_pair(e, EN)
    check(same["plan"]["version"] == v0, f"та же пара — новая версия плана: {v0} → {same['plan']['version']}")
    # ребёнок 10–13: ru-zh не видит, сменить на неё нельзя (ни из «Мои языки», ни правкой плана)
    p.switch(c.data["kid"])
    try:
        mk = languages(p)
        kp = {x["pair_id"] for x in mk["pairs"]}
        check(mk["active_pair_id"] == EN and ZH not in kp and EN in kp, f"«Мои языки» ребёнка: {sorted(kp)}")
        body = p.ok("PUT", "/v1/languages/active", 409, "PAIR_NOT_AVAILABLE", json={"pair_id": ZH})
        check((body.get("details") or {}).get("pair_id") == ZH, f"PAIR_NOT_AVAILABLE ребёнку: {body}")
        s1.plan_patch(p, {"course_pair": ZH}, 409, "PAIR_NOT_AVAILABLE")
        check(p.ok("GET", "/v1/plan")["course_pair"] == EN, "план ребёнка сменил пару")
        tr = s9.tree(p)
        check(tr["course_id"] == EN_COURSE and tr["level_labels"] is None, f"«Все уроки» ребёнка: {tr['course_id']}")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-116 онбординг «Какой язык учим?» → китайский «С нуля»


def s_onboarding_zh(c: s2.Ctx) -> None:
    a = c.lc.users["A"]
    m0, lessons, order = c.data["zh_m0"], c.data["zh_lessons"], c.data["zh_order"]
    check(a.ok("GET", "/v1/plan")["course_pair"] == EN, "план до выбора языка — не ru-en")
    plan = s1.plan_patch(a, {"course_pair": ZH})
    check(plan["course_pair"] == ZH, f"«Какой язык учим?» → китайский: {plan['course_pair']}")
    s1.plan_patch(a, {"level_self": "zero"})
    done = a.ok("POST", "/v1/plan/onboarding/complete")
    check(done["onboarding_completed_at"] and done["course_pair"] == ZH, f"онбординг: {done.get('course_pair')}")
    check(languages(a)["active_pair_id"] == ZH, "активная пара после онбординга")
    t = a.ok("GET", "/v1/plan/trajectory")
    nxt = t["next"]
    check(nxt and nxt["lesson_id"] == m0[0] and nxt["module_id"] == ZH_FIRST_MODULE and nxt["level"] == "A0"
          and nxt["explanation"]["ru"] and t["basis"]["diagnostic_result_id"] is None,
          f"план китайского «С нуля»: next {nxt and (nxt['lesson_id'], nxt['module_id'], nxt['level'])}")
    check([x["lesson_id"] for x in t["mandatory"][:len(m0)]] == m0, f"план начинается с «Пиньинь и тоны»: "
          f"{[x['lesson_id'] for x in t['mandatory'][:len(m0)]]}")
    check(all(x["lesson_id"] in lessons for x in t["mandatory"] + t.get("optional", [])),
          "в плане китайского — уроки не из zh-core")
    tr = s9.tree(a)
    labels = c.data["zh_course"]["level_labels"]
    check(tr["pair_id"] == ZH and tr["course_id"] == ZH_COURSE and tr["working_band"] == "A0"
          and tr["working_source"] == "onboarding" and tr["level_labels"] == labels,
          f"«Все уроки» китайского: {tr['pair_id']} {tr['course_id']} {tr['working_band']} {tr['working_source']}")
    bands = [lv["band"] for lv in tr["levels"]]
    les = s9.tree_lessons(tr)
    check(bands == [b for b in ZH_BANDS if b in bands] and bands[0] == "A0" and bands[-1] == "B1",
          f"уровни китайского: {bands}")
    check({x["lesson_id"] for x in les} == set(order) and sum(1 for x in les if x["status"] == "next") == 1,
          f"«Все уроки» китайского: {len(les)} уроков (в курсе {len(order)})")
    check(s9.level_of(tr, "B1")["level_check"] == {"available": False, "next_attempt_at": None},
          f"«Проверить уровень» на B1 (HSK 3): {s9.level_of(tr, 'B1')['level_check']}")
    card = a.ok("GET", f"/v1/lessons/{m0[0]}")
    check(card.get("format") == "micro" and [x["part"] for x in card.get("parts") or []] == PARTS,
          f"карточка урока китайского: {card.get('format')} {card.get('parts')}")
    c.data["a_first"] = m0[0]


# ---------------------------------------------------------------- AT-118/121 короткий урок китайского: часть «Слова»


def s_zh_words(c: s2.Ctx) -> None:
    need(c, "a_first")
    a = c.lc.users["A"]
    lid = c.data["a_first"]
    mark = len(s4.LEARNER_BODIES)
    s = a.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    check(s["kind"] == "lesson" and s.get("lang") == "zh" and s["format"] == "micro"
          and s["part"] == {"code": "words", "index": 1, "total": 3}, f"сессия урока китайского: {str(s)[:400]}")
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
            check(step.get("lang") == "zh", f"знакомство без lang zh: {str(step)[:200]}")
            for w in step["words"]:
                han = HAN.findall(w["en"])
                check(has_han(w["en"]) and is_pinyin(w.get("pinyin")) and w["gloss"]["ru"] and w["gloss"]["uz"]
                      and has_han(w["speech_text"]) and not LATIN.search(w["speech_text"])
                      and w.get("strokes") and all(HAN.fullmatch(ch) for ch in w["strokes"])
                      and len(set(w["strokes"])) == len(w["strokes"]) and set(w["strokes"]) <= set(han)
                      and (not w.get("example_en") or is_pinyin(w.get("example_pinyin"))),
                      f"знакомство (иероглифы, пиньинь, «Как пишется», озвучка): {json.dumps(w, ensure_ascii=False)[:400]}")
                intros.append(w["en"])
            if not spoke:  # озвучка слова — иероглифы голосом zh-CN; проверка текста tts — настоящая
                w0 = step["words"][0]
                speak(a, w0["speech_text"], "zh-CN")
                speak(a, w0["speech_text"], "zh-CN-m")
                speak(a, w0["speech_text"], "zh-CN")  # повтор — из кеша tts
                speak(a, w0["pinyin"], "zh-CN", status=422)  # пиньинь — не китайский текст
                speak(a, w0["speech_text"], "en-US", status=422)  # иероглифы английским голосом — нет латиницы
                spoke = True
            step = s4.post_step(a, sid, step, {})["next"]
            continue
        check(t == "item", f"в части «Слова» шаг {t}")
        item = step["item"]
        typ = item["item_type"]
        if is_zh_micro(item):
            check_zh_item(item, lesson)
        if typ in ("tone_choice", "listen_choice") and typ not in seen:
            speak(a, item["speech_text"], "zh-CN")
        # первый раз каждого типа — ошибка (но не две подряд: лёгкий режим не нужен), затем верно
        wrong = is_zh_micro(item) and typ not in wrong_types and not last_wrong and typ != "match_pairs"
        r = s4.post_step(a, sid, step, zh_answer_body(step, lesson, keys, right=not wrong))
        if wrong:
            fb = r["feedback"] or {}
            check(fb.get("correct") is False and fb.get("correct_answer"), f"{typ}: ошибка без верного ответа: {fb}")
            want = str(fb["correct_answer"])
            if typ in ("tone_choice", "pinyin_choice"):
                check(is_pinyin(want), f"{typ}: верный ответ — не пиньинь: {want!r}")
            elif typ in ("hanzi_choice", "listen_choice"):
                check(has_han(want), f"{typ}: верный ответ — не иероглифы: {want!r}")
            wrong_types[typ] = want
        else:
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: {r['feedback']}")
        last_wrong = wrong
        seen.append(typ)
        step = r["next"]
    else:
        raise StepFailed("часть «Слова» не закончилась за 100 шагов")
    heads = [str(w["en"]) for w in kws]
    check(sorted(intros) == sorted(heads), f"знакомство не со всеми словами урока: {intros} / {heads}")
    check("tone_choice" in seen and {"pinyin_choice", "hanzi_choice"} & set(seen),
          f"шаги китайского в части «Слова»: {dict(Counter(seen))}")
    check(step["part"] == "words" and step["next_part"] == "phrases", f"«Часть 1 из 3 готова»: {step}")
    check(not leaks(mark), f"ключи ответов в ответах ученику: {leaks(mark)[:5]}")
    c.data["a_lesson"] = {"sid": sid, "lesson_id": lid, "content": content, "keys": keys, "step": step, "mark": mark}
    print(f"      знакомство со словами {len(intros)}; задания {dict(Counter(seen))}; ошибки — верный ответ "
          f"{wrong_types}", flush=True)


# ---------------------------------------------------------------- AT-118 часть «Фразы»: подсказка, сборка без пробелов, пропуск


def s_zh_phrases(c: s2.Ctx) -> None:
    need(c, "a_lesson")
    a = c.lc.users["A"]
    m = c.data["a_lesson"]
    sid, lesson, keys = m["sid"], m["content"]["lesson"], m["keys"]
    step = s4.post_step(a, sid, m["step"], {})["next"]
    check(step["type"] == "tip" and step.get("lang") == "zh" and step["text"]["ru"] and step["examples"]
          and all(has_han(x["en"]) and is_pinyin(x.get("pinyin")) and x["gloss"]["ru"] for x in step["examples"]),
          f"подсказка части «Фразы»: {json.dumps(step, ensure_ascii=False)[:400]}")
    step = s4.post_step(a, sid, step, {})["next"]
    seen: list[str] = []
    assembled: list[str] = []
    wrong_assemble = False
    for _ in range(40):
        if step["type"] == "part_done":
            break
        check(step["type"] == "item" and step["stage"] == "phrases", f"часть «Фразы»: {str(step)[:200]}")
        item = step["item"]
        typ = item["item_type"]
        if is_zh_micro(item):
            check_zh_item(item, lesson)
        if typ == "assemble" and not wrong_assemble:
            r = s4.post_step(a, sid, step, zh_answer_body(step, lesson, keys, right=False))
            fb = r["feedback"] or {}
            want = zh_micro_answer(item, lesson)["answer"]
            ca = str(fb.get("correct_answer") or "")
            check(fb.get("correct") is False and has_han(ca) and " " not in ca and han_only(ca) == "".join(want),
                  f"сборка с ошибкой: верный ответ «{ca}» (слова {want}) — склейка без пробелов")
            wrong_assemble = True
        else:
            r = s4.post_step(a, sid, step, zh_answer_body(step, lesson, keys))
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: {r['feedback']}")
            if typ == "assemble":
                assembled.append("".join(zh_micro_answer(item, lesson)["answer"]))
        seen.append(typ)
        step = r["next"]
    else:
        raise StepFailed("часть «Фразы» не закончилась за 40 шагов")
    check("assemble" in seen, f"нет сборки фразы: {seen}")
    check(step["part"] == "phrases" and step["next_part"] == "dialogue", f"«Часть 2 из 3 готова»: {step}")
    m["step"] = step
    print(f"      задания «Фраз»: {dict(Counter(seen))}; собрано без пробелов: {assembled[:2]}", flush=True)


# ---------------------------------------------------------------- AT-118/121 часть «Диалог и проверка», итоги


def s_zh_dialogue(c: s2.Ctx) -> None:
    need(c, "a_lesson")
    a = c.lc.users["A"]
    m = c.data["a_lesson"]
    sid, content, keys = m["sid"], m["content"], m["keys"]
    scn = content["scenario"]
    step = s4.post_step(a, sid, m["step"], {})["next"]
    graded = 0
    if scn is not None:
        check(step["type"] == "roleplay", f"часть 3 начинается не с ролевой игры: {step['type']}")
        node = scn["nodes"][step["node_id"]]
        voices = {ch["id"]: ch["voice"] for ch in scn["characters"]}
        check(step.get("lang") == "zh" and step["line_en"] == node["line_en"]
              and step.get("line_pinyin") == node.get("line_pinyin") and is_pinyin(step.get("line_pinyin"))
              and step["character"]["voice"] in ZH_VOICES and step["character"]["voice"] == voices[node["speaker"]]
              and step["choices"] and all(has_han(ch["text_en"]) and is_pinyin(ch.get("text_pinyin"))
                                          for ch in step["choices"]) and step["choices_first"] is True,
              f"ролевая игра китайского: {json.dumps(step, ensure_ascii=False)[:500]}")
        speak(a, step["line_en"], step["character"]["voice"])
        step = s4.play(a, sid, step, scn, "success")
        check(step["type"] == "roleplay_end" and step["outcome"] == "success", f"исход ролевой игры: {step}")
    while step["type"] != "done":
        if step["type"] == "item" and step["graded_later"]:
            item = step["item"]
            check(item.get("lang") == "zh" and has_han(item["prompt_en"]) and step["hint_available"] is False
                  and not set(item) & {"answer", "correct"}, f"контрольное задание китайского: {str(item)[:300]}")
            if item["item_type"] == "order_words":
                check(all(has_han(o) for o in item["options"]), f"порядок слов: {item['options']}")
            r = s4.post_step(a, sid, step, zh_answer_body(step, content["lesson"], keys))
            check(r["feedback"] is None, f"правильность контрольного задания показана: {r['feedback']}")
            graded += 1
            step = r["next"]
        else:
            step = zh_walk(a, sid, step, content, keys, stop=lambda x: x["type"] == "item" and x["graded_later"])
    check(graded >= 1, "в уроке нет контрольных заданий")
    summ = s4.finish(a, sid)
    if summ["evaluation"] is None:
        summ = wait_for(lambda: (x := a.ok("GET", f"/v1/sessions/{sid}/summary"))["evaluation"] and x, 40,
                        interval=1.0, what="оценка урока китайского")
    kw = summ["key_words"]
    check(summ["evaluation"]["passed"] is True and kw and all(has_han(x["en"]) and is_pinyin(x.get("pinyin")) for x in kw),
          f"итоги урока китайского: passed {summ['evaluation'] and summ['evaluation']['passed']}, слова {kw[:3]}")
    check(not leaks(m["mark"]), f"ключи ответов в ответах ученику: {leaks(m['mark'])[:5]}")
    ev = wait_for(lambda: outbox_rows("lessons", "lesson.session.completed.v1",
                                      f"envelope->'payload'->>'session_id' = '{s1.uid(sid)}'") or None, 20,
                  what="lesson.session.completed.v1")
    check(len(ev) == 1 and ev[0]["pair_id"] == ZH and ev[0]["lesson_id"] == m["lesson_id"], f"событие урока: {ev}")
    # learning-plan получает завершение и оценку событиями (в любом порядке) — статус «passed» не мгновенный
    def lesson_status() -> str:
        return next(x for x in s9.tree_lessons(s9.tree(a)) if x["lesson_id"] == m["lesson_id"])["status"]

    deadline = time.monotonic() + 20
    while (status := lesson_status()) != "passed" and time.monotonic() < deadline:
        time.sleep(0.5)
    check(status == "passed", f"пройденный урок в «Все уроки»: {status}")
    m["summary"] = summ
    print(f"      ролевая игра — {'вариантами к успеху' if scn else 'нет'}; контрольных заданий {graded}; итоги "
          f"passed={summ['evaluation']['passed']}, слов с пиньинем {len(kw)}", flush=True)


# ---------------------------------------------------------------- AT-117 переключение английский ↔ китайский


def s_switch(c: s2.Ctx) -> None:
    e = c.lc.users["E"]
    m0 = c.data["zh_m0"]
    # английский: рабочий уровень A1 (выбран учеником) и знакомство с набором слов
    t_en = e.ok("PUT", "/v1/plan/level", json={"band": "A1"})
    tr_en = s9.tree(e)
    check(tr_en["working_band"] == "A1" and tr_en["working_source"] == "learner" and tr_en["course_id"] == EN_COURSE,
          f"английский: уровень {tr_en['working_band']} {tr_en['working_source']}")
    en_next = t_en["next"]["lesson_id"]
    ses = e.ok("POST", f"/v1/memory/word-sets/{EN_SET}/learn", 201, json={"batch": 5}, idem=True)
    check(ses.get("pair_id") in (None, EN), f"сессия «Учить» английского: {ses}")
    log: list[dict[str, Any]] = []
    s5.run_review(c, e, ses["session_id"], lambda _t, _n: "right", log, {})
    e.ok("POST", f"{s5.rs(ses['session_id'])}/finish")
    en_cards = {x["card_id"] for x in s5.dictionary(e)}
    check(len(en_cards) == 5 and not any(has_han(x["text_en"]) for x in s5.dictionary(e)), f"словарь английского: {len(en_cards)}")
    g_en = e.ok("GET", "/v1/game/summary")
    # → китайский: свой план с первого урока «Пиньинь и тоны», уровень A0
    r = set_pair(e, ZH)
    t_zh = e.ok("GET", "/v1/plan/trajectory")
    check(t_zh["next"]["lesson_id"] == m0[0] and t_zh["next"]["level"] == "A0", f"план китайского: {t_zh['next']}")
    tr_zh = s9.tree(e)
    check(tr_zh["course_id"] == ZH_COURSE and tr_zh["working_band"] == "A0" and tr_zh["working_source"] == "onboarding",
          f"«Все уроки» китайского: {tr_zh['course_id']} {tr_zh['working_band']} {tr_zh['working_source']}")
    # общее: серия, тилы, уровень игры — одни на оба языка
    g_zh = e.ok("GET", "/v1/game/summary")
    check(all(g_zh[k] == g_en[k] for k in ("til_balance", "freeze_stock", "level")),
          f"игра в китайском ≠ английскому: { {k: (g_en[k], g_zh[k]) for k in ('til_balance', 'freeze_stock', 'level')} }")
    check(s5.dictionary(e) == [] and overview(e)["total_cards"] == 0, "словарь китайского — не пустой (английские карточки?)")
    # наборы другой пары не видны
    e.ok("GET", f"/v1/memory/word-sets/{EN_SET}", 404, "WORD_SET_NOT_FOUND")
    # начатый урок китайского → смена на английский — 409 SESSION_ACTIVE (одна активная сессия)
    s = e.ok("POST", f"/v1/lessons/{m0[0]}/sessions", 201, idem=True)
    check(s.get("lang") == "zh", f"урок китайского: {str(s)[:200]}")
    s4.cur(e, s["session_id"])
    body = e.ok("PUT", "/v1/languages/active", 409, "SESSION_ACTIVE", json={"pair_id": EN})
    d = body.get("details") or {}
    check(d.get("session_id") == s["session_id"] and d.get("source") == "lesson" and d.get("kind") == "lesson"
          and d.get("pair_id") == ZH and (d.get("title") or {}).get("ru"), f"SESSION_ACTIVE: {body}")
    check(e.ok("GET", "/v1/plan")["course_pair"] == ZH, "после 409 пара сменилась")
    check(e.ok("POST", f"/v1/sessions/{s['session_id']}/cancel")["status"] == "cancelled", "отмена урока китайского")
    # ← английский: прежний план и уровень
    set_pair(e, EN)
    t_back = e.ok("GET", "/v1/plan/trajectory")
    tr_back = s9.tree(e)
    check(t_back["next"]["lesson_id"] == en_next and tr_back["working_band"] == "A1"
          and tr_back["working_source"] == "learner" and tr_back["course_id"] == EN_COURSE,
          f"английский после китайского: next {t_back['next']['lesson_id']} (было {en_next}), уровень "
          f"{tr_back['working_band']} {tr_back['working_source']}")
    check({x["card_id"] for x in s5.dictionary(e)} == en_cards, "словарь английского изменился")
    # → китайский снова: план китайского сохранился
    set_pair(e, ZH)
    tr2 = s9.tree(e)
    check(tr2["working_band"] == "A0" and tr2["course_id"] == ZH_COURSE, f"китайский снова: {tr2['working_band']}")
    ev = outbox_rows("learning_plan", "learning.plan.updated.v1",
                     f"envelope->'payload'->>'user_id' = '{s1.uid(e.learner_id)}' "
                     "AND envelope->'payload'->'changed_fields' ? 'course_pair'")
    check([x["course_pair"] for x in ev] == [ZH, EN, ZH], f"события смены пары: {[x['course_pair'] for x in ev]}")
    c.data["e_en_cards"] = en_cards
    print(f"      английский A1 (next {en_next}) ↔ китайский A0 (next {m0[0]}); SESSION_ACTIVE на начатом уроке; "
          f"версия плана {r['plan']['version']}", flush=True)


# ---------------------------------------------------------------- AT-122 наборы HSK, «Учить 5», словарь и «Повторение» по паре


def s_word_sets(c: s2.Ctx) -> None:
    need(c, "e_en_cards")
    e = c.lc.users["E"]
    sets = c.data["zh_sets"]
    check(e.ok("GET", "/v1/plan")["course_pair"] == ZH, "E не на китайском")
    items = s9.ws_list(e)
    ids = {x["set_id"] for x in items}
    check(ids == set(sets), f"наборы китайского: {len(ids)} из {len(sets)}; лишние {sorted(ids - set(sets))[:3]}, "
          f"нет {sorted(set(sets) - ids)[:3]}")
    check(all(x["total"] == sets[x["set_id"]]["words"] and x["new"] == x["total"] for x in items),
          "число слов наборов ≠ каталогу")
    hsk1 = sorted(k for k, v in sets.items() if v["level"] == "A1")
    check(hsk1, "нет наборов HSK 1 (A1)")
    a1 = s9.ws_list(e, level="A1")
    check({x["set_id"] for x in a1} == set(hsk1), f"фильтр HSK 1: {sorted(x['set_id'] for x in a1)}")
    set_id = hsk1[0]
    d = e.ok("GET", f"/v1/memory/word-sets/{set_id}")
    payload = word_set_payload(set_id)
    check(len(d["words"]) == len(payload["words"]) == d["total"], f"набор {set_id}: слов {len(d['words'])}")
    for w in d["words"]:
        check(has_han(w["en"]) and is_pinyin(w.get("pinyin")) and w["status"] == "new"
              and (not w.get("example_en") or (is_pinyin(w.get("example_pinyin")) and w.get("example_tokens")
                                               and "".join(w["example_tokens"]) == "".join(w["example_en"].split()))),
              f"слово набора китайского: {json.dumps(w, ensure_ascii=False)[:300]}")
    ses = e.ok("POST", f"/v1/memory/word-sets/{set_id}/learn", 201, json={"batch": 5}, idem=True)
    sid = ses["session_id"]
    check(ses["mode"] == "learn" and ses["new_cards"] == 5 and ses.get("pair_id") == ZH, f"«Учить 5»: {ses}")
    # незавершённое «Учить» китайского → смена на английский — 409 SESSION_ACTIVE (source review)
    body = e.ok("PUT", "/v1/languages/active", 409, "SESSION_ACTIVE", json={"pair_id": EN})
    dd = body.get("details") or {}
    check(dd.get("session_id") == sid and dd.get("source") == "review" and dd.get("kind") == "learn"
          and dd.get("pair_id") == ZH, f"SESSION_ACTIVE (повторение): {body}")
    cache: dict[str, dict[str, Any]] = {}
    log = run_zh_review(e, sid, cache)
    types = Counter(x["task"]["type"] for x in log)
    check(types["intro"] == 5 and set(types) <= ZH_REVIEW_TYPES and {"hanzi_choice", "pinyin_choice"} & set(types),
          f"«Учить 5» китайского: {dict(types)}")
    e.ok("POST", f"{s5.rs(sid)}/finish")
    zh_cards = s5.dictionary(e)
    check(len(zh_cards) == 5 and all(has_han(x["text_en"]) and is_pinyin(x.get("pinyin")) for x in zh_cards),
          f"словарь китайского: {[(x['text_en'], x.get('pinyin')) for x in zh_cards]}")
    zh_ids = {x["card_id"] for x in zh_cards}
    det = e.ok("GET", f"/v1/memory/cards/{zh_cards[0]['card_id']}")
    check(any(src["kind"] == "word_set" for src in det["sources"]) and is_pinyin(det.get("pinyin")),
          f"карточка китайского: {json.dumps(det, ensure_ascii=False)[:300]}")
    check(overview(e)["total_cards"] == 5 and cards_by_pair(e.learner_id) == {EN: 5, ZH: 5},
          f"карточки по парам: {cards_by_pair(e.learner_id)}")
    # «прошло 4 дня»: ТЕСТОВОЕ ИЗМЕНЕНИЕ БД — сроки карточек обеих пар своего ученика
    s5.shift_cards(e.learner_id, 4)
    s5.shift_sessions(e.learner_id, 1)
    rv = e.ok("POST", "/v1/memory/review-sessions", 201, idem=True)
    check(rv["mode"] == "review" and rv.get("pair_id") == ZH, f"«Повторение дня» китайского: {rv}")
    rlog = run_zh_review(e, rv["session_id"], cache)
    met = {x["task"]["card_id"] for x in rlog if x["task"]["card_id"]}
    check(met and met <= zh_ids, f"в «Повторении дня» китайского — чужие карточки: {met - zh_ids}")
    e.ok("POST", f"{s5.rs(rv['session_id'])}/finish")
    # английский: свой словарь и своё повторение (повторение китайского сегодня его не закрывает)
    set_pair(e, EN)
    en_dict = s5.dictionary(e)
    check({x["card_id"] for x in en_dict} == c.data["e_en_cards"] and not any(has_han(x["text_en"]) for x in en_dict),
          f"словарь английского после китайского: {[x['text_en'] for x in en_dict]}")
    e.ok("GET", f"/v1/memory/word-sets/{set_id}", 404, "WORD_SET_NOT_FOUND")
    rv2 = e.ok("POST", "/v1/memory/review-sessions", 201, idem=True)
    check(rv2.get("pair_id") == EN, f"«Повторение дня» английского: {rv2}")
    elog: list[dict[str, Any]] = []
    s5.run_review(c, e, rv2["session_id"], lambda _t, _n: "right", elog, {})
    emet = {x["task"]["card_id"] for x in elog if x["task"]["card_id"]}
    check(emet and emet <= c.data["e_en_cards"] and not any(x["task"].get("lang") == "zh" for x in elog),
          f"в «Повторении» английского — карточки китайского: {emet - c.data['e_en_cards']}")
    e.ok("POST", f"{s5.rs(rv2['session_id'])}/finish")
    print(f"      наборов китайского {len(items)}, HSK 1 — {len(hsk1)}; «Учить 5» ({set_id}): {dict(types)}; "
          f"повторение: китайский {len(met)} карточек, английский {len(emet)}", flush=True)


# ---------------------------------------------------------------- AT-123 «Проверить уровень» китайского


def s_level_check(c: s2.Ctx) -> None:
    lu = c.lc.users["L"]
    set_pair(lu, ZH)
    tr = s9.tree(lu)
    check(tr["working_band"] == "A0" and all(lv["level_check"]["next_attempt_at"] is None for lv in tr["levels"])
          and all(lv["level_check"]["available"] is True for lv in tr["levels"] if lv["band"] in ("A1", "A2"))
          and s9.level_of(tr, "B1")["level_check"] == {"available": False, "next_attempt_at": None},
          f"«Проверить уровень» китайского: {[(lv['band'], lv['level_check']) for lv in tr['levels']]}")
    body = lu.ok("POST", "/v1/level-checks", 409, "LEVEL_CHECK_NOT_AVAILABLE", json={"band": "B1"}, idem=True)
    check((body.get("details") or {}).get("band") == "B1", f"проверка B1 (HSK 3): {body}")
    sid, res, n = s9.run_check(lu, "A1", right=True)
    check(res["passed"] is True and res["band"] == "A1" and res["correct"] == res["total"] == n,
          f"итог проверки HSK 1: {str(res)[:300]}")
    zh_lessons = c.data["zh_lessons"]
    refs = s4.session_row(sid)["cv"].get("level_check") or []
    check(refs and all(r["key"] in zh_lessons and zh_lessons[r["key"]]["level"] == "A1" for r in refs),
          f"задания проверки — не из уроков HSK 1 zh-core: {[r['key'] for r in refs][:5]}")
    check(s4.sess(lu, sid).get("lang") == "zh", "сессия проверки уровня без lang zh")

    def lifted() -> dict[str, Any] | None:
        t = s9.tree(lu)
        return t if t["working_band"] == "A2" and t["working_source"] == "level_check" else None

    tr = wait_for(lifted, 40, interval=1.0, what="рабочий уровень китайского A2 (lesson.level_check.completed.v1)")
    check(s9.level_of(tr, "A1")["covered"] is True and s9.level_of(tr, "A1")["level_check"]["available"] is False,
          f"HSK 1 засчитан: {s9.level_of(tr, 'A1')}")
    ev = s9.outbox("lessons", "lesson.level_check.completed.v1", sid)
    check(len(ev) == 1 and ev[0]["pair_id"] == ZH and ev[0]["passed"] is True, f"событие проверки уровня: {ev}")
    # английский уровень ученика не изменился
    set_pair(lu, EN)
    tr_en = s9.tree(lu)
    check(tr_en["course_id"] == EN_COURSE and tr_en["working_source"] != "level_check",
          f"английский после проверки китайского: {tr_en['working_band']} {tr_en['working_source']}")
    print(f"      HSK 3 (B1) не предлагается; HSK 1 (A1): {n} заданий из уроков zh-core → рабочий уровень A2 (HSK 2)",
          flush=True)


# ---------------------------------------------------------------- AT-124 диагностика китайского (по желанию)


def s_diagnostics(c: s2.Ctx) -> None:
    d = c.lc.users["D"]
    st_en = d.ok("GET", "/v1/diagnostics/state")
    check(st_en["pair_id"] == EN and st_en["status"] == "none", f"диагностика английского: {st_en['pair_id']} {st_en['status']}")
    set_pair(d, ZH)
    st = d.ok("GET", "/v1/diagnostics/state")
    check(st["pair_id"] == ZH and st["status"] == "none" and st["audience"] == "adults" and st["session"] is None,
          f"диагностика китайского: {st}")
    s = d.ok("POST", "/v1/diagnostics/sessions", 201, json={}, idem=True)
    sid = s["session_id"]
    check(s["pair_id"] == ZH and s["test_version"].startswith("dx-zh-adult@") and s["status"] == "in_progress",
          f"сессия диагностики ru-zh: {s}")
    items, _row = s3.dx_test(s["test_version"])
    cur = d.ok("GET", f"/v1/diagnostics/sessions/{sid}/next")
    keys = s3.ITEM_KEYS | {"prompt_pinyin", "passage_pinyin", "options_pinyin"}
    per_band: Counter[str] = Counter()
    spoke = False
    with_pinyin = 0
    for n in range(80):
        check(isinstance(cur, dict) and set(cur) <= keys and s3.ITEM_KEYS <= set(cur) and "answer" not in cur,
              f"задание диагностики: {sorted(cur) if isinstance(cur, dict) else cur}")
        meta = items[cur["item_id"]]
        check(has_han(cur["prompt_en"] + (cur["passage_en"] or "") + (cur["audio_text_en"] or "") + "".join(cur["options"])),
              f"задание без иероглифов: {cur}")
        if cur.get("prompt_pinyin"):
            check(is_pinyin(cur["prompt_pinyin"]), f"пиньинь задания: {cur['prompt_pinyin']!r}")
            with_pinyin += 1
        if meta["band"] in ("A2", "B1"):  # распознавание иероглифов — без пиньиня
            check(not cur.get("prompt_pinyin") and not cur.get("options_pinyin"), f"пиньинь у задания {meta['band']}: {cur}")
        if cur["audio_text_en"] and not spoke:
            check(has_han(cur["audio_text_en"]) and not LATIN.search(cur["audio_text_en"]), f"аудирование: {cur}")
            speak(d, cur["audio_text_en"], "zh-CN")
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
        raise StepFailed("диагностика китайского не завершилась")
    result = d.ok("POST", f"/v1/diagnostics/sessions/{sid}/finish")
    check(result["pair_id"] == ZH and result["test_version"] == s["test_version"] and '"answer"' not in json.dumps(result)
          and result["provisional_level"] in ZH_BANDS, f"результат диагностики ru-zh: {json.dumps(result)[:400]}")
    level = result["provisional_level"]

    def applied() -> dict[str, Any] | None:
        t = s9.tree(d)
        return t if t["working_band"] == level and t["working_source"] == "diagnostic" else None

    tr = wait_for(applied, 40, interval=1.0, what=f"рабочий уровень китайского {level} по диагностике")
    check(tr["course_id"] == ZH_COURSE, f"дерево: {tr['course_id']}")
    t = d.ok("GET", "/v1/plan/trajectory")
    check(t["basis"]["diagnostic_result_id"] == result["result_id"], f"план китайского по диагностике: {t['basis']}")
    set_pair(d, EN)
    st_en2 = d.ok("GET", "/v1/diagnostics/state")
    check(st_en2["pair_id"] == EN and st_en2["status"] == "none" and st_en2["last_result"] is None,
          f"диагностика английского после китайской: {st_en2['status']}")
    check(s9.tree(d)["working_source"] != "diagnostic", "уровень английского — по диагностике китайского")
    print(f"      {s['test_version']}: заданий {sum(per_band.values())} ({dict(per_band)}), с пиньинем {with_pinyin}; "
          f"уровень {level} → рабочий уровень китайского", flush=True)


# ---------------------------------------------------------------- AT-125 ИИ на китайском


def to_roleplay(u: s1.U, lid: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    s = u.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    check(s.get("lang") == "zh" and s["ai_mode"] == "full", f"урок китайского с ИИ: {str(s)[:300]}")
    content = s4.content_of(sid)
    check(content["scenario"] is not None, f"у урока {lid} нет сценария")
    step = zh_walk(u, sid, s4.cur(u, sid), content, s9.control_keys(sid), stop=lambda x: x["type"] == "roleplay")
    check(step["type"] == "roleplay", f"урок {lid} без ролевой игры: {step['type']}")
    return sid, step, content


def free_text(scn: dict[str, Any], node_id: str, *, pinyin: bool) -> tuple[str, str] | None:
    """Свободная реплика (иероглифами или пиньинем), которую fake отнесёт к переходу к успеху: (текст, намерение)."""
    node = scn["nodes"][node_id]
    path = s4.route(scn, node_id, "success") or []
    for intent in path[:1]:
        t = s4.transition(scn, node_id, intent)
        for ex in (t.get("examples_pinyin") if pinyin else t.get("examples_en")) or []:
            if fake_intent_zh is None or fake_intent_zh(str(ex), node.get("transitions") or []) == intent:
                return str(ex), intent
    return None


def s_ai(c: s2.Ctx) -> None:
    ru = c.lc.users["R"]
    b = c.staff["root"].browser
    # агенты китайского: сид — черновики (автор — система); на стенде их публикует ai-gateway после золотых тестов на fake
    rows = {x["agent_id"]: x for x in expect(b.get("/admin/v1/ai/agents"), 200)["items"]}
    for agent in ZH_AGENTS:
        row = rows.get(agent)
        check(row and row["implementation"] == "llm", f"агент {agent}: {str(row)[:200]}")
        v1 = pj("SELECT json_build_object('author', author_id, 'status', status) FROM ai_gateway.agent_versions "
                f"WHERE agent_id = '{agent}' AND version = 1")
        check(v1 and v1["author"] == SEED_ACTOR, f"{agent} v1: {v1} — не из сида")
        golden = expect(b.get(f"/admin/v1/ai/agents/{agent}/golden-cases"), 200)["items"]
        check(len(golden) >= 10, f"{agent}: эталонных тестов {len(golden)} (нужно ≥ 10)")
    published = {a: rollout(a) for a in ZH_AGENTS}
    print(f"      агенты *_zh: опубликованы на стенде {published} (сид — черновики; стенд публикует после золотых тестов "
          "на fake)", flush=True)
    set_pair(ru, ZH)
    lid = first_zh_lesson_with_scenario(c, set())
    said: list[str] = []
    # 1) агент опубликован: свободный ответ иероглифами и пиньинем → ИИ (conversation_partner_zh)
    if published["conversation_partner_zh"] is not None:
        sid, step, content = to_roleplay(ru, lid)
        scn = content["scenario"]
        check(step["free_text_allowed"] is True, f"свободный ответ недоступен при опубликованном агенте: {str(step)[:300]}")
        for pinyin in (False, True):
            if step["type"] != "roleplay":
                break
            found = free_text(scn, step["node_id"], pinyin=pinyin)
            if found is None:
                print(f"      узел {step['node_id']}: нет примера {'пиньинем' if pinyin else 'иероглифами'}", flush=True)
                continue
            text, intent = found
            to = s4.transition(scn, step["node_id"], intent)["to"]
            r = s4.post_step(ru, sid, step, {"text": text})
            rep = r["reply"] or {}
            check(rep.get("clarification") is False and has_han(rep.get("text_en")) and not CYR.search(rep["text_en"])
                  and "text_pinyin" in rep, f"ответ персонажа ИИ ({'пиньинь' if pinyin else 'иероглифы'}): {rep}")
            nxt = r["next"]
            check((nxt["type"] == "roleplay" and nxt["node_id"] == to) or nxt["type"] == "roleplay_end",
                  f"после свободного ответа ожидали узел {to}: {nxt.get('type')} {nxt.get('node_id')}")
            said.append(f"«{text}» → «{rep['text_en']}»")
            step = nxt
        check(len(said) == 2, f"свободные ответы иероглифами и пиньинем: {said}")
        used = usage_of(sid)
        check(any(x["agent_id"] == "conversation_partner_zh" and x["status"] == "ok" for x in used)
              and not any(x["agent_id"] == "conversation_partner" for x in used),
              f"вызовы ИИ урока китайского: {used}")
        check(ru.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
    # 2) агент не опубликован (черновик): ТЕСТОВОЕ ИЗМЕНЕНИЕ БД — снять опубликованную версию на время шага
    agent = "conversation_partner_zh"
    v = published[agent]
    if v is not None:
        RESTORE_FILE.write_text(json.dumps({"agent_rollout": {agent: v}}))
        s1._psql(f"UPDATE ai_gateway.agent_rollout SET published_version = NULL WHERE agent_id = '{agent}' "
                 f"AND published_version = {int(v)} RETURNING agent_id")
    try:
        check(rollout(agent) is None, f"{agent}: опубликованная версия не снята")
        sid, step, content = to_roleplay(ru, lid)
        scn = content["scenario"]
        found = free_text(scn, step["node_id"], pinyin=False)
        check(step["free_text_allowed"] is True and found, f"ролевая игра без агента: {str(step)[:300]}")
        assert found is not None
        r = s4.post_step(ru, sid, step, {"text": found[0]})
        rep = r["reply"] or {}
        check(rep.get("clarification") is True and rep.get("text_en") == "请选一个回答。"
              and is_pinyin(rep.get("text_pinyin")), f"без агента — «Давайте выберем ответ»: {rep}")
        nxt = r["next"]
        check(nxt["type"] == "roleplay" and nxt["node_id"] == step["node_id"] and nxt["free_text_allowed"] is False
              and nxt["choices"] and all(is_pinyin(ch.get("text_pinyin")) for ch in nxt["choices"]),
              f"дальше — только варианты: {str(nxt)[:300]}")
        used = usage_of(sid)
        check(any(x["agent_id"] == agent and x["status"] == "refused" and x["reason"] == "agent_not_active" for x in used),
              f"вызов ИИ без опубликованного агента: {used}")
        end = s4.play(ru, sid, nxt, scn, "success")
        check(end["type"] == "roleplay_end" and end["outcome"] == "success", f"варианты до успеха: {end}")
        check(ru.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
        said.append(f"без агента «{found[0]}» → «{rep['text_en']}» ({rep['text_pinyin']}), дальше варианты")
    finally:
        for line in restore_agents("конец шага Z12"):
            print(f"      {line}", flush=True)
    check(rollout(agent) == v, f"{agent}: версия не возвращена ({rollout(agent)} ≠ {v})")
    print(f"      урок {lid}: " + "; ".join(said), flush=True)


# ---------------------------------------------------------------- дуэли, уроки вдвоём, медиа, чтение, сценарии практики


def s_features(c: s2.Ctx) -> None:
    a = c.lc.users["A"]
    check(languages(a)["active_pair_id"] == ZH, "A не на китайском")
    member = "mb_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(22))
    body = a.ok("POST", "/v1/game/duels", 409, "DUELS_NOT_AVAILABLE", json={"opponent_member_id": member}, idem=True)
    check((body.get("details") or {}).get("pair_id") == ZH, f"дуэль на китайском: {body}")
    sc = sorted(c.data["zh_scenarios"])[0]
    body = a.ok("POST", "/v1/pair-rooms", 409, "PAIR_NOT_AVAILABLE", idem=True,
                json={"partner_member_id": member, "pair_id": ZH, "scenario_id": sc, "start": "now"})
    check((body.get("details") or {}).get("pair_id") == ZH, f"урок вдвоём на китайском: {body}")
    check(a.ok("GET", "/v1/media")["items"] == [], "медиатека у китайского не пуста")
    check(a.ok("GET", "/v1/practice/readings")["items"] == [], "тексты для чтения у китайского")
    # сценарии практики — только своей пары; превью — с пиньинем
    cards = a.ok("GET", "/v1/scenarios", params={"limit": 50})["items"]
    check(cards and all(x["scenario_id"] in c.data["zh_scenarios"] for x in cards), f"сценарии китайского: "
          f"{[x['scenario_id'] for x in cards][:5]}")
    sid = cards[0]["scenario_id"]
    det = a.ok("GET", f"/v1/scenarios/{sid}")
    op = det["opening"]
    scn = c.data["zh_scenarios"][sid]
    start = scn["nodes"][scn["start_node"]]
    check(has_han(op["line_en"]) and op.get("line_pinyin") == start["line_pinyin"]
          and all(has_han(r["example_en"]) and is_pinyin(r.get("example_pinyin")) for r in op["replies"])
          and "nodes" not in det, f"превью сценария китайского: {json.dumps(op, ensure_ascii=False)[:400]}")
    en_sc = sorted(k for k, v in s3.published("scenario").items() if not v.get("pair_id") and "adults" in v["audience"])
    if en_sc:
        a.ok("GET", f"/v1/scenarios/{en_sc[0]}", 404, "SCENARIO_NOT_FOUND")
    # у английского — как раньше: дуэли доступны (409 не DUELS_NOT_AVAILABLE), превью без пиньиня
    e = c.lc.users["E"]
    set_pair(e, EN)
    r = e.req("POST", "/v1/game/duels", json={"opponent_member_id": member}, idem=True)
    check(r.status_code != 409 or r.json().get("code") != "DUELS_NOT_AVAILABLE", f"дуэль на английском: {r.text[:200]}")
    if en_sc:
        en_det = e.ok("GET", f"/v1/scenarios/{en_sc[0]}")
        check("line_pinyin" not in en_det["opening"] and all("example_pinyin" not in x for x in en_det["opening"]["replies"]),
              f"превью английского сценария с пиньинем: {en_det['opening']}")


# ---------------------------------------------------------------- AT-129 «Что нового» s10


def s_whats_new(c: s2.Ctx) -> None:
    a, p = c.lc.users["A"], c.lc.users["P"]
    note = note_of(a, NOTE_ZH)
    check(note and note["slug"] == "s10-zh" and note["illustration"] == "s10-zh" and note["audience"] == "existing"
          and "китайск" in note["title"].lower(), f"«Что нового» s10-zh взрослому: {str(note)[:300]}")
    assert note is not None
    links = {i["link"] for i in note["items"]}
    check("languages" in links and all(i["title"] and i["text"] for i in note["items"]), f"s10-zh: переходы {links}")
    check(note_of(p, NOTE_ZH) is not None, "s10-zh нет у взрослого с английским")
    p.switch(c.data["kid"])
    try:
        check(note_of(p, NOTE_ZH) is None, "детскому профилю показана заметка о китайском")
        s10 = [x for x in p.ok("GET", "/v1/news", params={"limit": 50})["items"] if str(x.get("slug", "")).startswith("s10")]
        check(not s10, f"детские заметки s10: {[x['slug'] for x in s10]}")
    finally:
        p.switch(p.account_id)


# ---------------------------------------------------------------- AT-126/127 админка: языки, пара ru-zh, проверка пиньиня


def s_admin(c: s2.Ctx) -> None:
    root = c.staff["root"]
    b = root.browser
    langs = {x["code"]: x for x in expect(b.get("/admin/v1/languages"), 200)["items"]}
    zh = langs.get("zh") or {}
    check(zh.get("script") == "Hans" and zh.get("status") == "active" and zh.get("variants") == ["zh-CN"]
          and set((zh.get("tts") or {}).get("voices") or []) == ZH_VOICES, f"язык zh: {zh}")
    pairs = {x["pair_id"]: x for x in expect(b.get("/admin/v1/language-pairs"), 200)["items"]}
    pz = pairs.get(ZH) or {}
    check(pz.get("status") == "published" and pz.get("course_id") == ZH_COURSE and pz.get("audiences") == ["teens", "adults"]
          and str((pz.get("readiness") or {}).get("diagnostic_test") or "").startswith("dx-zh-adult@")
          and (pz.get("readiness") or {}).get("lessons_published") == len(c.data["zh_order"]),
          f"пара ru-zh в «Языках»: {json.dumps(pz, ensure_ascii=False)[:400]}")
    check(pairs.get(EN, {}).get("audiences") is None, f"ru-en: аудитории {pairs.get(EN, {}).get('audiences')}")
    # сухая проверка урока китайского с ошибкой пиньиня (последний урок курса — не в путях учеников прогона)
    key = safe_key(c.data["zh_order"][-1])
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
        kw0 = bad["key_words"][0]
        kw0["pinyin"] = f"{kw0['pinyin']} ma"  # лишний слог: слогов больше, чем иероглифов
        bad["examples"][0]["pinyin"] = "ni3 hao3"  # цифры тонов
        upd = s3.put_version(b, "lesson", key, v, bad, cur["payload_hash"])
        val = expect(b.post(s3.content_path("lesson", key, v, "/validate")), 200)
        errs = {(e["path"], e["code"]) for e in val["errors"]}
        check(val["ok"] is False and ("payload.key_words[0].pinyin", "PINYIN_MISMATCH") in errs
              and ("payload.examples[0].pinyin", "PINYIN_FORMAT") in errs
              and all(e.get("message") for e in val["errors"]), f"сухая проверка: {sorted(errs)}")
        expect(b.post(s3.content_path("lesson", key, v, "/submit")), 422, "CONTENT_INVALID")
    finally:
        now = expect(b.get(s3.content_path("lesson", key, v)), 200)
        s3.put_version(b, "lesson", key, v, base, now["payload_hash"])
    # тело опубликованной версии — без ошибок контента (в режиме публикации остаются только отметки вычитки RU/UZ
    # нового черновика — LOCALE_NOT_CHECKED, их ставит проверяющий)
    ok = expect(b.post(s3.content_path("lesson", key, v, "/validate")), 200)
    left = {e["code"] for e in ok["errors"]}
    check(left <= {"LOCALE_NOT_CHECKED"}, f"черновик с телом опубликованной версии: {ok['errors'][:3]}")
    check(s3.detail(b, "lesson", key)["row"]["published_version"] == pub, "опубликованная версия урока изменилась")
    print(f"      урок {key}: PINYIN_MISMATCH и PINYIN_FORMAT в сухой проверке, отправка — 422; черновик v{v} "
          f"возвращён к телу v{pub}; предупреждений {len(ok.get('warnings') or [])}; хеш {upd['payload_hash'][:8]}",
          flush=True)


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
    check(pairs.get(ZH, 0) >= 1, f"lesson.session.started.v1 по парам: {pairs}")
    after, before = s1.dlq_counts(), c.data.get("dlq_before", {})
    grown = {k: v - before.get(k, 0) for k, v in after.items() if v > before.get(k, 0)}
    check(not grown, f"новые сообщения в DLQ: {grown}")
    print(f"      занятия по парам: {pairs}", flush=True)


STEPS: list[tuple[str, Callable[[s2.Ctx], None], bool]] = [
    ("Z00 стенд спринта 10: миграции, tts zh (fake), маршруты, сид zh-core и пара ru-zh, тест ru-zh; уборка",
     s_stand, True),
    ("Z01 super_admin (bootstrap): вход с TOTP", s_staff, True),
    ("Z02 ученики через telegram-bff: A (онбординг), E, L, D, R, родитель + ребёнок 10–13", s_learners, True),
    ("Z03 AT-116 «Мои языки»: взрослому ru-en и ru-zh (активная ru-en, подписи HSK, без дуэлей и медиа); ребёнку — "
     "только ru-en, смена на ru-zh — 409 PAIR_NOT_AVAILABLE", s_languages, False),
    ("Z04 AT-116/117 онбординг «Какой язык учим?» → китайский «С нуля» → план с «Пиньинь и тоны», уровень A0, «Все "
     "уроки» zh-core с подписями HSK", s_onboarding_zh, False),
    ("Z05 AT-118/121 урок китайского, «Слова»: иероглифы + пиньинь + «Как пишется», озвучка zh-CN, тон на слух, "
     "пиньинь, иероглиф, верный ответ при ошибке, ключей нет", s_zh_words, False),
    ("Z06 AT-118 «Фразы»: подсказка с пиньинем, сборка из tokens без пробелов, пропуск подстрокой", s_zh_phrases, False),
    ("Z07 AT-118/121 «Диалог и проверка»: ролевая игра zh (голоса, пиньинь), контрольные задания, итоги с пиньинем",
     s_zh_dialogue, False),
    ("Z08 AT-117 английский A1 ↔ китайский A0: свои план, уровень, словарь; игра общая; начатый урок другой пары — "
     "409 SESSION_ACTIVE", s_switch, False),
    ("Z09 AT-122 наборы HSK → «Учить 5» (только выбор), словарь и «Повторение дня» не смешивают пары",
     s_word_sets, False),
    ("Z10 AT-123 «Проверить уровень» китайского: HSK 1 → рабочий уровень A2; на B1 (HSK 3) не предлагается",
     s_level_check, False),
    ("Z11 AT-124 диагностика ru-zh (тест опубликован): задания с пиньинем, результат → рабочий уровень китайского",
     s_diagnostics, False),
    ("Z12 AT-125 ИИ: агенты *_zh из сида; свободный ответ иероглифами и пиньинем; без опубликованного агента — "
     "варианты", s_ai, False),
    ("Z13 ru-zh: дуэли и уроки вдвоём — 409, медиа и чтение пусты; сценарии практики своей пары с пиньинем",
     s_features, False),
    ("Z14 AT-129 «Что нового» s10-zh: взрослым — есть, ребёнку — нет", s_whats_new, False),
    ("Z15 AT-126/127 админка: язык zh (Hans), пара ru-zh с аудиториями; сухая проверка урока — PINYIN_MISMATCH",
     s_admin, False),
    ("Z16 события по паре, outbox опубликован, DLQ", s_events, False),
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
        print("уборка стенда (агенты *_zh): " + ("; ".join(done) if done else "остатков прерванных прогонов нет"),
              flush=True)
        return 0
    tag = "Z" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    base_tg = 9_200_000_000 + secrets.randbelow(40_000_000) * 8
    results: list[tuple[str, str, str]] = []
    with httpx.Client(base_url=args.bff, timeout=45) as tg:
        lc = s1.Ctx(bff=tg, tag=tag, base_tg=base_tg)
        lc.data["zone_day"] = s1.pick_zone(datetime.now(UTC), 10 * 60, 16 * 60, 13 * 60)
        c = s2.Ctx(bff=args.admin_bff, lc=lc, tag=tag)
        c.data["started_at"] = int(time.time()) - 1
        print(f"TilHero e2e (спринт 10, китайский язык): admin-bff {args.admin_bff}, telegram-bff {args.bff}, "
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
            try:  # агент *_zh — всегда с опубликованной версией (снятие — только на время шага Z12)
                for line in cleanup_leftovers():
                    print(f"      уборка в конце прогона: {line}", flush=True)
            except Exception as exc:
                print(f"      уборка в конце прогона не удалась: {exc} — запустите --cleanup", flush=True)
    passed = sum(1 for r in results if r[1] == "PASS")
    failed = [r for r in results if r[1] == "FAIL"]
    skipped = [r for r in results if r[1] == "SKIP"]
    print(f"\nИтого: {passed}/{len(results)} PASS" + (f", {len(skipped)} SKIP" if skipped else "")
          + f" (выполнено проверок: {s1.CHECKS[0]})")
    (s1.E2E_DIR / "last-run-zh.json").write_text(json.dumps(
        {"tag": tag, "checks": s1.CHECKS[0], "results": [{"step": n, "status": s, "detail": d} for n, s, d in results]},
        ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
