"""Спринт 10 · поток C (INTERNAL_API §2.4, AT-124): тест диагностики китайского dx-zh-adult v1 — ≈45 заданий A0–B1,
пиньинь у текстов A0–A1 (тоновые знаки, слогов — сколько иероглифов), распознавание иероглифов без пиньиня на A2–B1,
аудирование — иероглифы (голос zh-CN), тоны — выбор пиньиня, порядок слов; проверка формата полей пиньиня; публикация
миграцией 0004 для пары ru-zh (аудитория adults — подростки и взрослые; детям пары нет); сессия по API."""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from conftest import assert_no_keys
from dx_testkit import up_to

from tilhero_diagnostics import pinyin
from tilhero_diagnostics.testdef import TestInvalid, validate

SEED_ZH = Path(__file__).resolve().parents[1] / "migrations" / "seed" / "zh" / "dx-zh-adult.v1.json"
RAW = json.loads(SEED_ZH.read_text(encoding="utf-8"))
TEST = validate(RAW)
EARLY = ("A0", "A1")
ZH_PAIR = {"pair_id": "ru-zh", "source": "ru", "target": "zh", "explanation_locales": ["ru"],
           "ui_locales": ["ru", "uz"], "title": {"ru": "Китайский", "uz": "Xitoy tili"}, "status": "published",
           "release_at": None, "course_id": "zh-core", "audiences": ["teens", "adults"]}
_LATIN = re.compile(r"[A-Za-z]")


def test_bank_shape_and_coverage() -> None:
    assert (TEST.test_id, TEST.version, TEST.pair_id, TEST.audience) == ("dx-zh-adult", 1, "ru-zh", "adults")
    assert 40 <= len(TEST.items) <= 50
    assert {i.band for i in TEST.items} == {"A0", "A1", "A2", "B1"}  # курс zh-core: A0–B1, B2 нет
    need = TEST.config.items_per_area + TEST.config.followup_items
    for area in ("vocabulary", "grammar", "reading", "listening"):
        mine = [i for i in TEST.items if i.area == area]
        assert len(mine) >= need, area
        bands = Counter(i.band for i in mine)
        assert all(bands[b] >= 2 for b in ("A0", "A1", "A2", "B1")), (area, bands)  # полоса засчитывается с 2 верных
    types = Counter(i.type for i in TEST.items)
    assert types["order_words"] >= 3 and types["listen_choice"] >= 8 and types["read_choice"] >= 8
    # ключ выбора — не один и тот же номер варианта
    keys = Counter(i.answer for i in TEST.items if isinstance(i.answer, int))
    assert len(keys) >= 3 and max(keys.values()) <= len(TEST.items) // 2
    assert len({i.item_id for i in TEST.items}) == len(TEST.items)


def test_bank_chinese_texts_and_pinyin() -> None:
    for i in TEST.items:
        texts = [i.prompt_en, *(i.passage_en or "",), *i.options]
        assert not any(re.search("[Ѐ-ӿ]", t) for t in texts), i.item_id
        if i.audio_text_en is not None:  # аудирование: иероглифы для синтеза zh-CN, без латиницы
            assert pinyin.HANZI.search(i.audio_text_en) and not _LATIN.search(i.audio_text_en), i.item_id
        hanzi_options = [o for o in i.options if pinyin.HANZI.search(o)]
        if i.band in EARLY:
            # A0–A1: у текстов с иероглифами — пиньинь (кроме задания, где ответ — само чтение слова)
            if pinyin.HANZI.search(i.prompt_en) and not hanzi_options and i.type != "listen_choice":
                assert i.prompt_pinyin is None, i.item_id  # варианты — чтение слова: пиньинь задания — ответ
            elif pinyin.HANZI.search(i.prompt_en):
                assert i.prompt_pinyin, i.item_id
            if i.passage_en is not None:
                assert i.passage_pinyin, i.item_id
            if hanzi_options:
                assert i.options_pinyin is not None and len(i.options_pinyin) == len(i.options), i.item_id
        else:  # A2–B1 — распознавание иероглифов без пиньиня
            assert i.prompt_pinyin is None and i.passage_pinyin is None and i.options_pinyin is None, i.item_id
            assert hanzi_options or pinyin.HANZI.search(i.prompt_en), i.item_id
        for pin in [i.prompt_pinyin, i.passage_pinyin, *(i.options_pinyin or ())]:
            if pin is not None:
                assert pinyin.syllables(pin) is not None and not re.search(r"\d", pin), (i.item_id, pin)
        # тоны: варианты — пиньинь одного слова, слоги одинаковые, тоны разные
        if not hanzi_options and i.options and all(pinyin.syllables(o) for o in i.options):
            bases = {tuple(s for s, _ in pinyin.syllables(o) or []) for o in i.options}
            assert len(bases) == 1 and len(set(i.options)) == len(i.options), i.item_id
        if i.type == "order_words":
            assert list(i.options) != list(i.answer) and all(pinyin.HANZI.search(o) for o in i.options)


