"""Спринт 11: сид узбекского `migrations/seed/uz/**` (потоки контента U1/U2/U3, INTERNAL_API спринта 11 §3.7, §12).

- Весь сид, что лежит в `seed/uz/` (course.json и каталоги потоков a0_a1, a2, b1), проходит проверку catalog как
  опубликованный вместе с английским сидом (схема, локали контента пары ru-uz — только RU, ссылки, графы сценариев,
  проверки узбекского §3.4: UZ_APOSTROPHE, UZ_SCRIPT, EXAMPLE_NO_WORD по основе) — без ошибок; предупреждения
  UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT — сводкой (pytest warnings summary и вывод `-s`), не блокируют.
- course.json — по контракту (uz-core, ru-uz, A0–B1, модули §12.2 по порядку, без подписей уровней); все Localized —
  `{ru: "…", uz: ""}` (К5).
- Каталог потока, который уже есть, — полный по §12.2–§12.3: модули по 6 уроков, формат урока, сценария, набора;
  ключевое слово урока — в наборе своего уровня, слово — ключевое и наборное только на своём первом уровне; ответ
  контрольного задания не виден во фразе над вопросом; числа в текстах A0–A1 — словами.
- **Полнота для миграции 0010**: пара ru-uz публикуется только по полному сиду (каталоги a0_a1, a2, b1 со всеми файлами
  и все модули course.json), на неполном 0010 падает. Пока потоки сдают уровни, тест полноты — xfail с перечнем
  недостающего, тесты отсутствующих потоков — skip; проверка того, что уже есть, — в полную силу.
- Нет каталога seed/uz — тесты пропускаются (поток контента ещё не сдал файлы).
Черновик потока до копирования в seed/uz проверяется так же: `CATALOG_UZ_SEED_ROOT=<каталог с uz/> pytest …`.
"""

from __future__ import annotations

import os
import re
import warnings
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from catalog_kit import REAL_SEED_DIR

from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.domain.seed import (
    Entry,
    SeedInvalid,
    check_seed,
    lang_entries,
    load_lang_seed,
    load_readings,
    load_seed_dir,
    load_word_sets,
    missing_seed_parts,
)
from tilhero_catalog.domain.text import contains, form_key
from tilhero_common.uz import uz_key

TODAY = date(2026, 12, 5)
SEED_ROOT = Path(os.environ.get("CATALOG_UZ_SEED_ROOT") or REAL_SEED_DIR)
SEED = load_lang_seed(SEED_ROOT, "uz")
need_seed = pytest.mark.skipif(not SEED.present, reason="сида узбекского (migrations/seed/uz) ещё нет")

STREAM_MODULES: dict[str, list[str]] = {
    "a0_a1": ["uz-m0-alifbo", "uz-m1-tanishuv", "uz-m2-kun", "uz-m3-xarid"],
    "a2": ["uz-m4-kundalik", "uz-m5-odamlar", "uz-m6-shahar"],
    "b1": ["uz-m7-uy", "uz-m8-ish", "uz-m9-sayohat", "uz-m10-madaniyat"],
}
STREAM_OWNER = {"a0_a1": "U1", "a2": "U2", "b1": "U3"}
STREAM_BANDS = {"a0_a1": {"A0", "A1"}, "a2": {"A2"}, "b1": {"B1"}}
COURSE_MODULES = [m for mods in STREAM_MODULES.values() for m in mods]
MODULE_BAND = {"uz-m0-alifbo": "A0", **{m: "A1" for m in COURSE_MODULES[1:4]},
               **{m: "A2" for m in STREAM_MODULES["a2"]}, **{m: "B1" for m in STREAM_MODULES["b1"]}}
