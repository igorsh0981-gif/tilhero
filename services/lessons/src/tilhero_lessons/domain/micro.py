"""Короткий формат урока (спринт 9, INTERNAL_API §2.1–2.2, К1–К5): три части из уже опубликованного контента урока,
учебные задания с правильностью сразу, подстройка сложности кодом (не ИИ), минуты частей для карточки.

План (sessions.plan) фиксируется при старте: {"format": "micro", "stages": [...]} — этапы с полем `part`:
  retrieval (words: 0–2 задания повторения) → words (знакомство группами по 3–4 слова → по учебному заданию на
  слово meaning_choice / en_choice / listen_choice по кругу → match_pairs → повтор слов с ошибкой → part_done) →
  phrases (tip → assemble / gap_fill по примерам → meaning_choice по фразе → повтор → part_done) → roleplay,
  assessment, summary
  (dialogue: ролевая игра, контрольные задания без подсказок, открытое задание при ИИ, done).
Единицы: word_intro {group, words} | practice {kind, word?, example?, group?, words?} | requeue {part} |
part_done {part} | tip; варианты, пары и лёгкий режим определяются, когда шаг становится текущим (воспроизводимо
по seed сессии).
Ключи учебных заданий (верный вариант, порядок слов, пары) — только в `steps.ref`; наружу не уходят.

Подстройка — `sessions.state.adapt` {err, ok, clean, easy, forced, easy_since, requeue, repeated, skipped,
skip_group, rq_kind}: 2 ошибки подряд в частях 1–2 → easy (3 варианта вместо 4, auto_hint, повтор слова в конце части);
3 верных подряд — easy выключается (кроме «Слишком сложно» — forced до конца сессии); 5 верных подряд без подсказок →
оставшиеся учебные задания текущей группы слов пропускаются (result skipped, причина mastered; знакомство и пары — нет).
Слово с ошибкой (и «не знаю») повторяется в конце своей части один раз.
"""

from __future__ import annotations

import re
from typing import Any

from tilhero_lessons.domain.common import Localized, answer_invalid, loc, seeded_order
from tilhero_lessons.domain.content import distance_to_end, item_view, normalize_gap

FORMAT = "micro"
PARTS = ("words", "phrases", "dialogue")
STAGE_PART = {"retrieval": "words", "words": "words", "phrases": "phrases", "roleplay": "dialogue",
              "assessment": "dialogue", "summary": "dialogue"}
PART_STAGES = {"words": ("retrieval", "words"), "phrases": ("phrases",),
               "dialogue": ("roleplay", "assessment", "summary")}
PRACTICE_STAGES = frozenset({"retrieval", "words", "phrases"})
WORD_KINDS = ("meaning_choice", "en_choice", "listen_choice")
GROUP_MAX = 4
PAIRS_MAX, PAIRS_EASY_MAX, PAIRS_MIN = 5, 4, 3
EXAMPLES_MAX = 4
ASSEMBLE_MIN, ASSEMBLE_MAX = 3, 12
OPTIONS, EASY_OPTIONS = 4, 3
EASY_ON_ERRORS, EASY_OFF_CORRECT, MASTERED_STREAK = 2, 3, 5
RETRIEVAL_MAX = 2
NO_EXAMPLE_WORDS = 3
TIP_SENTENCES = 2
# оценка минут карточки (§2.1): секунды на шаг
SECONDS_PRACTICE, SECONDS_INTRO, SECONDS_ASSEMBLE, SECONDS_REPLY, SECONDS_CONTROL = 20, 30, 40, 40, 30
ABBR = {"meaning_choice": "mc", "en_choice": "ec", "listen_choice": "lc", "match_pairs": "mp", "assemble": "as",
        "gap_fill": "gf"}

ITEM_DEFAULTS: dict[str, Any] = {"speech_text": None, "pairs": None, "easy": False, "auto_hint": None,
                                 "practice": False}

MEANING_INSTRUCTION = loc("Что значит это слово или фраза? Выберите перевод.",
                          "Bu soʻz yoki ibora nimani anglatadi? Tarjimasini tanlang.")