def test_bank_pinyin_matches_pypinyin_syllables() -> None:
    """Слоги пиньиня (без тона) — те же, что у словаря pypinyin (с учётом многозначных иероглифов); тоны авторские
    (К3: лёгкий тон, 一 / 不 как произносятся) — не сверяются."""
    pp = pytest.importorskip("pypinyin")
    for i in TEST.items:
        pairs = [(i.prompt_en, i.prompt_pinyin), (i.passage_en or "", i.passage_pinyin),
                 *zip(i.options, i.options_pinyin or (None,) * len(i.options), strict=True)]
        for text, pin in pairs:
            if not pin:
                continue
            syls = pinyin.syllables(pin) or []
            hanzi = [ch for ch in text if pinyin.HANZI.match(ch)]
            if any(er for _, er in syls):  # эризация: 儿 после слога с «r» своего слога не имеет
                hanzi = [ch for k, ch in enumerate(hanzi) if not (ch == "儿" and k > 0)]
            mine = [s for s, _ in syls]
            assert len(mine) == len(hanzi), (i.item_id, text, pin)
            for ch, syl in zip(hanzi, mine, strict=True):
                readings = {r.replace("v", "ü") for r in pp.pinyin(ch, style=pp.Style.NORMAL, heteronym=True)[0]}
                assert syl in readings, (i.item_id, ch, syl, readings)


def _item(**kw: Any) -> dict[str, Any]:
    base = {"item_id": "zh-x", "area": "vocabulary", "band": "A1", "tags": [], "skill_ids": [], "type": "gap_choice",
            "instruction": {"ru": "Выберите слово.", "uz": "Soʻzni tanlang."}, "prompt_en": "我___茶。",
            "passage_en": None, "audio_text_en": None, "options": ["喝", "吃"], "answer": 0,
            "prompt_pinyin": "Wǒ ___ chá.", "options_pinyin": ["hē", "chī"]}
    base.update(kw)
    return base


@pytest.mark.parametrize(("patch", "code"), [
    ({"prompt_pinyin": "Wo3 ___ cha2."}, "PINYIN_FORMAT"),
    ({"prompt_pinyin": "Wǒ ___ chá hē."}, "PINYIN_MISMATCH"),
    ({"prompt_pinyin": "Привет"}, "PINYIN_FORMAT"),
    ({"options_pinyin": ["hē"]}, "OPTIONS_PINYIN_INVALID"),
    ({"options_pinyin": ["hē", "chī le"]}, "PINYIN_MISMATCH"),
    ({"passage_pinyin": "Nǐ hǎo."}, "PINYIN_UNEXPECTED"),
    ({"tone_pinyin": "x"}, "UNKNOWN_FIELD"),
])
def test_pinyin_fields_are_validated(patch: dict[str, Any], code: str) -> None:
    raw = {**RAW, "items": [*RAW["items"], _item(**patch)]}
    with pytest.raises(TestInvalid) as exc:
        validate(raw)
    assert code in {e["code"] for e in exc.value.errors}, exc.value.errors


def test_pinyin_erhua_and_public_shape() -> None:
    assert pinyin.matches("一点儿", "yìdiǎnr") and pinyin.matches("这儿", "zhèr") and pinyin.matches("女儿", "nǚ'ér")
    assert not pinyin.matches("你好", "nǐ") and pinyin.syllables("ni3") is None
    zh = next(i for i in TEST.items if i.band == "A1" and i.options_pinyin)
    pub = zh.public(1)
    assert pub["prompt_pinyin"] == zh.prompt_pinyin and pub["options_pinyin"] == list(zh.options_pinyin or [])
    hard = next(i for i in TEST.items if i.band == "B1")
    assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(hard.public(1))
    # английский тест — задание без полей спринта 10
    en = validate(json.loads((SEED_ZH.parents[1] / "dx-en-adult.v1.json").read_text(encoding="utf-8")))
    assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(en.items[0].public(1))


async def test_zh_diagnostic_session_by_api(env, user) -> None:
    env.catalog.pairs.append(dict(ZH_PAIR))
    r = await env.c.get("/internal/v1/diagnostics/state", params={"pair_id": "ru-zh"}, headers=env.h(user))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "none" and r.json()["audience"] == "adults"
    session = await env.start(user, pair_id="ru-zh")
    assert session["test_version"] == "dx-zh-adult@1" and session["total_estimate"] == 20
    shown = await env.run(user, session, up_to("A1"))
    assert len(shown) == 20
    for item in shown:
        assert_no_keys(item)
        full = TEST.item(item["item_id"])
        assert full is not None
        assert item.get("prompt_pinyin") == full.prompt_pinyin
        assert item.get("options_pinyin") == (list(full.options_pinyin) if full.options_pinyin else None)
        if full.band in ("A2", "B1"):
            assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(item)
    listening = [i for i in shown if i["area"] == "listening"]
    assert listening and all(pinyin.HANZI.search(i["audio_text_en"]) for i in listening)
    result = await env.finish(user, session)
    assert result["provisional_level"] == "A1" and result["pair_id"] == "ru-zh"
    # английская диагностика того же ученика — отдельная пара, задания без пиньиня
    other = await env.start(user)
    assert other["test_version"] == "dx-en-adult@1"
    r = await env.c.get(f"/internal/v1/diagnostics/sessions/{other['session_id']}/next", headers=env.h(user))
    assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(r.json())


async def test_zh_diagnostic_not_for_kids(env) -> None:
    env.catalog.pairs.append(dict(ZH_PAIR))
    kid = uuid.uuid4()
    r = await env.c.post("/internal/v1/diagnostics/sessions", params={"audience": "kids"}, json={"pair_id": "ru-zh"},
                         headers={**env.h(kid), "Idempotency-Key": f"key-{uuid.uuid4()}"})
    assert r.status_code == 409 and r.json()["code"] == "PAIR_NOT_AVAILABLE", r.text