LESSONS_PER_MODULE = 6
BAND_KEY = {"A0": "a0", "A1": "a1", "A2": "a2", "B1": "b1"}
BANDS = ("A0", "A1", "A2", "B1")
AUDIENCE = ["teens", "adults"]
ITEM_TYPES = {"single_choice", "translate_choice", "order_words", "gap_fill"}
UZ_VOICES = {"uz-UZ", "uz-UZ-m"}
WORD_SET_POS = {"noun", "verb", "adjective", "adverb", "pronoun", "phrase"}  # §12.3: preposition не используется
KEY_PATTERNS = {
    "module": re.compile(r"^uz-m(\d{1,2})-[a-z0-9-]+$"),
    "lesson": re.compile(r"^uz-l-(a0|a1|a2|b1)-(\d{2})-[a-z0-9-]+$"),
    "skill": re.compile(r"^uz\.(a0|a1|a2|b1)\.(vocabulary|grammar|reading|listening|speaking|writing|function)"
                        r"\.[a-z0-9-]+$"),
    "scenario": re.compile(r"^uz-sc-(a0|a1|a2|b1)-(\d{2})-[a-z0-9-]+$"),
    "word_set": re.compile(r"^uz-ws-(a0|a1|a2|b1)-[a-z0-9-]+$"),
}
GAP_MARKERS = ("___", "…")
_DIGIT = re.compile(r"\d")


def english_published() -> dict[tuple[str, str], dict[str, Any]]:
    """Опубликованное до 0010 (английский сид спринтов 3–9: курс en-core, рубрики, навыки…); китайский курс не нужен —
    ключи узбекского с ним не пересекаются (пространство имён uz-)."""
    entries = (load_seed_dir(REAL_SEED_DIR) + load_readings(REAL_SEED_DIR) + load_seed_dir(REAL_SEED_DIR / "a0")
               + load_word_sets(REAL_SEED_DIR))
    return {(k, p[KEY_FIELDS[k]]): p for k, p in entries}


def of_kind(kind: str, entries: list[Entry] | None = None) -> list[dict[str, Any]]:
    return [p for k, p in (SEED.entries if entries is None else entries) if k == kind]


def stream_entries(stream: str) -> list[Entry]:
    folder = SEED_ROOT / "uz" / stream
    return load_seed_dir(folder) + load_word_sets(folder)


def present_streams() -> list[str]:
    return [s for s in STREAM_MODULES if (SEED_ROOT / "uz" / s).is_dir()]


