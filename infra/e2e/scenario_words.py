# ruff: noqa: S608 — QA-скрипт dev-стенда: psql (SQL только из ключей/UUID сценария, проверенных регуляркой, и констант)
"""Сквозной сценарий спринта 9 TilHero «Уровень и слова» (старт с нуля, короткие уроки и подстройка, «Слишком сложно»,
«Все уроки» и рабочий уровень, «Проверить уровень», наборы слов, детский профиль, «Что нового» s9) через публичные
API — как Mini App (telegram-bff) и браузер admin-web (admin-bff).

Предусловие: `infra/e2e/run_local.sh words` (сброс учёток admin-identity + up + этот сценарий; ИИ и речь — fake).
Отдельно, на уже поднятом стенде со свежим bootstrap-сотрудником:
    uv run python infra/e2e/scenario_words.py [--admin-bff http://127.0.0.1:8002] [--bff http://127.0.0.1:8001] [-v]
    uv run python infra/e2e/scenario_words.py --cleanup   # только уборка остатков прерванного прогона

Сотрудник — bootstrap super_admin (временный пароль → смена → TOTP; step-up для снятия набора с публикации).
Помощники — сценарии спринтов 1 (`scenario.py`: ученики, онбординг, psql), 2 (`scenario_admin.py`: браузер admin-web,
TOTP, step-up), 3 (`scenario_content.py`: прогрев admin-identity, psql-помощники), 4 (`scenario_lessons.py`: шаги урока,
ролевая ситуация, учебные задания короткого урока) и 5 (`scenario_memory.py`: «Повторение», словарь, сдвиг времени).

Доменные сервисы напрямую не вызываются; прямой доступ к БД (psql) — только чтение того, чего нет в API: ключи
заданий и примеры урока из catalog (ученику не отдаются), версии контента сессии, активное время сессии (пауза не
считается), outbox (события спринта 9), usage ai-gateway (проверка уровня без ИИ), сид контента (m0-start, наборы).
ТЕСТОВОЕ ИЗМЕНЕНИЕ БД (только свой ученик, как в scenario_memory): «прошло 4 дня» — сроки карточек, выученных из
набора, и прошлые сессии повторения сдвигаются в прошлое (`memory.cards.due_at / last_review_at`,
`memory.review_sessions.*`), чтобы слова набора пришли в «Повторение дня» без ожидания.

Что сценарий меняет в общем стенде и как возвращает: набор `ws-verbs-a0` снимается с публикации в админке (AT-113) и
в finally шага возвращается откатом к прежней опубликованной версии; остаток прерванного прогона (набор без
опубликованной версии) возвращает W00 / `--cleanup`. Рабочие уровни, проверки уровня и карточки — у учеников прогона.

Печатает PASS/FAIL/SKIP по шагам и «Итого: N/M PASS»; код выхода 1, если хоть один шаг упал. Шаги после сбоя
критичного шага — SKIP.
"""

from __future__ import annotations

import argparse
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
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenario as s1  # ученики (telegram-bff), онбординг, psql
import scenario_admin as s2  # браузер admin-web, TOTP, step-up
import scenario_content as s3  # прогрев admin-identity, psql-помощники
import scenario_lessons as s4  # шаги урока, ролевая ситуация, учебные задания короткого урока
import scenario_memory as s5  # «Повторение», словарь, сдвиг времени

check, expect, wait_for = s1.check, s1.expect, s1.wait_for
StepFailed, StepSkipped = s1.StepFailed, s1.StepSkipped
Staff = s2.Staff
idem = s2.idem
parse_ts = s2.parse_ts
need, pj, safe_key = s3.need, s3.pj, s3.safe_key

TG_BFF = s2.TG_BFF
LESSONS, MEMORY = s4.LESSONS, s5.MEMORY
COURSE = "en-core"
FIRST_MODULE = "m0-start"
VERBS = "ws-verbs-a0"  # «Глаголы: первые слова» (A0, все аудитории)
BANDS = ("A0", "A1", "A2", "B1", "B2")
STATUSES = {"passed", "repeat", "next", "in_plan", "covered", "new"}
PARTS = ["words", "phrases", "dialogue"]
CHOICE_PRACTICE = {"meaning_choice", "en_choice", "listen_choice"}
# «Что нового» s9 (experience-config 0012): id — uuid5 сида experience-config
SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-711e7e000000")
NOTE_ADULT = str(uuid.uuid5(SEED_NS, "release_note:s9-words"))
NOTE_KIDS = str(uuid.uuid5(SEED_NS, "release_note:s9-words-kids"))
S9_EVENTS = ("lesson.difficulty_reported.v1", "lesson.level_check.completed.v1")


# =============================================================================================== помощники


def iso_z(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def seq(step: dict[str, Any]) -> int:
    return int(str(step["step_id"])[1:])


def tree(u: s1.U) -> dict[str, Any]:
    return u.ok("GET", "/v1/plan/course")


def tree_lessons(t: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**les, "band": lv["band"], "module_id": m["module_id"]}
            for lv in t["levels"] for m in lv["modules"] for les in m["lessons"]]


def level_of(t: dict[str, Any], band: str) -> dict[str, Any]:
    found = [lv for lv in t["levels"] if lv["band"] == band]
    check(found, f"уровня {band} нет в «Все уроки»: {[lv['band'] for lv in t['levels']]}")
    return found[0]


def active_seconds(sid: str) -> int:
    return int(s1._psql(f"SELECT active_seconds FROM lessons.sessions WHERE session_id = '{s1.uid(sid)}'"))


def published_word_sets() -> dict[str, dict[str, Any]]:
    """Опубликованные наборы слов курса en-core (catalog): set_id → {audience, level, category, words}. Спринт 10:
    у пары ru-zh свои наборы (zh-core, HSK) — ученику английского они не показываются (scenario_zh.py)."""
    return pj("SELECT coalesce(json_object_agg(cv.key, json_build_object('audience', cv.payload->'audience', 'level', "
              "cv.payload->>'level', 'category', cv.payload->>'category', 'words', "
              "jsonb_array_length(cv.payload->'words'), 'version', cv.version)), '{}') FROM catalog.content_versions cv "
              "JOIN catalog.content_pointers p ON p.kind = cv.kind AND p.key = cv.key "
              "AND p.published_version = cv.version WHERE cv.kind = 'word_set' "
              f"AND cv.payload->>'course_id' = '{COURSE}'") or {}


def lesson_audiences() -> dict[str, list[str]]:
    return {k: v["audience"] for k, v in s3.published("lesson").items()}


def control_keys(sid: str) -> dict[str, list[dict[str, Any]]]:
    """Контрольные задания с ключами из версий уроков, зафиксированных в сессии (урок, повторение, проверка уровня)."""
    cv = s4.session_row(sid)["cv"]
    refs = [cv["lesson"]] if isinstance(cv.get("lesson"), dict) else []
    refs += list(cv.get("retrieval") or []) + list(cv.get("level_check") or [])
    out: dict[str, list[dict[str, Any]]] = {}
    for r in refs:
        for ci in s4.version_payload("lesson", r["key"], int(r["version"])).get("control_items") or []:
            out.setdefault(str(ci["item_id"]), []).append(ci)
    return out


def control_item(keys: dict[str, list[dict[str, Any]]], view: dict[str, Any]) -> dict[str, Any]:
    cands = keys.get(str(view["item_id"])) or []
    if len(cands) > 1:  # одинаковые item_id в разных уроках — по тексту задания
        cands = [x for x in cands if str(x.get("prompt_en")) == str(view.get("prompt_en"))] or cands
    check(cands, f"ключа задания {view['item_id']} нет в версиях уроков сессии")
    return cands[0]


def control_value(view: dict[str, Any], item: dict[str, Any], *, right: bool) -> Any:
    """Ответ на контрольное задание по ключу catalog: верный или заведомо неверный."""
    t, opts, k = view["item_type"], list(view.get("options") or []), item["answer"]
    if t in s4.CHOICE_TYPES:
        text = str((item.get("options") or [])[int(k)]) if item.get("options") else None
        good = opts.index(text) if text in opts else int(k)
        return good if right else (good + 1) % len(opts)
    if t in s4.GAP_TYPES:
        return str(k[0] if isinstance(k, list) else k) if right else "xyzzy"
    good = s4.right_answer(view, item)
    return good if right else list(reversed(good))


def answer_body(step: dict[str, Any], lesson: dict[str, Any] | None, keys: dict[str, list[dict[str, Any]]], *,
                right: bool = True) -> dict[str, Any]:
    """Тело ответа на шаг item: учебное задание короткого урока — по контенту урока, иначе — по ключу задания."""
    item = step["item"]
    if s4.is_micro_item(item):
        check(lesson is not None, "учебное задание без урока в версиях сессии")
        assert lesson is not None
        return s4.micro_answer(item, lesson, right=right)
    return {"answer": control_value(item, control_item(keys, item), right=right)}