LISTEN_INSTRUCTION = loc("Послушайте и выберите, что прозвучало.", "Tinglang va eshitganingizni tanlang.")
PAIRS_INSTRUCTION = loc("Соедините слово и перевод.", "Soʻz va tarjimasini juftlang.")
GAP_INSTRUCTION = loc("Выберите слово, которого не хватает.", "Tushib qolgan soʻzni tanlang.")

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[«\"A-ZА-ЯЁ])")
_ELLIPSIS = re.compile(r"\s*(…|\.\.\.)\s*")
_EDGE = re.compile(r"^[\s«\"'(]+|[\s.,!?;:…»\"')]+$")
_LATIN = re.compile(r"[A-Za-z]")


# ---------------------------------------------------------------- состояние сессии


def is_micro(plan: dict[str, Any] | None) -> bool:
    return (plan or {}).get("format") == FORMAT


def new_adapt() -> dict[str, Any]:
    return {"err": 0, "ok": 0, "clean": 0, "easy": False, "forced": False, "easy_since": None, "requeue": [],
            "repeated": [], "skipped": [], "skip_group": None, "rq_kind": {}}


def adapt_of(state: dict[str, Any] | None) -> dict[str, Any]:
    raw = (state or {}).get("adapt")
    return {**new_adapt(), **(raw if isinstance(raw, dict) else {})}


def part_of_stage(stage: str | None) -> str | None:
    return STAGE_PART.get(stage or "")


def part_info(plan: dict[str, Any], stage_i: int) -> dict[str, Any] | None:
    """LessonSession.part: часть текущего этапа короткого урока."""
    stages = plan.get("stages") or []
    if not stages:
        return None
    stage = stages[min(max(stage_i, 0), len(stages) - 1)]
    code = stage.get("part") or part_of_stage(stage.get("type")) or PARTS[0]
    return {"code": code, "index": PARTS.index(code) + 1, "total": len(PARTS)}


# ---------------------------------------------------------------- тексты контента


def word_id(i: int) -> str:
    return f"kw-{i + 1}"


def word_index(wid: str) -> int | None:
    m = re.fullmatch(r"kw-(\d{1,3})", wid or "")
    return int(m.group(1)) - 1 if m else None


def gloss(entry: dict[str, Any], locale: str) -> str:
    g = entry.get("gloss") or {}
    return str(g.get(locale) or g.get("ru") or "")


# Названия букв для озвучки (ревью M9-2): синтез (piper / espeak) читает одиночное «A» как артикль, поэтому ключевое
# «слово» из одних букв («A, E, I, O, U», «T-O-M») озвучивается названиями букв
LETTER_NAMES: dict[str, str] = {
    "A": "ay", "B": "bee", "C": "see", "D": "dee", "E": "ee", "F": "ef", "G": "jee", "H": "aitch", "I": "eye",
    "J": "jay", "K": "kay", "L": "el", "M": "em", "N": "en", "O": "oh", "P": "pee", "Q": "cue", "R": "ar", "S": "ess",
    "T": "tee", "U": "you", "V": "vee", "W": "double you", "X": "ex", "Y": "why", "Z": "zed",
}
_LETTERS_ONLY = re.compile(r"^[A-Z](?:\s*[,\-–—]\s*[A-Z])+[.!?…]*$")


def speech_text(en: str) -> str:
    """Что озвучить: без многоточий-заполнителей («My name is …»), варианты через запятую («Goodbye! / Bye!»);
    буквы по одной («A, E, I», «T-O-M») — названиями букв («ay, ee, eye»)."""
    text = _ELLIPSIS.sub(" ", en).replace(" / ", ", ").replace("/", ", ")
    text = " ".join(text.split()).strip(" ,")
    if _LETTERS_ONLY.match(text):
        return ", ".join(LETTER_NAMES[c] for c in text if c in LETTER_NAMES)
    return text[:400] if _LATIN.search(text) else en[:400]


def word_forms(en: str) -> list[str]:
    """Формы ключевого слова для поиска в примере: альтернативы через «/», без многоточий и краевой пунктуации."""
    out = []
    for part in en.split("/"):
        form = _EDGE.sub("", _ELLIPSIS.sub(" ", part)).strip()
        form = " ".join(form.split())
        if len(form) >= 2 and _LATIN.search(form) and form not in out:
            out.append(form)
    return out