def _localized(value: Any, path: str) -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(value, dict):
        if set(value) == {"ru", "uz"} and all(isinstance(v, str) for v in value.values()):
            yield path, value
            return
        for k, v in value.items():
            yield from _localized(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _localized(v, f"{path}[{i}]")


def uz_texts(kind: str, p: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """(путь, текст) полей изучаемого языка (§3.4) — то, что озвучивается и вводится."""
    if kind == "lesson":
        for i, kw in enumerate(p["key_words"]):
            yield f"key_words[{i}].en", kw["en"]
            yield f"key_words[{i}].example_en", kw["example_en"]
        for i, ex in enumerate(p["examples"]):
            yield f"examples[{i}].en", ex["en"]
        for i, it in enumerate(p["control_items"]):
            yield f"control_items[{i}].prompt_en", it["prompt_en"]
            yield from ((f"control_items[{i}].options[{j}]", o) for j, o in enumerate(it["options"]))
            if isinstance(it["answer"], list):
                yield from ((f"control_items[{i}].answer[{j}]", a) for j, a in enumerate(it["answer"]))
    elif kind == "scenario":
        for node_id, node in p["nodes"].items():
            yield f"nodes.{node_id}.line_en", node["line_en"]
            for i, t in enumerate(node["transitions"]):
                yield from ((f"nodes.{node_id}.transitions[{i}].examples_en[{j}]", e)
                            for j, e in enumerate(t["examples_en"]))
    elif kind == "word_set":
        for i, w in enumerate(p["words"]):
            yield f"words[{i}].en", w["en"]
            yield f"words[{i}].example_en", w["example_en"]
            yield from ((f"words[{i}].forms[{j}]", f) for j, f in enumerate(w["forms"]))


# ---------------------------------------------------------------- проверка catalog


@need_seed
def test_uz_seed_passes_catalog_validation_with_warnings_summary(capsys: pytest.CaptureFixture[str]) -> None:
    if SEED.course is None:
        pytest.fail("нет migrations/seed/uz/course.json — курс uz-core пишет поток U1")
    entries = lang_entries(SEED)
    assert entries, "в сиде нет ни одного модуля из course.json"
    notes: list[str] = []
    published = english_published()
    try:
        checked = check_seed(entries, published=published, pairs={"ru-en", "ru-uz"}, blobs=set(), today=TODAY,
                             external_sources=False, pair_targets={"ru-en": "en", "ru-uz": "uz"},
                             pair_locales={"ru-en": ["ru", "uz"], "ru-uz": ["ru"]}, warnings=notes)
    except SeedInvalid as exc:
        pytest.fail(str(exc), pytrace=False)
    counts = Counter(kind for kind, _ in checked)
    keys = [(k, p[KEY_FIELDS[k]]) for k, p in entries]
    assert len(keys) == len(set(keys))
    assert not set(keys) & set(published), "ключи сида узбекского не пересекаются с английским"
    by_code = Counter(n.split(" ")[2] for n in notes)
    words = sum(len(p["words"]) for p in of_kind("word_set"))
    summary = (f"сид узбекского: {dict(sorted(counts.items()))}, слов в наборах {words}; потоки: "
               f"{', '.join(SEED.streams) or '—'}; предупреждений {len(notes)} {dict(by_code)}")
    with capsys.disabled():
        print("\n" + summary + "".join(f"\n  {n}" for n in notes[:200]))
    if notes:
        warnings.warn(summary + "".join(f"\n  {n}" for n in notes[:30]), UserWarning, stacklevel=1)


@need_seed
def test_uz_seed_complete_for_migration_0010() -> None:
    """0010 публикует пару ru-uz только по полному сиду — до сдачи всех уровней миграция падает (это ожидаемо)."""
    problems = missing_seed_parts(SEED_ROOT, SEED, STREAM_MODULES)
    if problems:
        owners = ", ".join(f"{STREAM_OWNER[s]} ({s})" for s in STREAM_MODULES if s not in SEED.streams) or "—"
        pytest.xfail(f"сид неполный — миграция 0010 упадёт до сдачи (потоки без контента: {owners}): "
                     + "; ".join(problems))
    assert [m for m in COURSE_MODULES if m not in {p["module_id"] for p in of_kind("module")}] == []
    assert len(of_kind("lesson")) == LESSONS_PER_MODULE * len(COURSE_MODULES)


@need_seed
def test_uz_course_json_contract() -> None:
    course = SEED.course
    assert isinstance(course, dict), "нет migrations/seed/uz/course.json"
    assert (course["course_id"], course["pair_id"], course["level_start"], course["level_end"]) == (
        "uz-core", "ru-uz", "A0", "B1")
    assert course["module_ids"] == COURSE_MODULES
    assert not course.get("level_labels"), "подписей уровней у uz-core нет (К9)"


@need_seed
def test_uz_texts_to_learner_only_russian() -> None:
    """К5: все Localized контента ru-uz — `{ru: "…", uz: ""}` (перевод на узбекский выдавал бы ответ)."""
    bad = []
    for kind, payload in [*SEED.entries, *([("course", SEED.course)] if SEED.course else [])]:
        for path, loc in _localized(payload, f"{kind}:{payload.get(KEY_FIELDS[kind])}"):
            if loc["uz"] != "" or not loc["ru"].strip():
                bad.append(f"{path} = {loc}")
    assert not bad, "\n".join(bad[:40])


# ---------------------------------------------------------------- формат потоков (§12.2, §12.3)


@need_seed
@pytest.mark.parametrize("stream", sorted(STREAM_MODULES))
def test_uz_stream_modules_complete(stream: str) -> None:
    if stream not in present_streams():
        pytest.skip(f"каталога seed/uz/{stream} ещё нет — поток {STREAM_OWNER[stream]}")
    entries = stream_entries(stream)
    modules = {p["module_id"]: p for p in of_kind("module", entries)}
    lessons = {p["lesson_id"]: p for p in of_kind("lesson", entries)}
    scenarios = {p["scenario_id"]: p for p in of_kind("scenario", entries)}
    missing = [m for m in STREAM_MODULES[stream] if m not in modules]
    assert not missing, f"поток {stream}: нет модулей {missing}"
    assert set(modules) == set(STREAM_MODULES[stream]), f"поток {stream}: чужие модули {set(modules)}"
    problems: list[str] = []
    for module_id in STREAM_MODULES[stream]:
        m = modules[module_id]
        if m["course_id"] != "uz-core" or len(m["lesson_ids"]) != LESSONS_PER_MODULE:
            problems.append(f"{module_id}: курс {m['course_id']}, уроков {len(m['lesson_ids'])}")
        for lesson_id in m["lesson_ids"]:
            les = lessons.get(lesson_id)
            if les is None:
                problems.append(f"{module_id}: нет урока {lesson_id}")
                continue
            problems.extend(f"{lesson_id}: {p}" for p in _lesson_format(les, module_id, scenarios))
    for p in of_kind("word_set", entries):
        if p["level"] not in STREAM_BANDS[stream]:
            problems.append(f"{p['set_id']}: уровень {p['level']} — не уровня потока {stream}")
        if not 8 <= len(p["words"]) <= 30:
            problems.append(f"{p['set_id']}: слов {len(p['words'])}, нужно 8..30")
        if p["audience"] != AUDIENCE or p["course_id"] != "uz-core":
            problems.append(f"{p['set_id']}: аудитория {p['audience']}, курс {p['course_id']}")
        if p["category"] == "pos" and p["part_of_speech"] not in WORD_SET_POS:
            problems.append(f"{p['set_id']}: часть речи {p['part_of_speech']} (§12.3: noun через темы, verb, "
                            f"adjective, adverb, pronoun, phrase)")
        for w in p["words"]:
            if len(w["forms"]) > 4:
                problems.append(f"{p['set_id']}.{w['word_id']}: форм {len(w['forms'])} > 4")
    for p in of_kind("scenario", entries):
        problems.extend(f"{p['scenario_id']}: {x}" for x in _scenario_format(p))
    assert not problems, "\n".join(problems[:60])


def _lesson_format(les: dict[str, Any], module_id: str, scenarios: dict[str, dict[str, Any]]) -> list[str]:
    out: list[str] = []
    band = MODULE_BAND[module_id]
    if les["level"] != band or les["module_id"] != module_id or les["course_id"] != "uz-core":
        out.append(f"уровень {les['level']} (нужен {band}), модуль {les['module_id']}")
    if les["audience"] != AUDIENCE:
        out.append(f"аудитория {les['audience']}")
    if les["scenario_id"] not in scenarios:
        out.append(f"нет сценария {les['scenario_id']} в каталоге потока")
    if les["duration_min"] != 15:
        out.append(f"длительность {les['duration_min']}, нужно 15")
    if not 6 <= len(les["key_words"]) <= 10:
        out.append(f"ключевых слов {len(les['key_words'])}, нужно 6..10")
    if not 5 <= len(les["examples"]) <= 6:
        out.append(f"примеров {len(les['examples'])}, нужно 5..6")
    types = [i["type"] for i in les["control_items"]]
    if len(types) != 5 or not set(types) <= ITEM_TYPES:
        out.append(f"контрольные задания {types}: нужно 5 из {sorted(ITEM_TYPES)}")
    if band != "A0" and "gap_fill" not in types:
        out.append("с A1 — хотя бы одно задание gap_fill (ввод)")
    return out


def _scenario_format(p: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if p.get("pair_id") != "ru-uz" or p["audience"] != AUDIENCE:
        out.append(f"пара {p.get('pair_id')}, аудитория {p['audience']}")
    if not 1 <= len(p["characters"]) <= 2 or not {c["voice"] for c in p["characters"]} <= UZ_VOICES:
        out.append(f"персонажи {[(c['id'], c['voice']) for c in p['characters']]}: 1–2, голоса uz-UZ / uz-UZ-m")
    with_transitions = [n for n in p["nodes"].values() if n["transitions"]]
    if len(p["nodes"]) != 5 or len(with_transitions) != 3:
        out.append(f"узлов {len(p['nodes'])} (с переходами {len(with_transitions)}), нужно 5 (3)")
    for node_id, node in p["nodes"].items():
        if node["transitions"] and len(node["transitions"]) != 2:
            out.append(f"узел {node_id}: переходов {len(node['transitions'])}, нужно 2")
    return out


@need_seed
def test_uz_key_namespaces_and_levels() -> None:
    problems: list[str] = []
    for kind, pattern in KEY_PATTERNS.items():
        for p in of_kind(kind):
            key = p[KEY_FIELDS[kind]]
            m = pattern.match(key)
            if not m:
                problems.append(f"{kind} «{key}» — не по пространству имён §12.1")
                continue
            if kind in ("lesson", "skill", "scenario", "word_set") and BAND_KEY[p["level"]] != m.group(1):
                problems.append(f"{kind} «{key}»: уровень {p['level']} ≠ полосе ключа")
            if kind in ("skill", "module", "lesson", "word_set") and p["course_id"] != "uz-core":
                problems.append(f"{kind} «{key}»: курс {p['course_id']}")
            if kind == "skill" and any(not t.startswith("uz.") for t in p["diagnostic_tags"]):
                problems.append(f"навык «{key}»: diagnostic_tags — uz.* ({p['diagnostic_tags']})")
            if kind == "word_set":
                problems.extend(f"слово «{w['word_id']}» набора {key}: word_id — латиница ASCII без апострофов"
                                for w in p["words"] if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", w["word_id"]))
    assert not problems, "\n".join(problems[:60])


@need_seed
def test_uz_key_words_in_word_sets_of_their_level() -> None:
    """Каждое ключевое слово урока — в наборе своего уровня; слово — ключевое и наборное только на своём первом
    уровне (§12.3)."""
    set_words: dict[str, set[str]] = defaultdict(set)  # уровень → ключи слов наборов
    levels: dict[str, set[str]] = defaultdict(set)  # ключ слова → уровни, где оно ключевое или наборное
    where: dict[str, list[str]] = defaultdict(list)
    for p in of_kind("word_set"):
        for w in p["words"]:
            key = uz_key(w["en"])
            set_words[p["level"]].add(key)
            levels[key].add(p["level"])
            where[key].append(f"{p['set_id']} ({p['level']})")
    problems: list[str] = []
    for les in of_kind("lesson"):
        for kw in les["key_words"]:
            key = uz_key(kw["en"])
            levels[key].add(les["level"])
            where[key].append(f"{les['lesson_id']} ({les['level']})")
            if key not in set_words[les["level"]]:
                problems.append(f"{les['lesson_id']}: ключевого слова «{kw['en']}» нет в наборах уровня {les['level']}")
    for key, bands in sorted(levels.items()):
        if len(bands) > 1:
            problems.append(f"«{key}» — на уровнях {sorted(bands, key=BANDS.index)}: {', '.join(where[key][:6])}")
    assert not problems, "\n".join(problems[:80])


@need_seed
def test_uz_control_items_do_not_reveal_answer() -> None:
    """Правило сида спринта 10 (M10-1): фраза над вопросом не показывает верный ответ. translate_choice и
    single_choice с пропуском — ответа нет во фразе, фраза — не один из вариантов; gap_fill — допустимых ответов нет во
    фразе; order_words — собранная фраза не совпадает с фразой над вопросом и не содержится в ней."""
    problems: list[str] = []
    for les in of_kind("lesson"):
        for it in les["control_items"]:
            prompt, kind, answer = it["prompt_en"], it["type"], it["answer"]
            item = f"{les['lesson_id']} {it['item_id']} ({kind})"
            if kind in ("single_choice", "translate_choice") and isinstance(answer, int):
                right = it["options"][answer] if answer < len(it["options"]) else ""
                gap = any(m in prompt for m in GAP_MARKERS)
                if (kind == "translate_choice" or gap) and form_key(right, "uz") and contains(prompt, right, "uz"):
                    problems.append(f"{item}: ответ «{right}» виден во фразе «{prompt}»")
                if kind == "translate_choice" and uz_key(prompt) in {uz_key(o) for o in it["options"]}:
                    problems.append(f"{item}: фраза «{prompt}» — один из вариантов")
            elif kind == "gap_fill" and isinstance(answer, list):
                shown = [a for a in answer if form_key(a, "uz") and contains(prompt, a, "uz")]
                if shown:
                    problems.append(f"{item}: ответ {shown} виден во фразе «{prompt}»")
            elif kind == "order_words" and isinstance(answer, list):
                joined = " ".join(answer)
                if uz_key(joined) == uz_key(prompt) or contains(prompt, joined, "uz"):
                    problems.append(f"{item}: собранная фраза «{joined}» — во фразе «{prompt}»")
    assert not problems, "\n".join(problems[:60])


@need_seed
def test_uz_numbers_as_words_at_a0_a1() -> None:
    """§12.4: числа в озвучиваемых текстах A0–A1 — словами (yetti, oʻn besh); цифры — с A2."""
    problems = [f"{kind}:{p[KEY_FIELDS[kind]]} {path}: «{text}»"
                for kind in ("lesson", "scenario", "word_set") for p in of_kind(kind) if p["level"] in ("A0", "A1")
                for path, text in uz_texts(kind, p) if _DIGIT.search(text)]
    assert not problems, "\n".join(problems[:60])
