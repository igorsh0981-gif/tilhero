"""Автопрогрев озвучки узбекского (релиз 11.1): tts сам, после старта и в фоне, озвучивает тексты узбекского контента,
которых ещё нет в постоянном хранилище. Прогрев скриптом (`scripts/warm_uz.py`) идёт по приватной сети Railway — из
песочницы разработки и с машины владельца она недоступна, поэтому прогрев переехал внутрь tts.

- Включается `TTS_UZ_AUTOWARM=true` вместе с `TTS_UZ_ENABLED=true` (по умолчанию выключен).
- Список текстов — `TTS_UZ_WARM_TEXTS` (в образе `/app/data/uz_texts.json`; генерирует `scripts/gen_uz_texts.py` из
  сида catalog и банка diagnostics тем же сбором, что `warm_uz.py`: реплика сценария — голосом персонажа, остальное —
  `uz-UZ`), скорости — `TTS_UZ_WARM_SPEEDS` (`normal`).
- Путь каждой записи — тот же, что `POST /internal/v1/speech/prepare` (`UzSpeech.prepare`): уже в хранилище — `hit` без
  синтеза, есть в Redis — переносится, иначе синтез → хранилище и Redis; правила текста — `prepare_text` маршрута.
  Повторный старт (выкладка, перезапуск) идёт по списку заново и быстро пропускает готовое — продолжает с того места,
  где остановился; два tts не пишут один файл дважды (запись атомарна).
- Не мешает ученикам: не больше `TTS_UZ_WARM_CONCURRENCY` записей сразу, синтез — в общей очереди узбекского с
  приоритетом прогрева (`gate.WARM`): ждущий живой запрос получает место раньше; идущий синтез не прерывается.
- Ждёт движок: пока сервис синтеза (`tts-uz`) не готов или пропал посреди прогрева — пауза и повтор той же записи (не
  пропуск). Хранилище переполнено (507 STORE_FULL) или недоступно — остановка с записью в лог. Сбой синтеза одного
  текста — ошибка в итоге и один повтор в конце прохода (досчитанный по таймауту звук к тому времени лежит в Redis).
- Лог: старт, прогресс раз в `TTS_UZ_WARM_LOG_EVERY` текстов и итог (`uz autowarm done`: hit, miss, ошибки по видам,
  пропущенные, время синтеза, объём хранилища) — без текстов.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, cast

from redis.asyncio import Redis

from tilhero_tts.settings import UZ_VARIANTS, Settings, Variant
from tilhero_tts.store import StoreFull, StoreUnavailable
from tilhero_tts.uz.gate import WARM
from tilhero_tts.uz.speech import SpeechFailed, UzSpeech, VoiceUnavailable
from tilhero_tts.uz.text import prepare_text

log = logging.getLogger("tilhero.tts.uz.autowarm")

# пауза после старта (сервис поднимает Redis и пробует движок) и между проверками готовности движка
START_DELAY_S: Final = 5.0
WAIT_INTERVAL_S: Final = 30.0
WAIT_LOG_EVERY_S: Final = 600.0


@dataclass(frozen=True)
class WarmItem:
    text: str
    variant: Variant
    speed: str


def load_texts(path: Path) -> list[tuple[str, Variant]]:
    """Список `data/uz_texts.json`: {"items": [[текст, голос], …]}. Неверная запись — ValueError (файл генерируется)."""
    data = json.loads(path.read_text("utf-8"))
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("uz_texts: no items")
    out: list[tuple[str, Variant]] = []
    for item in items:
        if not (isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and item[1] in UZ_VARIANTS):
            raise ValueError("uz_texts: bad item")
        out.append((item[0], cast(Variant, item[1])))
    return out


def plan(texts: list[tuple[str, Variant]], speeds: tuple[str, ...]) -> list[WarmItem]:
    """Записи прогрева в порядке списка: текст × скорость (голос — из списка), без повторов."""
    seen: dict[WarmItem, None] = {}
    for text, variant in texts:
        for speed in speeds:
            seen.setdefault(WarmItem(text, variant, speed), None)
    return list(seen)


@dataclass
class WarmReport:
    total: int = 0
    done: int = 0
    hit: int = 0
    miss: int = 0
    skipped: int = 0  # текст не проходит правила прогрева (как 422 маршрута)
    errors: dict[str, int] = field(default_factory=dict)
    synth_ms: int = 0
    seconds: float = 0.0
    stopped: str | None = None  # texts | closed | disabled | store | store_full

    def fields(self) -> dict[str, object]:
        return {"total": self.total, "done": self.done, "hit": self.hit, "miss": self.miss, "skipped": self.skipped,
                "errors": dict(self.errors), "synth_ms": self.synth_ms, "seconds": round(self.seconds, 1),
                "stopped": self.stopped}


class AutoWarm:
    def __init__(self, speech: UzSpeech, settings: Settings, cache: Callable[[], Redis | None], *,
                 start_delay: float | None = None, wait_interval: float | None = None) -> None:
        self.speech = speech
        self.settings = settings
        self.cache = cache
        self.start_delay = START_DELAY_S if start_delay is None else start_delay
        self.wait_interval = WAIT_INTERVAL_S if wait_interval is None else wait_interval
        self.report = WarmReport()
        self._next = 0

    # ---------- готовность

    async def _engine_ready(self) -> bool:
        """Ждать, пока движок узбекского готов (проба сервиса синтеза). False — прогрев останавливается."""
        waited_log = 0.0
        while True:
            if self.speech.closed:
                self.report.stopped = "closed"
                return False
            if not self.speech.enabled:
                self.report.stopped = "disabled"
                return False
            if await self.speech.state() == "ok":
                return True
            now = time.monotonic()
            if now - waited_log >= WAIT_LOG_EVERY_S:
                waited_log = now
                log.info("uz autowarm waits for the voice engine", extra={"done": self.report.done,
                                                                          "total": self.report.total})
            await asyncio.sleep(self.wait_interval)

    # ---------- одна запись

    async def _one(self, item: WarmItem, retry: list[WarmItem] | None) -> None:
        report = self.report
        text = prepare_text(item.text, self.settings.tts_max_text_chars)
        if text is None:
            report.skipped += 1
            return
        while True:
            if self.speech.closed:
                report.stopped = "closed"
                return
            try:
                result = await self.speech.prepare(text, item.variant, item.speed, self.cache(), priority=WARM)
            except StoreFull:
                report.stopped = "store_full"
                log.warning("uz autowarm stopped: store is full (TTS_UZ_STORE_MAX_MB)", extra=report.fields())
                return
            except (StoreUnavailable, OSError) as exc:
                report.stopped = "store"
                log.error("uz autowarm stopped: store unavailable", extra={"error_type": type(exc).__name__,
                                                                           **report.fields()})
                return
            except VoiceUnavailable:
                # сервис синтеза перезапускается или ещё грузит модель — ждать и повторить эту же запись
                if not await self._engine_ready():
                    return
                continue
            except SpeechFailed as exc:
                if self.speech.closed:
                    report.stopped = "closed"
                    return
                kind = str(exc) or type(exc).__name__
                report.errors[kind] = report.errors.get(kind, 0) + 1
                if retry is not None:
                    retry.append(item)
                return
            break
        if result.get("cache") == "hit":
            report.hit += 1
        else:
            report.miss += 1
            ms = result.get("ms")
            report.synth_ms += ms if isinstance(ms, int) else 0

    async def _pass(self, items: list[WarmItem], retry: list[WarmItem] | None) -> None:
        self._next = 0

        async def worker() -> None:
            while self.report.stopped is None and self._next < len(items):
                item = items[self._next]
                self._next += 1
                await self._one(item, retry)
                if retry is not None:
                    self.report.done += 1
                    if self.report.done % self.settings.tts_uz_warm_log_every == 0:
                        log.info("uz autowarm progress", extra={**self.report.fields(),
                                                                "store": self.speech.store_status()})

        await asyncio.gather(*(worker() for _ in range(self.settings.tts_uz_warm_concurrency)))

    # ---------- проход

    async def run(self) -> WarmReport:
        report = self.report
        started = time.monotonic()
        path = self.settings.uz_warm_texts_path
        try:
            texts = load_texts(path)
        except (OSError, ValueError) as exc:
            report.stopped = "texts"
            log.error("uz autowarm: texts list is unreadable", extra={"error_type": type(exc).__name__,
                                                                       "path": str(path)})
            return report
        items = plan(texts, self.settings.uz_warm_speeds)
        report.total = len(items)
        await asyncio.sleep(self.start_delay)
        if not await self._engine_ready():
            return report
        if self.speech.store.state != "ok":
            report.stopped = "store"
            log.error("uz autowarm: store unavailable (TTS_UZ_STORE_DIR, volume)",
                      extra={"store": self.speech.store_status()})
            return report
        log.info("uz autowarm started", extra={"total": report.total, "speeds": list(self.settings.uz_warm_speeds),
                                               "concurrency": self.settings.tts_uz_warm_concurrency,
                                               "store": self.speech.store_status()})
        retry: list[WarmItem] = []
        await self._pass(items, retry)
        if retry and report.stopped is None:  # один повтор сбоев (по таймауту звук мог досчитаться в Redis)
            failed = sum(report.errors.values())
            report.errors.clear()
            await self._pass(retry, None)
            report.errors = {k: v for k, v in report.errors.items() if v}
            log.info("uz autowarm retried failures", extra={"retried": failed, "still_failed": sum(
                report.errors.values())})
        report.seconds = time.monotonic() - started
        log.info("uz autowarm done", extra={**report.fields(), "store": self.speech.store_status()})
        return report

    async def run_safe(self) -> None:
        """Фоновая задача: неожиданный сбой — в лог (иначе исключение фоновой задачи пропало бы молча)."""
        try:
            await self.run()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("uz autowarm crashed", extra={"error_type": type(exc).__name__, **self.report.fields()})