def walk(u: s1.U, sid: str, step: dict[str, Any], content: dict[str, Any], keys: dict[str, list[dict[str, Any]]], *,
         stop: Callable[[dict[str, Any]], bool], log: list[tuple[dict[str, Any], dict[str, Any] | None]] | None = None,
         decide: Callable[[dict[str, Any]], str] | None = None) -> dict[str, Any]:
    """Проходит урок «как ученик», пока stop(шаг) ложно: учебные и контрольные задания — по decide (right | wrong |
    dont_know, по умолчанию right), ролевая ситуация — вариантами к успеху, открытое задание — «не знаю»,
    остальные шаги — «Дальше». log — (шаг, ответ сервиса)."""
    lesson, scn = content.get("lesson"), content.get("scenario")
    for _ in range(120):
        if stop(step) or step["type"] == "done":
            return step
        t = step["type"]
        if t == "roleplay":
            check(scn is not None, "шаг roleplay без сценария в версиях сессии")
            end = s4.play(u, sid, step, scn, "success")
            if log is not None:
                log.append((step, None))
            step = end
            continue
        if t == "item":
            mode = decide(step) if decide else "right"
            body = {"dont_know": True} if mode == "dont_know" else answer_body(step, lesson, keys, right=mode == "right")
        elif t == "open_answer":
            body = {"dont_know": True}
        else:  # word_intro, tip, part_done, notice, roleplay_end — «Дальше»
            body = {}
        r = s4.post_step(u, sid, step, body)
        if log is not None:
            log.append((step, r))
        step = r["next"]
    raise StepFailed("урок не дошёл до цели за 120 шагов")


def outbox(schema: str, event: str, sid: str) -> list[dict[str, Any]]:
    check(schema in ("lessons", "learning_plan") and re.fullmatch(r"[a-z_.]+v\d", event), event)
    return pj("SELECT coalesce(json_agg(envelope->'payload' ORDER BY created_at), '[]') FROM "
              f"{schema}.outbox WHERE envelope->>'event_type' = '{event}' "
              f"AND envelope->'payload'->>'session_id' = '{s1.uid(sid)}'") or []


def ai_usage(sid: str) -> int:
    return int(s1._psql(f"SELECT count(*) FROM ai_gateway.usage WHERE session_id = '{s1.uid(sid)}'"))


def speak(u: s1.U, text: str) -> None:
    sp = u.req("POST", "/v1/speech", json={"text": text, "variant": "en-US"})
    check(sp.status_code == 200 and sp.headers.get("content-type", "").startswith("audio/mpeg") and sp.content,
          f"озвучка «{text}»: {sp.status_code} {sp.headers.get('content-type')} {sp.text[:200]}")


def ws_list(u: s1.U, **params: str) -> list[dict[str, Any]]:
    return u.ok("GET", "/v1/memory/word-sets", params=params or None)["items"]


def restore_word_set(reason: str) -> str | None:
    """Набор VERBS без опубликованной версии (снят сценарием, прогон прерван) → откат к последней опубликованной.
    Только dev-стенд: staff API catalog от имени admin-bff (ключ стенда), как уборка сценариев спринтов 3–5."""
    row = pj("SELECT json_build_object('published', p.published_version, 'last', (SELECT max(version) FROM "
             "catalog.content_versions WHERE kind = 'word_set' AND key = p.key AND status = 'archived' "
             f"AND published_at IS NOT NULL)) FROM catalog.content_pointers p WHERE p.kind = 'word_set' AND p.key = '{VERBS}'")
    if not row or row["published"] is not None or row["last"] is None:
        return None
    hdr = s2.staff_token("catalog", s3.ALL_PERMS, str(uuid.uuid4()), "super_admin")
    r = httpx.post(f"{s3.CATALOG}/admin/v1/content/word_set/{VERBS}/rollback", json={"to_version": int(row["last"]),
                   "reason": reason}, headers={**hdr, **idem()}, timeout=20)
    check(r.status_code in (200, 201), f"уборка: вернуть {VERBS}: {r.status_code} {r.text[:200]}")
    return f"word_set:{VERBS}: снова опубликована v{row['last']}"


def cleanup_leftovers() -> list[str]:
    if s1._psql("SELECT to_regclass('catalog.content_pointers') IS NOT NULL") != "t":
        return []
    done = restore_word_set("e2e: уборка после прерванного прогона")
    return [done] if done else []


def options_pool(typ: str, lesson: dict[str, Any]) -> int:
    """Сколько разных вариантов может дать урок для выбора по слову (переводы — для meaning_choice, слова — иначе)."""
    words = lesson.get("key_words") or []
    if typ == "meaning_choice":
        return len({s4.norm(str((w.get("gloss") or {}).get("ru") or "")) for w in words})
    return len({s4.norm(str(w["en"])) for w in words})


def explanation_ru(lesson: dict[str, Any]) -> str:
    stage = next((x for x in lesson.get("stages") or [] if x.get("type") == "explanation"), {})
    return " ".join(str((stage.get("instructions") or {}).get("ru") or "").split())


# =============================================================================================== шаги


