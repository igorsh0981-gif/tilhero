"""Ход занятия (оркестратор `learning_orchestrator` — код, не LLM): этапы плана, шаги s{n}, ответы, подсказки,
«объясни проще», ролевая ситуация по графу сценария.

План (sessions.plan) фиксируется при старте: {"stages": [{"type", "units": [...]}]}. Единицы:
  notice | item {src: retrieval|lesson|exercise} | explanation | meaning | roleplay | open_answer | listen | done;
  спринт 5 (чтение): reading (текст) | question {question_id} (вопрос на понимание — без подсказок, оценивает
  assessment по ключам версии текста).
Шаг материализуется, когда становится текущим (sessions.step_index), и дальше неизменяем: payload — ровно то, что
видит ученик (без ключей), ref — служебная ссылка (ключ проверки понимания, соответствие вариантов реплик).
Положение — sessions.state: {"cursor": {stage, unit}, "turns": n, "rp": {...}, "simpler": n, "ai_off": stage|"all"}.

Спринт 9 (короткий урок, plan.format = micro — domain/micro.py): единицы word_intro | practice (учебное задание,
правильность сразу) | requeue (повтор слов с ошибкой в конце части; единица остаётся текущей, пока есть слова) |
tip | part_done; подстройка — state.adapt. Проверка уровня (kind level_check): item {src: level_check} — проверка по
ключу версии урока кодом, правильность не показывается.

Ролевая ситуация: узел графа → шаг roleplay (варианты = examples_en[0] переходов, перемешаны по seed сессии);
выбор → переход графа; свободный текст (ai_mode full, не ребёнок) → conversation_partner относит его к переходу
(или unclear/off_topic → уточнение, после 2 подряд — только варианты); ИИ недоступен → «Давайте выберем ответ»
(варианты), сессия ai_degraded, ИИ не вызывается до конца этапа. Конец графа → roleplay_end с исходом; fail →
одна повторная попытка с ближайшей точки восстановления. После паузы — продолжение с ближайшей точки восстановления.

Спринт 10: язык сессии — plan.lang ("zh" у пары с целевым китайским; нет поля — английский, всё как раньше). У шагов
китайского — поля пиньиня (StepItem.lang/prompt_pinyin/options_pinyin, знакомство, подсказка, ролевая игра
line_pinyin / choices[].text_pinyin / history[].text_pinyin, reply.text_pinyin); голоса zh-CN / zh-CN-m; реплики
«Давайте выберем ответ» / «Повторите» — по-китайски; ИИ — с target_language "zh" (агенты *_zh выбирает ai-gateway).

Спринт 11 (INTERNAL_API §4.1): plan.lang = "uz" — у заданий, знакомства, подсказки и ролевой игры `lang: "uz"` (полей
пиньиня нет), голоса uz-UZ / uz-UZ-m, реплики «Давайте выберем ответ» / «Повторите» — по-узбекски. Локали текстов
контента пары — plan.locales (нет поля — ru и uz; у ru-uz — только ru, К5): переводы в вариантах и подстановках —
по «локали контента» сессии, интерфейсные тексты шагов (loc ru/uz) — по-прежнему на двух языках.

Спринт 11 · поток R: item {src: fix} — «Исправить ошибки» из итогов (сессия kind review, plan.mode = fix): неверное
контрольное задание урока ещё раз, проверка кодом по ключу версии урока и правильность сразу (domain/lesson_check.py).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.errors import ApiError, conflict
from tilhero_lessons.clients import AgentResult
from tilhero_lessons.domain import micro, micro_zh
from tilhero_lessons.domain.common import (
    TARGET_LANGS,
    UI_LOCALES,
    Localized,
    answer_invalid,
    content_locale,
    hints_not_allowed,
    loc,
    seeded_order,
    session_state,
    step_not_current,
)
from tilhero_lessons.domain.content import (
    MEDIA_ITEM_TYPES,
    Bundle,
    character,
    choice_ref,
    content_answer,
    control_item_view,
    correct_text,
    distance_to_end,
    exercise_view,
    find_control_item,
    find_question,
    grade_control_item,
    item_hint,
    item_view,
    question_view,
    reading_view,
    validate_answer,
    voices,
)
from tilhero_lessons.models import ReviewItem, Session, Step, Turn
from tilhero_lessons.settings import Settings

STAGES_BY_KIND: dict[str, list[str]] = {
    "lesson": ["retrieval", "explanation", "roleplay", "assessment", "summary"],
    "scenario": ["roleplay", "summary"],
    "media": ["listen", "exercises", "summary"],
    "review": ["assessment", "summary"],
    "reading": ["reading", "questions", "summary"],
    "duel": ["assessment", "summary"],
}
HISTORY_IN_STEP = 10
HISTORY_FOR_AI = 6
UNCLEAR_LIMIT = 2
OPEN_ANSWER_MAX = 300
REPLY_MAX = 240

NOTICE_NOTHING = loc("Повторять пока нечего — сразу переходим к новой теме.",
                     "Hozircha takrorlash uchun hech narsa yoʻq — yangi mavzuga oʻtamiz.")
LETS_CHOOSE_EN = "Let's choose an answer."
LETS_CHOOSE = loc("Давайте выберем ответ", "Keling, javobni tanlaymiz")
SAY_AGAIN_EN = "Sorry, could you say that again?"
# спринт 11 (INTERNAL_API §4.1): реплики персонажа узбекского при сбое ИИ
LETS_CHOOSE_UZ = "Keling, javoblardan birini tanlaymiz."
SAY_AGAIN_UZ = "Kechirasiz, yana bir marta ayting."
MEANING_INSTRUCTION = loc("Что значит это слово или фраза? Выберите перевод.",
                          "Bu soʻz yoki ibora nimani anglatadi? Tarjimasini tanlang.")


# ---------------------------------------------------------------- состояние


def st(s: Session) -> dict[str, Any]:
    return dict(s.state or {})


def put(s: Session, **changes: Any) -> None:
    """JSONB state меняется только присваиванием нового словаря (отслеживание изменений SQLAlchemy)."""
    s.state = {**st(s), **changes}


def rp(s: Session) -> dict[str, Any]:
    return dict(st(s).get("rp") or {})


def put_rp(s: Session, **changes: Any) -> None:
    put(s, rp={**rp(s), **changes})


def stages(s: Session) -> list[dict[str, Any]]:
    return list(s.plan.get("stages") or [])


def cursor(s: Session) -> tuple[int, int]:
    c = st(s).get("cursor") or {}
    return int(c.get("stage", 0)), int(c.get("unit", 0))


def ai_off(s: Session, stage: str) -> bool:
    return st(s).get("ai_off") in (stage, "all")


def drop_open_answer(s: Session) -> None:
    """Ревью спринта 11 (🟡1, К8): агент отказал до конца занятия (refused: agent_not_active — агент языка не
    опубликован) — открытое задание для оценщика, ещё не показанное, из плана убирается, как свободный ответ в сцене:
    ответ ученика некому оценить. Только не-английские языки (у английского отказ — лишь детям, им задание и так не
    выдаётся); единицы до курсора не трогаются (номера шагов не сдвигаются)."""
    if lang(s) == "en":
        return
    stage_i, unit_i = cursor(s)
    changed = False
    out = []
    for i, stage in enumerate(stages(s)):
        units = list(stage.get("units") or [])
        kept = [u for j, u in enumerate(units) if u.get("t") != "open_answer" or (i, j) <= (stage_i, unit_i)]
        changed = changed or len(kept) != len(units)
        out.append({**stage, "units": kept})
    if changed:
        s.plan = {**(s.plan or {}), "stages": out}


def text_allowed(s: Session, unclear: int) -> bool:
    """Свободный ответ: ИИ (full), не ребёнок, ИИ не выключен на этапе, < 2 непонятных подряд; спринт 9 — не после
    «Слишком сложно» (state.choices_only: ролевая игра только вариантами)."""
    return (s.ai_mode == "full" and s.audience != "kids" and not ai_off(s, "roleplay") and unclear < UNCLEAR_LIMIT
            and not st(s).get("choices_only"))


def is_micro(s: Session) -> bool:
    return micro.is_micro(s.plan)


def lang(s: Session) -> str:
    """Изучаемый язык сессии (спринт 10): plan.lang, по умолчанию en; спринт 11 — и uz."""
    value = (s.plan or {}).get("lang")
    return value if isinstance(value, str) and value in TARGET_LANGS else "en"


def is_zh(s: Session) -> bool:
    return lang(s) == "zh"


def is_uz(s: Session) -> bool:
    return lang(s) == "uz"


def locales(s: Session) -> tuple[str, ...]:
    """Локали текстов контента пары сессии (спринт 11, К5): plan.locales, зафиксированные при старте; нет поля — ru и
    uz (английский, китайский), у сессии uz без поля — ru."""
    raw = (s.plan or {}).get("locales")
    if isinstance(raw, list) and raw and all(x in UI_LOCALES for x in raw):
        return tuple(str(x) for x in raw)
    return ("ru",) if is_uz(s) else UI_LOCALES


def content_loc(s: Session, locale: str | None = None) -> str:
    """Локаль контента сессии (INTERNAL_API §0): переводы в вариантах, explain_locale коуча, locale оценщика."""
    return content_locale(locale or s.locale, locales(s))


def adapt(s: Session) -> dict[str, Any]:
    return micro.adapt_of(st(s))


def put_adapt(s: Session, value: dict[str, Any]) -> None:
    put(s, adapt=value)


def choices_first(s: Session) -> bool:
    """К5: короткий урок A0–A1, детский профиль или «Слишком сложно» — сначала варианты, свой ответ — кнопкой."""
    return is_micro(s) and (s.level in ("A0", "A1") or s.audience == "kids" or bool(adapt(s)["forced"]))


def stage_views(s: Session) -> list[dict[str, Any]]:
    """LessonSession.stages: done | current | pending | skipped (пустой этап, «повторять нечего»)."""
    out = []
    cur_stage, _ = cursor(s)
    started = s.step_index > 0
    for i, stage in enumerate(stages(s)):
        units = stage.get("units") or []
        empty = not units or (stage["type"] == "retrieval" and units[0].get("t") == "notice")
        if s.status == "completed":
            status = "skipped" if empty else "done"
        elif started and i < cur_stage:
            status = "skipped" if empty else "done"
        elif started and i == cur_stage:
            status = "current"
        else:
            status = "skipped" if empty else "pending"
        out.append({"type": stage["type"], "status": status})
    return out


# ---------------------------------------------------------------- шаги и реплики


async def step_at(db: AsyncSession, s: Session, seq: int) -> Step | None:
    if seq < 1:
        return None
    return await db.get(Step, (s.session_id, seq))


async def current_step(db: AsyncSession, s: Session) -> Step | None:
    return await step_at(db, s, s.step_index)


async def step_by_id(db: AsyncSession, s: Session, step_id: str) -> Step | None:
    return (await db.execute(
        select(Step).where(Step.session_id == s.session_id, Step.step_id == step_id)
    )).scalar_one_or_none()


def _add_step(db: AsyncSession, s: Session, stage: str, type_: str, payload: dict[str, Any], ref: dict[str, Any],
              now: datetime) -> Step:
    seq = s.step_index + 1
    step = Step(session_id=s.session_id, seq=seq, step_id=f"s{seq}", stage=stage, type=type_, payload=payload,
                ref=ref, hints=0, created_at=now)
    db.add(step)
    s.step_index = seq
    s.stage = stage
    return step


def _add_turn(db: AsyncSession, s: Session, *, step_seq: int, node_id: str, speaker: str, mode: str,
              text: str | None, now: datetime, intent: str | None = None, character_id: str | None = None,
              hinted: bool = False, ai_call_id: str | None = None) -> Turn:
    n = int(st(s).get("turns", 0)) + 1
    put(s, turns=n)
    turn = Turn(session_id=s.session_id, seq=n, turn_id=f"T{n}", step_seq=step_seq,
                attempt=int(rp(s).get("attempt", 1)), node_id=node_id, speaker=speaker, character_id=character_id,
                mode=mode, text=(text or "")[:500], intent=intent, hinted=hinted, ai_call_id=ai_call_id,
                created_at=now)
    db.add(turn)
    return turn


def mark_answered(step: Step, answer: Any, result: str | None, response: dict[str, Any], now: datetime) -> None:
    step.answer = answer
    step.result = result
    step.response = response
    step.answered_at = now


# ---------------------------------------------------------------- материализация


def _lesson_stage(b: Bundle, stage_type: str) -> dict[str, Any]:
    assert b.lesson is not None
    return next((x for x in b.lesson.get("stages") or [] if x.get("type") == stage_type),
                {"type": stage_type, "minutes": 1, "instructions": loc("", "")})


def _choice_ref(item: dict[str, Any], seed: str) -> dict[str, Any]:
    """M11-1: порядок показа вариантов контрольного задания с выбором — в steps.ref (как в control_item_view)."""
    return choice_ref(seed, str(item["item_id"]), str(item["type"]), list(item.get("options") or []))


async def enter_unit(db: AsyncSession, s: Session, b: Bundle, stage_i: int, unit_i: int, now: datetime) -> Step:
    plan = stages(s)
    stage = plan[stage_i]
    units = stage["units"]
    unit = units[unit_i]
    if cursor(s)[0] != stage_i and st(s).get("ai_off") not in (None, "all"):
        put(s, ai_off=None)  # ИИ выключен только до конца этапа (INTERNAL_API §2.2)
    put(s, cursor={"stage": stage_i, "unit": unit_i})
    base = {"position": unit_i + 1, "stage_total": len(units)}
    t = unit["t"]
    stype = stage["type"]
    if t == "roleplay":
        assert b.scenario is not None
        put(s, rp={"attempt": 1, "path": [], "count": 0, "unclear": 0, "retry_used": False, "outcome": None})
        if is_zh(s):  # пиньинь реплик сцены — для истории чата (реплики хранятся текстом)
            put(s, rp_pinyin=scenario_pinyin(b.scenario))
        return await enter_node(db, s, b, str(b.scenario["start_node"]), now)
    if t == "notice":
        return _add_step(db, s, stype, "notice", {**base, "text": unit.get("text") or NOTICE_NOTHING}, {}, now)
    if t == "word_intro":
        assert b.lesson is not None
        return _add_step(db, s, stype, "word_intro", {**base, **micro.intro_payload(b.lesson, unit, lang(s))},
                         {"words": [micro.word_id(i) for i in unit["words"]]}, now)
    if t == "tip":
        assert b.lesson is not None
        return _add_step(db, s, stype, "tip",
                         {**base, **micro.tip_payload(b.lesson, bool(lesson_examples(b)), lang(s), locales(s))}, {},
                         now)
    if t == "practice":
        assert b.lesson is not None
        a = adapt(s)
        if micro.should_skip(a, unit):  # 5 верных подряд без подсказок — оставшиеся задания группы пропускаются
            view, ref = micro.make_item(b.lesson, unit, seed=s.seed, salt=str(s.step_index + 1),
                                        locale=content_loc(s), easy=False, lang=lang(s), locales=locales(s))
            step = _add_step(db, s, stype, "item", {**base, "item": view, "hint_available": False,
                                                    "graded_later": False},
                             {**ref, "skip_reason": "mastered"}, now)
            mark_answered(step, None, "skipped", {"feedback": None, "reply": None, "next_seq": step.seq + 1,
                                                  "skip_reason": "mastered"}, now)
            put_adapt(s, {**a, "skipped": [*a["skipped"], step.step_id]})
            return await advance(db, s, b, now)
        view, ref = micro.make_item(b.lesson, unit, seed=s.seed, salt=str(s.step_index + 1), locale=content_loc(s),
                                    easy=bool(a["easy"]), lang=lang(s), locales=locales(s))
        return _add_step(db, s, stype, "item", {**base, "item": view, "hint_available": True, "graded_later": False},
                         ref, now)
    if t == "requeue":
        assert b.lesson is not None
        a = adapt(s)
        pending = micro.pending_requeue(a, str(unit.get("part") or "words"))
        if not pending:
            return await advance(db, s, b, now)
        wid = pending[0]
        i = micro.word_index(wid)
        assert i is not None
        kind = str((a["rq_kind"].get(wid) or {}).get("kind") or "meaning_choice")
        if is_zh(s) and not micro_zh.feasible(kind, i, list(b.lesson.get("key_words") or [])):
            kind = "meaning_choice"
        rq_unit = {"t": "practice", "kind": kind, "word": i, "part": unit.get("part") or "words"}
        view, ref = micro.make_item(b.lesson, rq_unit, seed=s.seed, salt=str(s.step_index + 1),
                                    locale=content_loc(s), easy=bool(a["easy"]), repeat=True, lang=lang(s),
                                    locales=locales(s))
        put_adapt(s, {**a, "requeue": [w for w in a["requeue"] if w != wid], "repeated": [*a["repeated"], wid]})
        return _add_step(db, s, stype, "item", {**base, "item": view, "hint_available": True, "graded_later": False},
                         ref, now)
    if t == "part_done":
        part = str(unit.get("part") or "words")
        correct, total = await part_score(db, s, part)
        idx = micro.PARTS.index(part)
        done: dict[str, Any] = {**base, "part": part, "part_index": idx + 1, "parts_total": len(micro.PARTS),
                                "next_part": micro.PARTS[idx + 1] if idx + 1 < len(micro.PARTS) else None,
                                "correct": correct, "total": total}
        return _add_step(db, s, stype, "part_done", done, {"part": part}, now)
    if t == "explanation":
        assert b.lesson is not None
        payload = {**base, "instructions": _lesson_stage(b, "explanation")["instructions"],
                   "examples": [{"en": e["en"], "gloss": e["gloss"]} for e in b.lesson.get("examples") or []],
                   "key_words": [{"en": k["en"], "gloss": k["gloss"], "example_en": k["example_en"]}
                                 for k in b.lesson.get("key_words") or []],
                   "can_simplify": bool(lesson_examples(b))}
        return _add_step(db, s, stype, "explanation", payload, {}, now)
    if t == "meaning":
        assert b.lesson is not None
        words = b.lesson["key_words"]
        word = words[int(unit["word"])]
        options = [micro.gloss(words[int(i)], content_loc(s)) for i in unit["options"]]
        view = item_view(f"kw-{int(unit['word']) + 1}", "meaning_check", MEANING_INSTRUCTION, word["en"], options)
        return _add_step(db, s, stype, "item",
                         {**base, "item": view, "hint_available": True, "graded_later": False},
                         {"src": "meaning", "word": int(unit["word"]), "correct": int(unit["correct"])}, now)
    if t == "item":
        if unit["src"] == "retrieval":
            lesson = b.retrieval[(unit["key"], int(unit["version"]))]
            item = find_control_item(lesson, unit["item_id"])
            assert item is not None
            view = control_item_view(item, s.seed, lang(s))
            if is_micro(s):  # короткий урок: повторение — тоже правильность сразу (StepItem.practice)
                view = {**view, **micro.ITEM_DEFAULTS, "practice": True}
            return _add_step(db, s, stype, "item",
                             {**base, "item": view, "hint_available": True, "graded_later": False},
                             {"src": "retrieval", "key": unit["key"], "version": int(unit["version"]),
                              "item_id": unit["item_id"], "skill_id": item.get("skill_id"),
                              "review_item_id": unit.get("review_item_id"), **_choice_ref(item, s.seed)}, now)
        assert b.lesson is not None
        item = find_control_item(b.lesson, unit["item_id"])
        assert item is not None
        if unit["src"] == "fix":
            # спринт 11 · поток R: «Исправить ошибки» — неверное задание урока ещё раз, правильность сразу (practice),
            # без подсказок и без оценки assessment
            return _add_step(db, s, stype, "item",
                             {**base, "item": {**control_item_view(item, s.seed, lang(s)), **micro.ITEM_DEFAULTS,
                                               "practice": True},
                              "hint_available": False, "graded_later": False},
                             {"src": "fix", "item_id": unit["item_id"], **_choice_ref(item, s.seed)}, now)
        # key_seen — верный ответ ученик видел в итогах прошлой сессии урока (R2-01): в оценку — как подсказка
        ref = {"src": "lesson", "item_id": unit["item_id"], **({"key_seen": True} if unit.get("key_seen") else {}),
               **_choice_ref(item, s.seed)}
        return _add_step(db, s, stype, "item",
                         {**base, "item": control_item_view(item, s.seed, lang(s)), "hint_available": False,
                          "graded_later": True}, ref, now)
    if t == "check_item":
        # «Проверить уровень» (спринт 9): контрольное задание урока уровня — без подсказок и ИИ, правильность не
        # показывается; проверка — кодом по ключу версии урока (b.retrieval)
        lesson = b.retrieval[(unit["key"], int(unit["version"]))]
        item = find_control_item(lesson, unit["item_id"])
        assert item is not None
        return _add_step(db, s, stype, "item",
                         {**base, "item": {**control_item_view(item, s.seed, lang(s)), **micro.ITEM_DEFAULTS},
                          "hint_available": False, "graded_later": True},
                         {"src": "level_check", "key": unit["key"], "version": int(unit["version"]),
                          "item_id": unit["item_id"], **_choice_ref(item, s.seed)}, now)
    if t == "duel_item":
        # задание дуэли (спринт 7): без подсказок и ИИ, правильность не показывается; варианты перемешаны по seed
        # набора — у обоих участников одинаково
        n = int(unit["n"])
        item = b.duel[n]["item"]
        return _add_step(db, s, stype, "item",
                         {**base, "item": control_item_view(item, b.duel_seed), "hint_available": False,
                          "graded_later": True},
                         {"src": "duel", "n": n, **_choice_ref(item, b.duel_seed)}, now)
    if t == "exercise":
        ex = b.exercises[unit["key"]]
        return _add_step(db, s, stype, "item",
                         {**base, "item": exercise_view(ex, s.seed), "hint_available": False,
                          "graded_later": True},
                         {"src": "exercise", "key": unit["key"],
                          **choice_ref(s.seed, ex["exercise_id"], MEDIA_ITEM_TYPES[ex["type"]],
                                       ex.get("options") or [])}, now)
    if t == "reading":
        assert b.reading is not None
        version = int((s.content_versions.get("reading") or {}).get("version", 1))
        return _add_step(db, s, stype, "reading", {**base, "reading": reading_view(b.reading, version)}, {}, now)
    if t == "question":
        # вопрос на понимание текста: без подсказок, правильность — только в итогах (оценивает assessment)
        assert b.reading is not None
        question = find_question(b.reading, unit["question_id"])
        assert question is not None
        return _add_step(db, s, stype, "item",
                         {**base, "item": question_view(question), "hint_available": False, "graded_later": True},
                         {"src": "reading", "question_id": unit["question_id"]}, now)
    if t == "open_answer":
        assert b.lesson is not None
        goal = b.lesson["goal"]
        # формулировка — как в золотых кейсах оценщика; ответ на английском, ≤ 300 символов. Ревью спринта 11 (🟡1,
        # К5): цель в узбекской строке — из локали контента пары (ru-uz — только RU), пустой uz — запасной RU
        goal_uz = str(goal.get("uz") or "") if "uz" in locales(s) else ""
        prompt = loc(f"Напишите 2–3 предложения по задаче урока: «{goal['ru']}»",
                     f"Dars vazifasi boʻyicha 2–3 ta gap yozing: «{goal_uz or goal['ru']}»")
        return _add_step(db, s, stype, "open_answer", {**base, "prompt": prompt, "max_length": OPEN_ANSWER_MAX},
                         {}, now)
    if t == "listen":
        assert b.media is not None
        m = b.media
        uses = (m.get("rights") or {}).get("allowed_uses") or []
        transcript = None
        if "show_transcript" in uses:
            translate = "translation" in uses
            transcript = [{"speaker": str(x["speaker"]), "text_en": x["text_en"],
                           "gloss": x["gloss"] if translate else None} for x in m.get("transcript") or []]
        payload = {**base, "asset_id": m["asset_id"], "title": m["title"],
                   "has_audio": m.get("audio_blob_id") is not None and "listen" in uses,
                   "transcript": transcript, "voices": voices(m.get("transcript") or []),
                   "can_listen": "listen" in uses}
        return _add_step(db, s, stype, "listen", payload, {}, now)
    if t == "done":
        return _add_step(db, s, stype, "done", base, {}, now)
    raise ValueError(f"unknown unit {t}")


def next_position(s: Session) -> tuple[int, int] | None:
    plan = stages(s)
    stage_i, unit_i = cursor(s)
    if unit_i + 1 < len(plan[stage_i]["units"]):
        return stage_i, unit_i + 1
    for j in range(stage_i + 1, len(plan)):
        if plan[j]["units"]:
            return j, 0
    return None


async def advance(db: AsyncSession, s: Session, b: Bundle, now: datetime) -> Step:
    stage_i, unit_i = cursor(s)
    plan = stages(s)
    if stage_i < len(plan) and unit_i < len(plan[stage_i]["units"]):
        unit = plan[stage_i]["units"][unit_i]
        if unit.get("t") == "requeue" and micro.pending_requeue(adapt(s), str(unit.get("part") or "words")):
            return await enter_unit(db, s, b, stage_i, unit_i, now)  # следующее слово с ошибкой — та же единица
    pos = next_position(s)
    if pos is None:  # после «done» шагов нет — защищено проверками выше
        raise session_state(s.status)
    return await enter_unit(db, s, b, pos[0], pos[1], now)


async def first_step(db: AsyncSession, s: Session, b: Bundle, now: datetime) -> Step:
    plan = stages(s)
    first = next(i for i, stage in enumerate(plan) if stage["units"])
    return await enter_unit(db, s, b, first, 0, now)


# ---------------------------------------------------------------- отображение


async def render(db: AsyncSession, s: Session, step: Step) -> dict[str, Any]:
    """LessonStep (bff.ts): только поля контракта — служебных (turn_mark, ref) нет."""
    p = step.payload
    out: dict[str, Any] = {"step_id": step.step_id, "stage": step.stage, "position": p["position"],
                           "stage_total": p["stage_total"], "type": step.type}
    if step.type == "notice":
        out["text"] = p["text"]
    elif step.type == "explanation":
        out.update({k: p[k] for k in ("instructions", "examples", "key_words", "can_simplify")})
    elif step.type == "item":
        # StepItem спринта 9: поля учебных заданий; у шагов, показанных до выкладки, — значения по умолчанию
        out.update({"item": {**micro.ITEM_DEFAULTS, **p["item"]}, "hint_available": p["hint_available"],
                    "hints_used": step.hints, "graded_later": p["graded_later"]})
    elif step.type == "word_intro":
        out.update({k: p[k] for k in ("group", "groups", "words")})
        if p.get("lang"):  # спринт 10: китайский
            out["lang"] = p["lang"]
    elif step.type == "tip":
        out.update({k: p[k] for k in ("text", "examples", "can_simplify")})
        if p.get("lang"):
            out["lang"] = p["lang"]
    elif step.type == "part_done":
        out.update({k: p[k] for k in ("part", "part_index", "parts_total", "next_part", "correct", "total")})
    elif step.type == "roleplay":
        out.update({k: p[k] for k in ("node_id", "character", "line_en", "gloss", "choices", "free_text_allowed",
                                      "hint_available", "unclear_attempts")})
        out["hints_used"] = step.hints
        out["choices_first"] = bool(p.get("choices_first", False))
        out["history"] = await history(db, s, int(p["attempt"]), int(p["turn_mark"]), HISTORY_IN_STEP)
        if p.get("lang"):  # спринт 10: китайский — пиньинь реплики и вариантов (в payload choices — с text_pinyin)
            out["lang"] = p["lang"]
            if p["lang"] == "zh":  # спринт 11: у узбекского полей пиньиня нет
                out["line_pinyin"] = p.get("line_pinyin")
    elif step.type == "roleplay_end":
        out.update({k: p[k] for k in ("outcome", "summary", "can_retry")})
    elif step.type == "listen":
        out.update({k: p[k] for k in ("asset_id", "title", "has_audio", "transcript", "voices", "can_listen")})
    elif step.type == "open_answer":
        out.update({"prompt": p["prompt"], "max_length": p["max_length"]})
    elif step.type == "reading":
        out["reading"] = p["reading"]
    return out


async def history(db: AsyncSession, s: Session, attempt: int, upto: int, limit: int) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(Turn).where(Turn.session_id == s.session_id, Turn.attempt == attempt, Turn.seq <= upto)
        .order_by(Turn.seq.desc()).limit(limit)
    )).scalars().all()
    out = [{"turn_id": t.turn_id, "speaker": t.speaker, "text_en": t.text or "", "character_id": t.character_id}
           for t in reversed(rows)]
    if is_zh(s):  # спринт 10: пиньинь реплик сценария (свой ответ ученика и ответы ИИ — без пиньиня)
        known = st(s).get("rp_pinyin") or {}
        for item in out:
            item["text_pinyin"] = known.get(item["text_en"]) if isinstance(known, dict) else None
    return out


def scenario_pinyin(scn: dict[str, Any]) -> dict[str, str]:
    """Пиньинь реплик сценария китайского: реплики персонажей и образцы ответов ученика (текст → пиньинь)."""
    out: dict[str, str] = {micro_zh.LETS_CHOOSE: micro_zh.LETS_CHOOSE_PINYIN,
                           micro_zh.SAY_AGAIN: micro_zh.SAY_AGAIN_PINYIN}
    for node in (scn.get("nodes") or {}).values():
        if node.get("line_pinyin"):
            out.setdefault(str(node["line_en"]), str(node["line_pinyin"]))
        for t in node.get("transitions") or []:
            pins = t.get("examples_pinyin") or []
            for k, text in enumerate(t.get("examples_en") or []):
                if k < len(pins) and pins[k]:
                    out.setdefault(str(text), str(pins[k]))
    return out


def _example_pinyin(t: dict[str, Any]) -> str | None:
    pins = t.get("examples_pinyin") or []
    return str(pins[0]) if pins and pins[0] else None


async def ai_history(db: AsyncSession, s: Session, step: Step) -> list[dict[str, str]]:
    """Контекст conversation_partner: ≤ 6 последних реплик сцены (только текущая попытка)."""
    rows = await history(db, s, int(step.payload["attempt"]), int(step.payload["turn_mark"]), HISTORY_FOR_AI)
    return [{"speaker": r["speaker"], "text": r["text_en"]} for r in rows if r["text_en"]]


# ---------------------------------------------------------------- ролевая ситуация


async def enter_node(db: AsyncSession, s: Session, b: Bundle, node_id: str, now: datetime,
                     *, announce: bool = True) -> Step:
    """Узел графа → шаг roleplay (или roleplay_end у конечного). announce — реплика узла записывается как реплика
    персонажа (не записывается при повторе узла после уточнения)."""
    assert b.scenario is not None
    scn = b.scenario
    node = scn["nodes"][node_id]
    state = rp(s)
    seq = s.step_index + 1
    turn_mark = int(st(s).get("turns", 0))
    if announce:
        _add_turn(db, s, step_seq=seq, node_id=node_id, speaker="character", mode="choice", text=node["line_en"],
                  character_id=node["speaker"], now=now)
        state["path"] = [*state.get("path", []), node_id]
    count = int(state.get("count", 0)) + 1
    state["count"] = count
    end = node.get("end")
    if end is not None:
        outcome = str(end["outcome"])
        state["outcome"] = outcome
        s.outcome = outcome
        can_retry = outcome == "fail" and not state.get("retry_used") and recovery_node(scn, state) is not None
        put(s, rp=state)
        return _add_step(db, s, "roleplay", "roleplay_end",
                         {"position": count, "stage_total": count, "outcome": outcome, "summary": end["summary"],
                          "can_retry": can_retry, "attempt": state.get("attempt", 1)},
                         {"node_id": node_id}, now)
    transitions = node.get("transitions") or []
    ordered = seeded_order(s.seed, f"choices:{node_id}", transitions, key=lambda t: str(t["intent"]))
    zh = is_zh(s)
    choices = [{"choice_id": f"c{i + 1}", "text_en": str((t.get("examples_en") or [""])[0]),
                **({"text_pinyin": _example_pinyin(t)} if zh else {})}
               for i, t in enumerate(ordered)]
    unclear = int(state.get("unclear", 0))
    put(s, rp=state)
    payload = {"position": count, "stage_total": count + distance_to_end(scn, node_id), "node_id": node_id,
               "character": character(scn, node["speaker"], lang(s)), "line_en": node["line_en"],
               "gloss": node["gloss"],
               "choices": choices, "free_text_allowed": text_allowed(s, unclear), "hint_available": True,
               "unclear_attempts": unclear, "turn_mark": turn_mark, "attempt": int(state.get("attempt", 1)),
               "choices_first": choices_first(s)}
    if zh:
        payload.update(lang="zh", line_pinyin=node.get("line_pinyin") or None)
    elif is_uz(s):  # спринт 11: реплика и варианты — узбекская латиница
        payload["lang"] = "uz"
    ref = {"node_id": node_id, "choices": {f"c{i + 1}": str(t["intent"]) for i, t in enumerate(ordered)}}
    return _add_step(db, s, "roleplay", "roleplay", payload, ref, now)


def recovery_node(scn: dict[str, Any], state: dict[str, Any]) -> str | None:
    """Ближайшая (последняя пройденная) точка восстановления текущей попытки."""
    for node_id in reversed(state.get("path") or []):
        node = scn["nodes"].get(node_id) or {}
        if node.get("recovery_point") and node.get("end") is None:
            return str(node_id)
    return None


def _transition(scn: dict[str, Any], node_id: str, intent: str) -> dict[str, Any] | None:
    for t in scn["nodes"][node_id].get("transitions") or []:
        if t.get("intent") == intent:
            return dict(t)
    return None


async def roleplay_choice(db: AsyncSession, s: Session, b: Bundle, step: Step, choice_id: str,
                          now: datetime) -> tuple[dict[str, Any], Step]:
    assert b.scenario is not None
    intent = (step.ref.get("choices") or {}).get(choice_id)
    if intent is None:
        raise answer_invalid("choice_id", "Такого варианта ответа нет")
    node_id = step.payload["node_id"]
    t = _transition(b.scenario, node_id, intent)
    assert t is not None
    _add_turn(db, s, step_seq=step.seq, node_id=node_id, speaker="learner", mode="choice",
              text=str((t.get("examples_en") or [""])[0]), intent=intent, hinted=step.hints > 0, now=now)
    put_rp(s, unclear=0)
    nxt = await enter_node(db, s, b, str(t["to"]), now)
    target = b.scenario["nodes"][t["to"]]
    reply = {"character_id": target["speaker"], "text_en": target["line_en"], "gloss": target["gloss"],
             "clarification": False}
    if is_zh(s):
        reply["text_pinyin"] = target.get("line_pinyin") or None
    return reply, nxt


async def roleplay_text(db: AsyncSession, s: Session, b: Bundle, step: Step, text: str, ai: AgentResult,
                        now: datetime) -> tuple[dict[str, Any], Step]:
    """Свободная реплика: переход по намерению conversation_partner; unclear/off_topic — уточнение на том же узле;
    unavailable/refused — «Давайте выберем ответ» (дальше только варианты до конца этапа).
    `hint_offered: true` (персонаж подсказал в ответе) — как явная подсказка (R1-06): реплика ученика и шаг
    отмечаются подсказанными и попадают в hint_usage оценки (подсказки ролевой ситуации, независимость)."""
    assert b.scenario is not None
    scn = b.scenario
    node_id = step.payload["node_id"]
    node = scn["nodes"][node_id]
    hinted = step.hints > 0
    if ai.status == "ok" and ai.output is not None:
        s.ai_used = True
        if ai.output.get("hint_offered") is True:
            step.hints += 1
            s.hints_used += 1
            hinted = True
        intent = str(ai.output.get("intent") or "unclear")[:64]
        reply_en = str(ai.output.get("reply_en") or "").strip()[:REPLY_MAX]
        t = _transition(scn, node_id, intent)
        _add_turn(db, s, step_seq=step.seq, node_id=node_id, speaker="learner", mode="text", text=text,
                  intent=intent if t is not None or intent in ("unclear", "off_topic") else "unclear",
                  hinted=hinted, ai_call_id=ai.request_id, now=now)
        if t is not None:
            put_rp(s, unclear=0)
            if reply_en:
                _add_turn(db, s, step_seq=step.seq, node_id=node_id, speaker="character", mode="text",
                          text=reply_en, character_id=node["speaker"], ai_call_id=ai.request_id, now=now)
            nxt = await enter_node(db, s, b, str(t["to"]), now)
            target = scn["nodes"][t["to"]]
            reply = ({"character_id": node["speaker"], "text_en": reply_en, "gloss": None, "clarification": False}
                     if reply_en else
                     {"character_id": target["speaker"], "text_en": target["line_en"], "gloss": target["gloss"],
                      "clarification": False})
            if is_zh(s):  # ответ ИИ — иероглифы без пиньиня (формат ответа агентов *_zh — как у английских)
                reply["text_pinyin"] = None if reply_en else (target.get("line_pinyin") or None)
            return reply, nxt
        question = reply_en or (micro_zh.SAY_AGAIN if is_zh(s) else SAY_AGAIN_UZ if is_uz(s) else SAY_AGAIN_EN)
        _add_turn(db, s, step_seq=step.seq, node_id=node_id, speaker="character", mode="text", text=question,
                  character_id=node["speaker"], ai_call_id=ai.request_id, now=now)
        put_rp(s, unclear=int(rp(s).get("unclear", 0)) + 1)
        nxt = await enter_node(db, s, b, node_id, now, announce=False)
        clarify: dict[str, Any] = {"character_id": node["speaker"], "text_en": question, "gloss": None,
                                   "clarification": True}
        if is_zh(s):
            clarify["text_pinyin"] = None if reply_en else micro_zh.SAY_AGAIN_PINYIN
        return clarify, nxt
    # ИИ недоступен (выключен, бюджет, сбой) или отказал: продолжаем выбором реплик, ученик не видит ошибку
    _add_turn(db, s, step_seq=step.seq, node_id=node_id, speaker="learner", mode="text", text=text, intent=None,
              hinted=hinted, ai_call_id=ai.request_id, now=now)
    if ai.status == "refused":
        put(s, ai_off="all")
        drop_open_answer(s)
    else:
        s.ai_degraded = True
        put(s, ai_off="roleplay")
    nxt = await enter_node(db, s, b, node_id, now, announce=False)
    if is_zh(s):
        return {"character_id": node["speaker"], "text_en": micro_zh.LETS_CHOOSE, "gloss": LETS_CHOOSE,
                "clarification": True, "text_pinyin": micro_zh.LETS_CHOOSE_PINYIN}, nxt
    return {"character_id": node["speaker"], "text_en": LETS_CHOOSE_UZ if is_uz(s) else LETS_CHOOSE_EN,
            "gloss": LETS_CHOOSE, "clarification": True}, nxt


async def roleplay_retry(db: AsyncSession, s: Session, b: Bundle, step: Step, now: datetime) -> Step:
    """Одна повторная попытка после исхода fail — с ближайшей точки восстановления (AT-43)."""
    assert b.scenario is not None
    if step.type != "roleplay_end" or step.answered_at is not None or not step.payload.get("can_retry"):
        raise conflict("RETRY_NOT_AVAILABLE", "Повторная попытка недоступна")
    target = recovery_node(b.scenario, rp(s))
    if target is None:
        raise conflict("RETRY_NOT_AVAILABLE", "Повторная попытка недоступна")
    mark_answered(step, {"retry": True}, None, {"feedback": None, "reply": None, "next_seq": step.seq + 1}, now)
    put(s, rp={"attempt": 2, "path": [], "count": 0, "unclear": 0, "retry_used": True, "outcome": None})
    s.outcome = None
    return await enter_node(db, s, b, target, now)


async def rewind_roleplay(db: AsyncSession, s: Session, b: Bundle, now: datetime) -> None:
    """После паузы ролевая ситуация продолжается с ближайшей точки восстановления (AT-42)."""
    step = await current_step(db, s)
    if step is None or step.type != "roleplay" or step.answered_at is not None or b.scenario is None:
        return
    scn = b.scenario
    node_id = str(step.payload["node_id"])
    if scn["nodes"][node_id].get("recovery_point"):
        return
    state = rp(s)
    path = list(state.get("path") or [])
    target, cut = str(scn["start_node"]), 0
    for i in range(len(path) - 1, -1, -1):
        if scn["nodes"].get(path[i], {}).get("recovery_point"):
            target, cut = str(path[i]), i
            break
    mark_answered(step, {"rewound": True}, "skipped", {"feedback": None, "reply": None, "next_seq": step.seq + 1},
                  now)
    put_rp(s, path=path[:cut], unclear=0)
    await enter_node(db, s, b, target, now)


# ---------------------------------------------------------------- задания, подсказки


async def queue_review(db: AsyncSession, s: Session, *, lesson_id: str, version: int, item_id: str,
                       skill_id: str, reason: str, now: datetime, settings: Settings) -> None:
    """Очередь повторения: ошибка или подсказка → задание вернётся через REVIEW_DELAY_DAYS (одна открытая запись)."""
    due = now + timedelta(days=settings.review_delay_days)
    stmt = insert(ReviewItem).values(
        id=uuid.uuid4(), user_id=s.user_id, pair_id=s.pair_id, lesson_id=lesson_id, lesson_version=version,
        item_id=item_id, skill_id=skill_id[:64], reason=reason, due_at=due, source_session_id=s.session_id,
        created_at=now)
    await db.execute(stmt.on_conflict_do_update(
        index_elements=["user_id", "pair_id", "lesson_id", "item_id"], index_where=ReviewItem.resolved_at.is_(None),
        set_={"due_at": due, "reason": reason, "lesson_version": version}))


async def answer_item(db: AsyncSession, s: Session, b: Bundle, step: Step, answer: Any, dont_know: bool,
                      now: datetime, settings: Settings,
                      pairs: Any = None) -> tuple[str | None, dict[str, Any] | None, dict[str, Any]]:
    """→ (result, feedback, сохраняемый ответ). Повторение, проверка понимания и учебные задания короткого урока —
    проверка сразу; проверка без подсказок и упражнения — правильность не показывается (оценивает assessment);
    проверка уровня — кодом по ключу, правильность не показывается."""
    view = step.payload["item"]
    if step.ref.get("src") == "practice":
        assert b.lesson is not None
        value = micro.validate(view, answer, pairs, dont_know)
        stored: dict[str, Any] = {"answer": None if view["item_type"] == "match_pairs" else value,
                                  "dont_know": dont_know}
        if view["item_type"] == "match_pairs" and not dont_know:
            stored["pairs"] = value
        correct, right, wrong = micro.grade(view, step.ref, b.lesson, content_loc(s), value, lang(s))
        result = "skipped" if dont_know else ("correct" if correct else "incorrect")
        put_adapt(s, micro.on_result(adapt(s), step_id=step.step_id, ref=step.ref, correct=correct,
                                     hinted=step.hints > 0, wrong_words=wrong, stage=step.stage, lang=lang(s)))
        return result, {"correct": correct, "correct_answer": None if correct else right}, stored
    if pairs is not None:
        raise answer_invalid("pairs", "Пары — только для задания «Соедините пары»")
    value = validate_answer(view["item_type"], view["options"], answer, dont_know)
    stored = {"answer": value, "dont_know": dont_know}  # как дал ученик (индекс показанного варианта)
    keyed = content_answer(step.ref, value)  # M11-1: индекс варианта в порядке контента — для проверки по ключу
    src = step.ref.get("src")
    if src == "retrieval":
        lesson = b.retrieval[(step.ref["key"], int(step.ref["version"]))]
        item = find_control_item(lesson, step.ref["item_id"])
        assert item is not None
        correct = grade_control_item(item, keyed, lang(s))
        result = "skipped" if dont_know else ("correct" if correct else "incorrect")
        hinted = step.hints > 0
        if correct and not hinted:
            if step.ref.get("review_item_id"):
                await db.execute(update(ReviewItem).where(
                    ReviewItem.id == uuid.UUID(step.ref["review_item_id"]), ReviewItem.user_id == s.user_id,
                    ReviewItem.resolved_at.is_(None)).values(resolved_at=now))
        else:
            await queue_review(db, s, lesson_id=step.ref["key"], version=int(step.ref["version"]),
                               item_id=step.ref["item_id"], skill_id=str(item.get("skill_id") or ""),
                               reason="wrong" if not correct else "hinted", now=now, settings=settings)
        if is_micro(s):  # повторение в части «Слова» тоже двигает счётчики подстройки
            put_adapt(s, micro.on_result(adapt(s), step_id=step.step_id, ref=step.ref, correct=correct,
                                         hinted=hinted, wrong_words=[], stage=step.stage))
        return result, {"correct": correct, "correct_answer": None if correct else correct_text(item, lang(s))}, stored
    if src == "fix":  # спринт 11 · поток R: «Исправить ошибки» — по ключу версии урока, правильность сразу
        assert b.lesson is not None
        item = find_control_item(b.lesson, step.ref["item_id"])
        assert item is not None
        correct = grade_control_item(item, keyed, lang(s))
        return ("skipped" if dont_know else ("correct" if correct else "incorrect"),
                {"correct": correct, "correct_answer": None if correct else correct_text(item, lang(s))}, stored)
    if src == "level_check":  # без обратной связи — разбор ошибок в итогах проверки
        lesson = b.retrieval[(step.ref["key"], int(step.ref["version"]))]
        item = find_control_item(lesson, step.ref["item_id"])
        assert item is not None
        correct = grade_control_item(item, keyed, lang(s))
        return ("skipped" if dont_know else ("correct" if correct else "incorrect")), None, stored
    if src == "duel":  # проверка по ключу снимка набора; ученику — без обратной связи (счёт — после дуэли)
        correct = grade_control_item(b.duel[int(step.ref["n"])]["item"], keyed)
        return ("skipped" if dont_know else ("correct" if correct else "incorrect")), None, stored
    if src == "meaning":
        correct = value == int(step.ref["correct"])
        result = "skipped" if dont_know else ("correct" if correct else "incorrect")
        right = view["options"][int(step.ref["correct"])]
        return result, {"correct": correct, "correct_answer": None if correct else right}, stored
    return None, None, stored


def lesson_examples(b: Bundle) -> list[tuple[str, Localized]]:
    """Примеры урока для «объясни проще» без ИИ: примеры, затем примеры ключевых слов."""
    if b.lesson is None:
        return []
    out = [(str(e["en"]), dict(e["gloss"])) for e in b.lesson.get("examples") or []]
    out += [(str(k["example_en"]), dict(k["gloss"])) for k in b.lesson.get("key_words") or []]
    return out


def lesson_examples_pinyin(b: Bundle) -> list[str | None]:
    """Пиньинь примеров lesson_examples (спринт 10, китайский) — в том же порядке."""
    if b.lesson is None:
        return []
    out: list[str | None] = [e.get("pinyin") or None for e in b.lesson.get("examples") or []]
    out += [k.get("example_pinyin") or None for k in b.lesson.get("key_words") or []]
    return out


async def hint(db: AsyncSession, s: Session, b: Bundle, step: Step) -> Localized:
    """Подсказка текущего шага (отмечается): повторение, проверка понимания, ролевая ситуация.
    Проверка без подсказок, упражнения к медиа и прочие шаги — 409 HINTS_NOT_ALLOWED."""
    n = step.hints + 1
    text: Localized
    if step.type == "item" and step.payload.get("hint_available"):
        if step.ref.get("src") == "practice":
            assert b.lesson is not None
            text = micro.hint(b.lesson, step.ref, n, lang(s), locales(s))
        elif step.ref.get("src") == "retrieval":
            lesson = b.retrieval[(step.ref["key"], int(step.ref["version"]))]
            item = find_control_item(lesson, step.ref["item_id"])
            assert item is not None
            text = item_hint(item, n)
        else:
            assert b.lesson is not None
            word = b.lesson["key_words"][int(step.ref["word"])]
            text = loc(f"Пример: {word['example_en']}", f"Misol: {word['example_en']}")
    elif step.type == "roleplay":
        assert b.scenario is not None
        node = b.scenario["nodes"][step.payload["node_id"]]
        if node.get("hint"):
            text = dict(node["hint"])
        else:
            first = (node.get("transitions") or [{}])[0]
            text = dict(first.get("description") or loc("Выберите один из вариантов.", "Variantlardan birini tanlang."))
    else:
        raise hints_not_allowed()
    step.hints = n
    s.hints_used += 1
    return text


def ensure_current(s: Session, step: Step | None, step_id: str) -> Step:
    if step is None or step.step_id != step_id or step.answered_at is not None:
        raise step_not_current(f"s{s.step_index}" if s.step_index else None)
    return step


def current_or_error(step: Step | None) -> ApiError:
    return step_not_current(step.step_id if step is not None else None)


async def answered_count(db: AsyncSession, s: Session) -> int:
    return int((await db.execute(
        select(func.count()).select_from(Step).where(Step.session_id == s.session_id, Step.answered_at.is_not(None))
    )).scalar_one())


async def part_score(db: AsyncSession, s: Session, part: str) -> tuple[int, int]:
    """part_done: верных / всего среди учебных заданий и повторения части (пропущенные «освоено» — не считаются)."""
    rows = (await db.execute(select(Step).where(
        Step.session_id == s.session_id, Step.stage.in_(micro.PART_STAGES[part]), Step.type == "item"))
    ).scalars().all()
    # отвеченные и задание, ответ на которое сейчас записывается (текущее, результат уже известен)
    counted = [r for r in rows if (r.answered_at is not None or r.seq == s.step_index) and r.result is not None
               and not (r.ref or {}).get("skip_reason")]
    return sum(1 for r in counted if r.result == "correct"), len(counted)
