"""Спринт 9: «ученик» короткого урока и проверки уровня — верные и неверные ответы вычисляются по контенту фейкового
catalog (ключевые слова, примеры, контрольные задания), а не по ответам lessons (ключей в шагах нет)."""

from __future__ import annotations

import uuid
from collections import deque
from datetime import timedelta
from typing import Any

from conftest import Env

from tilhero_lessons.domain import micro_zh
from tilhero_lessons.domain.micro import assemble_source, speech_text


def lessons_of(env: Env) -> dict[str, dict[str, Any]]:
    return {k: env.catalog.payload("lesson", k) for (kind, k), v in env.catalog.published.items()
            if kind == "lesson" and v is not None}


def _gl(x: dict[str, Any], locale: str = "ru") -> str:
    return str(x["gloss"][locale])


def control_item(env: Env, item_id: str) -> dict[str, Any]:
    for lesson in lessons_of(env).values():
        for c in lesson["control_items"]:
            if c["item_id"] == item_id:
                return dict(c)
    raise AssertionError(f"unknown control item {item_id}")


def solve(env: Env, step: dict[str, Any], lesson: dict[str, Any] | None) -> dict[str, Any]:
    """Верный ответ на шаг item."""
    item = step["item"]
    t, opts = item["item_type"], item["options"]
    words = (lesson or {}).get("key_words") or []
    examples = (lesson or {}).get("examples") or []
    if item.get("practice") and step["stage"] != "retrieval" and item.get("lang") == "zh":
        return solve_zh(item, words, examples)
    # спринт 11: узбекский — английский путь; локали контента ru-uz — только RU (К5), «на слух» — без названий букв
    lang = str(item.get("lang") or "en")
    locales = ("ru",) if lang == "uz" else ("ru", "uz")
    if item.get("practice") and step["stage"] != "retrieval":
        if t == "meaning_choice":
            for x in [*words, *examples]:
                if x["en"] == item["prompt_en"]:
                    return {"answer": opts.index(_gl(x))}
        if t == "en_choice":
            for w in words:
                if f"«{_gl(w)}»" in item["instruction"]["ru"]:
                    return {"answer": opts.index(w["en"])}
        if t == "listen_choice":
            for w in words:
                if speech_text(w["en"], lang) == item["speech_text"]:
                    return {"answer": opts.index(w["en"])}
        if t == "match_pairs":
            en2g = {w["en"]: _gl(w) for w in words}
            right = item["pairs"]["right"]
            return {"pairs": [[i, right.index(en2g[en])] for i, en in enumerate(item["pairs"]["left"])]}
        if t == "assemble":
            for e in examples:
                src = assemble_source(e, locales)
                if src and f"«{src[1]['ru']}»" in item["instruction"]["ru"] and sorted(src[0].split()) == sorted(opts):
                    return {"answer": src[0].split()}
        if t == "gap_fill":
            for i, o in enumerate(opts):
                if any(item["prompt_en"].replace("___", o) == e["en"] for e in examples):
                    return {"answer": i}
        raise AssertionError(f"cannot solve {item}")
    c = control_item(env, item["item_id"])
    if c["type"] == "gap_fill":
        return {"answer": c["answer"][0]}
    if isinstance(c["answer"], int):  # ревью спринта 11 (M11-1): варианты показаны перемешанными — номер по тексту
        return {"answer": shown_index(item, c)}
    return {"answer": c["answer"]}


def shown_index(item: dict[str, Any], control: dict[str, Any]) -> int:
    """Номер показанного варианта с текстом верного варианта контента (M11-1: lessons перемешивает варианты заданий с
    выбором по seed сессии, ключ — индекс в порядке контента)."""
    good = str(control["options"][int(control["answer"])])
    shown = [str(o) for o in item["options"]]
    assert good in shown, (item["item_id"], good, shown)
    return shown.index(good)