def s_stand(c: s2.Ctx) -> None:
    for name, url in [("lessons", f"{LESSONS}/health/ready"), ("memory", f"{MEMORY}/health/ready"),
                      ("catalog", f"{s3.CATALOG}/health/ready"), ("learning-plan", f"{s1.LEARNING_PLAN}/health/ready"),
                      ("assessment", f"{s4.ASSESSMENT}/health/ready"), ("ai-gateway", f"{s4.AI_GATEWAY}/health/ready"),
                      ("experience-config", f"{s1.EXPERIENCE}/health/ready"), ("admin-bff", f"{c.bff}/health/ready"),
                      ("telegram-bff", f"{TG_BFF}/health/ready")]:
        r = httpx.get(url, timeout=5)
        check(r.status_code == 200, f"{name} не ready: {r.status_code} {r.text[:200]}")
    # learning-plan знает lessons (LESSONS_URL — срок «Проверить уровень» в «Все уроки»); окружение процесса стенда
    try:
        pid = int((s1.ROOT / ".dev" / "run" / "learning-plan.pid").read_text().strip())
        raw = Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace")
        lp_env = dict(kv.split("=", 1) for kv in raw.split("\x00") if "=" in kv)
    except (OSError, ValueError):
        lp_env = None
        print("      окружение learning-plan не читается (/proc) — LESSONS_URL не сверен", flush=True)
    if lp_env is not None:
        check(lp_env.get("LESSONS_URL", "").rstrip("/") == LESSONS,
              f"learning-plan: LESSONS_URL={lp_env.get('LESSONS_URL')!r} (ожидали {LESSONS})")
    # маршруты спринта 9 есть (без сессии — 401, а не 404 «маршрут не найден»)
    missing = []
    for method, path in (("GET", "/v1/plan/course"), ("PUT", "/v1/plan/level"), ("POST", "/v1/level-checks"),
                         ("GET", "/v1/lessons/parts?ids=l-01-greetings"), ("GET", "/v1/memory/word-sets"),
                         ("GET", f"/v1/memory/word-sets/{VERBS}"), ("POST", f"/v1/memory/word-sets/{VERBS}/learn"),
                         ("POST", f"/v1/sessions/{uuid.uuid4()}/too-hard"),
                         ("POST", f"/v1/sessions/{uuid.uuid4()}/difficulty")):
        r = httpx.request(method, f"{TG_BFF}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"telegram-bff {method} {path} → {r.status_code}")
    for path in ("/admin/v1/level-checks/stats", "/admin/v1/lessons/l-01-greetings/difficulty",
                 "/admin/v1/content/word_set"):
        r = httpx.get(f"{c.bff}{path}", timeout=5)
        if r.status_code != 401:
            missing.append(f"admin-bff GET {path} → {r.status_code}")
    check(not missing, f"маршруты спринта 9 не готовы: {missing}")
    for line in cleanup_leftovers():
        print(f"      уборка: {line}", flush=True)
    # сид спринта 9 (catalog 0006+): m0-start первым в курсе, уроки A0 всем аудиториям, наборы слов. Число уроков,
    # наборов и слов не фиксируем — контент дополняется миграциями сида; ниже сверяем ответы API с каталогом в БД
    course = s3.published("course").get(COURSE) or {}
    mods = s3.published("module")
    lessons = s3.published("lesson")
    a0 = (mods.get(FIRST_MODULE) or {}).get("lesson_ids") or []
    check((course.get("module_ids") or [None])[0] == FIRST_MODULE, f"первый модуль курса: {course.get('module_ids')}")
    check(len(a0) >= 2 and all(lessons.get(x, {}).get("level") == "A0"
                               and set(lessons.get(x, {}).get("audience") or []) == {"kids", "teens", "adults"}
                               for x in a0), f"уроки {FIRST_MODULE}: {a0}")
    sets = published_word_sets()
    words = sum(int(v["words"]) for v in sets.values())
    check(VERBS in sets and all(int(v["words"]) >= 5 for v in sets.values())
          and {v["category"] for v in sets.values()} == {"pos", "topic"}
          and {v["level"] for v in sets.values()} <= {"A0", "A1", "A2"}, f"наборы слов: {len(sets)}, слов {words}")
    c.data.update(a0=a0, course=course, sets=sets, lessons=lessons)
    c.data["dlq_before"] = s1.dlq_counts()
    c.data["policy"] = expect(httpx.get(f"{TG_BFF}/v1/legal/policy", params={"lang": "ru"}), 200)
    c.lc.data["policy"] = c.data["policy"]
    print(f"      курс {COURSE}: модули {course.get('module_ids')[:3]}…, уроков {len(lessons)}; наборов {len(sets)} "
          f"({words} слов); уровни курса {course.get('level_start')}–{course.get('level_end')}", flush=True)


def s_staff(c: s2.Ctx) -> None:
    s3.warm_admin_identity(c)
    root = Staff(c.browser("root"), s2.BOOT_EMAIL, s2.BOOT_PASSWORD, display_name="Администратор")
    c.staff["root"] = root
    c.remember("пароль bootstrap", s2.BOOT_PASSWORD)
    r = root.browser.post("/admin/v1/auth/login", {"email": s2.BOOT_EMAIL, "password": s2.BOOT_PASSWORD})
    if r.status_code == 401:
        raise StepFailed("bootstrap-учётка уже использована — запускайте `run_local.sh words` (сбрасывает учётки "
                         "admin-identity)")
    me = s2.login(c, root, expect_next=["password_change", "mfa_enroll", "done"])
    check(me["staff"]["role"] == "super_admin"
          and {"content.read", "content.publish", "qa.read"} <= set(me["permissions"]), me["staff"])


def s_learners(c: s2.Ctx) -> None:
    lc = c.lc
    z = lc.data["zone_day"]
    # N — новичок «С нуля»; H — «Слишком сложно» с уровня A1; F/S — «Проверить уровень» (провал/успех); W — наборы
    n = lc.user("N", "Нодира")
    s1.onboard(n, zone=z, complete=False)
    s1.plan_patch(n, {"level_self": "zero"})
    check(n.ok("POST", "/v1/plan/onboarding/complete")["onboarding_completed_at"], "N: онбординг не завершён")
    for role, name in (("H", "Хасан"), ("F", "Фарход"), ("S", "Санжар"), ("W", "Вазира"), ("P", "Парвина")):
        s1.onboard(lc.user(role, name), zone=z)
    p = lc.users["P"]
    kid_name = f"Камрон {c.tag}K"
    kid = p.ok("POST", "/v1/learners", 201, json={"display_name": kid_name, "age_band": "6-9"}, idem=True)
    c.data["kid"] = kid["learner_id"]
    p.switch(kid["learner_id"])
    try:
        check(p.session["learner"]["kind"] == "child", p.session["learner"])
        s1.plan_patch(p, {"goal": "study", "level_self": "zero", "schedule": {
            "preset": "daily", "preferred_time": "17:00", "duration_min": 15, "reminders_enabled": False,
            "timezone": z}})
        p.ok("POST", "/v1/plan/onboarding/complete")
    finally:
        p.switch(p.account_id)
    c.data["marker"] = f"Zw{c.tag}x"


# ---------------------------------------------------------------- AT-102 старт с нуля


def s_zero(c: s2.Ctx) -> None:
    n = c.lc.users["N"]
    a0 = c.data["a0"]
    t = n.ok("GET", "/v1/plan/trajectory")
    nxt = t["next"]
    check(nxt and nxt["module_id"] == FIRST_MODULE and nxt["level"] == "A0" and nxt["lesson_id"] == a0[0]
          and t["basis"]["diagnostic_result_id"] is None and "no_diagnostic" in (nxt.get("reason_codes") or [])
          and nxt["explanation"]["ru"], f"план «С нуля»: next {nxt and nxt.get('lesson_id')} "
          f"{nxt and nxt.get('reason_codes')}, basis {t['basis']}")
    check([x["lesson_id"] for x in t["mandatory"][:len(a0)]] == a0, f"план начинается с «Первых шагов»: "
          f"{[x['lesson_id'] for x in t['mandatory'][:len(a0)]]}")
    tr = tree(n)
    check(tr["working_band"] == "A0" and tr["working_source"] == "onboarding" and tr["course_id"] == COURSE,
          f"«Все уроки» новичка: {tr['working_band']} {tr['working_source']}")
    # проверка уровня не обязательна, но доступна
    st = n.ok("GET", "/v1/diagnostics/state")
    check(st["status"] == "none" and st["session"] is None, f"диагностика новичка: {st['status']}")
    c.data["l1_id"] = nxt["lesson_id"]


# ---------------------------------------------------------------- AT-103 карточка и старт короткого урока


def s_card(c: s2.Ctx) -> None:
    need(c, "l1_id")
    n = c.lc.users["N"]
    lid = c.data["l1_id"]
    card = n.ok("GET", f"/v1/lessons/{lid}")
    parts = card.get("parts") or []
    check(card.get("format") == "micro" and [p["part"] for p in parts] == PARTS and all(p["minutes"] >= 1 for p in parts),
          f"карточка короткого урока: format {card.get('format')} parts {parts}")
    lp = n.ok("GET", "/v1/lessons/parts", params={"ids": f"{lid},{c.data['a0'][1]},l-no-such-e2e"})
    got = {x["lesson_id"]: x for x in lp["items"]}
    check(set(got) == {lid, c.data["a0"][1]} and got[lid]["parts"] == parts and got[lid]["format"] == "micro",
          f"части уроков для карточек: {lp}")
    s = n.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    check(s["kind"] == "lesson" and s["format"] == "micro" and s["easy_mode"] is False and s["level_band"] is None
          and s["part"] == {"code": "words", "index": 1, "total": 3}, f"сессия короткого урока: {str(s)[:400]}")
    content = s4.content_of(sid)
    lesson = content["lesson"]
    kws = lesson.get("key_words") or []
    check(6 <= len(kws) <= 10 and len(lesson.get("examples") or []) >= 2, f"урок A0 {lid}: слов {len(kws)}, "
          f"примеров {len(lesson.get('examples') or [])}")
    step = s4.cur(n, sid)
    c.data["l1"] = {"sid": sid, "lesson_id": lid, "content": content, "keys": control_keys(sid), "step": step}


# ---------------------------------------------------------------- AT-103/105 часть 1 «Слова»: знакомство, выбор, пары, пропуск


def s_words(c: s2.Ctx) -> None:
    need(c, "l1")
    n = c.lc.users["N"]
    m = c.data["l1"]
    sid, lesson, keys = m["sid"], m["content"]["lesson"], m["keys"]
    kw_en = [k["en"] for k in lesson["key_words"]]
    step = m["step"]
    intros: list[list[str]] = []
    seen: list[str] = []
    answered: list[str] = []
    skipped: list[str] = []
    streak = 0
    for _ in range(80):
        t = step["type"]
        if t == "part_done":
            break
        check(step["stage"] in ("retrieval", "words"), f"часть «Слова»: шаг {t} этапа {step['stage']}")
        if t == "word_intro":
            ws = step["words"]
            check(1 <= len(ws) <= 4 and step["group"] == len(intros) + 1 and step["groups"] >= step["group"]
                  and all(w["en"] and w["gloss"]["ru"] and w["gloss"]["uz"] and w["speech_text"] and w["word_id"]
                          for w in ws), f"знакомство: {str(step)[:300]}")
            intros.append([w["en"] for w in ws])
            if len(intros) == 1:
                speak(n, ws[0]["speech_text"])
            r = s4.post_step(n, sid, step, {})
        elif t == "item":
            item = step["item"]
            typ = item["item_type"]
            check(item["practice"] is True and step["graded_later"] is False and step["hint_available"] is True
                  and item["easy"] is False and item["auto_hint"] is None,
                  f"учебное задание (правильность сразу, без лёгкого режима): {str(step)[:300]}")
            check((item["speech_text"] is not None) == (typ == "listen_choice")
                  and (item["pairs"] is not None) == (typ == "match_pairs"),
                  f"{typ}: speech_text {item['speech_text']!r}, pairs {item['pairs']}")
            if typ in CHOICE_PRACTICE and s4.is_micro_item(item):
                want_n = min(4, options_pool(typ, lesson))
                check(len(item["options"]) == want_n, f"{typ}: вариантов {len(item['options'])} (ожидали {want_n})")
            if typ == "match_pairs":
                pl, pr = item["pairs"]["left"], item["pairs"]["right"]
                check(len(pl) == len(pr) and 3 <= len(pl) <= 5 and set(pl) <= set(kw_en), f"пары: {item['pairs']}")
            if typ == "listen_choice" and "listen_choice" not in seen:
                speak(n, item["speech_text"])
            r = s4.post_step(n, sid, step, answer_body(step, lesson, keys))
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: правильность сразу — "
                  f"{r['feedback']}")
            seen.append(typ)
            answered.append(step["step_id"])
            streak += 1
            gap = seq(r["next"]) - seq(step) - 1
            if gap > 0:  # шаги, пропущенные «освоено», — без показа ученику
                check(streak >= 5, f"пропуск после {streak} верных подряд (нужно 5): {step['step_id']} → "
                      f"{r['next']['step_id']}")
                skipped += [f"s{k}" for k in range(seq(step) + 1, seq(r["next"]))]
        else:
            raise StepFailed(f"в части «Слова» шаг {t}")
        step = r["next"]
    else:
        raise StepFailed("часть «Слова» не закончилась за 80 шагов")
    check(sorted(w for g in intros for w in g) == sorted(kw_en),f"знакомство не со всеми словами урока: {intros} / {kw_en}")
    check({"meaning_choice", "en_choice", "listen_choice", "match_pairs"} <= set(seen), f"типы заданий: {Counter(seen)}")
    check(skipped, f"5 верных подряд без подсказок — лёгкие задания группы не пропущены (заданий {len(answered)})")
    check(step["part"] == "words" and step["part_index"] == 1 and step["parts_total"] == 3
          and step["next_part"] == "phrases" and step["total"] == len(answered) and step["correct"] == len(answered),
          f"«Часть 1 из 3 готова»: {step} (ответов {len(answered)})")
    m.update(step=step, skipped=skipped)
    print(f"      знакомство {len(intros)} групп, заданий {len(answered)} ({dict(Counter(seen))}), пропущено «освоено» "
          f"{len(skipped)}: {skipped}", flush=True)


