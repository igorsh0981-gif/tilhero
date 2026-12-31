"""31.12.2026 «Итоги 2026 года»: рассылка заводится миграцией 0005 при выкладке (system:release, по поручению владельца)
и дальше идёт обычным путём рассылки: та же проверка содержимого, аудит без текстов, запуск в send_at шагом :dispatch,
аудитория identity-consent, детям — никогда, кнопка — маршрут year_review; повторный подъём не дублирует; откат — только
пока не запущена."""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

from alembic import command
from alembic.config import Config
from conftest import RELEASE_CAMPAIGNS
from notif_testkit import SERVICE_DIR
from sqlalchemy import select, update
from test_notifications_campaigns import CBASE, campaign_rows, dispatch, get

from tilhero_common.testing import assert_event_conforms, migrate
from tilhero_notifications.campaigns import ROUTES, check_content
from tilhero_notifications.models import Campaign

CAMPAIGN = str(RELEASE_CAMPAIGNS[0])


def migration() -> ModuleType:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0005_campaign_year_2026.py"
    spec = importlib.util.spec_from_file_location("notif_migration_0005", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def alembic(env, action: str, revision: str) -> None:
    if action == "upgrade":
        await migrate(SERVICE_DIR, env.settings, revision)
        return
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = env.settings
    await asyncio.to_thread(getattr(command, action), cfg, revision)


async def release(env) -> Campaign:
    """Рассылка, как её заводит выкладка (фикстура env её убирает — у остальных тестов список рассылок пуст)."""
    await alembic(env, "stamp", "0004")
    await alembic(env, "upgrade", "head")
    async with env.runtime.transaction() as s:
        return (await s.execute(select(Campaign).where(Campaign.campaign_id == uuid.UUID(CAMPAIGN)))).scalar_one()


def test_content_passes_service_checks() -> None:
    m = migration()
    assert str(m.CAMPAIGN_ID) == CAMPAIGN and (m.revision, m.down_revision) == ("0005", "0004")
    assert check_content(m.TITLE, m.TEXTS, m.ROUTE, m.SEGMENT) == [] and m.ROUTE in ROUTES
    assert m.SEGMENT == {"age": ["adults", "teens"]}  # детям рассылок нет
    for lang in ("ru", "uz"):
        assert "{learner_name}" in m.TEXTS[lang]["body"] and m.TEXTS[lang]["button"]
    # 15:00 по Ташкенту; выкладка позже — через 15 минут после неё
    assert m.send_time(datetime(2026, 12, 31, 8, 0, tzinfo=UTC)) == datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    late = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    assert m.send_time(late) == late + timedelta(minutes=15)


async def test_release_campaign_scheduled_with_audit(env) -> None:
    m = migration()
    row = await release(env)
    assert (row.status, row.version, row.title, row.route, row.segment, row.texts) == (
        "scheduled", 2, "Итоги 2026 года", "year_review", {"age": ["adults", "teens"]}, m.TEXTS)
    assert row.created_by == row.scheduled_by == "system:release" and row.send_at is not None
    assert row.send_at >= m.SEND_AT and row.audience_count is None and row.started_at is None
    card = await get(env, CAMPAIGN)
    assert card["status"] == "scheduled" and card["route"] == "year_review"
    audits = [a for a in await env.audit() if a["object_id"] == CAMPAIGN]
    # оба события — одной транзакции миграции: порядок доставки из outbox не гарантирован
    assert sorted(a["action"] for a in audits) == ["campaign.created", "campaign.scheduled"]
    for a in audits:
        assert (a["actor_type"], a["actor_id"], a["actor_role"]) == ("system", "system:release", None)
        assert a["reason"] == "Итоги 2026 года: рассылка по поручению владельца 31.12.2026"
        assert "learner_name" not in str(a) and "Смотреть итоги" not in str(a)  # без текстов
    for e in await env.events("admin.audit.recorded.v1"):
        assert_event_conforms(e)


async def test_sent_at_send_at_by_dispatch_never_to_kids(env) -> None:
    adult, uz_adult = env.add_user(name="Алишер"), env.add_user(locale="uz", name="Dilnoza")
    parent = env.add_user()
    kid = env.add_child(parent)
    env.to_audience(adult, uz_adult, kid)
    await release(env)
    await dispatch(env)  # время не пришло — не запускается
    assert (await get(env, CAMPAIGN))["status"] == "scheduled" and env.gateway.calls == []
    async with env.runtime.transaction() as s:
        await s.execute(update(Campaign).where(Campaign.campaign_id == uuid.UUID(CAMPAIGN))
                        .values(send_at=datetime.now(UTC) - timedelta(seconds=1)))
    await dispatch(env)
    state = await get(env, CAMPAIGN)
    assert state["status"] == "done" and state["stats"]["created"] == 3, state
    by_user = {c["telegram_user_id"]: c for c in env.gateway.calls}
    ru, uz = by_user[env.telegram_id(adult)], by_user[env.telegram_id(uz_adult)]
    assert ru["text"].startswith("<b>Ваш 2026 год в TilHero</b>\nАлишер, ваши итоги года готовы")
    assert ru["buttons"] == [[{"text": "Смотреть итоги", "startapp": "route_year_review"}]]
    assert uz["text"].startswith("<b>TilHero bilan 2026-yilingiz</b>\nDilnoza, yil yakunlaringiz tayyor")
    assert uz["buttons"] == [[{"text": "Yakunlarni koʻrish", "startapp": "route_year_review"}]]
    assert {(r.telegram_status, r.reason) for r in await campaign_rows(env, kid)} == {("skipped", "kid_excluded")}
    assert env.telegram_id(parent) not in by_user and len(env.gateway.calls) == 2  # детям — никогда
    # повторный подъём — без второй рассылки; откат запущенную не снимает
    await alembic(env, "stamp", "0004")
    await alembic(env, "upgrade", "head")
    await alembic(env, "downgrade", "0004")
    async with env.runtime.transaction() as s:
        rows = (await s.execute(select(Campaign.status))).scalars().all()
    assert rows == ["done"]
    await alembic(env, "upgrade", "head")
    await dispatch(env)
    assert len(env.gateway.calls) == 2


async def test_downgrade_removes_campaign_until_started(env) -> None:
    await release(env)
    await alembic(env, "downgrade", "0004")
    assert (await env.client.get(f"{CBASE}/{CAMPAIGN}", headers=env.staff())).status_code == 404
    await alembic(env, "upgrade", "head")
    assert (await get(env, CAMPAIGN))["status"] == "scheduled"
