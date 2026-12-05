"""Спринт 11 (К11, INTERNAL_API спринта 11 §5.4, Уточнение 8): дуэли на узбекском недоступны — пара ru-uz не в списке
разрешённых DUEL_PAIRS (по умолчанию только ru-en): вызов по паре плана ru-uz или с pair_id ru-uz — 409
DUELS_NOT_AVAILABLE {pair_id} до запросов к social. Совместимость: NO_DUEL_PAIRS спринта 10, заданный в окружении,
по-прежнему закрывает свои пары поверх DUEL_PAIRS; английские дуэли не меняются, ru-uz не открывается и при старом
NO_DUEL_PAIRS='["ru-zh"]' (дописывать ru-uz в Railway не нужно)."""

from __future__ import annotations

import uuid

import pytest
from conftest import Env, make_settings
from pydantic import ValidationError
from test_social_duels import pair


async def test_duel_for_uzbek_pair_not_available(env: Env) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    social_calls = len(env.social.calls)
    out = await env.challenge(a, b, 409, pair_id="ru-uz")
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-uz"}
    assert len(env.social.calls) == social_calls  # до запросов к social
    # активная пара плана — ru-uz: вызов без pair_id и с английской парой из запроса — тоже 409 по паре плана
    await env.plan(a, pair="ru-uz")
    out = await env.challenge(a, b, 409)
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-uz"}
    out = await env.challenge(a, b, 409, pair_id="ru-en")
    assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": "ru-uz"}
    assert await env.sql("SELECT count(*) FROM duels") == [(0,)]
    assert await env.events("game.duel.challenged.v1") == []
    # обратно на английский — дуэль как раньше
    await env.plan(a, pair="ru-en")
    d = await env.challenge(a, b, pair_id="ru-en")
    assert d["pair_id"] == "ru-en" and d["status"] == "challenged"


async def test_switch_en_zh_uz_only_english_duels(env: Env) -> None:
    """Переключение ru-en → ru-zh → ru-uz → ru-en: дуэли — только на английском, отказ называет пару плана."""
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    for p in ("ru-zh", "ru-uz"):
        await env.plan(a, pair=p)
        out = await env.challenge(a, b, 409)
        assert out["code"] == "DUELS_NOT_AVAILABLE" and out["details"] == {"pair_id": p}, p
    await env.plan(a, pair="ru-en")
    assert (await env.challenge(a, b))["pair_id"] == "ru-en"


async def test_uzbek_duels_open_only_by_allow_list(env: Env) -> None:
    """ru-uz открывается только явным DUEL_PAIRS (когда появятся дуэльные наборы); NO_DUEL_PAIRS его не открывает."""
    a, b = uuid.uuid4(), uuid.uuid4()
    await pair(env, a, b)
    await env.plan(a, pair="ru-uz")
    env.settings.no_duel_pairs = []
    assert (await env.challenge(a, b, 409))["details"] == {"pair_id": "ru-uz"}
    env.settings.duel_pairs = ["ru-en", "ru-uz"]
    d = await env.challenge(a, b)
    assert d["pair_id"] == "ru-uz"


def test_duel_pairs_defaults_and_legacy_no_duel_pairs(monkeypatch: pytest.MonkeyPatch) -> None:
    s = make_settings()
    assert s.duel_pairs == ["ru-en"] and s.no_duel_pairs == []
    assert s.duels_available("ru-en")
    assert not any(s.duels_available(p) for p in ("ru-zh", "ru-uz", "ru-kk", "en-uz"))
    # старый NO_DUEL_PAIRS из окружения (спринт 10) работает: закрывает свои пары, ru-uz закрыт списком разрешённых
    monkeypatch.setenv("NO_DUEL_PAIRS", '["ru-zh"]')
    legacy = make_settings()
    assert legacy.no_duel_pairs == ["ru-zh"]
    assert legacy.duels_available("ru-en") and not legacy.duels_available("ru-zh")
    assert not legacy.duels_available("ru-uz")
    monkeypatch.setenv("NO_DUEL_PAIRS", '["ru-en"]')  # аварийный рычаг: английские дуэли выключены
    assert not make_settings().duels_available("ru-en")
    monkeypatch.delenv("NO_DUEL_PAIRS")
    monkeypatch.setenv("DUEL_PAIRS", '["ru-en", "ru-uz"]')
    opened = make_settings()
    assert opened.duel_pairs == ["ru-en", "ru-uz"] and opened.duels_available("ru-uz")
    with pytest.raises(ValidationError):
        make_settings(duel_pairs=["RU_EN"])