# ---------------------------------------------------------------- AT-104 пауза между частями


def s_pause(c: s2.Ctx) -> None:
    need(c, "l1")
    n = c.lc.users["N"]
    m = c.data["l1"]
    sid, done = m["sid"], m["step"]
    check(done["type"] == "part_done", f"нет паузы части: {done['type']}")
    p = n.ok("POST", f"/v1/sessions/{sid}/pause")
    check(p["status"] == "paused" and p["paused_at"] and p["part"] == {"code": "phrases", "index": 2, "total": 3},
          f"«Позже»: {p['status']} part {p.get('part')}")
    before = active_seconds(sid)
    time.sleep(2.5)  # время паузы не идёт в длительность
    check(n.ok("GET", "/v1/sessions/active")["session"]["status"] == "paused", "активная сессия не на паузе")
    step = s4.cur(n, sid)  # возврат: запрос шага продолжает со следующей части
    s = s4.sess(n, sid)
    check(step["type"] == "tip" and step["stage"] == "phrases" and s["status"] == "in_progress"
          and s["part"]["code"] == "phrases", f"после паузы: шаг {step['type']} {step['stage']}, {s['status']}")
    check(active_seconds(sid) == before, f"время паузы засчитано: {before} → {active_seconds(sid)} с")
    n.ok("POST", f"/v1/sessions/{sid}/steps/{done['step_id']}", 409, "STEP_NOT_CURRENT", json={})
    m["step"] = step


# ---------------------------------------------------------------- AT-103/105 часть 2 «Фразы»: подсказка, сборка, лёгкий режим


def s_phrases(c: s2.Ctx) -> None:
    need(c, "l1")
    n = c.lc.users["N"]
    m = c.data["l1"]
    sid, lesson, keys = m["sid"], m["content"]["lesson"], m["keys"]
    step = m["step"]
    check(step["type"] == "tip" and step["text"]["ru"] and step["text"]["uz"] and 1 <= len(step["examples"]) <= 2
          and all(e["en"] and e["gloss"]["ru"] for e in step["examples"]) and isinstance(step["can_simplify"], bool),
          f"подсказка части «Фразы»: {str(step)[:300]}")
    # подсказка — первые ≤ 2 предложения объяснения урока (начало инструкции этапа explanation)
    tip, full = " ".join(step["text"]["ru"].split()), explanation_ru(lesson)
    check(full.startswith(tip) and len(tip) <= len(full), f"подсказка не из начала объяснения: «{tip[:80]}» / "
          f"«{full[:80]}»")
    step = s4.post_step(n, sid, step, {})["next"]
    seen: list[str] = []
    errors, after_easy, hinted = 0, 0, False
    total = correct = 0
    for _ in range(40):
        if step["type"] == "part_done":
            break
        check(step["type"] == "item" and step["stage"] == "phrases" and step["item"]["practice"] is True,
              f"часть «Фразы»: {str(step)[:200]}")
        item = step["item"]
        typ = item["item_type"]
        seen.append(typ)
        total += 1
        if errors < 2:  # две ошибки подряд: неверный ответ и «не знаю»
            body = answer_body(step, lesson, keys, right=False) if errors == 0 else {"dont_know": True}
            r = s4.post_step(n, sid, step, body)
            check(r["feedback"] and r["feedback"]["correct"] is False and r["feedback"]["correct_answer"],
                  f"ошибка ({typ}): {r['feedback']}")
            errors += 1
            if errors == 2:
                check(s4.sess(n, sid)["easy_mode"] is True, "после двух ошибок подряд лёгкий режим не включён")
        else:
            if after_easy == 0:  # первое задание лёгкого режима: 3 варианта, перевод-подсказка сразу
                check(item["easy"] is True and item["auto_hint"] and item["auto_hint"]["ru"]
                      and (typ not in (*CHOICE_PRACTICE, "gap_fill") or len(item["options"]) == 3),
                      f"лёгкий режим ({typ}): easy {item['easy']}, вариантов {len(item['options'])}, "
                      f"подсказка {item['auto_hint']}")
            if not hinted and step["hint_available"]:  # подсказка ученика отмечается
                h = n.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}/hint")
                check(h["hint"]["ru"] and s4.cur(n, sid)["hints_used"] == 1, f"подсказка: {h}")
                hinted = True
            r = s4.post_step(n, sid, step, answer_body(step, lesson, keys))
            check(r["feedback"] == {"correct": True, "correct_answer": None}, f"{typ}: {r['feedback']}")
            after_easy += 1
            correct += 1
        step = r["next"]
    else:
        raise StepFailed("часть «Фразы» не закончилась за 40 шагов")
    check(errors == 2 and after_easy >= 1, f"заданий части «Фразы» {total}: лёгкий режим не проверен")
    check("assemble" in seen, f"нет сборки фразы: {seen}")
    check(step["part"] == "phrases" and step["part_index"] == 2 and step["next_part"] == "dialogue"
          and step["total"] == total and step["correct"] == correct, f"«Часть 2 из 3 готова»: {step} "
          f"(заданий {total}, верно {correct})")
    if after_easy >= 3:  # нет «вечного лёгкого режима»: 3 верных подряд выключают его
        check(s4.sess(n, sid)["easy_mode"] is False, f"лёгкий режим не выключился после {after_easy} верных")
    m["step"] = step
    print(f"      задания «Фраз»: {dict(Counter(seen))}; ошибок 2 → лёгкий режим, затем верных {after_easy}", flush=True)


# ---------------------------------------------------------------- AT-103/106/108 часть 3, итоги, «Как вам урок?»


def s_dialogue(c: s2.Ctx) -> None:
    need(c, "l1")
    n = c.lc.users["N"]
    m = c.data["l1"]
    sid, content, keys = m["sid"], m["content"], m["keys"]
    step = s4.post_step(n, sid, m["step"], {})["next"]
    check(s4.sess(n, sid)["part"] == {"code": "dialogue", "index": 3, "total": 3}, "часть 3 «Диалог и проверка»")
    if content["scenario"] is not None:
        check(step["type"] == "roleplay" and step["choices_first"] is True and step["choices"],
              f"ролевая игра A0 — сначала варианты: {str(step)[:300]}")
    log: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    graded: list[dict[str, Any]] = []

    def decide(st: dict[str, Any]) -> str:
        if st["graded_later"]:
            graded.append(st)
        return "right"

    step = walk(n, sid, step, content, keys, stop=lambda x: x["type"] == "done", log=log, decide=decide)
    check(graded and all(g["hint_available"] is False and g["item"]["practice"] is False and g["item"]["auto_hint"]
                         is None and g["item"]["speech_text"] is None for g in graded),
          f"контрольные задания без подсказок: {len(graded)}")
    check(all(r is None or r["feedback"] is None for st, r in log if st["type"] == "item"),
          "правильность контрольных заданий показана до итогов")
    n.ok("POST", f"/v1/sessions/{sid}/difficulty", 409, "SESSION_STATE", json={"rating": "ok"})
    summ = s4.finish(n, sid)
    if summ["evaluation"] is None:
        summ = wait_for(lambda: (x := n.ok("GET", f"/v1/sessions/{sid}/summary"))["evaluation"] and x, 40,
                        interval=1.0, what="оценка урока A0")
    check(summ["evaluation"] and isinstance(summ["evaluation"]["passed"], bool), f"итоги: {str(summ)[:300]}")
    # «Как вам урок?» — один раз: тот же ответ — 204, другой — 409
    n.ok("POST", f"/v1/sessions/{sid}/difficulty", 204, json={"rating": "ok"})
    n.ok("POST", f"/v1/sessions/{sid}/difficulty", 204, json={"rating": "ok"})
    body = n.ok("POST", f"/v1/sessions/{sid}/difficulty", 409, "DIFFICULTY_ALREADY_SET", json={"rating": "hard"})
    check((body.get("details") or {}).get("rating") == "ok", f"DIFFICULTY_ALREADY_SET: {body}")
    ev = outbox("lessons", "lesson.difficulty_reported.v1", sid)
    check(len(ev) == 1 and ev[0]["source"] == "summary" and ev[0]["rating"] == "ok" and ev[0]["lesson_level"] == "A0"
          and ev[0]["lesson_id"] == m["lesson_id"] and ev[0]["user_id"] == n.learner_id, f"событие отзыва: {ev}")
    calls = ai_usage(sid)
    m["summary"] = summ
    print(f"      итоги: passed={summ['evaluation']['passed']}, контрольных заданий {len(graded)}, вызовов ИИ "
          f"{calls} (ролевая игра — вариантами, открытое задание — «не знаю»)", flush=True)


# ---------------------------------------------------------------- AT-107 «Слишком сложно»


