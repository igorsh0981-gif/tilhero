"""«Проверка урока» в итогах (спринт 11 · поток R, bff.ts «Спринт 11 · поток R» — LessonCheck): контрольные задания
урока с отметкой верно / неверно сразу после finish — без ожидания независимой оценки и ИИ.

- Источник — lessons: ответы шагов `item {src: lesson}` (проверка без подсказок, micro и classic) сверяются кодом с
  ключом зафиксированной версии урока (`content.grade_control_item`, как повторение; узбекский — `uz_key` общего
  модуля `tilhero_common.uz`). Навыки, зачёт и критерии по-прежнему определяет только assessment.
- Форма задания — как `EvaluationView.items` (item_id, prompt_en, your_answer, correct, hinted, correct_answer) +
  instruction (что просило задание; тексты контента пары — К5: у ru-uz только RU) и error_type — тип ошибки по
  существующим кодам `ec.*`: порядок слов (order_words) → грамматика (навык задания из области grammar) → пропущенное
  слово (gap_fill) → выбор слова (навык из области vocabulary) → неверный вариант. «Правило урока» (rule) — текст
  этапа «объяснение» урока (один на урок).
- В summary сессии хранится всё (correct_answer и error_type — у каждого задания), наружу (`view`) — по правилам
  контракта: у верного — null. Пришла оценка assessment — правильность задания из её `items` (она независима и
  меняется апелляцией), уточнённый тип — из `key_errors` с turn_id задания, если код точнее общих кодов закрытых
  заданий; оценка дополняет проверку, но не заменяет её.
- «Исправить ошибки» (`mode fix`): сессия kind review с plan.mode = fix — только неверные задания, правильность сразу
  (StepResult.feedback), без assessment и без влияния на освоение; её итог — та же проверка с mode fix («Исправлено
  N из M»).
- Неверные и подсказанные задания урока уходят в очередь повторения lessons сразу при finish (как после оценки —
  та же запись, идемпотентно).
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.uz import canon
from tilhero_lessons.domain import flow, micro
from tilhero_lessons.domain.common import Localized
from tilhero_lessons.domain.content import (
    Bundle,
    answer_text,
    content_answer,
    correct_text,
    find_control_item,
    grade_control_item,
)
from tilhero_lessons.models import Session, Step
from tilhero_lessons.settings import Settings

FIX = "fix"
LESSON = "lesson"
SOURCES = frozenset({"lesson", FIX})  # шаги контрольных заданий: проверка урока и «Исправить ошибки»
RULE_MAX = 600
# коды ошибок закрытых заданий assessment (rules.closed_error_code) и общие — тип проверки ими не уточняется
GENERIC_CODES = frozenset({"gap_fill", "word_order", "line_order", "wrong_choice", "other"})
# коды, которыми key_errors уточняют тип задания (словарь ec.* Mini App)
REFINING_CODES = frozenset({"missing_be", "third_person_s", "wrong_tense", "verb_form", "article", "preposition",
                            "plural", "question_form", "pronoun", "vocabulary", "grammar"})
GRAMMAR_AREAS = frozenset({"gram", "grammar"})
VOCABULARY_AREAS = frozenset({"voc", "vocab", "vocabulary"})


def is_fix(s: Session) -> bool:
    return (s.plan or {}).get("mode") == FIX


def skill_area(skill_id: Any) -> str | None:
    """Область навыка по его id: en.gram.to-be, uz.a1.grammar.case-da → grammar; en.voc.x, zh.a0.vocabulary.x →
    vocabulary; остальные (function, reading, listening …) — None."""
    parts = str(skill_id or "").split(".")[1:]
    if GRAMMAR_AREAS & set(parts):
        return "grammar"
    if VOCABULARY_AREAS & set(parts):
        return "vocabulary"
    return None


def error_type(item: dict[str, Any]) -> str:
    """Тип ошибки задания простыми словами (ключ ec.* Mini App)."""
    if item.get("type") == "order_words":
        return "word_order"
    area = skill_area(item.get("skill_id"))
    if area == "grammar":
        return "grammar"
    if item.get("type") == "gap_fill":
        return "gap_fill"
    if area == "vocabulary":
        return "vocabulary"
    return "wrong_choice"


def _locales_only(text: Any, locales: tuple[str, ...], limit: int | None = None) -> Localized:
    """Тексты контента пары: локаль вне пары — пустая строка (К5: Mini App покажет запасной RU)."""
    raw = text if isinstance(text, dict) else {}
    out = {}
    for lang in ("ru", "uz"):
        value = " ".join(str(raw.get(lang) or "").split()) if lang in locales else ""
        out[lang] = value[:limit] if limit else value
    return out


def rule_of(lesson: dict[str, Any], locales: tuple[str, ...]) -> Localized | None:
    """«Правило урока» — текст этапа «объяснение» урока; нет текста — None."""
    rule = _locales_only(micro.explanation_instructions(lesson), locales, RULE_MAX)
    return rule if any(rule.values()) else None


def build(s: Session, b: Bundle, steps: list[Step]) -> dict[str, Any] | None:
    """Проверка урока по ответам сессии (хранимая форма). Нет отвеченных контрольных заданий — None."""
    lesson = b.lesson
    if lesson is None:
        return None
    lang = flow.lang(s)
    locales = flow.locales(s)
    items: list[dict[str, Any]] = []
    for step in steps:
        ref = step.ref or {}
        if step.type != "item" or ref.get("src") not in SOURCES or step.answered_at is None:
            continue
        item = find_control_item(lesson, str(ref.get("item_id")))
        if item is None:
            continue
        stored = step.answer if isinstance(step.answer, dict) else {}
        value = None if stored.get("dont_know") else stored.get("answer")
        shown = list((step.payload.get("item") or {}).get("options") or [])
        your = answer_text(shown, value, lang)
        if your is not None and lang == "uz":
            your = canon(your)  # ввод с любым апострофом — в каноне oʻ gʻ (как свободный ответ, К8)
        items.append({
            "item_id": str(item["item_id"]), "prompt_en": str(item.get("prompt_en") or ""),
            "instruction": _locales_only(item.get("instruction"), locales),
            "your_answer": your[:300] if your is not None else None,
            "correct": grade_control_item(item, content_answer(ref, value), lang),  # M11-1: индекс контента
            "hinted": step.hints > 0 or bool(ref.get("key_seen")),
            "correct_answer": correct_text(item, lang), "error_type": error_type(item)})
    if not items:
        return None
    out: dict[str, Any] = {"mode": FIX if is_fix(s) else LESSON, "rule": rule_of(lesson, locales), "items": items}
    if lang != "en":
        out["lang"] = lang
    return out


def view(check: Any, evaluation: Any, *, completed: bool) -> dict[str, Any] | None:
    """LessonCheck (bff.ts): хранимая проверка + актуальная оценка (правильность из её items, уточнённый тип из
    key_errors); у верного задания correct_answer и error_type — null."""
    if not isinstance(check, dict) or not isinstance(check.get("items"), list):
        return None
    ev = evaluation if isinstance(evaluation, dict) else {}
    graded = {str(i.get("item_id")): i for i in ev.get("items") or [] if isinstance(i, dict)}
    refined = {str(e.get("turn_id")): str(e["error_code"]) for e in ev.get("key_errors") or []
               if isinstance(e, dict) and e.get("error_code") in REFINING_CODES}
    items = []
    for raw in check["items"]:
        if not isinstance(raw, dict):
            continue
        it = copy.deepcopy(raw)
        official = graded.get(str(it.get("item_id")))
        if official is not None and isinstance(official.get("correct"), bool):
            it["correct"] = official["correct"]
            if not it["correct"] and not it.get("correct_answer") and official.get("correct_answer"):
                it["correct_answer"] = str(official["correct_answer"])
        correct = bool(it.get("correct"))
        etype = refined.get(str(it.get("item_id"))) or it.get("error_type") or "wrong_choice"
        items.append({"item_id": str(it.get("item_id")), "prompt_en": str(it.get("prompt_en") or ""),
                      "instruction": dict(it.get("instruction") or {"ru": "", "uz": ""}),
                      "your_answer": it.get("your_answer"), "correct": correct, "hinted": bool(it.get("hinted")),
                      "correct_answer": None if correct else it.get("correct_answer"),
                      "error_type": None if correct else etype})
    right = sum(1 for i in items if i["correct"])
    out: dict[str, Any] = {"mode": FIX if check.get("mode") == FIX else LESSON, "total": len(items),
                           "correct": right, "rule": check.get("rule") or None, "items": items,
                           "can_fix": completed and right < len(items)}
    if check.get("lang") in ("zh", "uz"):
        out["lang"] = check["lang"]
    return out


def wrong_ids(check: dict[str, Any] | None) -> list[str]:
    return [str(i["item_id"]) for i in (check or {}).get("items") or [] if not i.get("correct")]


async def queue_review(db: AsyncSession, s: Session, check: dict[str, Any], now: datetime,
                       settings: Settings, b: Bundle) -> None:
    """Неверные и подсказанные задания урока → очередь повторения lessons сразу (оценка позже обновит ту же запись)."""
    lref = s.content_versions.get("lesson") or {}
    if s.kind != "lesson" or b.lesson is None or not lref:
        return
    for i in check.get("items") or []:
        if i.get("correct") and not i.get("hinted"):
            continue
        item = find_control_item(b.lesson, str(i.get("item_id")))
        if item is None:
            continue
        await flow.queue_review(db, s, lesson_id=str(lref.get("key")), version=int(lref.get("version", 1)),
                                item_id=item["item_id"], skill_id=str(item.get("skill_id") or ""),
                                reason="wrong" if not i.get("correct") else "hinted", now=now, settings=settings)


def redact(check: Any) -> Any:
    """Срок хранения (TEXT_RETENTION_DAYS, как копия оценки): ответ ученика стирается, отметки остаются."""
    if not isinstance(check, dict):
        return check
    out = copy.deepcopy(check)
    for i in out.get("items") or []:
        if isinstance(i, dict):
            i["your_answer"] = None
    return out
