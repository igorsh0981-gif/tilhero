"""billing: цены каталога v1 в Telegram Stars (релиз 8.1 — продажи только звёздами, решение владельца 29.11.2026).

Владелец утвердил: `plus_30d` — 250 ⭐ (нативная подписка Stars, 30 дней), `plus_90d` — 650 ⭐ (разовый платёж), пакеты
тилов пропорционально — `til_100` 25 ⭐, `til_550` 125 ⭐, `til_1200` 250 ⭐ (PLAN О1 закрыт).

Миграция вписывает цены **только** в черновик каталога v1 из миграции 0001: черновик есть, это версия 1 и ни у одного
товара нет `price_stars`. Иначе (каталог уже активирован — стенд dev/test, сотрудник правил черновик, вписал цены или
создал другую версию) — ничего не трогает: правки сотрудника важнее. Хэш черновика пересчитывается так же, как в коде
(`domain/common.canonical_hash`: sha256 канонического JSON — ключи по порядку, без пробелов, UTF-8); `validated_hash`
сбрасывается — черновик изменён, его снова нужно «Проверить». Активирует каталог сотрудник в админке («Деньги» →
«Тарифы и товары» → «Проверить» → «Активировать», step-up) — DEPLOYMENT §13.

Откат (downgrade) возвращает пустые `price_stars`, только если черновик v1 всё ещё ровно тот, что записала эта миграция
(тот же хэш); иначе ничего не трогает.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""
import copy
import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# цены в Stars, утверждённые владельцем 29.11.2026 (целые звёзды, ADR-0001); подписка Stars ≤ 10 000 (Bot API)
STARS_PRICES: dict[str, int] = {"plus_30d": 250, "plus_90d": 650, "til_100": 25, "til_550": 125, "til_1200": 250}
COMMENT = "Каталог v1 (миграция 0002): цены в Stars — решение владельца 29.11.2026; продажи только звёздами (релиз 8.1)"
COMMENT_0001 = "Каталог v1 (миграция 0001): цены сайта В2 и В5, цены в Stars — О1, реквизиты — О4"


def _canonical_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _table() -> sa.TableClause:
    return sa.table("catalog_versions", sa.column("version"), sa.column("status"), sa.column("payload", pg.JSONB()),
                    sa.column("payload_hash"), sa.column("validated_hash"), sa.column("comment"),
                    sa.column("updated_at"))


def _draft_v1() -> dict[str, Any] | None:
    """Черновик каталога версии 1 (payload — dict) или None."""
    t = _table()
    row = op.get_bind().execute(sa.select(t.c.version, t.c.payload).where(t.c.status == "draft")).first()
    if row is None or row.version != 1 or not isinstance(row.payload, dict):
        return None
    return dict(row.payload)


def _products(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = payload.get("products")
    return [p for p in items if isinstance(p, dict)] if isinstance(items, list) else []


def with_stars_prices(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Черновик с ценами в Stars или None — трогать нельзя (у какого-то товара цена уже есть или нет товаров)."""
    products = _products(payload)
    if not products or any(p.get("price_stars") is not None for p in products):
        return None
    out = copy.deepcopy(payload)
    for p in _products(out):
        code = p.get("code")
        if isinstance(code, str) and code in STARS_PRICES:
            p["price_stars"] = STARS_PRICES[code]
    return out


def _write(payload: dict[str, Any], comment: str) -> None:
    t = _table()
    op.get_bind().execute(t.update().where(t.c.status == "draft", t.c.version == 1).values(
        payload=payload, payload_hash=_canonical_hash(payload), validated_hash=None, comment=comment,
        updated_at=datetime.now(UTC)))


def upgrade() -> None:
    draft = _draft_v1()
    if draft is None:
        return
    priced = with_stars_prices(draft)
    if priced is not None:
        _write(priced, COMMENT)


def downgrade() -> None:
    draft = _draft_v1()
    if draft is None:
        return
    bare = copy.deepcopy(draft)
    for p in _products(bare):
        if p.get("code") in STARS_PRICES:
            p["price_stars"] = None
    # ровно то, что записала upgrade (тот же хэш) — иначе черновик правил сотрудник, не трогаем
    again = with_stars_prices(bare)
    if again is None or _canonical_hash(again) != _canonical_hash(draft):
        return
    _write(bare, COMMENT_0001)
