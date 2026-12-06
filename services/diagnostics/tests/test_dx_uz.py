"""Спринт 11 · поток C (INTERNAL_API §4.3, §12.5, К2, К5, К7, AT-138): тест диагностики узбекского dx-uz-adult —
правила формата для пары ru-uz (инструкция только RU: `uz` — пустая строка, иначе LOCALE_NOT_ALLOWED; тексты задания —
латиница в каноне апострофов: UZ_SCRIPT, UZ_APOSTROPHE; варианты — кириллица допустима, латинские — по апострофам;
пиньиня нет), миграция-загрузчик 0005 (`migrations/seed/uz/*.json`) и сессия по API для пары ru-uz (детям — нет;
аудирование без голоса — не оценивается).

Банк `dx-uz-adult.v1.json` пишет поток U4: пока файла нет, проверки банка пропускаются, а сессия по API идёт на
маленьком тесте того же формата (вставка в БД)."""

from __future__ import annotations

import importlib.util
import json
import re
import uuid
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import assert_no_keys
from dx_testkit import up_to

from tilhero_common.uz import apostrophe_issues, script_issue
from tilhero_diagnostics.testdef import TestInvalid, checksum, target_of, validate

ROOT = Path(__file__).resolve().parents[1]
SEED_UZ = ROOT / "migrations" / "seed" / "uz" / "dx-uz-adult.v1.json"
NO_BANK = "банк dx-uz-adult.v1 (migrations/seed/uz) пишет поток U4 — его ещё нет; до него миграция 0005 ничего не " \
          "публикует"
UZ_PAIR = {"pair_id": "ru-uz", "source": "ru", "target": "uz", "explanation_locales": ["ru"], "ui_locales": ["ru"],
           "title": {"ru": "Узбекский", "uz": "Oʻzbek tili"}, "status": "published", "release_at": None,
           "course_id": "uz-core", "audiences": ["teens", "adults"], "voice": None}
BANDS = ("A0", "A1", "A2", "B1")
AREAS = ("vocabulary", "grammar", "reading", "listening")
CYR = re.compile("[Ѐ-ӿ]")


def uz_mini_test(**patch_item: Any) -> dict[str, Any]:
    """Маленький валидный тест пары ru-uz: по 3 задания в клетке область × полоса A0–B1 (формат §12.5)."""
    items = []
    for area in AREAS:
        for band in BANDS:
            for k in range(3):
                item: dict[str, Any] = {
                    "item_id": f"uz-{area[0]}-{band.lower()}-{k}", "area": area, "band": band,
                    "tags": [f"uz.{area}"], "skill_ids": [],
                    "type": {"reading": "read_choice", "listening": "listen_choice"}.get(area, "gap_choice"),
                    "instruction": {"ru": "Выберите ответ.", "uz": ""},
                    "prompt_en": "Bu soʻzning maʼnosi ___ ?" if area != "listening" else "Nima eshitdingiz?",
                    "passage_en": "Aziz Toshkentda yashaydi. U talaba." if area == "reading" else None,
                    "audio_text_en": "Men oʻzbek tilini oʻrganyapman." if area == "listening" else None,
                    "options": ["kitob", "qalam", "yoʻl"] if area != "vocabulary" else ["книга", "ручка", "дорога"],
                    "answer": k % 3,
                }
                items.append(item)
    items[0].update(patch_item)
    return {"test_id": "dx-uz-mini", "version": 1, "pair_id": "ru-uz", "audience": "adults",
            "config": {"areas": list(AREAS), "items_per_area": 5, "start_band": "A1", "min_items_assessed": 3,
                       "min_correct_per_band": 2, "followup_items": 3, "retest_days": 14, "time_limit_min": 15},
            "items": items}


def _codes(raw: dict[str, Any]) -> set[str]:
    with pytest.raises(TestInvalid) as exc:
        validate(raw)
    return {e["code"] for e in exc.value.errors}


# ---------------------------------------------------------------- формат


def test_uz_mini_test_is_valid_and_public_shape() -> None:
    test = validate(uz_mini_test())
    assert target_of(test.pair_id) == "uz" and target_of("ru-en") == "en" and target_of(None) == ""
    pub = test.items[0].public(1)
    assert pub["instruction"] == {"ru": "Выберите ответ.", "uz": ""}
    assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(pub)


