"""Спринт 10: сид китайского `migrations/seed/zh/**` (потоки контента A1/A2/A3, INTERNAL_API спринта 10 §1.4, §1.5).

- Весь сид, что лежит в `seed/zh/` (course.json и каталоги потоков a0_a1, a2, b1), проходит проверку catalog как
  опубликованный вместе с английским сидом (схема, локализации RU/UZ, ссылки, графы сценариев, проверки китайского
  §1.3) — без ошибок; предупреждения PINYIN_SUSPECT — сводкой (pytest warnings summary и вывод `-s`), не блокируют.
- course.json — по контракту (zh-core, ru-zh, A0–B1, подписи HSK, модули §1.5 по порядку).
- Полнота: каталог потока, который уже есть, содержит все свои модули по 6 уроков; когда есть все три каталога —
  все модули course.json в сиде (до того тест полноты курса пропускается с перечнем недостающих потоков). Миграция
  0008 на частичном сиде публикует курс с имеющимися модулями (domain/seed.py `zh_entries`).
- Пространства имён ключей и уровни: модули zh-m<N>-…, уроки zh-l-<band>-<NN>-…, навыки zh.<band>.<area>.…,
  сценарии zh-sc-<band>-<NN>-…, наборы zh-ws-hsk<1|2|3>-…; уровень урока и набора — по полосе ключа.
Нет сида китайского — тесты пропускаются (поток контента ещё не сдал файлы).
"""

from __future__ import annotations

import re
import warnings
from collections import Counter
from datetime import date
from typing import Any

import pytest
from catalog_kit import REAL_SEED_DIR

from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.domain.seed import (
    SeedInvalid,
    check_seed,
    load_readings,
    load_seed_dir,
    load_word_sets,
    load_zh_seed,
    zh_entries,
)

TODAY = date(2026, 12, 4)
SEED = load_zh_seed(REAL_SEED_DIR)
HAS_SEED = bool(SEED.entries) or SEED.course is not None
need_seed = pytest.mark.skipif(not HAS_SEED, reason="сида китайского (migrations/seed/zh) ещё нет")

STREAM_MODULES: dict[str, list[str]] = {
    "a0_a1": ["zh-m0-pinyin", "zh-m1-meet", "zh-m2-day", "zh-m3-life"],
    "a2": ["zh-m4-routine", "zh-m5-people", "zh-m6-city"],
    "b1": ["zh-m7-home", "zh-m8-work", "zh-m9-travel", "zh-m10-health", "zh-m11-culture"],
}
COURSE_MODULES = [m for mods in STREAM_MODULES.values() for m in mods]
MODULE_BAND = {"zh-m0-pinyin": "A0", **{m: "A1" for m in COURSE_MODULES[1:4]},
               **{m: "A2" for m in STREAM_MODULES["a2"]}, **{m: "B1" for m in STREAM_MODULES["b1"]}}
LESSONS_PER_MODULE = 6
BAND_KEY = {"A0": "a0", "A1": "a1", "A2": "a2", "B1": "b1"}
# уровень набора по префиксу: HSK 1 → A1 (наборы модуля A0 «Пиньинь и тоны» — тоже hsk1, уровень A0: AGENT_BRIEF
# «модуль A0 — A0», отдельного префикса для A0 в §1.4 нет), HSK 2 → A2, HSK 3 → B1
HSK_BANDS = {"hsk1": {"A0", "A1"}, "hsk2": {"A2"}, "hsk3": {"B1"}}
LEVEL_LABELS = {"A0": {"ru": "Пиньинь и тоны", "uz": "Pinyin va tonlar"}, "A1": {"ru": "HSK 1", "uz": "HSK 1"},
                "A2": {"ru": "HSK 2", "uz": "HSK 2"}, "B1": {"ru": "HSK 3", "uz": "HSK 3"}}
KEY_PATTERNS = {
    "module": re.compile(r"^zh-m(\d{1,2})-[a-z0-9-]+$"),
    "lesson": re.compile(r"^zh-l-(a0|a1|a2|b1)-(\d{2})-[a-z0-9-]+$"),
    "skill": re.compile(r"^zh\.(a0|a1|a2|b1)\.(vocabulary|grammar|reading|listening|speaking|writing|function)"
                        r"\.[a-z0-9-]+$"),
    "scenario": re.compile(r"^zh-sc-(a0|a1|a2|b1)-(\d{2})-[a-z0-9-]+$"),
    "word_set": re.compile(r"^zh-ws-(hsk1|hsk2|hsk3)-[a-z0-9-]+$"),
}
ZH_ITEM_TYPES = {"single_choice", "translate_choice", "order_words"}


def english_published() -> dict[tuple[str, str], dict[str, Any]]:
    """Опубликованное до 0008: сид спринтов 3–9 (курс en-core, рубрики, навыки, наборы слов…)."""
    entries = (load_seed_dir(REAL_SEED_DIR) + load_readings(REAL_SEED_DIR) + load_seed_dir(REAL_SEED_DIR / "a0")
               + load_word_sets(REAL_SEED_DIR))
    return {(k, p[KEY_FIELDS[k]]): p for k, p in entries}


