"""Контент сессии: версии, зафиксированные при старте (content_versions), и работа с заданиями и графом сценария.

content_versions: {"lesson"|"scenario"|"rubric"|"media_asset"|"reading": {"key", "version"}, "media_exercises":
[{"key", "version"}], "retrieval": [{"key", "version"}]} — уроки, из которых взяты задания повторения; спринт 9 —
"level_check": [{"key", "version"}] — уроки заданий «Проверить уровень».
Ключи ответов (control_items[].answer, упражнения) используются только здесь — для проверки повторения и проверки
понимания; в ответах ученику их нет (render_* строят StepItem без answer).
Спринт 10: у заданий пары с целевым языком zh — поля StepItem lang, prompt_pinyin, options_pinyin (пиньинь вариантов
перемешан вместе с вариантами); «по порядку» — склейка без пробелов; голоса — zh-CN / zh-CN-m.
Спринт 11: у заданий пары с целевым языком uz — `lang: "uz"` (полей пиньиня нет); ввод пропуска сравнивается по ключу
`uz_key` (tilhero_common.uz: любой апостроф и регистр — верно, пропущенный апостроф — неверно); голоса — uz-UZ /
uz-UZ-m; «по порядку» — через пробел, как у английского.
Ревью спринта 11 (M11-1): варианты заданий с выбором (`SHUFFLED_CHOICE_TYPES` — контрольные задания и упражнения к
медиа) показываются перемешанными по seed сессии и id задания (у дуэли — по seed набора): верный вариант контента
почти всегда первый (сид uz и zh). Порядок показа — номера вариантов контента — лежит в `steps.ref.options_order`
(наружу не уходит); ответ ученика хранится как он его дал (индекс показанного варианта: повтор ответа, «ваш ответ»),
а в проверку по ключу и в запрос оценки идёт индекс в порядке контента (`content_answer`). Шаги, показанные до
выкладки (без `options_order`), — варианты в порядке контента, ответ не переводится. Вопросы к тексту для чтения
(`true_false` — «True / False») не перемешиваются.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from tilhero_common.answers import gap_key
from tilhero_lessons.catalog import CatalogGateway
from tilhero_lessons.domain.common import Localized, answer_invalid, loc, seeded_order

CHOICE_TYPES = frozenset({"single_choice", "translate_choice", "comprehension", "phrase_meaning", "meaning_check"})
# M11-1: варианты перемешиваются при показе (ключ — индекс варианта контента); meaning_check короткого урока уже
# собирается в перемешанном порядке (ключ — в ref.correct)
SHUFFLED_CHOICE_TYPES = frozenset({"single_choice", "translate_choice", "comprehension", "phrase_meaning"})
ORDER_REF = "options_order"
GAP_TYPES = frozenset({"gap_fill", "gap_fill_media"})
ORDER_TYPES = frozenset({"order_words", "order_lines"})
MEDIA_ITEM_TYPES = {"comprehension": "comprehension", "gap_fill": "gap_fill_media", "order_lines": "order_lines",
                    "phrase_meaning": "phrase_meaning"}  # shadowing и roleplay — до голоса (пропускаются)
MAX_GAP_ANSWER = 100


@dataclass
class Bundle:
    lesson: dict[str, Any] | None = None
    scenario: dict[str, Any] | None = None
    rubric: dict[str, Any] | None = None
    media: dict[str, Any] | None = None
    reading: dict[str, Any] | None = None
    exercises: dict[str, dict[str, Any]] = field(default_factory=dict)
    retrieval: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)
    # спринт 7: задания дуэли — снимки набора с ключами (duel_sets.items) и seed набора (перемешивание одинаково у
    # обоих участников)
    duel: list[dict[str, Any]] = field(default_factory=list)
    duel_seed: str = ""


def ref(key: str, version: int) -> dict[str, Any]:
    return {"key": key, "version": version}


async def load_bundle(catalog: CatalogGateway, cv: dict[str, Any]) -> Bundle:
    """Версии сессии из catalog (кеш бессрочный). 404 любой версии → ContentGone (сессия → failed)."""
    b = Bundle()
    for kind, attr in (("lesson", "lesson"), ("scenario", "scenario"), ("rubric", "rubric"),
                       ("media_asset", "media"), ("reading", "reading")):
        r = cv.get(kind)
        if isinstance(r, dict):
            setattr(b, attr, await catalog.version(kind, r["key"], int(r["version"])))
    for r in cv.get("media_exercises") or []:
        b.exercises[r["key"]] = await catalog.version("media_exercise", r["key"], int(r["version"]))
    # уроки заданий повторения и (спринт 9) «Проверить уровень» — по ключам версий
    for r in [*(cv.get("retrieval") or []), *(cv.get("level_check") or [])]:
        b.retrieval[(r["key"], int(r["version"]))] = await catalog.version("lesson", r["key"], int(r["version"]))
    return b


# ---------------------------------------------------------------- задания


def find_control_item(lesson: dict[str, Any], item_id: str) -> dict[str, Any] | None:
    return next((c for c in lesson.get("control_items") or [] if c.get("item_id") == item_id), None)


def item_view(item_id: str, item_type: str, instruction: Localized, prompt_en: str | None,
              options: list[str]) -> dict[str, Any]:
    """StepItem (bff.ts): без ключа ответа."""
    return {"item_id": item_id, "item_type": item_type, "instruction": instruction, "prompt_en": prompt_en or "",
            "options": list(options)}


def order_key(item_type: str, options: list[str], answer: Any) -> list[str] | None:
    """Верный порядок задания «по порядку» строками: order_words — answer (слова); order_lines — options по индексам
    answer. Ключ не по формату — None."""
    if item_type == "order_words" and isinstance(answer, list) and all(isinstance(a, str) for a in answer):
        return list(answer)
    if item_type == "order_lines" and isinstance(answer, list) and all(
            isinstance(a, int) and not isinstance(a, bool) and 0 <= a < len(options) for a in answer):
        return [str(options[a]) for a in answer]
    return None


def _shown_order(seed: str, item_id: str, item_type: str, options: list[str],
                 answer: Any) -> tuple[list[str], list[int] | None]:
    """(варианты для показа, их номера в options — None, если показаны слова ответа)."""
    if item_type in SHUFFLED_CHOICE_TYPES:  # M11-1: равномерно по seed — верный первым ≈ 1/n заданий
        shuffled = seeded_order(seed, f"choice:{item_id}", list(enumerate(options)), key=lambda p: str(p[0]))
        return [o for _, o in shuffled], [i for i, _ in shuffled]
    if item_type not in ORDER_TYPES:
        return list(options), list(range(len(options)))
    key = order_key(item_type, options, answer)
    pool = [str(o) for o in options] or (list(key) if item_type == "order_words" and key else [])
    pairs = seeded_order(seed, f"order:{item_id}", list(enumerate(pool)), key=lambda p: str(p[0]))
    if key is not None and len(pairs) > 1 and [w for _, w in pairs] == key:
        pairs = pairs[1:] + pairs[:1]
    return [w for _, w in pairs], ([i for i, _ in pairs] if options else None)


def shown_options(seed: str, item_id: str, item_type: str, options: list[str], answer: Any) -> list[str]:
    """Варианты для показа. Слова order_words и реплики order_lines перемешиваются по seed сессии (R1-13):
    воспроизводимо для сессии, у разных сессий — по-разному; совпал перемешанный порядок с ответом — сдвиг на один.
    У order_words без вариантов (опубликовано до запрета в catalog) — слова ответа. Задания с выбором
    (SHUFFLED_CHOICE_TYPES, M11-1) — тоже по seed сессии, ответ — индекс показанного варианта (`choice_ref`,
    `content_answer`). Остальные типы — как в контенте."""
    return _shown_order(seed, item_id, item_type, options, answer)[0]


def choice_ref(seed: str, item_id: str, item_type: str, options: list[Any]) -> dict[str, Any]:
    """Дополнение steps.ref шага задания с выбором (M11-1): порядок показа — номера вариантов контента. Тот же seed и
    id задания — тот же порядок (перезагрузка экрана, повтор шага)."""
    if item_type not in SHUFFLED_CHOICE_TYPES or not options:
        return {}
    order = _shown_order(seed, item_id, item_type, list(options), None)[1]
    return {ORDER_REF: order} if order is not None else {}


def content_answer(ref: dict[str, Any] | None, value: Any) -> Any:
    """Ответ ученика (индекс показанного варианта) → индекс варианта в порядке контента — для проверки по ключу и
    запроса оценки (EvaluationRequest.answers: «индекс варианта в порядке контента»). Без порядка в ref (шаг показан
    до выкладки M11-1, другие виды заданий) и не индекс — как есть."""
    order = (ref or {}).get(ORDER_REF)
    if isinstance(value, int) and not isinstance(value, bool) and isinstance(order, list) and 0 <= value < len(order):
        return int(order[value])
    return value


def control_item_view(item: dict[str, Any], seed: str, lang: str = "en") -> dict[str, Any]:
    """StepItem контрольного задания. Китайский (спринт 10): + lang, prompt_pinyin, options_pinyin (в порядке показа;
    нет пиньиня у какого-то варианта — null)."""
    options, order = _shown_order(seed, item["item_id"], item["type"], item.get("options") or [], item.get("answer"))
    view = item_view(item["item_id"], item["type"], item["instruction"], item.get("prompt_en"), options)
    if lang == "uz":  # спринт 11: язык текста задания (пиньиня нет)
        return {**view, "lang": "uz"}
    if lang != "zh":
        return view
    raw = item.get("options_pinyin")
    pins: list[str] | None = None
    if isinstance(raw, list) and order is not None and len(raw) == len(item.get("options") or []) \
            and all(isinstance(p, str) and p for p in raw):
        pins = [str(raw[i]) for i in order]
    return {**view, "lang": "zh", "prompt_pinyin": item.get("prompt_pinyin") or None, "options_pinyin": pins}


def exercise_view(ex: dict[str, Any], seed: str) -> dict[str, Any]:
    item_type = MEDIA_ITEM_TYPES[ex["type"]]
    options = shown_options(seed, ex["exercise_id"], item_type, ex.get("options") or [], ex.get("answer"))
    return item_view(ex["exercise_id"], item_type, ex["instruction"], ex.get("prompt_en"), options)


def normalize_gap(value: str, lang: str = "en") -> str:
    """gap_fill: без регистра, лишних пробелов и концевой пунктуации; узбекский — ключ `uz_key` (апострофы по позиции,
    oʻn и on — разные слова). Ревью спринта 11 (🟢5): одна функция с assessment — `tilhero_common.answers.gap_key`
    (правила официальной оценки: отметка «Проверки урока» не меняется, когда приходит оценка; кавычки и скобки по
    краям больше не снимаются — как в assessment)."""
    return gap_key(value, lang)


def validate_answer(item_type: str, options: list[str], answer: Any, dont_know: bool) -> Any:
    """Ответ на задание по типу (422 ANSWER_INVALID): индекс варианта | строка пропуска | слова/реплики по порядку
    (перестановка показанных вариантов) | None («не знаю»)."""
    if dont_know:
        if answer not in (None, "", []):
            raise answer_invalid("answer", "При «не знаю» ответ не передаётся")
        return None
    if item_type in CHOICE_TYPES:
        if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < len(options):
            raise answer_invalid("answer", "Выберите один из вариантов")
        return answer
    if item_type in GAP_TYPES:
        if not isinstance(answer, str) or not answer.strip() or len(answer) > MAX_GAP_ANSWER:
            raise answer_invalid("answer", "Впишите слово (до 100 символов)")
        return answer.strip()
    if item_type in ORDER_TYPES:
        if not isinstance(answer, list) or not all(isinstance(a, str) for a in answer) \
                or sorted(answer) != sorted(options):
            raise answer_invalid("answer", "Расставьте все показанные варианты по порядку")
        return list(answer)
    raise answer_invalid("answer")


def grade_control_item(item: dict[str, Any], answer: Any, lang: str = "en") -> bool:
    """Проверка по ключу опубликованной версии: повторение, проверка уровня, «Проверка урока» в итогах и «Исправить
    ошибки» (спринт 11 · поток R — отметки сразу; навыки и зачёт по-прежнему оценивает assessment).
    lang (спринт 11) — сравнение пропуска узбекского по `uz_key`."""
    key = item.get("answer")
    if answer is None:
        return False
    if item["type"] in ("single_choice", "translate_choice"):
        return isinstance(key, int) and answer == key
    if item["type"] == "gap_fill":
        keys = key if isinstance(key, list) else [key]
        return isinstance(answer, str) and normalize_gap(answer, lang) in {normalize_gap(str(k), lang) for k in keys}
    if item["type"] == "order_words":
        return isinstance(key, list) and list(answer) == [str(k) for k in key]
    return False


def correct_text(item: dict[str, Any], lang: str = "en") -> str | None:
    """Верный ответ текстом — для обратной связи повторения после ответа ученика (китайский порядок слов — без
    пробелов)."""
    key = item.get("answer")
    options = item.get("options") or []
    if item["type"] in ("single_choice", "translate_choice") and isinstance(key, int) and 0 <= key < len(options):
        return str(options[key])
    if item["type"] == "gap_fill" and isinstance(key, list) and key:
        return str(key[0])
    if item["type"] == "order_words" and isinstance(key, list):
        return ("" if lang == "zh" else " ").join(str(k) for k in key)
    return None


def item_hint(item: dict[str, Any], n: int) -> Localized:
    """Подсказка к заданию повторения (отмечается): первая буква / первое слово / разбор вариантов."""
    key = item.get("answer")
    if item["type"] == "gap_fill" and isinstance(key, list) and key and str(key[0]):
        first = str(key[0])[0]
        return loc(f"Слово начинается на «{first}».", f"Soʻz «{first}» harfi bilan boshlanadi.")
    if item["type"] == "order_words" and isinstance(key, list) and key:
        first = str(key[0])
        return loc(f"Фраза начинается со слова «{first}».", f"Ibora «{first}» soʻzi bilan boshlanadi.")
    if n <= 1:
        return loc("Прочитайте все варианты и уберите явно неподходящие.",
                   "Barcha variantlarni oʻqing va aniq mos kelmaydiganlarini chiqarib tashlang.")
    return loc("Вспомните пример из прошлого урока — ответ похож на него.",
               "Oʻtgan darsdagi misolni eslang — javob unga oʻxshaydi.")


def answer_text(options: list[str], answer: Any, lang: str = "en") -> str | None:
    """Ответ ученика текстом (транскрипт для QA, «ваш ответ»); китайский порядок слов — без пробелов."""
    if answer is None:
        return None
    if isinstance(answer, bool):
        return str(answer)
    if isinstance(answer, int):
        return str(options[answer]) if 0 <= answer < len(options) else str(answer)
    if isinstance(answer, list):
        return ("" if lang == "zh" else " ").join(str(a) for a in answer)
    if isinstance(answer, dict):
        return str(answer["text"]) if isinstance(answer.get("text"), str) else None
    return str(answer)


# ---------------------------------------------------------------- текст для чтения (спринт 5)


# Вопрос текста → тип шага (StepItemType, bff.ts): в StepItemType нет `true_false` — это выбор из двух вариантов
# ["True", "False"] (ответ — индекс, как у single_choice); gap_fill — строка (сравнение в assessment).
READING_ITEM_TYPES = {"single_choice": "single_choice", "true_false": "single_choice", "gap_fill": "gap_fill"}


def find_question(reading: dict[str, Any], question_id: str) -> dict[str, Any] | None:
    return next((q for q in reading.get("questions") or [] if q.get("question_id") == question_id), None)


def question_view(question: dict[str, Any]) -> dict[str, Any]:
    """StepItem вопроса на понимание — без ключа (answer остаётся в catalog/assessment)."""
    item_type = READING_ITEM_TYPES[str(question["type"])]
    options = [] if item_type == "gap_fill" else [str(o) for o in question.get("options") or []]
    return item_view(str(question["question_id"]), item_type, question["instruction"], question.get("prompt_en"),
                     options)


def reading_view(reading: dict[str, Any], version: int) -> dict[str, Any]:
    """ReadingView (bff.ts): текст по предложениям с переводом, глоссарий (подсветка), число и типы вопросов — без
    вопросов и ответов. `in_dictionary` — null: есть ли слово в словаре ученика, знает memory (дополняет BFF)."""
    questions = reading.get("questions") or []
    types: list[str] = []
    for q in questions:
        if q.get("type") not in types:
            types.append(str(q.get("type")))
    return {
        "reading_id": reading["reading_id"], "version": version, "title": reading["title"],
        "level": reading["level"], "voice": reading.get("voice") or "en-GB",
        "paragraphs": [{"p_id": str(p["p_id"]),
                        "sentences": [{"s_id": str(x["s_id"]), "text_en": x["text_en"], "gloss": x["gloss"]}
                                      for x in p.get("sentences") or []]}
                       for p in reading.get("paragraphs") or []],
        "glossary": [{"en": g["en"], "gloss": g["gloss"], "note": g.get("note"), "in_dictionary": None}
                     for g in reading.get("glossary") or []],
        "questions_count": len(questions), "question_types": types,
        "est_minutes": int(reading.get("est_minutes") or 0),
    }


def reading_audience_ok(reading: dict[str, Any], audience: str) -> bool:
    """Аудитория текста подходит ученику; ребёнку — только детский текст (аудитория ровно [kids])."""
    segments = [str(a) for a in reading.get("audience") or []]
    if audience == "kids":
        return segments == ["kids"]
    return audience in segments


# ---------------------------------------------------------------- граф сценария


def scenario_node(scenario: dict[str, Any], node_id: str) -> dict[str, Any]:
    return dict(scenario["nodes"][node_id])


def character(scenario: dict[str, Any], speaker: str, lang: str = "en") -> dict[str, Any]:
    default = VOICES.get(lang, VOICES["en"])[0]
    for c in scenario.get("characters") or []:
        if c.get("id") == speaker:
            return {"id": c["id"], "name": c["name"], "role": c["role"], "voice": c.get("voice", default)}
    return {"id": speaker, "name": speaker, "role": loc(speaker, speaker), "voice": default}


def distance_to_end(scenario: dict[str, Any], start: str) -> int:
    """Число переходов до ближайшего конечного узла (оценка длины этапа для stage_total)."""
    nodes = scenario["nodes"]
    seen = {start}
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    while queue:
        nid, d = queue.popleft()
        node = nodes.get(nid) or {}
        if node.get("end") is not None:
            return d
        for t in node.get("transitions") or []:
            if t.get("to") in nodes and t["to"] not in seen:
                seen.add(t["to"])
                queue.append((t["to"], d + 1))
    return 0


# голоса синтеза речи языка (спринт 10, К12): по очереди — свои для изучаемого языка; спринт 11 — узбекский (у модели с
# одним диктором оба варианта звучат одним голосом, INTERNAL_API §3.2)
VOICES: dict[str, tuple[str, str]] = {"en": ("en-GB", "en-US"), "zh": ("zh-CN", "zh-CN-m"), "uz": ("uz-UZ", "uz-UZ-m")}


def voices(transcript: list[dict[str, Any]], lang: str = "en") -> dict[str, str]:
    """Голоса синтеза речи по говорящим (как catalog): по очереди en-GB / en-US (китайский — zh-CN / zh-CN-m)."""
    pair = VOICES.get(lang, VOICES["en"])
    out: dict[str, str] = {}
    for line in transcript:
        speaker = str(line.get("speaker"))
        if speaker not in out:
            out[speaker] = pair[0] if len(out) % 2 == 0 else pair[1]
    return out