def s_too_hard(c: s2.Ctx) -> None:
    h = c.lc.users["H"]
    t = h.ok("PUT", "/v1/plan/level", json={"band": "A1"})
    check(t["next"] and t["next"]["level"] == "A1" and "working_level_learner" in t["next"]["reason_codes"],
          f"рабочий уровень A1: next {t['next'] and (t['next']['lesson_id'], t['next']['level'])} "
          f"{t['next'] and t['next'].get('reason_codes')}")
    tr = tree(h)
    check(tr["working_band"] == "A1" and tr["working_source"] == "learner", f"уровень A1: {tr['working_band']}")
    lid = t["next"]["lesson_id"]
    s = h.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
    sid = s["session_id"]
    content = s4.content_of(sid)
    keys = control_keys(sid)
    first = s4.cur(h, sid)
    res = h.ok("POST", f"/v1/sessions/{sid}/too-hard", json={"reason": "words"})
    sug = res.get("suggested") or {}
    check(res["easy_mode"] is True and res["lesson_level"] == "A1" and res["band"] == "A0"
          and res["previous_band"] == "A1" and res["changed"] is True and sug.get("level") == "A0"
          and sug.get("module_id") == FIRST_MODULE, f"«Слишком сложно» (A1): {res}")
    again = h.ok("POST", f"/v1/sessions/{sid}/too-hard", json={"reason": "words"})
    check(again["band"] == "A0" and again["previous_band"] == "A1"
          and (again.get("suggested") or {}).get("lesson_id") == sug["lesson_id"], f"повтор «Слишком сложно»: {again}")
    t2 = h.ok("GET", "/v1/plan/trajectory")
    check(t2["next"]["lesson_id"] == sug["lesson_id"] and t2["next"]["level"] == "A0"
          and "working_level_lowered" in t2["next"]["reason_codes"], f"план после «Слишком сложно»: {t2['next']}")
    tr = tree(h)
    check(tr["working_band"] == "A0" and tr["working_source"] == "too_hard", f"после понижения: {tr['working_band']} "
          f"{tr['working_source']}")
    check(s4.sess(h, sid)["easy_mode"] is True, "лёгкий режим после «Слишком сложно»")
    # дальше — только лёгкие учебные задания и ролевая игра вариантами
    log: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    step = walk(h, sid, first, content, keys, stop=lambda x: x["type"] in ("roleplay", "done")
                or (x["type"] == "item" and x["graded_later"]), log=log)
    later = [st["item"] for st, _ in log if st["type"] == "item" and st["item"]["practice"]
             and seq(st) > seq(first) and s4.is_micro_item(st["item"])]
    check(later and all(i["easy"] is True and i["auto_hint"] for i in later),
          f"задания после «Слишком сложно» не лёгкие: {[(i['item_id'], i['easy']) for i in later]}")
    if step["type"] == "roleplay":
        check(step["free_text_allowed"] is False and step["choices_first"] is True,
              f"ролевая игра после «Слишком сложно»: free_text {step['free_text_allowed']}")
    else:
        print("      у урока нет ролевой игры — «только варианты» не проверено", flush=True)
    check(h.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена урока")
    ev = outbox("lessons", "lesson.difficulty_reported.v1", sid)
    check(len(ev) == 1 and ev[0]["source"] == "too_hard" and ev[0]["rating"] == "hard" and ev[0]["lesson_level"] == "A1",
          f"событие «Слишком сложно» (одно на сессию): {ev}")
    c.data["h"] = {"sid": sid, "lesson_id": lid}
    # A0: уровень не меняется — только лёгкий режим (новичок N, урок «Первых шагов»)
    n = c.lc.users["N"]
    t = n.ok("GET", "/v1/plan/trajectory")
    lid0 = t["next"]["lesson_id"]
    check(t["next"]["level"] == "A0", f"N: следующий урок {lid0} {t['next']['level']}")
    s0 = n.ok("POST", f"/v1/lessons/{lid0}/sessions", 201, idem=True)["session_id"]
    s4.cur(n, s0)
    r0 = n.ok("POST", f"/v1/sessions/{s0}/too-hard", json={})
    check(r0["easy_mode"] is True and r0["lesson_level"] == "A0" and r0["band"] == "A0" and r0["previous_band"] == "A0"
          and r0["changed"] is False and r0["suggested"] is None, f"«Слишком сложно» на A0: {r0}")
    check(tree(n)["working_band"] == "A0", "уровень новичка изменился на A0-уроке")
    check(n.ok("POST", f"/v1/sessions/{s0}/cancel")["status"] == "cancelled", "отмена урока A0")
    print(f"      A1 {lid} → рабочий уровень A0, предложен {sug['lesson_id']}; A0 {lid0} — только лёгкий режим",
          flush=True)


# ---------------------------------------------------------------- AT-109/110 «Все уроки» и «Мой уровень»


def s_all_lessons(c: s2.Ctx) -> None:
    need(c, "l1")
    n = c.lc.users["N"]
    audiences = lesson_audiences()
    tr = tree(n)
    bands = [lv["band"] for lv in tr["levels"]]
    check(bands == sorted(bands, key=BANDS.index) and {"A0", "A1", "A2"} <= set(bands), f"уровни: {bands}")
    a0 = level_of(tr, "A0")
    check(a0["modules"][0]["module_id"] == FIRST_MODULE and [x["lesson_id"] for x in a0["modules"][0]["lessons"]]
          == c.data["a0"] and a0["modules"][0]["title"]["ru"], f"модуль «Первые шаги»: {a0['modules'][0]}")
    les = tree_lessons(tr)
    check(all(x["status"] in STATUSES for x in les) and sum(1 for x in les if x["status"] == "next") == 1,
          f"статусы: {Counter(x['status'] for x in les)}")
    check(all("adults" in audiences.get(x["lesson_id"], []) for x in les), "в «Все уроки» взрослого — чужие уроки")
    l1 = next(x for x in les if x["lesson_id"] == c.data["l1"]["lesson_id"])
    want = "passed" if c.data["l1"]["summary"]["evaluation"]["passed"] else "repeat"
    check(l1["status"] == want, f"пройденный урок A0: {l1['status']} (ожидали {want})")
    # попыток не было: срока нет; уровни от A1 и ниже верхнего проверить можно; верхний уровень уроков аудитории
    # (взрослым — A2) «Проверить уровень» не предлагает — выше него уроков нет (ревью спринта 9, INTERNAL_API)
    top = bands[-1]
    check(all(lv["level_check"]["next_attempt_at"] is None for lv in tr["levels"])
          and all(lv["level_check"]["available"] is True for lv in tr["levels"] if lv["band"] not in ("A0", top))
          and level_of(tr, top)["level_check"] == {"available": False, "next_attempt_at": None},
          f"«Проверить уровень» (верхний {top}): {[(lv['band'], lv['level_check']) for lv in tr['levels']]}")
    # урок A2 вне плана стартует
    a2 = next((x for x in les if x["band"] == "A2" and x["status"] != "next"), None)
    check(a2, "нет урока A2 в «Все уроки»")
    assert a2 is not None
    s = n.ok("POST", f"/v1/lessons/{a2['lesson_id']}/sessions", 201, idem=True)
    check(s["format"] == "micro" and s["lesson_id"] == a2["lesson_id"], f"урок A2 вне плана: {str(s)[:200]}")
    check(n.ok("POST", f"/v1/sessions/{s['session_id']}/cancel")["status"] == "cancelled", "отмена урока A2")
    # «Мой уровень: A0 · Изменить» → A2
    t = n.ok("PUT", "/v1/plan/level", json={"band": "A2"})
    check(t["next"]["level"] == "A2" and "working_level_learner" in t["next"]["reason_codes"]
          and t["next"]["explanation"]["ru"], f"план с уровня A2: {t['next']}")
    t_again = n.ok("PUT", "/v1/plan/level", json={"band": "A2"})
    check(t_again["revision"] == t["revision"], f"тот же уровень — новая ревизия: {t['revision']} → {t_again['revision']}")
    tr = tree(n)
    check(tr["working_band"] == "A2" and tr["working_source"] == "learner", f"«Мой уровень»: {tr['working_band']}")
    check(level_of(tr, "A0")["covered"] is True and level_of(tr, "A1")["covered"] is True
          and level_of(tr, "A2")["covered"] is False, "уровни ниже A2 — «можно пропустить»")
    below = [x for x in tree_lessons(tr) if x["band"] in ("A0", "A1")]
    wrong = [(x["lesson_id"], x["status"]) for x in below if x["status"] not in ("covered", "passed", "repeat")]
    check(not wrong, f"уроки ниже рабочего уровня не «можно пропустить»: {wrong[:6]}")
    end = c.data["course"].get("level_end")
    if end in BANDS and end != "B2":
        out_band = BANDS[BANDS.index(end) + 1]
        body = n.ok("PUT", "/v1/plan/level", 422, "LEVEL_NOT_IN_COURSE", json={"band": out_band})
        check((body.get("details") or {}).get("band") == out_band, f"LEVEL_NOT_IN_COURSE: {body}")
    print(f"      уровни {bands}; урок A2 {a2['lesson_id']} ({a2['status']}) стартовал вне плана; рабочий уровень A2",
          flush=True)


# ---------------------------------------------------------------- AT-111 «Проверить уровень»


def run_check(u: s1.U, band: str, *, right: bool) -> tuple[str, dict[str, Any], int]:
    key = str(uuid.uuid4())
    r = u.req("POST", "/v1/level-checks", json={"band": band})
    check(r.status_code in (400, 422), f"проверка уровня без Idempotency-Key: {r.status_code}")
    s = u.ok("POST", "/v1/level-checks", 201, json={"band": band}, idem=key)
    sid = s["session_id"]
    check(s["kind"] == "level_check" and s["level_band"] == band and s["status"] == "ready" and s["part"] is None
          and s["minutes"] == 0, f"сессия проверки уровня: {str(s)[:300]}")
    check(u.ok("POST", "/v1/level-checks", 200, json={"band": band}, idem=key)["session_id"] == sid,
          "повтор Idempotency-Key — другая сессия")
    u.ok("POST", "/v1/level-checks", 409, "SESSION_ACTIVE", json={"band": band}, idem=True)
    keys = control_keys(sid)
    step = s4.cur(u, sid)
    u.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}/hint", 409, "HINTS_NOT_ALLOWED")
    n = 0
    for _ in range(20):
        if step["type"] == "done":
            break
        check(step["type"] == "item" and step["graded_later"] is True and step["hint_available"] is False
              and step["item"]["practice"] is False, f"задание проверки: {str(step)[:300]}")
        r = s4.post_step(u, sid, step, answer_body(step, None, keys, right=right))
        check(r["feedback"] is None, f"правильность задания проверки показана: {r['feedback']}")
        n += 1
        step = r["next"]
    check(step["type"] == "done" and 6 <= n <= 10, f"заданий проверки {n} (6–10)")
    return sid, u.ok("POST", f"/v1/sessions/{sid}/finish"), n


