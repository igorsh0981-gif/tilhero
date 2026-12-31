"""«Итоги года» (bff.ts YearReview, GET /internal/v1/game/year/{year}): XP и тилы года, дни занятий, лучший день,
лучшая серия, значки, дуэли, герой. Покупки и ручные начисления — не «заработано»; обратная запись вычитает XP;
ничья — не победа; будущий год — 404; чужие начисления не видны."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any


async def _duel(env: Any, challenger: uuid.UUID, opponent: uuid.UUID, result: str, finished: str) -> None:
    await env.sql(
        "INSERT INTO duels (duel_id, challenger, opponent, pair_id, level_band, status, accept_deadline, result, "
        "idempotency_key, request_hash, created_at, finished_at, updated_at) VALUES (:d, :c, :o, 'ru-en', 'A2', "
        "'finished', :f, :r, :k, 'h', :f, :f, :f)",
        d=uuid.uuid4(), c=challenger, o=opponent, r=result, k=str(uuid.uuid4()),
        f=datetime.fromisoformat(finished))


async def test_year_summary_counts_the_learners_year(env: Any) -> None:
    me, other = uuid.uuid4(), uuid.uuid4()
    empty = await env.get(me, "year/2026")
    assert empty["xp_earned"] == 0 and empty["active_days"] == 0 and empty["best_day"] is None
    assert empty["duels"] == {"played": 0, "won": 0, "lost": 0, "draws": 0, "opponents": []}
    assert empty["hero"] is None and empty["year"] == 2026 and empty["active_dates"] == []
    await env.lesson(me)
    env.now += timedelta(days=1)
    await env.lesson(me)
    await env.lesson(me, kind="reading")
    await env.lesson(other)
    y = await env.get(me, "year/2026")
    assert y["active_days"] == 2 and len(y["active_dates"]) == 2
    assert y["active_dates"] == sorted(y["active_dates"]) and y["active_dates"][-1] == env.today.isoformat()
    assert y["xp_earned"] > 0 and y["xp_earned"] == y["xp_total"]
    assert y["best_day"]["date"] == env.today.isoformat(), "второй день — урок и чтение"
    assert y["til_earned"] >= 0
    # ручное начисление и покупка — не «заработано»: тилы года не растут
    before = y["til_earned"]
    for reason in ("manual", "purchase"):
        await env.sql(
            "INSERT INTO ledger (op_id, user_id, currency, amount, reason, source_kind, source_ref, local_date, "
            "status, actor, idempotency_key, created_at) VALUES (:o, :u, 'til', 500, :r, 'staff', 'x', :d, "
            "'confirmed', 'staff:1', :k, now())", o=uuid.uuid4(), u=me, r=reason, d=env.today, k=str(uuid.uuid4()))
    assert (await env.get(me, "year/2026"))["til_earned"] == before
    # дуэли года: победа, поражение, ничья; дуэль 2025 года не считается
    await _duel(env, me, other, "challenger", "2026-12-01T10:00:00Z")
    await _duel(env, other, me, "challenger", "2026-12-02T10:00:00Z")
    await _duel(env, other, me, "draw", "2026-12-03T10:00:00Z")
    await _duel(env, me, other, "challenger", "2025-12-31T18:30:00Z")  # 23:30 в Ташкенте — ещё 2025
    third = uuid.uuid4()
    await _duel(env, third, me, "opponent", "2026-12-04T10:00:00Z")  # победа над третьим
    y = await env.get(me, "year/2026")
    d = y["duels"]
    assert {k: d[k] for k in ("played", "won", "lost", "draws")} == {"played": 4, "won": 2, "lost": 1, "draws": 1}
    # соперники года: больше всего дуэлей — первым; карточка — как в списке дуэлей (member_id, ник, герой)
    assert [(o["played"], o["won"], o["lost"], o["draws"]) for o in d["opponents"]] == [(3, 1, 1, 1), (1, 1, 0, 0)]
    assert all(set(o) == {"member_id", "nickname", "hero", "played", "won", "lost", "draws"} for o in d["opponents"])
    assert len({o["member_id"] for o in d["opponents"]}) == 2 and str(other) not in str(d["opponents"])
    od = (await env.get(other, "year/2026"))["duels"]
    assert {k: od[k] for k in ("played", "won", "lost", "draws")} == {"played": 3, "won": 1, "lost": 1, "draws": 1}
    assert [o["played"] for o in od["opponents"]] == [3]


async def test_year_future_and_bounds(env: Any) -> None:
    me = uuid.uuid4()
    await env.get(me, "year/2025", expect=422)
    r = await env.get(me, "year/2027", expect=404)
    assert r["code"] == "YEAR_NOT_AVAILABLE"
