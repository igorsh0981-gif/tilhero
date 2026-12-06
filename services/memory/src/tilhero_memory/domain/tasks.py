"""Задания «Повторения дня» (INTERNAL_API §1.3): тип по стадии карточки, содержимое (без ключа) и ключ, проверка
ответа и оценка — правила, не ИИ (скилл spaced_repetition_coach). Вариант детерминирован: seed = session_id + card_id.

| Ответ | Оценка |
|---|---|
| неверно, «Не помню» (раскрытие) или пропуск | again |
| верно выбором (meaning_choice, listen_choice) | hard — выбор не равен воспроизведению |
| верно вводом / сборкой с подсказкой «первая буква», или почти верно (опечатка) | hard |
| верно вводом / сборкой без подсказки | good |
`easy` не ставится никогда.

Спринт 10 (К8, INTERNAL_API спринта 10 §4): у китайского — только задания с выбором (`domain/zh.py`): знакомство →
узнавание (meaning_choice, listen_choice — оценка hard, как у английского) → «воспроизведение» выбором (hanzi_choice —
иероглифы по переводу, pinyin_choice — пиньинь по иероглифам; верно без раскрытия — good: у китайского это высшая
ступень задания). В содержимом задания китайского — `lang: "zh"`, пиньинь (`prompt.pinyin`, `prompt.example_pinyin`,
`options_pinyin`); у английского содержимое не меняется.

Спринт 11 (К4, К7, INTERNAL_API спринта 11 §5.2): узбекский — задания английского пути (знакомство → узнавание →
typed / cloze с вводом; ошибки — error_fix / typed), в содержимом и ключе — `lang: "uz"`. Узнавание на слух
(listen_choice) — только если у пары голос server (`listen`, фиксируется при старте сессии); иначе — meaning_choice.
Сравнение ввода, пропуск в cloze и подсказка «первая буква» — по правилам узбекского (`domain/normalize.py`:
uz_key, «почти» при пропущенном апострофе; первая буква — oʻ, gʻ, sh, ch целиком). Объяснения ошибок — справочник
узбекского (`explanations.UZ_ERROR_CODES`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

from tilhero_common import uz as uzt
from tilhero_memory.domain import explanations, zh
from tilhero_memory.domain.common import digest, seeded_order, seeded_pick
from tilhero_memory.domain.normalize import (
    card_key,
    check_gap,
    check_order,
    compare,
    letters_of,
    locate,
    normalize,
    split_alternatives,
    ws,
)
from tilhero_memory.models import Card

CHOICE_TASKS: Final = frozenset({"meaning_choice", "listen_choice"})
# спринт 10: «воспроизведение» китайского выбором
ZH_CHOICE_TASKS: Final = frozenset({"hanzi_choice", "pinyin_choice"})
ZH_TASKS: Final = frozenset({"intro", "meaning_choice", "listen_choice", *ZH_CHOICE_TASKS})
TEXT_TASKS: Final = frozenset({"typed", "cloze", "error_fix"})
GRADED_CARD_TASKS: Final = frozenset({"meaning_choice", "listen_choice", "typed", "cloze", "assemble", "error_fix",
                                      *ZH_CHOICE_TASKS})
ANSWER_MODE: Final = {"meaning_choice": "choice", "listen_choice": "listen", "typed": "typed", "cloze": "typed",
                      "error_fix": "typed", "assemble": "assemble", "intro": "manual", "hanzi_choice": "choice",
                      "pinyin_choice": "choice"}
EN: Final = "en"
UZ: Final = "uz"
# спринт 11: буквы узбекского алфавита из двух знаков — подсказка «первая буква» показывает их целиком
UZ_DIGRAPHS: Final = ("sh", "ch")
MAX_OPTIONS: Final = 4
CHECK_CHOICE: Final = frozenset({"single_choice", "translate_choice"})
MAX_LETTER_TILES: Final = 12
RECOGNITION_STABILITY: Final = 3.0
GAP: Final = "___"


@dataclass
class Built:
    type: str
    payload: dict[str, Any]  # что показано ученику (без ключа)
    key: dict[str, Any]  # ключ — только у сервиса


def prompt(**fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"text_en": None, "gloss": None, "example_en": None, "example_gap": None,
                            "speech_text": None, "explanation": None, "evidence": None, "instruction": None,
                            "prompt_en": None}
    base.update(fields)
    return base


def _payload(p: dict[str, Any], *, answer_kind: str, hints: list[str], options: list[str] | None = None,
             tiles: list[str] | None = None, check: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"prompt": p, "options": options or [], "tiles": tiles or [], "answer_kind": answer_kind,
            "hints": hints, "check": check}


def zh_production(card: Card, seed: str) -> str:
    """Китайский: «воспроизведение» выбором — пиньинь по иероглифам (если у карточки есть пиньинь) или иероглифы по
    переводу."""
    return "pinyin_choice" if card.pinyin and seeded_pick(seed + ":prod", 2) == 1 else "hanzi_choice"


def card_task_type(card: Card, *, young: bool, seed: str, lang: str = EN, listen: bool = True) -> str:
    """Тип задания по стадии: new → intro; learning / review с S < 3 → узнавание; review с S ≥ 3 → воспроизведение
    (дети 6–9 — сборка); карточка ошибки → error_fix (цитата стёрта — typed по исправлению с объяснением).
    Спринт 10: китайский — только выбор (воспроизведение — hanzi_choice / pinyin_choice). Спринт 11: listen=False (у
    пары нет голоса server, К7) — узнавание только переводом (meaning_choice)."""
    if lang == zh.ZH:
        if card.fsrs_state == "new":
            return "intro"
        if card.kind == "error" or card.fsrs_state == "learning" or (card.stability or 0) < RECOGNITION_STABILITY:
            return "meaning_choice" if seeded_pick(seed + ":rec", 2) == 0 else "listen_choice"
        return zh_production(card, seed)
    if card.kind == "error":
        if young:
            return "assemble"
        return "error_fix" if (card.error or {}).get("evidence") else "typed"
    if card.fsrs_state == "new":
        return "intro"
    if card.fsrs_state == "learning" or (card.stability or 0) < RECOGNITION_STABILITY:
        return "meaning_choice" if not listen or seeded_pick(seed + ":rec", 2) == 0 else "listen_choice"
    if young:
        if card.kind == "phrase" or 0 < len(letters_of(card.text_en)) <= MAX_LETTER_TILES:
            return "assemble"
        return "meaning_choice"
    if _cloze(card, lang) is not None and seeded_pick(seed + ":prod", 2) == 1:
        return "cloze"
    return "typed"


def from_word_set(card: Card) -> bool:
    return any(isinstance(s, dict) and s.get("kind") == "word_set" for s in card.sources or [])


def _answers(card: Card) -> list[str]:
    base = card.error["correction"] if card.error is not None else card.text_en
    if card.error is None and from_word_set(card):
        # спринт 9: слово набора — ответ только само слово (go), не его формы из словаря курса (went, gone)
        return list(dict.fromkeys([base, *split_alternatives(base)]))
    return list(dict.fromkeys([base, *[a for a in card.answers_en if isinstance(a, str)]]))


def _display(card: Card) -> str:
    return str(card.error["correction"]) if card.error is not None else card.text_en


def _cloze(card: Card, lang: str = EN) -> tuple[str, str] | None:
    """(пример с пропуском, вырезанный фрагмент) — режется исходная строка по найденной позиции; если ответ всё ещё
    виден в примере (повтор слова) — пропуска нет: задание не должно показывать ответ. Спринт 11: узбекский — только
    точное слово (словоформа `kitobni` для `kitob` не ищется — Уточнение 3)."""
    if not card.example_en:
        return None
    sentence = card.example_en
    span = locate(sentence, _answers(card), lang)
    if span is None:
        return None
    fragment = sentence[span[0]:span[1]]
    gapped = sentence[:span[0]] + GAP + sentence[span[1]:]
    if locate(gapped, [fragment], lang) is not None:
        return None
    return gapped, fragment


def _gloss_text(gloss: Any, locale: str) -> str:
    return str(gloss.get(locale) or gloss.get("ru") or "") if isinstance(gloss, dict) else ""


def _options(card: Card, pool: list[dict[str, Any]], seed: str, *, english: bool, locale: str,
             lang: str = EN) -> tuple[list[str], int]:
    """4 варианта: верный + до 3 отвлекающих (варианты карточки — ключевые слова того же урока — и карточки ученика),
    без дублей; порядок — по seed. english — варианты на изучаемом языке (дубли — по ключу карточки языка)."""
    right = card.text_en if english else _gloss_text(card.gloss, locale)

    def key(text: str) -> str:
        return card_key(text, lang) if english else normalize(text)

    seen = {key(right)}
    candidates: list[str] = []
    for d in [*card.distractors, *pool]:
        text = str(d.get("en") or "") if english else _gloss_text(d.get("gloss"), locale)
        n = key(text)
        if text and n and n not in seen:
            seen.add(n)
            candidates.append(text)
    picked = seeded_order(seed + ":distractors", candidates, key=lambda t: t)[:3]
    options = seeded_order(seed + ":options", [right, *picked], key=lambda t: t)
    return options, options.index(right)


def _shuffle_tiles(tiles: list[str], seed: str) -> list[str]:
    """Перемешанные плитки, не совпадающие с правильным порядком (если это возможно)."""
    indexed = list(enumerate(tiles))
    for attempt in range(8):
        order = seeded_order(f"{seed}:tiles:{attempt}", indexed, key=lambda it: f"{it[0]}")
        out = [t for _, t in order]
        if out != tiles or len(set(tiles)) <= 1:
            return out
    return list(reversed(tiles))


def _shuffle_choice(options: list[str], answer: Any, seed: str) -> tuple[list[str], list[int], Any]:
    """Ревью спринта 11 (M11-1): варианты контрольного задания с выбором — в порядке seed задания (верный вариант
    контента почти всегда первый). → (варианты для показа, их номера в контенте, индекс верного среди показанных).
    Ключ задания хранит показанный порядок: проверка и «верный ответ» — по нему."""
    order = [i for i, _ in seeded_order(f"{seed}:choice", list(enumerate(options)), key=lambda it: str(it[0]))]
    shown = [options[i] for i in order]
    valid = isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer < len(options)
    return shown, order, order.index(answer) if valid else answer


def _assemble_target(text: str, phrase: bool) -> list[str]:
    if phrase:
        return [t for t in ws(text).split(" ") if t]
    return letters_of(text)


def _zh_payload(p: dict[str, Any], *, answer_kind: str, hints: list[str], options: list[str] | None = None,
                options_pinyin: list[str] | None = None, check: dict[str, Any] | None = None) -> dict[str, Any]:
    """Содержимое задания китайского: как у английского + lang, пиньинь вариантов (по одному на вариант или [])."""
    return {**_payload(p, answer_kind=answer_kind, hints=hints, options=options, check=check), "lang": zh.ZH,
            "options_pinyin": options_pinyin or []}


def zh_prompt(**fields: Any) -> dict[str, Any]:
    return prompt(**{"pinyin": None, "example_pinyin": None, **fields})


def _zh_candidates(card: Card, pool: list[dict[str, Any]]) -> dict[str, str]:
    """Иероглифы → пиньинь (карточка, варианты урока/набора и карточки ученика той же пары)."""
    out: dict[str, str] = {}
    for d in [{"en": card.text_en, "pinyin": card.pinyin}, *card.distractors, *pool]:
        en, py = d.get("en"), d.get("pinyin")
        if isinstance(en, str) and isinstance(py, str) and py.strip() and normalize(en) not in out:
            out[normalize(en)] = py.strip()
    return out


def _pinyin_options(card: Card, pool: list[dict[str, Any]], seed: str) -> tuple[list[str], int]:
    """Верный пиньинь + до 2 тоновых вариантов + пиньинь других слов (всего ≤ 4), без дублей; порядок — по seed."""
    right = str(card.pinyin or "").strip()
    seen = {zh.norm_pinyin(right)}
    tones = seeded_order(seed + ":tones", zh.tone_variants(right), key=lambda t: t)[:2]
    others: list[str] = []
    for py in _zh_candidates(card, pool).values():
        n = zh.norm_pinyin(py)
        if n not in seen:
            seen.add(n)
            others.append(py)
    picked: list[str] = []
    for t in tones:
        if zh.norm_pinyin(t) not in {zh.norm_pinyin(x) for x in picked}:
            picked.append(t)
    picked += [o for o in seeded_order(seed + ":distractors", others, key=lambda t: t)
               if zh.norm_pinyin(o) not in {zh.norm_pinyin(x) for x in picked}]
    options = seeded_order(seed + ":options", [right, *picked[:MAX_OPTIONS - 1]], key=lambda t: t)
    return options, options.index(right)


def build_zh_task(card: Card, task_type: str, *, seed: str, locale: str, pool: list[dict[str, Any]]) -> Built:
    """Задания китайского (только выбор). Ключ — у сервиса; иероглифы ответа в задании на слух — стимул (как у
    английского listen_choice)."""
    gloss = dict(card.gloss)
    reveal_only = ["reveal"]
    if task_type == "intro":
        p = zh_prompt(text_en=card.text_en, pinyin=card.pinyin, gloss=gloss, example_en=card.example_en,
                      example_pinyin=card.example_pinyin)
        return Built(task_type, _zh_payload(p, answer_kind="none", hints=[]), {"lang": zh.ZH})
    if task_type == "pinyin_choice" and card.pinyin:
        options, correct = _pinyin_options(card, pool, seed)
        return Built(task_type, _zh_payload(zh_prompt(text_en=card.text_en), answer_kind="choice", hints=reveal_only,
                                            options=options),
                     {"correct": correct, "display": options[correct], "lang": zh.ZH})
    if task_type == "meaning_choice":
        options, correct = _options(card, pool, seed, english=False, locale=locale)
        p = zh_prompt(text_en=card.text_en, pinyin=card.pinyin)
        return Built(task_type, _zh_payload(p, answer_kind="choice", hints=reveal_only, options=options),
                     {"correct": correct, "display": options[correct], "lang": zh.ZH})
    # listen_choice — иероглифы на слух (варианты с пиньинем); hanzi_choice — иероглифы по переводу (без пиньиня
    # вариантов: иначе это сопоставление пиньиня); pinyin_choice без пиньиня у карточки — тоже hanzi_choice
    typ = "listen_choice" if task_type == "listen_choice" else "hanzi_choice"
    options, correct = _options(card, pool, seed, english=True, locale=locale)
    if typ == "listen_choice":
        by_text = _zh_candidates(card, pool)
        p = zh_prompt(speech_text=card.text_en)
        payload = _zh_payload(p, answer_kind="choice", hints=reveal_only, options=options,
                              options_pinyin=[by_text.get(normalize(o), "") for o in options])
    else:
        payload = _zh_payload(zh_prompt(gloss=gloss, pinyin=card.pinyin), answer_kind="choice", hints=reveal_only,
                              options=options)
    return Built(typ, payload, {"correct": correct, "display": options[correct], "lang": zh.ZH})


def _tagged(b: Built, lang: str) -> Built:
    """Спринт 11: задание не-английского языка общего пути (uz) — `lang` в содержимом и ключе (сравнение ответа,
    подсказка, голос задания); у английского содержимое и ключ не меняются."""
    if lang != EN:
        b.payload["lang"] = lang
        b.key["lang"] = lang
    return b


def build_card_task(card: Card, task_type: str, *, seed: str, locale: str, pool: list[dict[str, Any]],
                    lang: str = EN) -> Built:
    if lang == zh.ZH:
        return build_zh_task(card, task_type if task_type in ZH_TASKS else "hanzi_choice", seed=seed, locale=locale,
                             pool=pool)
    return _tagged(_build_card_task(card, task_type, seed=seed, locale=locale, pool=pool, lang=lang), lang)


def _build_card_task(card: Card, task_type: str, *, seed: str, locale: str, pool: list[dict[str, Any]],
                     lang: str) -> Built:
    gloss = dict(card.gloss)
    reveal_only = ["reveal"]
    full = ["first_letter", "reveal"]
    if task_type == "intro":
        return Built(task_type, _payload(prompt(text_en=card.text_en, gloss=gloss, example_en=card.example_en),
                                         answer_kind="none", hints=[]), {})
    if task_type in CHOICE_TASKS:
        english = task_type == "listen_choice"
        options, correct = _options(card, pool, seed, english=english, locale=locale, lang=lang)
        p = prompt(speech_text=card.text_en) if english else prompt(text_en=card.text_en)
        return Built(task_type, _payload(p, answer_kind="choice", hints=reveal_only, options=options),
                     {"correct": correct, "display": options[correct]})
    if task_type == "assemble":
        text = _display(card)
        phrase = card.kind != "word" or len(letters_of(text)) > MAX_LETTER_TILES or len(text.split()) > 1
        target = _assemble_target(text, phrase)
        tiles = _shuffle_tiles(target, seed)
        p = prompt(gloss=gloss if card.kind != "error" else None,
                   explanation=explanations.explanation(card.error_code, lang) if card.kind == "error" else None)
        return Built(task_type, _payload(p, answer_kind="order", hints=full, tiles=tiles),
                     {"target": target, "display": text, "unit": "word" if phrase else "letter"})
    if task_type == "error_fix":
        # цитата ученика в задании не хранится (стирается через 90 дней в карточке) — подставляется при выдаче
        p = prompt(explanation=explanations.explanation(card.error_code, lang))
        return Built(task_type, _payload(p, answer_kind="text", hints=full),
                     {"answers": _answers(card), "display": _display(card)})
    cloze = _cloze(card, lang) if card.kind != "error" else None
    if task_type == "cloze" and cloze is not None:
        gapped, fragment = cloze
        p = prompt(example_gap=gapped, gloss=gloss)
        return Built(task_type, _payload(p, answer_kind="text", hints=full),
                     {"answers": list(dict.fromkeys([fragment, *_answers(card)])), "display": fragment})
    # typed (cloze без найденного пропуска — тоже typed)
    if card.kind == "error":
        p = prompt(gloss=gloss, explanation=explanations.explanation(card.error_code, lang))
    else:
        p = prompt(gloss=gloss, example_gap=cloze[0] if cloze else None)
    return Built("typed", _payload(p, answer_kind="text", hints=full),
                 {"answers": _answers(card), "display": _display(card)})


def build_check_task(item: dict[str, Any], *, check_id: str, skill_title: dict[str, str] | None, position: int,
                     of: int, seed: str, lang: str = EN) -> Built:
    """Контрольное задание урока без подсказок; верный ответ — только в конце блока проверки. Спринт 10: у китайского
    — пиньинь задания и вариантов (ControlItem.prompt_pinyin / options_pinyin), сборка — без пробелов. Спринт 11:
    узбекский — как английский (все виды заданий, К4), gap_fill — по ключу uz_key (`lang` в ключе). Ревью спринта 11
    (M11-1): варианты выбора (и их пиньинь) — в порядке seed задания, в ключе — показанные варианты и индекс верного
    среди них (задания, выданные до выкладки, проверяются своим ключом — как были показаны)."""
    if lang != zh.ZH:
        return _tagged(_build_check_task(item, check_id=check_id, skill_title=skill_title, position=position,
                                         of=of, seed=seed, lang=lang), lang)
    return _build_check_task(item, check_id=check_id, skill_title=skill_title, position=position, of=of, seed=seed,
                             lang=lang)


def _build_check_task(item: dict[str, Any], *, check_id: str, skill_title: dict[str, str] | None, position: int,
                      of: int, seed: str, lang: str) -> Built:
    typ = str(item["type"])
    options = [str(o) for o in item.get("options") or []]
    check = {"check_id": check_id, "skill_title": skill_title, "position": position, "of": of}
    key: dict[str, Any] = {"type": typ, "answer": item.get("answer"), "prompt_en": item.get("prompt_en"),
                           "options": options}
    if lang == zh.ZH:
        key["lang"] = zh.ZH
        raw_py = item.get("options_pinyin")
        opt_py = [str(x) for x in raw_py] if isinstance(raw_py, list) and len(raw_py) == len(options) else []
        prompt_py = item.get("prompt_pinyin") if isinstance(item.get("prompt_pinyin"), str) else None
        p = zh_prompt(instruction=item.get("instruction"), prompt_en=item.get("prompt_en"), pinyin=prompt_py)
        if typ in CHECK_CHOICE:
            shown, order, key["answer"] = _shuffle_choice(options, item.get("answer"), seed)
            key["options"] = shown
            return Built("check_item", _zh_payload(p, answer_kind="choice", hints=[], options=shown,
                                                   options_pinyin=[opt_py[i] for i in order] if opt_py else [],
                                                   check=check), key)
        target = [str(w) for w in item.get("answer") or []]
        shown = _shuffle_tiles(options or target, seed)
        key["options"] = shown
        return Built("check_item", _zh_payload(p, answer_kind="order", hints=[], options=shown, check=check), key)
    p = prompt(instruction=item.get("instruction"), prompt_en=item.get("prompt_en"))
    if typ in CHECK_CHOICE:
        shown, _, key["answer"] = _shuffle_choice(options, item.get("answer"), seed)
        key["options"] = shown
        return Built("check_item", _payload(p, answer_kind="choice", hints=[], options=shown, check=check), key)
    if typ == "order_words":
        target = [str(w) for w in item.get("answer") or []]
        shown = _shuffle_tiles(options or target, seed)
        key["options"] = shown
        return Built("check_item", _payload(p, answer_kind="order", hints=[], options=shown, check=check), key)
    return Built("check_item", _payload(p, answer_kind="text", hints=[], check=check), key)


def valid_check_item(item: Any, lang: str = EN) -> bool:
    """Спринт 10 (К8): у китайского задания с вводом текста (gap_fill) в проверку не берутся."""
    if not isinstance(item, dict) or not isinstance(item.get("item_id"), str):
        return False
    typ, answer, options = item.get("type"), item.get("answer"), item.get("options") or []
    if lang == zh.ZH and typ not in (*CHECK_CHOICE, "order_words"):
        return False
    if typ in CHECK_CHOICE:
        return isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer < len(options)
    if typ in ("gap_fill", "order_words"):
        return isinstance(answer, list) and bool(answer) and all(isinstance(a, str) for a in answer)
    return False


# ---------------------------------------------------------------- проверка ответа и оценка


class AnswerInvalid(Exception):
    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


@dataclass
class Checked:
    result: str  # correct | almost | incorrect
    shown_answer: str | None  # ответ ученика для итогов проверки (check_item)


def _given_kind(body: dict[str, Any]) -> str | None:
    present = [k for k in ("choice", "text", "order") if body.get(k) is not None]
    if len(present) > 1:
        raise AnswerInvalid(present[1])
    return present[0] if present else None


def check_answer(task_type: str, payload: dict[str, Any], key: dict[str, Any], body: dict[str, Any]) -> Checked:
    """Ответ без нужного поля — пропуск (incorrect → again). Чужое поле, индекс вне диапазона, не перестановка → 422."""
    if body.get("known") is not None:
        raise AnswerInvalid("known")
    kind = payload["answer_kind"]
    given = _given_kind(body)
    if given is None:
        return Checked("incorrect", None)
    expected = {"choice": "choice", "text": "text", "order": "order"}.get(kind)
    if given != expected:
        raise AnswerInvalid(given)
    if task_type == "check_item":
        return _check_item(key, body, given)
    if given == "choice":
        choice = body["choice"]
        if not 0 <= choice < len(payload["options"]):
            raise AnswerInvalid("choice")
        return Checked("correct" if choice == key["correct"] else "incorrect", payload["options"][choice])
    if given == "text":
        text = str(body["text"])
        return Checked(compare(text, key["answers"], _lang(key)) if text.strip() else "incorrect", text[:200])
    seq = _sequence(payload["tiles"], body["order"])
    return Checked("correct" if check_order(seq, key["target"]) else "incorrect", None)


def _sequence(tiles: list[str], order: Any) -> list[str]:
    if not isinstance(order, list) or len(order) != len(tiles) or len(set(order)) != len(order) \
            or not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(tiles) for i in order):
        raise AnswerInvalid("order")
    return [tiles[i] for i in order]


def _check_item(key: dict[str, Any], body: dict[str, Any], given: str) -> Checked:
    typ = key["type"]
    options = [str(o) for o in key.get("options") or []]
    if typ in CHECK_CHOICE:
        choice = body["choice"]
        if not 0 <= choice < len(options):
            raise AnswerInvalid("choice")
        return Checked("correct" if choice == key["answer"] else "incorrect", options[choice][:200])
    if typ == "gap_fill":
        text = str(body["text"])
        return Checked("correct" if check_gap(text, key["answer"], _lang(key)) else "incorrect", text[:200])
    seq = _sequence(options, body["order"])
    return Checked("correct" if check_order(seq, key["answer"]) else "incorrect", _joiner(key).join(seq)[:200])


def _lang(key: dict[str, Any]) -> str:
    """Язык задания из ключа (спринт 10–11: zh, uz; нет — английский)."""
    value = key.get("lang")
    return value if isinstance(value, str) and value else EN


def _joiner(key: dict[str, Any]) -> str:
    """Склейка слов фразы: у китайского — без пробелов (К2)."""
    return "" if key.get("lang") == zh.ZH else " "


def correct_check_answer(key: dict[str, Any]) -> str:
    typ, answer, options = key["type"], key["answer"], key.get("options") or []
    if typ in CHECK_CHOICE:
        return str(options[answer])
    if typ == "gap_fill":
        return str(answer[0])
    return _joiner(key).join(str(w) for w in answer)


def grade_for(task_type: str, result: str, hints: list[str]) -> str:
    """Оценка строго по таблице (INTERNAL_API §1.3); easy не ставится никогда."""
    if "reveal" in hints or result == "incorrect":
        return "again"
    if task_type in CHOICE_TASKS:
        return "hard"
    if task_type in ZH_CHOICE_TASKS:
        return "good"  # спринт 10: «воспроизведение» китайского выбором (ввода текста нет, К8)
    if result == "almost" or "first_letter" in hints:
        return "hard"
    return "good"


def _uz_first_letter(display: str) -> str | None:
    """Первая буква узбекского слова: oʻ, gʻ (апостроф любого вида — канон ʻ), sh, ch — целиком."""
    i = next((n for n, ch in enumerate(display) if ch.isalpha() and ch not in uzt.APOSTROPHE_LIKE), None)
    if i is None:
        return None
    head = display[i:i + 2]
    if head[:1].lower() in ("o", "g") and head[1:2] and head[1:2] in uzt.APOSTROPHE_LIKE:
        return head[:1] + uzt.OKINA
    return head if head.lower() in UZ_DIGRAPHS else display[i]


def hint_text(kind: str, key: dict[str, Any]) -> str:
    display = str(key.get("display") or "")
    if kind == "reveal":
        return display
    if key.get("unit") == "word":
        first = display.split(" ")[0] if display else ""
        return f"{first}…"
    if _lang(key) == UZ and (uz_first := _uz_first_letter(display)) is not None:
        return f"{uz_first}…"
    letters = [ch for ch in display if ch.isalpha()]
    return f"{letters[0] if letters else display[:1]}…"


def task_seed(session_id: str, target: str, n: int) -> str:
    return digest(session_id, target, n)


_GAP_RE = re.compile(re.escape(GAP))


def has_gap(text: str | None) -> bool:
    return bool(text) and bool(_GAP_RE.search(text or ""))