def s_level_fail(c: s2.Ctx) -> None:
    f = c.lc.users["F"]
    started = datetime.now(UTC)
    sid, res, n = run_check(f, "A1", right=False)
    nat = parse_ts(res["next_attempt_at"])
    check(res["band"] == "A1" and res["passed"] is False and res["correct"] == 0 and res["total"] == n
          and len(res["mistakes"]) == n and all(x["correct_answer"] and x["prompt_en"] is not None
                                                 for x in res["mistakes"])
          and abs((nat - started - timedelta(hours=24)).total_seconds()) < 120, f"итог проверки (провал): "
          f"{str(res)[:400]}")
    check(f.ok("GET", f"/v1/sessions/{sid}/summary") == res, "итог проверки из истории ≠ итогу finish")
    body = f.ok("POST", "/v1/level-checks", 409, "LEVEL_CHECK_TOO_SOON", json={"band": "A1"}, idem=True)
    det = body.get("details") or {}
    check(det.get("band") == "A1" and parse_ts(det["next_attempt_at"]) == nat, f"LEVEL_CHECK_TOO_SOON: {det}")
    s = s4.sess(f, sid)
    check(s["status"] == "completed" and s["minutes"] == 0, f"минуты проверки уровня: {s['minutes']}")
    check(ai_usage(sid) == 0, "вызовы ИИ в проверке уровня")
    tr = tree(f)
    lc = level_of(tr, "A1")["level_check"]
    check(lc["available"] is False and lc["next_attempt_at"] and parse_ts(lc["next_attempt_at"]) == nat,
          f"«Все уроки»: попытка A1 — {lc}")
    check(tr["working_source"] != "level_check" and level_of(tr, "A1")["covered"] is False,
          f"после провала уровень изменился: {tr['working_band']} {tr['working_source']}")
    ev = outbox("lessons", "lesson.level_check.completed.v1", sid)
    check(len(ev) == 1 and ev[0]["passed"] is False and ev[0]["band"] == "A1" and ev[0]["total"] == n,
          f"событие проверки уровня: {ev}")
    check(not outbox("lessons", "lesson.session.completed.v1", sid), "проверка уровня публикует lesson.session.*")
    c.data["check_fail"] = sid


def s_level_pass(c: s2.Ctx) -> None:
    s = c.lc.users["S"]
    sid, res, n = run_check(s, "A1", right=True)
    check(res["passed"] is True and res["correct"] == res["total"] == n and res["mistakes"] == [],
          f"итог проверки (успех): {str(res)[:300]}")

    def lifted() -> dict[str, Any] | None:
        tr = tree(s)
        return tr if tr["working_band"] == "A2" and tr["working_source"] == "level_check" else None

    tr = wait_for(lifted, 40, interval=1.0, what="рабочий уровень A2 (lesson.level_check.completed.v1 → learning-plan)")
    check(level_of(tr, "A1")["covered"] is True and level_of(tr, "A0")["covered"] is True
          and level_of(tr, "A2")["covered"] is False, f"засчитанный уровень A1: "
          f"{[(lv['band'], lv['covered']) for lv in tr['levels']]}")
    t = s.ok("GET", "/v1/plan/trajectory")
    check(t["next"]["level"] == "A2" and "level_checked" in t["next"]["reason_codes"], f"план после проверки: {t['next']}")
    check(ai_usage(sid) == 0, "вызовы ИИ в проверке уровня")
    c.data["check_pass"] = sid


# ---------------------------------------------------------------- AT-112 наборы слов


def s_word_sets(c: s2.Ctx) -> None:
    w = c.lc.users["W"]
    sets = c.data["sets"]
    adult = {k for k, v in sets.items() if "adults" in v["audience"]}
    items = ws_list(w)
    ids = [x["set_id"] for x in items]
    check(set(ids) == adult and len(ids) == len(adult), f"наборы взрослого: {len(ids)} из {len(adult)}")
    check(all(x["total"] == x["words_count"] == sets[x["set_id"]]["words"] and x["new"] == x["total"]
              and x["learning"] == x["known"] == x["due"] == 0 for x in items), "прогресс новых наборов")
    check({x["category"] for x in items} == {"pos", "topic"}, "категории «Части речи» и «Темы»")
    pos_a0 = ws_list(w, category="pos", level="A0")
    check(pos_a0 and VERBS in [x["set_id"] for x in pos_a0] and all(x["category"] == "pos" and x["level"] == "A0"
                                                                      for x in pos_a0), f"фильтр pos/A0: {pos_a0}")
    d = w.ok("GET", f"/v1/memory/word-sets/{VERBS}")
    words = d["words"]
    check(d["set_id"] == VERBS and len(words) == d["total"] >= 10 and all(x["status"] == "new" and x["card_id"] is None
                                                                       and x["gloss"]["ru"] and x["example_en"]
                                                                       for x in words), f"набор {VERBS}: {str(d)[:300]}")
    r = w.req("POST", f"/v1/memory/word-sets/{VERBS}/learn", json={"batch": 5})
    check(r.status_code in (400, 422), f"«Учить» без Idempotency-Key: {r.status_code}")
    key = str(uuid.uuid4())
    ses = w.ok("POST", f"/v1/memory/word-sets/{VERBS}/learn", 201, json={"batch": 5}, idem=key)
    sid = ses["session_id"]
    check(ses["mode"] == "learn" and ses["word_set_id"] == VERBS and ses["status"] == "active"
          and ses["new_cards"] == 5, f"сессия знакомства: {ses}")
    check(w.ok("POST", f"/v1/memory/word-sets/{VERBS}/learn", 200, json={"batch": 5}, idem=key)["session_id"] == sid,
          "повтор ключа «Учить» — другая сессия")
    busy = w.ok("POST", f"/v1/memory/word-sets/{VERBS}/learn", 409, "REVIEW_ACTIVE", json={"batch": 5}, idem=True)
    check((busy.get("details") or {}).get("session_id") == sid, f"REVIEW_ACTIVE: {busy}")
    cache: dict[str, dict[str, Any]] = {}
    log: list[dict[str, Any]] = []
    wrong_card: list[str] = []

    def policy(task: dict[str, Any], _n: int) -> str:
        if task["type"] == "meaning_choice" and not wrong_card:
            wrong_card.append(task["card_id"])
            return "wrong"
        return "right"

    s5.run_review(c, w, sid, policy, log, cache)
    types = Counter(e["task"]["type"] for e in log)
    intros = {e["task"]["card_id"] for e in log if e["task"]["type"] == "intro"}
    check(len(intros) == 5 and {"intro", "meaning_choice", "listen_choice", "typed"} <= set(types),
          f"знакомство: {dict(types)}, intro {len(intros)}")
    first_wrong = next(i for i, e in enumerate(log) if e["task"]["card_id"] == wrong_card[0] and e["act"] == "wrong")
    check(any(e["task"]["card_id"] == wrong_card[0] and e["task"]["type"] != "intro" for e in log[first_wrong + 1:]),
          "слово с ошибкой не повторилось в конце")
    summ = w.ok("POST", f"{s5.rs(sid)}/finish")
    check(summ["status"] == "completed", f"итоги знакомства: {summ}")
    d = w.ok("GET", f"/v1/memory/word-sets/{VERBS}")
    first5, rest = d["words"][:5], d["words"][5:]
    check(all(x["card_id"] and x["status"] in ("learning", "due") for x in first5)
          and all(x["status"] == "new" and x["card_id"] is None for x in rest),
          f"статусы слов после «Учить 5»: {[(x['en'], x['status']) for x in d['words'][:7]]}")
    prog = next(x for x in ws_list(w) if x["set_id"] == VERBS)
    check(prog["new"] == prog["total"] - 5 and prog["learning"] + prog["due"] == 5, f"прогресс набора: {prog}")
    learned = {x["en"]: x["card_id"] for x in first5}
    dict_texts = {x["text_en"] for x in s5.dictionary(w)}
    check(set(learned) <= dict_texts, f"слова набора не в словаре: {set(learned) - dict_texts}")
    card = w.ok("GET", f"/v1/memory/cards/{next(iter(learned.values()))}")
    check(any(src["kind"] == "word_set" for src in card["sources"]), f"источник карточки: {card['sources']}")
    # «Знаю это» по слову; неизвестное слово — 404
    k6 = rest[0]
    kc = w.ok("POST", f"/v1/memory/word-sets/{VERBS}/words/{k6['word_id']}/known")
    check(kc["status"] == "known" and kc["text_en"] == k6["en"], f"«Знаю это»: {kc}")
    w.ok("POST", f"/v1/memory/word-sets/{VERBS}/words/no-such-word-e2e/known", 404, "WORD_NOT_FOUND")
    d = w.ok("GET", f"/v1/memory/word-sets/{VERBS}")
    check(next(x for x in d["words"] if x["word_id"] == k6["word_id"])["status"] == "known" and d["known"] == 1,
          f"статус «Знаю это» в наборе: known {d['known']}")
    # «Повторение дня»: ТЕСТОВОЕ ИЗМЕНЕНИЕ БД — «прошло 4 дня» для выученных слов своего ученика
    s5.shift_cards(w.learner_id, 4, card_ids=list(learned.values()))
    s5.shift_sessions(w.learner_id, 1)
    rv = w.ok("POST", "/v1/memory/review-sessions", 201, idem=True)
    check(rv["mode"] == "review", f"«Повторение дня»: mode {rv.get('mode')}")
    rlog: list[dict[str, Any]] = []
    s5.run_review(c, w, rv["session_id"], lambda _t, _n: "right", rlog, cache)
    met = {e["task"]["card_id"] for e in rlog if e["task"]["type"] != "intro"} & set(learned.values())
    check(met, f"слова набора не пришли в «Повторение дня»: {Counter(e['task']['type'] for e in rlog)}")
    w.ok("POST", f"{s5.rs(rv['session_id'])}/finish")
    # всё в словаре → NOTHING_NEW с предложением повторить
    for x in rest[1:]:
        w.ok("POST", f"/v1/memory/word-sets/{VERBS}/words/{x['word_id']}/known")
    body = w.ok("POST", f"/v1/memory/word-sets/{VERBS}/learn", 409, "NOTHING_NEW", json={"batch": 10}, idem=True)
    check(isinstance((body.get("details") or {}).get("due"), int), f"NOTHING_NEW: {body}")
    c.data["w_cards"] = learned
    print(f"      «Учить 5»: {dict(types)}; в «Повторении дня» слов набора {len(met)}; «Знаю это» — остальные "
          f"{len(rest)}", flush=True)