def find_keyword(example_en: str, key_words: list[dict[str, Any]]) -> tuple[int, int, int] | None:
    """Ключевое слово урока в примере (без учёта регистра, по границе слова): (индекс слова, начало, конец);
    из нескольких — самая длинная форма."""
    best: tuple[int, int, int] | None = None
    for i, kw in enumerate(key_words):
        for form in word_forms(str(kw.get("en") or "")):
            m = re.search(r"(?<![A-Za-z'’])" + re.escape(form) + r"(?![A-Za-z'’])", example_en, flags=re.IGNORECASE)
            if m and (best is None or (m.end() - m.start()) > (best[2] - best[1])):
                best = (i, m.start(), m.end())
    return best


def tokens(example_en: str) -> list[str]:
    return example_en.split()


def sentences(text: str) -> list[str]:
    """Предложения текста: граница — . ! ? … и пробел перед заглавной буквой или кавычкой, но не внутри скобок
    (английские примеры в объяснении: «(I'm afraid I can't. I have …)»)."""
    out: list[str] = []
    for piece in _SENTENCE_END.split(" ".join(text.split())):
        if out and out[-1].count("(") > out[-1].count(")"):
            out[-1] = f"{out[-1]} {piece}"
        elif piece.strip():
            out.append(piece)
    return out


def tip_text(instructions: Localized) -> Localized:
    """Первые ≤ 2 предложения инструкции этапа explanation (на каждом языке отдельно)."""
    return {lang: " ".join(sentences(str((instructions or {}).get(lang) or ""))[:TIP_SENTENCES])
            for lang in ("ru", "uz")}


def explanation_instructions(lesson: dict[str, Any]) -> Localized:
    stage = next((x for x in lesson.get("stages") or [] if x.get("type") == "explanation"), None)
    return dict((stage or {}).get("instructions") or loc("", ""))


