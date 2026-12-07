"""Релиз 11.1: автопрогрев озвучки узбекского в tts (`TTS_UZ_AUTOWARM`) и очередь с приоритетом живых запросов.

- Очередь узбекского (`uz/gate.py`): ждущий живой запрос получает место раньше прогрева, живой запрос поднимает
  приоритет ждущего синтеза прогрева того же текста, снятый ждущий не занимает место.
- Автопрогрев: тот же путь, что `/speech/prepare` (хранилище и Redis, правила текста маршрута — пропуск), повторный
  старт — только hit (продолжает с того же места), хранилище полно — остановка, движок пропал — ожидание и повтор той же
  записи (без пропуска), сбой синтеза — один повтор в конце; живой запрос — впереди очереди прогрева; запуск из старта
  tts только при TTS_UZ_ENABLED и TTS_UZ_AUTOWARM; прогресс и итог — в лог без текстов.
- Список текстов `data/uz_texts.json` синхронен с сидом (CI ловит изменённый сид без перегенерации) и проходит правила
  прогрева целиком.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_tts_uz import UzEnv, _files, uz_env

from tilhero_tts.uz import FakeUzSynthesizer
from tilhero_tts.uz import autowarm as autowarm_mod
from tilhero_tts.uz.autowarm import AutoWarm, load_texts, plan
from tilhero_tts.uz.base import EngineUnavailable, UzAudio
from tilhero_tts.uz.gate import LIVE, WARM, PriorityGate
from tilhero_tts.uz.text import prepare_text

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DATA = Path(__file__).resolve().parents[1] / "data" / "uz_texts.json"


def texts_file(tmp_path: Path, items: list[list[str]]) -> Path:
    path = tmp_path / "uz_texts.json"
    path.write_text(json.dumps({"items": items}, ensure_ascii=False), "utf-8")
    return path


def warmer(e: UzEnv) -> AutoWarm:
    return AutoWarm(e.app.state.uz, e.settings, lambda: e.app.state.audio_cache, start_delay=0, wait_interval=0.01)


# ---------------------------------------------------------------- очередь с приоритетом


async def test_gate_serves_live_before_warm_in_arrival_order() -> None:
    gate = PriorityGate(1)
    order: list[str] = []
    holder = gate.ticket(WARM)
    await gate.acquire(holder)

    async def take(name: str, priority: int) -> None:
        async with gate.ticket(priority):
            order.append(name)
            await asyncio.sleep(0)

    tasks = [asyncio.create_task(take(n, p)) for n, p in (("w1", WARM), ("w2", WARM), ("l1", LIVE), ("l2", LIVE))]
    await asyncio.sleep(0.01)
    assert gate.waiting == 4 and gate.waiting_live() == 2
    gate.release(holder)
    await asyncio.gather(*tasks)
    assert order == ["l1", "l2", "w1", "w2"] and gate.active == 0


async def test_gate_promote_and_cancel_while_waiting() -> None:
    gate = PriorityGate(1)
    holder = gate.ticket(WARM)
    await gate.acquire(holder)
    order: list[str] = []
    warm_ticket = gate.ticket(WARM)

    async def take(name: str, ticket: Any) -> None:
        async with ticket:
            order.append(name)

    first = asyncio.create_task(take("first-warm", gate.ticket(WARM)))
    promoted = asyncio.create_task(take("promoted", warm_ticket))
    dropped = asyncio.create_task(take("dropped", gate.ticket(LIVE)))
    await asyncio.sleep(0.01)
    warm_ticket.promote()  # ученик ждёт тот же текст, что и прогрев
    dropped.cancel()  # снятый ждущий (живой лимит) места не занимает
    await asyncio.sleep(0.01)
    gate.release(holder)
    await asyncio.gather(first, promoted, return_exceptions=True)
    assert order == ["promoted", "first-warm"] and gate.active == 0 and gate.waiting == 0


# ---------------------------------------------------------------- автопрогрев


def logged(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    """JSON-строки лога сервиса (tilhero_common.logging пишет в stdout)."""
    out = []
    for line in capsys.readouterr().out.splitlines():
        if line.startswith("{"):
            out.append(json.loads(line))
    return out


async def test_autowarm_fills_store_skips_invalid_then_resumes_with_hits(tmp_path: Path,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    path = texts_file(tmp_path, [["Salom", "uz-UZ"], ["Salom", "uz-UZ"], ["Assalomu alaykum! Nima ichasiz?", "uz-UZ-m"],
                                 ["Привет", "uz-UZ"], ["O'n bir", "uz-UZ"], ["Ayşe keldi", "uz-UZ"],
                                 ["x" * 201, "uz-UZ"]])
    async for e in uz_env(tmp_path, tts_uz_warm_texts=str(path), tts_uz_warm_log_every=2):
        report = await warmer(e).run()
        # повтор «Salom» убран; кириллица, чужая буква и > 200 знаков — пропуск (маршрут ответил бы 422)
        assert (report.total, report.miss, report.hit, report.skipped, report.errors, report.stopped) == (
            6, 3, 0, 3, {}, None)
        assert sorted(c[:2] for c in e.engine.calls) == sorted([("Salom", ""), ("Assalomu alaykum! Nima ichasiz?", ""),
                                                                ("Oʻn bir", "")])
        assert len(_files(tmp_path / "store")) == 3
        # ученик получает звук из Redis без синтеза
        r = await e.speak("Oʻn bir", "uz-UZ")
        assert (r.status_code, r.headers["x-tts-source"]) == (200, "redis") and len(e.engine.calls) == 3
        # повторный старт (выкладка): готовое — hit без синтеза
        again = await warmer(e).run()
        assert (again.hit, again.miss, len(e.engine.calls)) == (3, 0, 3)
        records = [r for r in logged(capsys) if r["logger"] == "tilhero.tts.uz.autowarm"]
        messages = [r["msg"] for r in records]
        assert messages.count("uz autowarm started") == 2 and messages.count("uz autowarm done") == 2
        assert messages.count("uz autowarm progress") == 6  # раз в 2 записи: по 3 на каждый из двух запусков
        done = next(r for r in records if r["msg"] == "uz autowarm done")
        assert (done["total"], done["miss"], done["skipped"], done["store"]["files"]) == (6, 3, 3, 3)
        assert "Salom" not in json.dumps(records, ensure_ascii=False)  # без текстов


async def test_autowarm_continues_after_partial_warm(tmp_path: Path) -> None:
    path = texts_file(tmp_path, [["Bir", "uz-UZ"], ["Ikki", "uz-UZ"], ["Uch", "uz-UZ"]])
    async for e in uz_env(tmp_path, tts_uz_warm_texts=str(path)):
        assert (await e.prepare("Ikki")).json()["cache"] == "miss"  # прошлый прогрев успел одну запись
        report = await warmer(e).run()
        assert (report.hit, report.miss) == (1, 2) and [c[0] for c in e.engine.calls] == ["Ikki", "Bir", "Uch"]


async def test_autowarm_slow_speed_when_configured(tmp_path: Path) -> None:
    path = texts_file(tmp_path, [["Choy", "uz-UZ"]])
    async for e in uz_env(tmp_path, tts_uz_warm_texts=str(path), tts_uz_warm_speeds="normal,slow"):
        report = await warmer(e).run()
        assert report.miss == 2 and sorted(c[2] for c in e.engine.calls) == [0.85, 1.0]


async def test_autowarm_stops_when_store_full(tmp_path: Path) -> None:
    path = texts_file(tmp_path, [["Bir", "uz-UZ"], ["Ikki", "uz-UZ"], ["Uch", "uz-UZ"]])
    async for e in uz_env(tmp_path, tts_uz_warm_texts=str(path)):
        e.app.state.uz.store.max_bytes = 1
        report = await warmer(e).run()
        assert report.stopped == "store_full" and report.miss == 0 and len(e.engine.calls) == 1
        assert _files(tmp_path / "store") == []


class FlakyEngine(FakeUzSynthesizer):
    """Сервис синтеза: недоступен (перезапуск tts-uz) — проба false, синтез — EngineUnavailable."""

    def __init__(self) -> None:
        super().__init__()
        self.available = False
        self.down_after: int | None = None

    async def probe(self) -> bool:
        return self.available

    async def synthesize(self, text: str, voice: str, speed: float) -> UzAudio:
        if not self.available:
            raise EngineUnavailable("tts-uz restarts")
        audio = await super().synthesize(text, voice, speed)
        if self.down_after is not None and len(self.calls) >= self.down_after:
            self.available, self.down_after = False, None
            asyncio.get_running_loop().call_later(0.05, setattr, self, "available", True)
        return audio


async def test_autowarm_waits_for_engine_and_retries_same_item(tmp_path: Path) -> None:
    path = texts_file(tmp_path, [["Bir", "uz-UZ"], ["Ikki", "uz-UZ"], ["Uch", "uz-UZ"]])
    engine = FlakyEngine()
    async for e in uz_env(tmp_path, engine=engine, tts_uz_warm_texts=str(path)):
        engine.down_after = 1  # после первой записи сервис синтеза пропадает на 50 мс
        task = asyncio.create_task(warmer(e).run())
        await asyncio.sleep(0.05)
        assert not task.done() and engine.calls == []  # ждёт готовности сервиса синтеза
        engine.available = True
        report = await asyncio.wait_for(task, 5)
        assert (report.miss, report.errors, report.skipped) == (3, {}, 0)
        assert [c[0] for c in engine.calls] == ["Bir", "Ikki", "Uch"]  # «Ikki» не пропущена, а повторена


async def test_autowarm_retries_failures_once(tmp_path: Path) -> None:
    path = texts_file(tmp_path, [["Bir", "uz-UZ"], ["Ikki", "uz-UZ"]])
    engine = FakeUzSynthesizer()
    async for e in uz_env(tmp_path, engine=engine, tts_uz_warm_texts=str(path)):
        engine.fail = RuntimeError("model crashed")
        report = await warmer(e).run()
        assert report.errors == {"RuntimeError": 2} and report.miss == 0  # повтор тоже не удался
        engine.fail = None
        report = await warmer(e).run()
        assert (report.errors, report.miss) == ({}, 2)


async def test_live_request_jumps_the_warm_queue(tmp_path: Path) -> None:
    """TTS_UZ_CONCURRENCY=1, два потока прогрева: ждущий в очереди прогрев пропускает вперёд живой запрос ученика."""
    path = texts_file(tmp_path, [["Bir", "uz-UZ"], ["Ikki", "uz-UZ"], ["Uch", "uz-UZ"], ["Toʻrt", "uz-UZ"]])
    engine = FakeUzSynthesizer(delay=0.1)
    async for e in uz_env(tmp_path, engine=engine, tts_uz_warm_texts=str(path), tts_uz_warm_concurrency=2,
                          tts_uz_live_timeout_seconds=2):
        task = asyncio.create_task(warmer(e).run())
        for _ in range(1000):
            if engine.started >= 1:
                break
            await asyncio.sleep(0.005)
        assert e.app.state.uz.queue().waiting == 1  # второй поток прогрева ждёт место
        r = await e.speak("Rahmat, ustoz!", "uz-UZ")
        assert (r.status_code, r.headers["x-tts-source"]) == (200, "live")
        await asyncio.wait_for(task, 5)
        calls = [c[0] for c in engine.calls]
        # живой запрос — сразу за идущим синтезом, до ждущего в очереди прогрева (какой из двух потоков прогрева
        # занял место первым — решает планировщик)
        assert calls[1] == "Rahmat, ustoz!" and sorted(calls[:1] + calls[2:]) == sorted(["Bir", "Ikki", "Uch", "Toʻrt"])


async def test_started_with_service_only_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autowarm_mod, "START_DELAY_S", 0.0)
    path = texts_file(tmp_path, [["Salom", "uz-UZ"], ["Xayr", "uz-UZ-m"]])
    async for e in uz_env(tmp_path, tts_uz_autowarm=True, tts_uz_warm_texts=str(path)):
        warm = e.app.state.uz_autowarm
        assert warm is not None
        for _ in range(500):
            if warm.report.seconds:
                break
            await asyncio.sleep(0.01)
        assert (warm.report.miss, warm.report.stopped) == (2, None)
        assert (await e.voices())["uz_store"]["files"] == 2
    for kw in ({"tts_uz_autowarm": False}, {"tts_uz_enabled": False, "tts_uz_autowarm": True}):
        async for e in uz_env(tmp_path / str(len(kw)), tts_uz_warm_texts=str(path), **kw):
            assert e.app.state.uz_autowarm is None


async def test_unreadable_texts_list_stops_with_log(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"items": [["Salom", "en-GB"]]}', "utf-8")
    async for e in uz_env(tmp_path, tts_uz_warm_texts=str(bad)):
        report = await warmer(e).run()
        assert report.stopped == "texts" and e.engine.calls == []
        assert "uz autowarm: texts list is unreadable" in [r["msg"] for r in logged(capsys)]


# ---------------------------------------------------------------- список текстов


def _gen() -> Any:
    spec = importlib.util.spec_from_file_location("tts_test_gen_uz_texts", SCRIPTS / "gen_uz_texts.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_texts_file_matches_seed() -> None:
    """Сид catalog / diagnostics seed/uz поменяли, а data/uz_texts.json — нет: перегенерировать
    `uv run --offline python services/tts/scripts/gen_uz_texts.py`."""
    assert DATA.read_text("utf-8") == _gen().build(), "uz_texts.json отстал от сида — запустите gen_uz_texts.py"


def test_texts_file_is_warmable_and_like_warm_uz() -> None:
    items = load_texts(DATA)
    head = json.loads(DATA.read_text("utf-8"))
    assert len(items) == head["count"] > 3000 and set(head["by_voice"]) == {"uz-UZ", "uz-UZ-m"}
    # каждый текст проходит правила прогрева (иначе автопрогрев пропустил бы его)
    assert all(prepare_text(text, 400) == text for text, _ in items)
    # реплики сценариев — голосом персонажа (мужские голоса есть), слова и примеры — uz-UZ
    assert head["by_voice"]["uz-UZ-m"] > 50
    assert len(plan(items, ("normal",))) == len(items) and len(plan(items, ("normal", "slow"))) == 2 * len(items)