def solve_zh(item: dict[str, Any], words: list[dict[str, Any]], examples: list[dict[str, Any]]) -> dict[str, Any]:
    """Спринт 10: верный ответ на учебное задание китайского — по контенту урока (не по ответам lessons)."""
    t, opts = item["item_type"], item["options"]
    if t == "meaning_choice":
        for x in [*words, *examples]:
            if x["en"] == item["prompt_en"]:
                return {"answer": opts.index(_gl(x))}
    if t == "hanzi_choice":
        for w in words:
            if f"«{_gl(w)}»" in item["instruction"]["ru"]:
                return {"answer": opts.index(micro_zh.head(w))}
    if t == "listen_choice":
        for w in words:
            if micro_zh.speech_text(w["en"]) == item["speech_text"]:
                return {"answer": opts.index(micro_zh.head(w))}
    if t in ("tone_choice", "pinyin_choice"):
        for w in words:
            if w["en"] == item["prompt_en"]:
                return {"answer": opts.index(micro_zh.word_pinyin(w))}
    if t == "match_pairs":
        en2g = {w["en"]: _gl(w) for w in words}
        right = item["pairs"]["right"]
        return {"pairs": [[i, right.index(en2g[en])] for i, en in enumerate(item["pairs"]["left"])]}
    if t == "assemble":
        for e in examples:
            src = micro_zh.assemble_source(e)
            if src and f"«{src['gloss']['ru']}»" in item["instruction"]["ru"] and sorted(src["tokens"]) == sorted(opts):
                return {"answer": list(src["tokens"])}
    if t == "gap_fill":
        for i, o in enumerate(opts):
            if any(item["prompt_en"].replace("___", o) == e["en"] for e in examples):
                return {"answer": i}
    raise AssertionError(f"cannot solve {item}")


def spoil(env: Env, step: dict[str, Any], lesson: dict[str, Any] | None) -> dict[str, Any]:
    """Неверный ответ на шаг item."""
    good = solve(env, step, lesson)
    item = step["item"]
    if "pairs" in good:
        pairs = good["pairs"]
        n = len(pairs)
        return {"pairs": [[a, pairs[(k + 1) % n][1]] for k, (a, _) in enumerate(pairs)]}
    value = good["answer"]
    if isinstance(value, list):
        wrong = list(reversed(value))
        return {"answer": wrong if wrong != value else value[1:] + value[:1]}
    if isinstance(value, str):
        return {"answer": "zzz"}
    return {"answer": (value + 1) % len(item["options"])}


def route_choice(env: Env, step: dict[str, Any], outcome: str = "success") -> str:
    """Вариант реплики на кратчайшем пути к концу с нужным исходом (граф сценария из фейкового catalog)."""
    for (kind, key), v in env.catalog.published.items():
        if kind != "scenario" or v is None:
            continue
        nodes = env.catalog.versions[(kind, key)][v]["nodes"]
        node = nodes.get(step["node_id"])
        if node is None or node["line_en"] != step["line_en"]:
            continue
        for want in (outcome, "success", "alt_success"):
            queue: deque[tuple[str, dict[str, Any] | None]] = deque([(step["node_id"], None)])
            seen = {step["node_id"]}
            while queue:
                nid, first = queue.popleft()
                end = nodes[nid].get("end")
                if end is not None and end["outcome"] == want and first is not None:
                    return next(c["choice_id"] for c in step["choices"] if c["text_en"] == first["examples_en"][0])
                for t in nodes[nid]["transitions"]:
                    if t["to"] not in seen:
                        seen.add(t["to"])
                        queue.append((t["to"], first or t))
    raise AssertionError(step["node_id"])


def body(env: Env, step: dict[str, Any], lesson: dict[str, Any] | None, *, wrong: bool = False) -> dict[str, Any]:
    if step["type"] == "item":
        return spoil(env, step, lesson) if wrong else solve(env, step, lesson)
    if step["type"] == "roleplay":
        return {"choice_id": route_choice(env, step)}
    if step["type"] == "open_answer":
        return {"text": "Hello! My name is Aziz. Nice to meet you."}
    return {}


async def play(env: Env, user: uuid.UUID, sid: str, lesson_id: str | None, *, until: str = "done",
               wrong_items: set[str] | None = None, start: dict[str, Any] | None = None,
               **hk: Any) -> list[dict[str, Any]]:
    """Проходит шаги до типа `until`; wrong_items — item_id, на которые отвечать неверно (каждый раз)."""
    lesson = env.catalog.payload("lesson", lesson_id) if lesson_id else None
    shown = [start or await env.current(user, sid, **hk)]
    while shown[-1]["type"] != until:
        step = shown[-1]
        assert step["type"] != "done", f"reached done before {until}"
        env.now += timedelta(seconds=env.step_seconds)
        wrong = step["type"] == "item" and step["item"]["item_id"] in (wrong_items or set())
        res = await env.answer(user, sid, step, body(env, step, lesson, wrong=wrong), **hk)
        assert res["accepted"] is True
        if step["type"] == "item" and step["item"]["practice"]:
            assert res["feedback"] is not None and res["feedback"]["correct"] is (not wrong), (step, res)
        shown.append(res["next"])
    return shown
