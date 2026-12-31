"""Итоги года ученика (Mini App «Итоги года», bff.ts YearReview): XP и тилы года, дни занятий, лучший день, лучшая
серия, значки, дуэли, герой.

Год — по дню ученика (`ledger.local_date`, пояс ученика) для начислений; для значков и дуэлей — по часам Ташкента
(Asia/Tashkent, пояс пилота), как у lessons и memory.
- `xp_earned` — XP года за вычетом обратных записей (сумма всех операций XP года);
- `til_earned` — тилы, заработанные занятиями и наградами (без покупок, ручных начислений и обратных записей);
- `active_days` — дни года, в которые ученик получил XP за занятие; `best_day` — день с наибольшим XP за занятия;
- `streak_best` — лучшая серия ученика (счётчик learners, за всё время — продукт запущен в 2026 году);
- `badges_earned` — значки, выданные за год; `duels` — завершённые дуэли года: сыграно и выиграно (ничьи — не победы);
- `hero` — код героя и ступень (картинку Mini App берёт из игровой сводки).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_gamification.models import Badge, Duel, Learner, Ledger, Wallet

YEAR_TZ = ZoneInfo("Asia/Tashkent")
YEAR_MIN = 2026
# начисления за занятия: дни занятий и лучший день
ACTIVITY_REASONS = ("lesson", "scenario", "media", "reading", "review", "skill_demonstrated", "skill_retained",
                    "quest", "quest_bonus", "duel", "pair_lesson")
# тилы «заработаны»: занятия и награды (без покупок за Stars, магазина, ручных начислений и обратных записей)
EARNED_TIL_REASONS = (*ACTIVITY_REASONS, "registration_bonus", "referral_bonus", "league_prize", "referral_welcome")


async def summary(db: AsyncSession, user_id: uuid.UUID, year: int) -> dict[str, Any]:
    """GameYear: {year, xp_earned, til_earned, active_days, best_day: {date, xp} | null, streak_best, level, xp_total,
    badges_earned, duels: {played, won}, hero: {code, stage} | null}."""
    first, after = date(year, 1, 1), date(year + 1, 1, 1)
    start, end = datetime(year, 1, 1, tzinfo=YEAR_TZ), datetime(year + 1, 1, 1, tzinfo=YEAR_TZ)
    in_year = (Ledger.user_id == user_id, Ledger.local_date >= first, Ledger.local_date < after)
    activity = (*in_year, Ledger.currency == "xp", Ledger.amount > 0, Ledger.status == "confirmed",
                Ledger.reason.in_(ACTIVITY_REASONS))
    xp_earned = int(await db.scalar(select(func.coalesce(func.sum(Ledger.amount), 0)).where(
        *in_year, Ledger.currency == "xp")) or 0)
    til_earned = int(await db.scalar(select(func.coalesce(func.sum(Ledger.amount), 0)).where(
        *in_year, Ledger.currency == "til", Ledger.amount > 0, Ledger.status == "confirmed",
        Ledger.reason.in_(EARNED_TIL_REASONS))) or 0)
    active_days = int(await db.scalar(select(func.count(func.distinct(Ledger.local_date))).where(*activity)) or 0)
    best = (await db.execute(
        select(Ledger.local_date, func.sum(Ledger.amount).label("xp")).where(*activity)
        .group_by(Ledger.local_date).order_by(func.sum(Ledger.amount).desc(), Ledger.local_date).limit(1)
    )).first()
    badges = int(await db.scalar(select(func.count()).select_from(Badge).where(
        Badge.user_id == user_id, Badge.earned_at >= start, Badge.earned_at < end)) or 0)
    duels = (await db.execute(
        select(Duel.challenger, Duel.result).where(
            or_(Duel.challenger == user_id, Duel.opponent == user_id), Duel.status == "finished",
            Duel.finished_at >= start, Duel.finished_at < end)
    )).all()
    won = sum(1 for challenger, result in duels
              if result == ("challenger" if challenger == user_id else "opponent"))
    learner = await db.get(Learner, user_id)
    wallet = await db.get(Wallet, user_id)
    return {
        "year": year,
        "xp_earned": max(0, xp_earned),
        "til_earned": til_earned,
        "active_days": active_days,
        "best_day": {"date": best[0].isoformat(), "xp": int(best[1])} if best else None,
        "streak_best": learner.streak_best if learner else 0,
        "level": wallet.level if wallet else 1,
        "xp_total": int(wallet.xp_total) if wallet else 0,
        "badges_earned": badges,
        "duels": {"played": len(duels), "won": won},
        "hero": ({"code": learner.hero_code, "stage": learner.hero_stage}
                 if learner is not None and learner.hero_code else None),
    }