def groups(n: int) -> list[list[int]]:
    """Группы по 3–4 слова в порядке урока (10 → 4+3+3, 8 → 4+4, 5 → 3+2)."""
    if n <= 0:
        return []
    count = -(-n // GROUP_MAX)
    base, extra = divmod(n, count)
    out, start = [], 0
    for g in range(count):
        size = base + (1 if g < extra else 0)
        out.append(list(range(start, start + size)))
        start += size
    return out


# ---------------------------------------------------------------- сборка плана (§2.1)


def words_units(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    words = lesson.get("key_words") or []
    gs = groups(len(words))
    units: list[dict[str, Any]] = []
    n = 0
    for g, members in enumerate(gs):
        units.append({"t": "word_intro", "group": g, "groups": len(gs), "words": members})
        for i in members:
            units.append({"t": "practice", "kind": WORD_KINDS[n % len(WORD_KINDS)], "word": i, "group": g,
                          "part": "words"})
            n += 1
    if len(words) >= PAIRS_MIN:  # < 4 слов — пары по всем, что есть (≥ 3); меньше — без пар
        units.append({"t": "practice", "kind": "match_pairs", "words": list(range(len(words))), "part": "words"})
    units.append({"t": "requeue", "part": "words"})
    units.append({"t": "part_done", "part": "words"})
    return units


_PHRASE_SPLIT = re.compile(r"(?<=[.!?])\s+(?:—\s+)?|\s+—\s+")


def assemble_source(example: dict[str, Any]) -> tuple[str, Localized] | None:
    """Фраза для сборки: пример целиком (3–12 слов) или, если он длиннее, его первое предложение с первым
    предложением перевода (когда число предложений в примере и переводах совпадает) — запасной вариант R1."""
    en = " ".join(str(example.get("en") or "").split())
    g = dict(example.get("gloss") or {})
    if ASSEMBLE_MIN <= len(tokens(en)) <= ASSEMBLE_MAX:
        return en, g
    parts = [p for p in _PHRASE_SPLIT.split(en) if p.strip()]
    glosses = {lang: [p for p in _PHRASE_SPLIT.split(" ".join(str(g.get(lang) or "").split())) if p.strip()]
               for lang in ("ru", "uz")}
    if len(parts) > 1 and all(len(v) == len(parts) for v in glosses.values()) \
            and ASSEMBLE_MIN <= len(tokens(parts[0])) <= ASSEMBLE_MAX:
        return parts[0], {lang: v[0] for lang, v in glosses.items()}
    return None


def _assemble_ok(example: dict[str, Any]) -> bool:
    return assemble_source(example) is not None


def phrases_units(lesson: dict[str, Any], seed: str) -> list[dict[str, Any]]:
    """tip → по примерам (до 4) попеременно assemble и gap_fill (нет ключевого слова в примере — сборка, длинная фраза
    — пропуск слова) → meaning_choice по фразе; нет примеров — tip и meaning_choice по ключевым словам."""
    words = lesson.get("key_words") or []
    examples = lesson.get("examples") or []
    units: list[dict[str, Any]] = [{"t": "tip"}]
    for j, ex in enumerate(examples[:EXAMPLES_MAX]):
        en = str(ex.get("en") or "")
        found = find_keyword(en, words) if len(words) >= 2 else None
        want = "assemble" if j % 2 == 0 else "gap_fill"
        if want == "gap_fill" and found is None:
            want = "assemble"
        if want == "assemble" and not _assemble_ok(ex):
            want = "gap_fill" if found is not None else ""
        if want == "assemble":
            units.append({"t": "practice", "kind": "assemble", "example": j, "part": "phrases"})
        elif want == "gap_fill" and found is not None:
            units.append({"t": "practice", "kind": "gap_fill", "example": j, "word": found[0], "part": "phrases"})
    if examples:
        units.append({"t": "practice", "kind": "meaning_choice", "example": len(examples) - 1, "part": "phrases"})
    elif len(words) >= 2:
        chosen = seeded_order(seed, "phrases:words", list(range(len(words))), key=str)[:NO_EXAMPLE_WORDS]
        units += [{"t": "practice", "kind": "meaning_choice", "word": i, "part": "phrases"} for i in chosen]
    units.append({"t": "requeue", "part": "phrases"})
    units.append({"t": "part_done", "part": "phrases"})
    return units


def build_plan(lesson: dict[str, Any], *, seed: str, retrieval: list[dict[str, Any]], has_scenario: bool,
               assessment: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Этапы короткого урока (поле part — часть урока). retrieval — 0–2 задания повторения (правила спринта 4)."""
    return [
        {"type": "retrieval", "part": "words",
         "units": [u for u in retrieval if u.get("t") != "notice"][:RETRIEVAL_MAX]},
        {"type": "words", "part": "words", "units": words_units(lesson)},
        {"type": "phrases", "part": "phrases", "units": phrases_units(lesson, seed)},
        {"type": "roleplay", "part": "dialogue", "units": [{"t": "roleplay"}] if has_scenario else []},
        {"type": "assessment", "part": "dialogue", "units": assessment},
        {"type": "summary", "part": "dialogue", "units": [{"t": "done"}]},
    ]


def _minutes(seconds: int) -> int:
    return max(1, int(seconds / 60 + 0.5))


def parts_minutes(lesson: dict[str, Any], scenario: dict[str, Any] | None) -> list[dict[str, Any]]:
    """LessonCard.parts: оценка по числу шагов (20 с — учебное задание, 30 с — знакомство и подсказка, 40 с — сборка и
    реплика, 30 с — контрольное задание), округление до минуты."""
    words = 0
    for u in words_units(lesson):
        if u["t"] == "word_intro":
            words += SECONDS_INTRO
        elif u["t"] == "practice":
            words += SECONDS_PRACTICE
    phrases = 0
    for u in phrases_units(lesson, ""):
        if u["t"] == "tip":
            phrases += SECONDS_INTRO
        elif u["t"] == "practice":
            phrases += SECONDS_ASSEMBLE if u["kind"] == "assemble" else SECONDS_PRACTICE
    replies = distance_to_end(scenario, str(scenario["start_node"])) if scenario else 0
    dialogue = replies * SECONDS_REPLY + len(lesson.get("control_items") or []) * SECONDS_CONTROL
    return [{"part": "words", "minutes": _minutes(words)}, {"part": "phrases", "minutes": _minutes(phrases)},
            {"part": "dialogue", "minutes": _minutes(dialogue)}]


# ---------------------------------------------------------------- шаги частей


def intro_payload(lesson: dict[str, Any], unit: dict[str, Any]) -> dict[str, Any]:
    words = lesson.get("key_words") or []
    return {"group": int(unit["group"]) + 1, "groups": int(unit["groups"]),
            "words": [{"word_id": word_id(i), "en": str(words[i]["en"]), "gloss": dict(words[i]["gloss"]),
                       "example_en": str(words[i].get("example_en") or ""), "example_gloss": None,
                       "speech_text": speech_text(str(words[i]["en"]))} for i in unit["words"]]}


def tip_payload(lesson: dict[str, Any], can_simplify: bool) -> dict[str, Any]:
    return {"text": tip_text(explanation_instructions(lesson)),
            "examples": [{"en": str(e["en"]), "gloss": dict(e["gloss"])} for e in (lesson.get("examples") or [])[:2]],
            "can_simplify": can_simplify}


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def _choice(seed: str, salt: str, correct: str, pool: list[str], count: int) -> tuple[list[str], int]:
    """Варианты: верный + отвлекающие из pool (уникальные без учёта регистра), перемешаны по seed."""
    seen = {_norm(correct)}
    others: list[str] = []
    for x in seeded_order(seed, f"{salt}:pool", pool, key=str):
        if x.strip() and _norm(x) not in seen:
            seen.add(_norm(x))
            others.append(x)
        if len(others) >= count - 1:
            break
    options = seeded_order(seed, f"{salt}:options", [correct, *others], key=str)
    return options, options.index(correct)


def _first(text: str) -> str:
    return (text.strip() or "?")[0]


def _prefix(correct: str, options: list[str]) -> str:
    """Начало верного варианта, которого нет у остальных вариантов задания (ревью F9-9: «t» не различает two / ten /
    three — подсказка «thr»). Всё слово не раскрывается: не различить короче слова — первая буква, как раньше."""
    c = correct.strip()
    others = [o.strip().casefold() for o in options if _norm(o) != _norm(c)]
    for k in range(1, len(c)):
        if not any(o.startswith(c[:k].casefold()) for o in others):
            return c[:k]
    return _first(c)


def _match_case(form: str, like: str) -> str:
    """Регистр первой буквы варианта пропуска — как у пропущенного слова (иначе вариант угадывается по регистру)."""
    if not form or not like:
        return form
    if like[0].islower() and not re.match(r"^I(\b|')", form):
        return form[0].lower() + form[1:]
    if like[0].isupper():
        return form[0].upper() + form[1:]
    return form


def make_item(lesson: dict[str, Any], unit: dict[str, Any], *, seed: str, salt: str, locale: str, easy: bool,
              repeat: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """Учебное задание → (StepItem для ученика без ключа, ref с ключом). salt — номер шага (повтор слова получает
    другие варианты)."""
    words = lesson.get("key_words") or []
    examples = lesson.get("examples") or []
    kind = str(unit["kind"])
    count = EASY_OPTIONS if easy else OPTIONS
    base_ref: dict[str, Any] = {"src": "practice", "kind": kind, "part": unit.get("part") or "words",
                                "group": unit.get("group"), "repeat": repeat, "easy": easy}
    extra: dict[str, Any] = {**ITEM_DEFAULTS, "easy": easy, "practice": True}
    salt = f"{kind}:{salt}"
    if kind in WORD_KINDS and unit.get("word") is not None:
        i = int(unit["word"])
        w = words[i]
        en, g_ru, g_uz = str(w["en"]), gloss(w, "ru"), gloss(w, "uz")
        ref = {**base_ref, "word": i, "word_id": word_id(i)}
        if kind == "meaning_choice":
            options, correct = _choice(seed, salt, gloss(w, locale), [gloss(x, locale) for x in words], count)
            view = item_view(f"mc-{word_id(i)}", "meaning_choice", MEANING_INSTRUCTION, en, options)
            hint = loc(f"Перевод начинается на «{_first(g_ru)}».", f"Tarjima «{_first(g_uz)}» harfi bilan boshlanadi.")
        else:
            options, correct = _choice(seed, salt, en, [str(x["en"]) for x in words], count)
            if kind == "en_choice":
                view = item_view(f"ec-{word_id(i)}", "en_choice",
                                 loc(f"Как сказать по-английски: «{g_ru}»?", f"Inglizcha qanday aytiladi: «{g_uz}»?"),
                                 "", options)
                head = _prefix(en, options)
                hint = loc(f"Слово начинается на «{head}».", f"Soʻz «{head}» bilan boshlanadi.")
            else:
                view = item_view(f"lc-{word_id(i)}", "listen_choice", LISTEN_INSTRUCTION, "", options)
                extra["speech_text"] = speech_text(en)
                hint = loc(f"Перевод: «{g_ru}».", f"Tarjimasi: «{g_uz}».")
        ref["correct"] = correct
        extra["auto_hint"] = hint if easy else None
        return {**view, **extra}, ref
    if kind == "meaning_choice" and unit.get("example") is not None:  # значение фразы
        j = int(unit["example"])
        ex = examples[j]
        pool = [gloss(x, locale) for x in examples] + [gloss(x, locale) for x in words]
        options, correct = _choice(seed, salt, gloss(ex, locale), pool, count)
        view = item_view(f"pm-ex-{j + 1}", "meaning_choice", MEANING_INSTRUCTION, str(ex["en"]), options)
        first_ru, first_uz = (gloss(ex, "ru").split() or ["?"])[0], (gloss(ex, "uz").split() or ["?"])[0]
        extra["auto_hint"] = loc(f"Перевод начинается со слова «{first_ru}».",
                                 f"Tarjima «{first_uz}» soʻzi bilan boshlanadi.") if easy else None
        found = find_keyword(str(ex["en"]), words)
        return {**view, **extra}, {**base_ref, "example": j, "correct": correct,
                                   "word": found[0] if found else None,
                                   "word_id": word_id(found[0]) if found else None}
    if kind == "match_pairs":
        chosen = seeded_order(seed, "pairs:words", list(unit.get("words") or []), key=str)
        chosen = chosen[:PAIRS_EASY_MAX if easy else PAIRS_MAX]
        left = seeded_order(seed, f"{salt}:left", chosen, key=str)
        right = seeded_order(seed, f"{salt}:right", chosen, key=str)
        if len(right) > 1 and right == left:
            right = right[1:] + right[:1]
        view = item_view("mp-1", "match_pairs", PAIRS_INSTRUCTION, "", [])
        extra["pairs"] = {"left": [str(words[i]["en"]) for i in left],
                          "right": [gloss(words[i], locale) for i in right]}
        w0 = words[left[0]]
        extra["auto_hint"] = loc(f"Первая пара: {w0['en']} — {gloss(w0, 'ru')}.",
                                 f"Birinchi juftlik: {w0['en']} — {gloss(w0, 'uz')}.") if easy else None
        return {**view, **extra}, {**base_ref, "left_words": left, "right_words": right}
    if kind == "assemble":
        j = int(unit["example"])
        source = assemble_source(examples[j])
        assert source is not None
        ex = {"en": source[0], "gloss": source[1]}
        key = tokens(str(ex["en"]))
        shown = [t for _, t in seeded_order(seed, f"{salt}:order", list(enumerate(key)), key=lambda p: str(p[0]))]
        if len(shown) > 1 and shown == key:
            shown = shown[1:] + shown[:1]
        view = item_view(f"as-ex-{j + 1}", "assemble",
                         loc(f"Соберите фразу: «{gloss(ex, 'ru')}»", f"Iborani tuzing: «{gloss(ex, 'uz')}»"), "", shown)
        extra["auto_hint"] = loc(f"Фраза начинается со слова «{key[0]}».",
                                 f"Ibora «{key[0]}» soʻzi bilan boshlanadi.") if easy else None
        found = find_keyword(str(ex["en"]), words)
        return {**view, **extra}, {**base_ref, "example": j, "tokens": key,
                                   "word": found[0] if found else None,
                                   "word_id": word_id(found[0]) if found else None}
    if kind == "gap_fill":
        j = int(unit["example"])
        ex = examples[j]
        en = str(ex["en"])
        found = find_keyword(en, words)
        assert found is not None
        i, start, end = found
        answer = en[start:end]
        pool = [_match_case(f, answer) for k, x in enumerate(words) if k != i for f in word_forms(str(x["en"]))[:1]]
        options, correct = _choice(seed, salt, answer, pool, count)
        view = item_view(f"gf-ex-{j + 1}", "gap_fill", GAP_INSTRUCTION, f"{en[:start]}___{en[end:]}", options)
        extra["auto_hint"] = loc(f"Перевод фразы: «{gloss(ex, 'ru')}».",
                                 f"Iboraning tarjimasi: «{gloss(ex, 'uz')}».") if easy else None
        return {**view, **extra}, {**base_ref, "example": j, "word": i, "word_id": word_id(i), "correct": correct,
                                   "answer": answer}
    raise ValueError(f"unknown practice unit {kind}")


# ---------------------------------------------------------------- ответы, проверка, подсказки


def validate(view: dict[str, Any], answer: Any, pairs: Any, dont_know: bool) -> Any:
    """Ответ на учебное задание (422 ANSWER_INVALID): индекс | слова по порядку | индекс или строка пропуска | пары."""
    kind = view["item_type"]
    options = list(view.get("options") or [])
    if dont_know:
        if answer not in (None, "", []) or pairs:
            raise answer_invalid("answer", "При «не знаю» ответ не передаётся")
        return None
    if kind == "match_pairs":
        if answer is not None:
            raise answer_invalid("answer", "Для пар нужен pairs")
        n = len((view.get("pairs") or {}).get("left") or [])
        if not isinstance(pairs, list) or len(pairs) != n:
            raise answer_invalid("pairs", "Соедините все пары")
        flat = [[int(a), int(b)] for a, b in pairs]
        if sorted(a for a, _ in flat) != list(range(n)) or sorted(b for _, b in flat) != list(range(n)):
            raise answer_invalid("pairs", "Каждое слово — ровно в одной паре")
        return flat
    if pairs is not None:
        raise answer_invalid("pairs", "Пары — только для задания «Соедините пары»")
    if kind == "assemble":
        if not isinstance(answer, list) or not all(isinstance(a, str) for a in answer) \
                or sorted(answer) != sorted(options):
            raise answer_invalid("answer", "Расставьте все слова по порядку")
        return list(answer)
    if kind == "gap_fill":
        if isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer < len(options):
            return answer
        if isinstance(answer, str) and answer.strip() and len(answer) <= 100:
            return answer.strip()
        raise answer_invalid("answer", "Выберите слово")
    if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < len(options):
        raise answer_invalid("answer", "Выберите один из вариантов")
    return answer


def grade(view: dict[str, Any], ref: dict[str, Any], lesson: dict[str, Any], locale: str,
          value: Any) -> tuple[bool, str | None, list[int]]:
    """→ (верно, верный ответ текстом для ошибки, слова с ошибкой — индексы ключевых слов)."""
    kind = ref["kind"]
    words = lesson.get("key_words") or []
    options = list(view.get("options") or [])
    word = ref.get("word")
    own = [int(word)] if isinstance(word, int) else []
    if value is None:  # «не знаю»
        right = _right_text(view, ref, words, locale, list(ref.get("left_words") or []))
        return False, right, own if kind != "match_pairs" else list(ref.get("left_words") or [])
    if kind == "match_pairs":
        left, right_w = list(ref["left_words"]), list(ref["right_words"])
        wrong = [left[a] for a, b in value if _norm(gloss(words[left[a]], locale)) != _norm(gloss(words[right_w[b]],
                                                                                                    locale))]
        return not wrong, (None if not wrong else _right_text(view, ref, words, locale, wrong)), wrong
    if kind == "assemble":
        ok = list(value) == list(ref["tokens"])
        return ok, None if ok else " ".join(ref["tokens"]), [] if ok else own
    if kind == "gap_fill":
        text = options[value] if isinstance(value, int) else str(value)
        ok = normalize_gap(text) == normalize_gap(str(ref["answer"]))
        return ok, None if ok else str(ref["answer"]), [] if ok else own
    ok = value == int(ref["correct"])
    return ok, None if ok else options[int(ref["correct"])], [] if ok else own


def _right_text(view: dict[str, Any], ref: dict[str, Any], words: list[dict[str, Any]], locale: str,
                wrong: list[int]) -> str | None:
    kind = ref["kind"]
    if kind == "match_pairs":
        return "; ".join(f"{words[i]['en']} — {gloss(words[i], locale)}" for i in wrong) or None
    if kind == "assemble":
        return " ".join(ref["tokens"])
    if kind == "gap_fill":
        return str(ref["answer"])
    options = list(view.get("options") or [])
    return options[int(ref["correct"])] if 0 <= int(ref["correct"]) < len(options) else None


def hint(lesson: dict[str, Any], ref: dict[str, Any], n: int) -> Localized:
    """Подсказка ученика к учебному заданию (отмечается; лёгкий режим показывает свою auto_hint сразу)."""
    words = lesson.get("key_words") or []
    examples = lesson.get("examples") or []
    kind = ref["kind"]
    if kind == "match_pairs":
        left = list(ref["left_words"])
        w = words[left[min(n, len(left)) - 1]]
        return loc(f"Пара: {w['en']} — {gloss(w, 'ru')}.", f"Juftlik: {w['en']} — {gloss(w, 'uz')}.")
    if kind == "assemble":
        first = " ".join(list(ref["tokens"])[:max(1, min(n, 2))])
        return loc(f"Фраза начинается так: «{first}».", f"Ibora shunday boshlanadi: «{first}».")
    if kind == "gap_fill":
        letter = _first(str(ref["answer"]))
        return loc(f"Слово начинается на «{letter}».", f"Soʻz «{letter}» harfi bilan boshlanadi.")
    if ref.get("example") is not None and isinstance(ref.get("word"), int):
        w = words[int(ref["word"])]
        return loc(f"Ключевое слово: {w['en']} — «{gloss(w, 'ru')}».",
                   f"Kalit soʻz: {w['en']} — «{gloss(w, 'uz')}».")
    if ref.get("example") is not None:
        ex = examples[int(ref["example"])]
        return loc(f"Перевод начинается со слова «{(gloss(ex, 'ru').split() or ['?'])[0]}».",
                   f"Tarjima «{(gloss(ex, 'uz').split() or ['?'])[0]}» soʻzi bilan boshlanadi.")
    w = words[int(ref["word"])]
    return loc(f"Пример: {w.get('example_en') or w['en']}", f"Misol: {w.get('example_en') or w['en']}")


# ---------------------------------------------------------------- подстройка (§2.2)


def on_result(adapt: dict[str, Any], *, step_id: str, ref: dict[str, Any], correct: bool, hinted: bool,
              wrong_words: list[int], stage: str) -> dict[str, Any]:
    """Счётчики после ответа на задание частей 1–2 (учебное или повторение): лёгкий режим, повтор слов, пропуск."""
    a = {**adapt}
    if correct:
        a["err"] = 0
        a["ok"] = int(a["ok"]) + 1
        a["clean"] = 0 if hinted else int(a["clean"]) + 1
        if a["easy"] and not a["forced"] and a["ok"] >= EASY_OFF_CORRECT:
            a["easy"] = False
        if stage == "words" and a["clean"] >= MASTERED_STREAK and ref.get("src") == "practice" \
                and ref.get("group") is not None and ref.get("kind") in WORD_KINDS:
            a["skip_group"] = ref["group"]
    else:
        a["err"] = int(a["err"]) + 1
        a["ok"] = 0
        a["clean"] = 0
        if not a["easy"] and a["err"] >= EASY_ON_ERRORS:
            a["easy"] = True
            a["easy_since"] = step_id
        if ref.get("src") == "practice" and not ref.get("repeat"):
            requeue = list(a["requeue"])
            rq_kind = dict(a["rq_kind"])
            for i in wrong_words:
                wid = word_id(i)
                if wid not in requeue and wid not in a["repeated"]:
                    requeue.append(wid)
                    rq_kind[wid] = {"part": ref.get("part") or "words",
                                    "kind": "en_choice" if ref.get("kind") == "meaning_choice" else "meaning_choice"}
            a["requeue"], a["rq_kind"] = requeue, rq_kind
    return a


def pending_requeue(adapt: dict[str, Any], part: str) -> list[str]:
    return [w for w in adapt["requeue"] if (adapt["rq_kind"].get(w) or {}).get("part", "words") == part]


def should_skip(adapt: dict[str, Any], unit: dict[str, Any]) -> bool:
    return (unit.get("t") == "practice" and unit.get("kind") in WORD_KINDS and unit.get("group") is not None
            and adapt.get("skip_group") is not None and int(unit["group"]) == int(adapt["skip_group"]))