# ---------------------------------------------------------------- AT-113 снятие набора с публикации


def s_unpublish(c: s2.Ctx) -> None:
    need(c, "w_cards")
    w = c.lc.users["W"]
    root = c.staff["root"]
    b = root.browser
    v = expect(b.get(s3.content_path("word_set", VERBS)), 200)["row"]["published_version"]
    check(isinstance(v, int), f"{VERBS}: нет опубликованной версии")
    s2.ensure_step_up(root)
    expect(b.request("POST", s3.content_path("word_set", VERBS, tail="/archive"),
                     json_body={"reason": f"e2e: снять набор с публикации [e2e {c.tag}]"}, headers=idem()), 200)
    try:
        wait_for(lambda: VERBS not in [x["set_id"] for x in ws_list(w)], 30, interval=1.0,
                 what="набор скрыт (catalog.version.published.v1 → memory)")
        w.ok("GET", f"/v1/memory/word-sets/{VERBS}", 404, "WORD_SET_NOT_FOUND")
        w.ok("POST", f"/v1/memory/word-sets/{VERBS}/learn", 404, "WORD_SET_NOT_FOUND", json={"batch": 5}, idem=True)
        for en, cid in c.data["w_cards"].items():
            cd = w.ok("GET", f"/v1/memory/cards/{cid}")
            check(cd["text_en"] == en and cd["status"] != "archived", f"карточка «{en}» после снятия: {cd['status']}")
        check(set(c.data["w_cards"]) <= {x["text_en"] for x in s5.dictionary(w)}, "выученные слова пропали из словаря")
    finally:
        s2.ensure_step_up(root)
        expect(b.request("POST", s3.content_path("word_set", VERBS, tail="/rollback"),
                         json_body={"to_version": int(v), "reason": f"e2e: вернуть набор [e2e {c.tag}]"},
                         headers=idem()), 200)
    wait_for(lambda: VERBS in [x["set_id"] for x in ws_list(w)], 30, interval=1.0, what="набор снова опубликован")


# ---------------------------------------------------------------- детский профиль


def s_kids(c: s2.Ctx) -> None:
    p = c.lc.users["P"]
    sets = c.data["sets"]
    kids_sets = {k for k, v in sets.items() if "kids" in v["audience"]}
    adult_only = sorted(k for k, v in sets.items() if "kids" not in v["audience"])
    p.switch(c.data["kid"])
    try:
        items = ws_list(p)
        check({x["set_id"] for x in items} == kids_sets and all("kids" in sets[x["set_id"]]["audience"] for x in items),
              f"детские наборы: {sorted(x['set_id'] for x in items)}")
        if adult_only:
            p.ok("GET", f"/v1/memory/word-sets/{adult_only[0]}", 404, "WORD_SET_NOT_FOUND")
        audiences = lesson_audiences()
        tr_k = tree(p)
        les = tree_lessons(tr_k)
        check(les and all("kids" in audiences.get(x["lesson_id"], []) for x in les)
              and {x["lesson_id"] for x in les} >= set(c.data["a0"]), f"«Все уроки» ребёнка: недетские "
              f"{[x['lesson_id'] for x in les if 'kids' not in audiences.get(x['lesson_id'], [])][:5]}")
        # верхний уровень детских уроков (и выше) «Проверить уровень» не предлагает — выше него детских уроков нет
        with_les = [lv["band"] for lv in tr_k["levels"] if any(m["lessons"] for m in lv["modules"])]
        top_k = with_les[-1]
        check(all(lv["level_check"] == {"available": False, "next_attempt_at": None} for lv in tr_k["levels"]
                  if BANDS.index(lv["band"]) >= BANDS.index(top_k)),
              f"«Проверить уровень» ребёнка (верхний {top_k}): {[(lv['band'], lv['level_check']) for lv in tr_k['levels']]}")
        t = p.ok("GET", "/v1/plan/trajectory")
        lid = t["next"]["lesson_id"]
        s = p.ok("POST", f"/v1/lessons/{lid}/sessions", 201, idem=True)
        sid = s["session_id"]
        check(s["format"] == "micro" and s["ai_mode"] == "choices", f"детский урок: {str(s)[:200]}")
        content = s4.content_of(sid)
        step = walk(p, sid, s4.cur(p, sid), content, control_keys(sid),
                    stop=lambda x: x["type"] == "roleplay" or (x["type"] == "item" and x["graded_later"]))
        if step["type"] == "roleplay":
            check(step["choices_first"] is True and step["free_text_allowed"] is False and step["choices"],
                  f"ролевая игра ребёнка: {str(step)[:200]}")
            p.ok("POST", f"/v1/sessions/{sid}/steps/{step['step_id']}", 403, "KIDS_NOT_ALLOWED",
                 json={"text": f"Hello! {c.data['marker']}"})
        check(p.ok("POST", f"/v1/sessions/{sid}/cancel")["status"] == "cancelled", "отмена детского урока")
        # «Учить 5» детского набора: без ввода текста
        kset = next(x for x in items if x["set_id"] != VERBS and x["level"] == "A0")
        ses = p.ok("POST", f"/v1/memory/word-sets/{kset['set_id']}/learn", 201, json={"batch": 5}, idem=True)
        log: list[dict[str, Any]] = []
        s5.run_review(c, p, ses["session_id"], lambda _t, _n: "right", log, {})
        types = Counter(e["task"]["type"] for e in log)
        check("typed" not in types and types["intro"] == 5, f"детское знакомство со словами: {dict(types)}")
        p.ok("POST", f"{s5.rs(ses['session_id'])}/finish")
        check(ai_usage(sid) == 0, "вызовы ИИ в детском уроке")
    finally:
        p.switch(p.account_id)
    print(f"      детских наборов {len(kids_sets)} из {len(sets)}; урок {lid} — варианты; набор {kset['set_id']}: "
          f"{dict(types)}", flush=True)


# ---------------------------------------------------------------- AT-115 «Что нового» s9


def note_of(u: s1.U, note_id: str) -> dict[str, Any] | None:
    return next((x for x in u.ok("GET", "/v1/news", params={"limit": 50})["items"] if x["release_note_id"] == note_id),
                None)


def s_whats_new(c: s2.Ctx) -> None:
    w, p = c.lc.users["W"], c.lc.users["P"]
    for u, mine, other, slug in ((w, NOTE_ADULT, NOTE_KIDS, "s9-words"), (p, NOTE_KIDS, NOTE_ADULT, "s9-words-kids")):
        if u is p:
            p.switch(c.data["kid"])
        try:
            note = note_of(u, mine)
            check(note and note["slug"] == slug and note["illustration"] == slug and note["audience"] == "existing",
                  f"«Что нового» {slug}: {str(note)[:300]}")
            assert note is not None
            links = {i["link"] for i in note["items"]}
            check({"all_lessons", "word_sets"} <= links and all(i["title"] for i in note["items"]),
                  f"{slug}: переходы {links}")
            check(note_of(u, other) is None, f"{slug}: чужая заметка в ленте")
        finally:
            if u is p:
                p.switch(p.account_id)