def of_kind(kind: str) -> list[dict[str, Any]]:
    return SEED.of_kind(kind)


@need_seed
def test_zh_seed_passes_catalog_validation_with_warnings_summary(capsys: pytest.CaptureFixture[str]) -> None:
    if SEED.course is None:
        pytest.fail("нет migrations/seed/zh/course.json — курс zh-core пишет поток A1")
    entries = zh_entries(SEED)
    assert entries, "в сиде нет ни одного модуля из course.json"
    notes: list[str] = []
    try:
        checked = check_seed(entries, published=english_published(), pairs={"ru-en", "ru-zh"}, blobs=set(),
                             today=TODAY, external_sources=False, pair_targets={"ru-en": "en", "ru-zh": "zh"},
                             warnings=notes)
    except SeedInvalid as exc:
        pytest.fail(str(exc), pytrace=False)
    counts = Counter(kind for kind, _ in checked)
    keys = [(k, p[KEY_FIELDS[k]]) for k, p in entries]
    assert len(keys) == len(set(keys))
    assert not set(keys) & set(english_published()), "ключи сида китайского не пересекаются с английским"
    by_code = Counter(n.split(" ")[2] for n in notes)
    summary = (f"сид китайского: {dict(sorted(counts.items()))}; потоки: {', '.join(SEED.streams)}; "
               f"предупреждений {len(notes)} {dict(by_code)}")
    with capsys.disabled():
        print("\n" + summary + "".join(f"\n  {n}" for n in notes[:200]))
    if notes:
        warnings.warn(summary + "".join(f"\n  {n}" for n in notes[:30]), UserWarning, stacklevel=1)


@need_seed
def test_zh_course_json_contract() -> None:
    course = SEED.course
    assert isinstance(course, dict), "нет migrations/seed/zh/course.json"
    assert (course["course_id"], course["pair_id"], course["level_start"], course["level_end"]) == (
        "zh-core", "ru-zh", "A0", "B1")
    assert course["module_ids"] == COURSE_MODULES
    assert course.get("level_labels") == LEVEL_LABELS


@need_seed
@pytest.mark.parametrize("stream", sorted(STREAM_MODULES))
def test_zh_stream_modules_complete(stream: str) -> None:
    if stream not in SEED.streams:
        pytest.skip(f"каталога seed/zh/{stream} ещё нет")
    modules = {p["module_id"]: p for p in of_kind("module")}
    lessons = {p["lesson_id"]: p for p in of_kind("lesson")}
    scenarios = {p["scenario_id"]: p for p in of_kind("scenario")}
    missing = [m for m in STREAM_MODULES[stream] if m not in modules]
    assert not missing, f"поток {stream}: нет модулей {missing}"
    for module_id in STREAM_MODULES[stream]:
        m = modules[module_id]
        assert m["course_id"] == "zh-core"
        assert len(m["lesson_ids"]) == LESSONS_PER_MODULE, (module_id, len(m["lesson_ids"]))
        for lesson_id in m["lesson_ids"]:
            les = lessons.get(lesson_id)
            assert les is not None, f"{module_id}: нет урока {lesson_id}"
            assert les["level"] == MODULE_BAND[module_id] and les["module_id"] == module_id, lesson_id
            assert les["audience"] == ["teens", "adults"], lesson_id
            assert les["scenario_id"] in scenarios, f"{lesson_id}: нет сценария {les['scenario_id']}"
            assert {i["type"] for i in les["control_items"]} <= ZH_ITEM_TYPES, lesson_id
            assert 6 <= len(les["key_words"]) <= 10, (lesson_id, len(les["key_words"]))


@need_seed
def test_zh_course_complete() -> None:
    """Все модули course.json — в сиде (когда сданы все три потока)."""
    absent = [s for s in STREAM_MODULES if s not in SEED.streams]
    if absent:
        pytest.skip(f"потоки ещё не сдали каталоги: {', '.join(absent)}")
    present = {p["module_id"] for p in of_kind("module")}
    assert SEED.course is not None
    assert [m for m in SEED.course["module_ids"] if m not in present] == []
    assert len(of_kind("lesson")) == LESSONS_PER_MODULE * len(COURSE_MODULES)


@need_seed
def test_zh_key_namespaces_and_levels() -> None:
    for kind, pattern in KEY_PATTERNS.items():
        for p in of_kind(kind):
            key = p[KEY_FIELDS[kind]]
            m = pattern.match(key)
            assert m, f"{kind} «{key}» — не по пространству имён §1.4"
            if kind in ("lesson", "skill", "scenario"):
                assert BAND_KEY[p["level"]] == m.group(1), f"{kind} «{key}»: уровень {p['level']}"
            if kind == "word_set":
                assert p["level"] in HSK_BANDS[m.group(1)] and p["course_id"] == "zh-core", key
                assert p["audience"] == ["teens", "adults"], key
            if kind == "scenario":
                assert p.get("pair_id") == "ru-zh" and p["audience"] == ["teens", "adults"], key
                assert {c["voice"] for c in p["characters"]} <= {"zh-CN", "zh-CN-m"}, key
            if kind in ("skill", "module", "lesson"):
                assert p["course_id"] == "zh-core", key
