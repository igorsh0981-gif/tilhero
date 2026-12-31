"""31.12.2026 «Итоги 2026 года»: рассылка запускается при выкладке (system:release) — по поручению владельца

Владелец 31.12.2026 12:58: «У меня нет доступа к администрации сейчас. Запускать тебе». Рассылка, которую сотрудник
создал бы в админке «Рассылки», заводится миграцией сразу запланированной — как заметки «Что нового» в
experience-config: та же проверка содержимого (`campaigns.check_content`), аудит в outbox той же транзакции
(`campaign.created` и `campaign.scheduled`, actor_type system, actor_id system:release, без текстов), дальше — обычный
путь рассылки: `:dispatch` (n8n, 5 мин) запускает её в `send_at`, identity-consent отбирает аудиторию (согласие
product_news, статус ACTIVE, без детских профилей, подростки — с согласием родителя), тихие часы ученика, лимит
частоты, «Остановить» в админке. Тексты — docs/year-2026/CAMPAIGN.md.

`send_at` — 31.12.2026 15:00 по Ташкенту; если выкладка позже — через 15 минут после неё (notifications выкладывается
последним, после Mini App с экраном «Итоги года» и experience-config — DEPLOYMENT §19). Повторный подъём не дублирует
(детерминированный id). Откат снимает рассылку, только пока она не запущена: отправленные сообщения не отзываются.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-31
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from tilhero_common.messaging import make_envelope
from tilhero_notifications import audit
from tilhero_notifications.campaigns import check_content, normalized_content

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

CAMPAIGN_ID = uuid.uuid5(uuid.NAMESPACE_URL, "tilhero:notifications:campaign:year-2026")
ACTOR = "system:release"
SEND_AT = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)  # 15:00 Asia/Tashkent
LATEST_DELAY = timedelta(minutes=15)
REASON = "Итоги 2026 года: рассылка по поручению владельца 31.12.2026"

TITLE = "Итоги 2026 года"
ROUTE = "year_review"
SEGMENT: dict[str, Any] = {"age": ["adults", "teens"]}  # детям рассылок нет — у них заставка y2026-kids
TEXTS: dict[str, dict[str, str]] = {
    "ru": {
        "title": "Ваш 2026 год в TilHero",
        "body": "{learner_name}, ваши итоги года готовы: дни занятий, лучшая серия, слова года и ваш герой. "
                "Посмотрите, как прошёл ваш 2026, — и начните 2027 с короткого урока.",
        "button": "Смотреть итоги",
    },
    "uz": {
        "title": "TilHero bilan 2026-yilingiz",
        "body": "{learner_name}, yil yakunlaringiz tayyor: mashgʻulot kunlari, eng yaxshi seriya, yil soʻzlari va "
                "qahramoningiz. 2026-yil qanday oʻtganini koʻring va 2027-yilni qisqa darsdan boshlang.",
        "button": "Yakunlarni koʻrish",
    },
}

campaigns_table = sa.table(
    "campaigns",
    sa.column("campaign_id", pg.UUID(as_uuid=True)), sa.column("title", sa.String), sa.column("texts", pg.JSONB),
    sa.column("route", sa.String), sa.column("segment", pg.JSONB), sa.column("status", sa.String),
    sa.column("version", sa.Integer), sa.column("send_at", sa.DateTime(timezone=True)),
    sa.column("audience_complete", sa.Boolean), sa.column("created_by", sa.String),
    sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)),
    sa.column("scheduled_by", sa.String), sa.column("scheduled_at", sa.DateTime(timezone=True)),
)
outbox_table = sa.table(
    "outbox",
    sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String), sa.column("envelope", pg.JSONB),
)


def content() -> dict[str, Any]:
    """Содержимое рассылки через ту же проверку, что и рассылка из админки (тексты, плейсхолдеры, маршрут, сегмент)."""
    errors = check_content(TITLE, TEXTS, ROUTE, SEGMENT)
    if errors:
        raise RuntimeError(f"campaign {TITLE}: invalid content: {errors}")
    data = normalized_content(TITLE, TEXTS, ROUTE, SEGMENT)
    if data != {"title": TITLE, "texts": TEXTS, "route": ROUTE, "segment": SEGMENT}:
        raise RuntimeError(f"campaign {TITLE}: content is not normalized")
    return data


def send_time(now: datetime) -> datetime:
    return max(SEND_AT, now + LATEST_DELAY)


def _audit(action: str, *, before: dict[str, Any] | None, after: dict[str, Any], now: datetime) -> None:
    payload = audit.record(action, audit.CAMPAIGN, str(CAMPAIGN_ID), actor=None, before=before, after=after,
                           reason=REASON, now=now)
    payload["actor_id"] = ACTOR  # system:release — как у заметок «Что нового» при выкладке
    env = make_envelope(audit.AUDIT_EVENT, payload, producer=audit.PRODUCER)
    op.bulk_insert(outbox_table, [{"id": env.event_id, "event_type": env.event_type,
                                   "envelope": env.model_dump(mode="json")}])


def upgrade() -> None:
    bind = op.get_bind()
    data = content()  # проверено до первой записи
    if bind.execute(sa.select(campaigns_table.c.campaign_id).where(
            campaigns_table.c.campaign_id == CAMPAIGN_ID)).first() is not None:
        return  # уже заведена (повторный подъём)
    now = datetime.now(UTC)
    send_at = send_time(now)
    op.execute(campaigns_table.insert().values(
        campaign_id=CAMPAIGN_ID, **data, status="scheduled", version=2, send_at=send_at, audience_complete=False,
        created_by=ACTOR, created_at=now, updated_at=now, scheduled_by=ACTOR, scheduled_at=now))
    _audit("campaign.created", before=None,
           after={"title": data["title"], "route": data["route"], "segment": data["segment"], "status": "draft"},
           now=now)
    _audit("campaign.scheduled", before={"status": "draft"},
           after={"status": "scheduled", "send_at": send_at.isoformat().replace("+00:00", "Z"),
                  "audience_estimate": None, "send_now": False}, now=now)


def downgrade() -> None:
    # снимается, только пока не запущена: запущенная уже создала записи журнала, их не отзывают
    op.execute(sa.text("DELETE FROM campaigns WHERE campaign_id = :c AND status IN ('draft', 'scheduled')")
               .bindparams(c=CAMPAIGN_ID))