@pytest.mark.parametrize(("patch", "code"), [
    ({"instruction": {"ru": "Выберите ответ.", "uz": "Javobni tanlang."}}, "LOCALE_NOT_ALLOWED"),
    ({"instruction": {"ru": "", "uz": ""}}, "TEXT_REQUIRED"),
    ({"instruction": {"ru": "Выберите ответ."}}, "LOCALE_MISSING"),
    ({"prompt_en": "Bu so'zning ___ ?"}, "UZ_APOSTROPHE"),  # ASCII-апостроф — не канон
    ({"prompt_en": "Bu ʻsoz ___ ?"}, "UZ_APOSTROPHE"),  # ʻ не после o/g
    ({"audio_text_en": "Men o’zbekman."}, "UZ_APOSTROPHE"),
    ({"prompt_en": "Это слово ___ ?"}, "UZ_SCRIPT"),
    ({"prompt_en": "Bu söz ___ ?"}, "UZ_SCRIPT"),
    ({"options": ["kitob", "qalam", "yo'l"]}, "UZ_APOSTROPHE"),
    ({"prompt_pinyin": "Nǐ hǎo."}, "PINYIN_UNEXPECTED"),
])
def test_uz_rules(patch: dict[str, Any], code: str) -> None:
    if "audio_text_en" in patch:  # первое задание — словарь: текст для синтеза — у listen_choice
        patch = {**patch, "area": "listening", "type": "listen_choice", "options": ["kitob", "qalam", "yoʻl"]}
    assert code in _codes(uz_mini_test(**patch))


def test_uz_tutuk_after_o_is_not_an_error() -> None:
    """ʼ после o/g (moʼjiza) — предупреждение каталога (UZ_APOSTROPHE_SUSPECT), не ошибка теста."""
    validate(uz_mini_test(prompt_en="Bu moʼjiza ___ ?"))


def test_uz_option_rules_and_other_pairs_unchanged() -> None:
    # перевод кириллицей в вариантах — допустим; слова порядка — изучаемый язык (кириллица — UZ_SCRIPT)
    validate(uz_mini_test(options=["книга", "ручка", "дорога"]))
    order = uz_mini_test(type="order_words", area="grammar", options=["kitob", "Bu", "мой"],
                         answer=["Bu", "мой", "kitob"])
    assert "UZ_SCRIPT" in _codes(order)
    # английский тест с узбекской инструкцией — как раньше (RU и UZ обязательны)
    en = uz_mini_test()
    en["pair_id"] = "ru-en"
    assert "TEXT_REQUIRED" in _codes(en)
    en_ok = uz_mini_test(prompt_en="Bu so'zning ___ ?")
    en_ok["pair_id"] = "ru-en"
    for it in en_ok["items"]:
        it["instruction"] = {"ru": "Выберите ответ.", "uz": "Javobni tanlang."}
    validate(en_ok)  # у английского апострофы и письмо текстов не проверяются