# ---------------------------------------------------------------- AT-105/107/111/114 админка


def s_admin(c: s2.Ctx) -> None:
    need(c, "l1")
    b = c.staff["root"].browser
    started = datetime.fromtimestamp(c.data["started_at"], UTC) - timedelta(minutes=1)
    period = {"from": iso_z(started), "to": iso_z(datetime.now(UTC) + timedelta(minutes=1))}
    l1 = c.data["l1"]
    card = expect(b.get(f"/admin/v1/qa/sessions/{l1['sid']}"), 200)
    sc = card.get("session") or {}
    lf = sc.get("lesson_format") or {}
    check(lf.get("format") == "micro" and lf.get("difficulty") == "ok" and set(l1["skipped"]) <= set(lf.get("skipped") or [])
          and lf.get("easy_since"), f"карточка сессии: формат {lf}")
    steps = {s["step_id"]: s for s in sc.get("steps") or []}
    check(all(steps.get(x, {}).get("skip_reason") == "mastered" and steps[x]["result"] == "skipped"
              for x in l1["skipped"]) and any(s["easy"] for s in steps.values())
          and any(s["practice"] for s in steps.values()), "шаги: пропуски «освоено», лёгкий режим, учебные задания")
    if c.data.get("h"):
        d = expect(b.get(f"/admin/v1/lessons/{c.data['h']['lesson_id']}/difficulty", params=period), 200)
        check(d["too_hard"] >= 1 and d["by_reason"]["words"] >= 1, f"«Сложность» урока A1: {d}")
    d = expect(b.get(f"/admin/v1/lessons/{l1['lesson_id']}/difficulty", params=period), 200)
    check(d["ok"] >= 1, f"«Как вам урок?» урока A0: {d}")
    if c.data.get("check_fail") and c.data.get("check_pass"):
        st = expect(b.get("/admin/v1/level-checks/stats", params=period), 200)
        a1 = next((x for x in st["levels"] if x["band"] == "A1"), None)
        check(a1 and a1["attempts"] >= 2 and a1["finished"] >= 2 and a1["passed"] >= 1, f"«Проверки уровня»: {st}")
    rows = expect(b.get("/admin/v1/content/word_set", params={"limit": "100"}), 200)["items"]
    check(set(c.data["sets"]) <= {r["key"] for r in rows}, f"«Наборы слов» в админке: {len(rows)} строк, "
          f"нет {sorted(set(c.data['sets']) - {r['key'] for r in rows})}")


# ---------------------------------------------------------------- события и DLQ


def s_events(c: s2.Ctx) -> None:
    since = int(c.data["started_at"])
    seen = pj("SELECT coalesce(json_object_agg(t, n), '{}') FROM (SELECT envelope->>'event_type' t, count(*) n FROM "
              f"lessons.outbox WHERE created_at >= to_timestamp({since}) AND envelope->>'event_type' IN "
              f"('{S9_EVENTS[0]}', '{S9_EVENTS[1]}') GROUP BY 1) x") or {}
    check(all(seen.get(e, 0) >= 1 for e in S9_EVENTS), f"события спринта 9: {seen}")
    unsent = int(s1._psql("SELECT count(*) FROM lessons.outbox WHERE published_at IS NULL "
                          f"AND created_at >= to_timestamp({since}) AND created_at < now() - interval '30 seconds'"))
    check(unsent == 0, f"outbox lessons не опубликован: {unsent}")
    # тексты учеников в событиях не нужны: в отзыве о сложности причины нет (она в счётчиках админки)
    ev = pj("SELECT coalesce(json_agg(envelope->'payload'), '[]') FROM lessons.outbox WHERE envelope->>'event_type' = "
            f"'{S9_EVENTS[0]}' AND created_at >= to_timestamp({since})") or []
    check(all(set(e) == {"user_id", "pair_id", "session_id", "lesson_id", "lesson_level", "source", "rating", "at"}
              for e in ev), f"поля lesson.difficulty_reported.v1: {[sorted(e) for e in ev][:2]}")
    after, before = s1.dlq_counts(), c.data.get("dlq_before", {})
    grown = {k: v - before.get(k, 0) for k, v in after.items() if v > before.get(k, 0)}
    check(not grown, f"новые сообщения в DLQ: {grown}")
    print(f"      события спринта 9: {seen}", flush=True)


STEPS: list[tuple[str, Callable[[s2.Ctx], None], bool]] = [
    ("W00 стенд спринта 9: маршруты BFF, LESSONS_URL learning-plan, сид m0-start и наборы слов; уборка",
     s_stand, True),
    ("W01 super_admin (bootstrap): вход с TOTP", s_staff, True),
    ("W02 ученики через telegram-bff: N «С нуля», H, F, S, W, родитель + ребёнок 6–9", s_learners, True),
    ("W03 AT-102 «С нуля» → план с m0-start без проверки уровня, рабочий уровень A0 (onboarding)", s_zero, False),
    ("W04 AT-103 карточка урока A0: 3 части с минутами, части для карточек, старт micro", s_card, False),
    ("W05 AT-103/105 «Слова»: знакомство с озвучкой, выбор, «послушай», пары, 5 верных → пропуск, часть 1 готова",
     s_words, False),
    ("W06 AT-104 «Позже» после части 1 → пауза → продолжение с части 2, время паузы не считается", s_pause, False),
    ("W07 AT-103/105 «Фразы»: подсказка ≤ 2 предложений, сборка, пропуск слова, 2 ошибки → лёгкий режим (3 варианта, "
     "подсказка), подсказка ученика, часть 2 готова", s_phrases, False),
    ("W08 AT-103/106/108 «Диалог и проверка»: варианты сначала, задания без подсказок, итоги, «Как вам урок?» один раз",
     s_dialogue, False),
    ("W09 AT-107 «Слишком сложно» A1 → рабочий уровень A0, план перестроен, урок A0 предложен, повтор без двойного "
     "понижения, лёгкий режим, только варианты; A0 — без смены уровня", s_too_hard, False),
    ("W10 AT-109/110 «Все уроки»: уровни → модули → статусы, урок A2 вне плана стартует, «Мой уровень» → A2",
     s_all_lessons, False),
    ("W11 AT-111 «Проверить уровень A1» — провал: разбор ошибок, 409 LEVEL_CHECK_TOO_SOON до следующих суток, без ИИ и "
     "минут", s_level_fail, False),
    ("W12 AT-111 «Проверить уровень A1» — успех: уровень засчитан (covered), рабочий уровень A2", s_level_pass, False),
    ("W13 AT-112 наборы слов: список и фильтры, «Учить 5» → знакомство → словарь и «Повторение дня», «Знаю это», "
     "NOTHING_NEW", s_word_sets, False),
    ("W14 AT-113 снятие набора с публикации в админке → скрыт, карточки остались; набор возвращён", s_unpublish, False),
    ("W15 детский профиль: детские наборы и уроки, без свободного текста, знакомство без ввода", s_kids, False),
    ("W16 AT-115 «Что нового» s9: взрослому s9-words, ребёнку s9-words-kids, переходы all_lessons и word_sets",
     s_whats_new, False),
    ("W17 AT-105/107/111/114 админка: карточка сессии (формат, пропуски, лёгкий режим), «Сложность», «Проверки "
     "уровня», «Наборы слов»", s_admin, False),
    ("W18 события спринта 9 по контрактам, outbox опубликован, DLQ", s_events, False),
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
        print("уборка стенда (наборы слов): " + ("; ".join(done) if done else "остатков прерванных прогонов нет"),
              flush=True)
        return 0
    tag = "W" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    base_tg = 9_100_000_000 + secrets.randbelow(40_000_000) * 8
    results: list[tuple[str, str, str]] = []
    with httpx.Client(base_url=args.bff, timeout=45) as tg:
        lc = s1.Ctx(bff=tg, tag=tag, base_tg=base_tg)
        lc.data["zone_day"] = s1.pick_zone(datetime.now(UTC), 10 * 60, 16 * 60, 13 * 60)
        c = s2.Ctx(bff=args.admin_bff, lc=lc, tag=tag)
        c.data["started_at"] = int(time.time()) - 1
        print(f"TilHero e2e (спринт 9, уровень и слова): admin-bff {args.admin_bff}, telegram-bff {args.bff}, "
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
            try:  # набор слов — всегда опубликован (снятие — только на время шага W14)
                for line in cleanup_leftovers():
                    print(f"      уборка в конце прогона: {line}", flush=True)
            except Exception as exc:
                print(f"      уборка в конце прогона не удалась: {exc} — запустите --cleanup", flush=True)
    passed = sum(1 for r in results if r[1] == "PASS")
    failed = [r for r in results if r[1] == "FAIL"]
    skipped = [r for r in results if r[1] == "SKIP"]
    print(f"\nИтого: {passed}/{len(results)} PASS" + (f", {len(skipped)} SKIP" if skipped else "")
          + f" (выполнено проверок: {s1.CHECKS[0]})")
    (s1.E2E_DIR / "last-run-words.json").write_text(json.dumps(
        {"tag": tag, "checks": s1.CHECKS[0], "results": [{"step": n, "status": s, "detail": d} for n, s, d in results]},
        ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
