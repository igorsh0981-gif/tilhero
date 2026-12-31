"""Итоги года ученика (Mini App «Итоги года», bff.ts YearReview): слова и фразы года, выученные, повторения, слова года.

Год — по часам Ташкента (Asia/Tashkent, пояс пилота), как у lessons. Все пары ученика (английский, китайский,
узбекский).
- `words_added` — карточки слов и фраз (kind word | phrase), появившиеся за год (кроме archived — их убрал сам ученик);
- `words_mastered` — из них «знаю» (known) или с прочной памятью (strength strong: S ≥ 21 дня, R ≥ 0.7, lapses < 2);
- `reviews` — ответы ученика в повторении за год (review_log без действий сотрудников);
- `top_words` — до пяти слов года (текст на изучаемом языке, пиньинь, перевод): сначала те, что ученик повторял чаще
  всего, затем — недавно добавленные (31.12.2026: страница «Слова года» показывает настоящие слова, а не одно число).
Ошибки (kind error) — не слова и в итоги не входят. Удалённый ученик — 410 USER_DELETED.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from tilhero_memory.domain import learners
from tilhero_memory.domain.context import Ctx
from tilhero_memory.domain.views import strength
from tilhero_memory.models import Card, ReviewLog

YEAR_TZ = ZoneInfo("Asia/Tashkent")
YEAR_MIN = 2026
WORD_KINDS = ("word", "phrase")
TOP_WORDS = 5


def bounds(year: int) -> tuple[datetime, datetime]:
    return datetime(year, 1, 1, tzinfo=YEAR_TZ), datetime(year + 1, 1, 1, tzinfo=YEAR_TZ)


async def summary(ctx: Ctx, year: int) -> dict[str, Any]:
    """MemoryYear: {year, words_added, words_mastered, reviews, pairs: [{pair_id, words}], top_words:
    [{text, pinyin, gloss, pair_id}]}."""
    start, end = bounds(year)
    uid = ctx.user_id
    async with ctx.rt.transaction() as db:
        await learners.ensure_not_deleted(db, uid)
        cards = (await db.execute(
            select(Card).where(Card.user_id == uid, Card.kind.in_(WORD_KINDS), Card.status != "archived",
                               Card.created_at >= start, Card.created_at < end)
            .order_by(Card.created_at, Card.card_id)
        )).scalars().all()
        reviews = int(await db.scalar(
            select(func.count()).select_from(ReviewLog).where(
                ReviewLog.user_id == uid, ReviewLog.created_at >= start, ReviewLog.created_at < end,
                ReviewLog.actor.not_like("staff:%"))
        ) or 0)
    now = ctx.now
    mastered = sum(1 for c in cards if c.status == "known" or strength(c, now) == "strong")
    by_pair: dict[str, int] = {}
    for c in cards:
        by_pair[c.pair_id] = by_pair.get(c.pair_id, 0) + 1
    repeated = sorted((c for c in cards if c.reps > 0), key=lambda c: (-c.reps, c.created_at, str(c.card_id)))
    recent = sorted((c for c in cards if c.reps == 0), key=lambda c: (c.created_at, str(c.card_id)), reverse=True)
    top = (repeated + recent)[:TOP_WORDS]
    return {
        "year": year,
        "words_added": len(cards),
        "words_mastered": mastered,
        "reviews": reviews,
        "pairs": [{"pair_id": p, "words": n} for p, n in sorted(by_pair.items(), key=lambda kv: (-kv[1], kv[0]))],
        "top_words": [
            {"text": c.text_en, "pinyin": c.pinyin, "gloss": dict(c.gloss), "pair_id": c.pair_id} for c in top
        ],
    }
