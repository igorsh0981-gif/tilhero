"""Очередь синтеза узбекского с приоритетом (релиз 11.1): живой запрос ученика впереди прогрева.

Не больше `TTS_UZ_CONCURRENCY` синтезов сразу (как прежний семафор), но место отдаётся сначала ждущим живым запросам
(`LIVE`: `/internal/v1/speech`), затем прогреву (`WARM`: `/internal/v1/speech/prepare` и автопрогрев tts) — в порядке
прихода внутри приоритета. Идущий синтез не прерывается: живой запрос ждёт только его конца, а не всю очередь прогрева.
Живой запрос, присоединившийся к ещё ждущему синтезу прогрева того же текста (single-flight), поднимает его приоритет.
"""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, field
from typing import Final

LIVE: Final = 0
WARM: Final = 1


@dataclass(eq=False)
class Ticket:
    gate: PriorityGate
    priority: int
    seq: int
    future: asyncio.Future[None] | None = field(default=None, repr=False)
    held: bool = False

    def promote(self) -> None:
        """Поднять до живого (ещё ждущий синтез прогрева, который ждёт и ученик)."""
        self.priority = min(self.priority, LIVE)

    async def __aenter__(self) -> Ticket:
        await self.gate.acquire(self)
        return self

    async def __aexit__(self, *_: object) -> None:
        self.gate.release(self)


class PriorityGate:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.active = 0
        self._waiting: list[Ticket] = []
        self._seq = itertools.count()

    def ticket(self, priority: int) -> Ticket:
        return Ticket(self, priority, next(self._seq))

    @property
    def waiting(self) -> int:
        return len(self._waiting)

    def waiting_live(self) -> int:
        return sum(1 for t in self._waiting if t.priority == LIVE)

    async def acquire(self, ticket: Ticket) -> None:
        if self.active < self.limit and not self._waiting:
            self.active += 1
            ticket.held = True
            return
        ticket.future = asyncio.get_running_loop().create_future()
        self._waiting.append(ticket)
        try:
            await ticket.future
        except BaseException:
            if ticket in self._waiting:
                self._waiting.remove(ticket)
            elif ticket.future.done() and not ticket.future.cancelled():
                ticket.held = True  # место уже передано, а ждущий снят — вернуть место следующему
                self.release(ticket)
            raise
        ticket.held = True

    def release(self, ticket: Ticket) -> None:
        if not ticket.held:
            return
        ticket.held = False
        while self._waiting:
            nxt = min(self._waiting, key=lambda t: (t.priority, t.seq))
            self._waiting.remove(nxt)
            if nxt.future is not None and not nxt.future.done():
                nxt.future.set_result(None)  # место переходит к следующему (active не меняется)
                return
        self.active -= 1