# ---------------------------------------------------------------- миграция 0005


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "seed_uz_migration", ROOT / "migrations" / "versions" / "0005_seed_uz_test.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_seed_uz_loader(tmp_path: Path) -> None:
    module = _migration()
    assert module.load_seed(tmp_path / "missing") == []  # банка U4 ещё нет — миграция ничего не публикует
    assert module.load_seed(tmp_path) == []
    (tmp_path / "dx-uz-mini.v1.json").write_text(json.dumps(uz_mini_test(), ensure_ascii=False), encoding="utf-8")
    assert [t["test_id"] for t in module.load_seed(tmp_path)] == ["dx-uz-mini"]
    bad = uz_mini_test(instruction={"ru": "Выберите ответ.", "uz": "Javobni tanlang."})
    (tmp_path / "dx-uz-mini.v1.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(RuntimeError, match="LOCALE_NOT_ALLOWED"):
        module.load_seed(tmp_path)
    (tmp_path / "dx-uz-mini.v1.json").write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not a JSON"):
        module.load_seed(tmp_path)


# ---------------------------------------------------------------- банк U4


@pytest.mark.skipif(not SEED_UZ.exists(), reason=NO_BANK)
def test_bank_shape_and_coverage() -> None:
    raw = json.loads(SEED_UZ.read_text(encoding="utf-8"))
    test = validate(raw)
    assert (test.test_id, test.version, test.pair_id, test.audience) == ("dx-uz-adult", 1, "ru-uz", "adults")
    assert test.config.start_band == "A1" and test.config.items_per_area == 5 and test.config.min_correct_per_band == 2
    assert 40 <= len(test.items) <= 50 and {i.band for i in test.items} == set(BANDS)
    need = test.config.items_per_area + test.config.followup_items
    for area in AREAS:
        mine = [i for i in test.items if i.area == area]
        assert len(mine) >= need, area
        bands = Counter(i.band for i in mine)
        assert all(bands[b] >= 2 for b in BANDS), (area, bands)
    types = Counter(i.type for i in test.items)
    assert types["order_words"] >= 3 and types["listen_choice"] >= 8 and types["read_choice"] >= 4
    keys = Counter(i.answer for i in test.items if isinstance(i.answer, int))
    assert len(keys) >= 3 and max(keys.values()) <= len(test.items) // 2
    for i in test.items:
        assert i.instruction["uz"] == "" and i.instruction["ru"].strip(), i.item_id
        assert all(t.startswith("uz.") for t in i.tags), i.item_id
        for text in (i.prompt_en, i.passage_en, i.audio_text_en):
            if text:
                assert script_issue(text) is None and not apostrophe_issues(text).errors, (i.item_id, text)
        if i.audio_text_en is not None:
            assert not CYR.search(i.audio_text_en), i.item_id
        if i.type == "order_words":
            assert list(i.options) != list(i.answer) and not any(CYR.search(o) for o in i.options), i.item_id


@pytest.mark.skipif(not SEED_UZ.exists(), reason=NO_BANK)
def test_bank_published_by_migration_list() -> None:
    assert [t["test_id"] for t in _migration().load_seed()] == ["dx-uz-adult"]


# ---------------------------------------------------------------- сессия по API


async def _uz_test(env: Any) -> dict[str, Any]:
    """Опубликованный тест пары ru-uz: банк U4 (миграция 0005) или маленький тест того же формата (вставка)."""
    if SEED_UZ.exists():
        return dict(json.loads(SEED_UZ.read_text(encoding="utf-8")))
    raw = uz_mini_test()
    await env.sql(
        "INSERT INTO tests (test_id, version, status, pair_id, audience, config, items, checksum, created_by, "
        "published_at, published_by) VALUES (:t, 1, 'published', 'ru-uz', 'adults', CAST(:c AS jsonb), "
        "CAST(:i AS jsonb), :h, 'test', now(), 'test')",
        t=raw["test_id"], c=json.dumps(raw["config"]), i=json.dumps(raw["items"], ensure_ascii=False),
        h=checksum({"config": raw["config"], "items": raw["items"]}))
    return raw


def _published_pair(env: Any) -> None:
    env.catalog.pairs = [p for p in env.catalog.pairs if p["pair_id"] != "ru-uz"] + [dict(UZ_PAIR)]


async def test_uz_diagnostic_session_by_api(env, user) -> None:
    _published_pair(env)
    raw = await _uz_test(env)
    by_id = {i["item_id"]: i for i in raw["items"]}
    r = await env.c.get("/internal/v1/diagnostics/state", params={"pair_id": "ru-uz"}, headers=env.h(user))
    assert r.status_code == 200 and r.json()["status"] == "none" and r.json()["audience"] == "adults", r.text
    session = await env.start(user, pair_id="ru-uz")
    assert session["test_version"] == f"{raw['test_id']}@1" and session["pair_id"] == "ru-uz"
    shown = await env.run(user, session, up_to("A1"))
    assert shown
    for item in shown:
        assert_no_keys(item)
        assert item["instruction"]["uz"] == "" and item["instruction"]["ru"]  # К5: только RU
        assert not {"prompt_pinyin", "passage_pinyin", "options_pinyin"} & set(item)
        assert by_id[item["item_id"]]["prompt_en"] == item["prompt_en"]
    listening = [i for i in shown if i["area"] == "listening"]
    assert listening and all(i["audio_text_en"] and not CYR.search(i["audio_text_en"]) for i in listening)
    result = await env.finish(user, session)
    assert result["pair_id"] == "ru-uz" and result["provisional_level"] == "A1"
    # английская диагностика того же ученика — отдельная пара, задания с RU и UZ инструкцией
    other = await env.start(user)
    assert other["test_version"] == "dx-en-adult@1"
    r = await env.c.get(f"/internal/v1/diagnostics/sessions/{other['session_id']}/next", headers=env.h(user))
    assert r.json()["instruction"]["uz"]


async def test_uz_listening_unavailable_and_kids(env, user) -> None:
    """К7: нет ни серверного голоса пары, ни голоса uz на устройстве — Mini App сообщает listening-unavailable:
    аудирование не оценивается; детям пары ru-uz нет (К11)."""
    _published_pair(env)
    await _uz_test(env)
    session = await env.start(user, pair_id="ru-uz")
    url = f"/internal/v1/diagnostics/sessions/{session['session_id']}"
    assert (await env.c.post(f"{url}/listening-unavailable", headers=env.h(user))).status_code == 204
    shown = await env.run(user, session, up_to("A2"))
    assert shown and not [i for i in shown if i["area"] == "listening"]
    result = await env.finish(user, session)
    listening = next(a for a in result["areas"] if a["area"] == "listening")
    assert listening["status"] == "not_assessed" and listening["reason"] == "no_speech_voice"
    kid = uuid.uuid4()
    r = await env.c.post("/internal/v1/diagnostics/sessions", params={"audience": "kids"}, json={"pair_id": "ru-uz"},
                         headers={**env.h(kid), "Idempotency-Key": f"key-{uuid.uuid4()}"})
    assert r.status_code == 409 and r.json()["code"] == "PAIR_NOT_AVAILABLE", r.text
