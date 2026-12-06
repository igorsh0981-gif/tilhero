"""спринт 11: тест диагностики узбекского dx-uz-adult v1 (пара ru-uz, аудитория adults — подростки и взрослые;
детского теста для ru-uz нет — пара недоступна детям, К11) публикуется из migrations/seed/uz/*.json

Копия схемы 0004 (0002 и 0004 не меняются): банк — в подкаталоге seed/uz, проверка — тем же валидатором, что публикация
в админке (`tilhero_diagnostics.testdef`, с правилами узбекского спринта 11: инструкция только RU, латиница и канон
апострофов); невалидный файл или второй опубликованный тест на (пару, аудиторию) — миграция падает. Повторный подъём не
дублирует версию.

Банк пишет поток U4 (INTERNAL_API §12.5). Пока файла нет, миграция ничего не публикует (без ошибки: иначе стенды и
тесты всех потоков стояли бы до появления банка) — к мержу файл `seed/uz/dx-uz-adult.v1.json` обязателен
(DEPLOYMENT §17: diagnostics 0004 → 0005 публикует dx-uz-adult@1; проверка — tests/test_dx_uz.py).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from tilhero_common.messaging import make_envelope
from tilhero_diagnostics.testdef import TestInvalid, checksum, validate

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed" / "uz"
SEED_ACTOR = "seed"
SEED_NS = uuid.UUID("5a0c3e1d-7b2f-4c8e-9d61-d1a900000000")  # тот же, что у сида 0002 (детерминированные id)
AT = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)


def load_seed(seed_dir: Path = SEED_DIR) -> list[dict]:
    """Файлы seed/uz → проверенные тела тестов (порядок — по имени файла); каталога или файлов нет — пусто (банк U4
    ещё не готов). Невалидный файл — RuntimeError."""
    tests: list[dict] = []
    for path in sorted(seed_dir.glob("*.json")) if seed_dir.is_dir() else []:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"diagnostics seed {path.name}: not a JSON file ({type(exc).__name__})") from None
        try:
            validate(raw)
        except TestInvalid as exc:
            head = "; ".join(f"{e['path']}: {e['code']}" for e in exc.errors[:10])
            raise RuntimeError(f"diagnostics seed {path.name}: {len(exc.errors)} error(s): {head}") from None
        tests.append(raw)
    return tests


def upgrade() -> None:
    conn = op.get_bind()
    tests = sa.table(
        "tests",
        sa.column("test_id", sa.String), sa.column("version", sa.Integer), sa.column("status", sa.String),
        sa.column("pair_id", sa.String), sa.column("audience", sa.String), sa.column("config", pg.JSONB),
        sa.column("items", pg.JSONB), sa.column("checksum", sa.String), sa.column("created_by", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)), sa.column("published_at", sa.DateTime(timezone=True)),
        sa.column("published_by", sa.String),
    )
    outbox = sa.table(
        "outbox",
        sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String), sa.column("envelope", pg.JSONB),
    )
    for raw in load_seed():
        ref = f"{raw['test_id']}@{raw['version']}"
        exists = conn.execute(sa.text("SELECT 1 FROM tests WHERE test_id = :t AND version = :v"),
                              {"t": raw["test_id"], "v": raw["version"]}).first()
        if exists is not None:
            continue
        other = conn.execute(sa.text(
            "SELECT test_id, version FROM tests WHERE pair_id = :p AND audience = :a AND status = 'published'"),
            {"p": raw["pair_id"], "a": raw["audience"]}).first()
        if other is not None:
            raise RuntimeError(f"diagnostics seed: {raw['pair_id']}/{raw['audience']} already has a published test")
        digest = checksum({"config": raw["config"], "items": raw["items"]})
        op.bulk_insert(tests, [{
            "test_id": raw["test_id"], "version": raw["version"], "status": "published", "pair_id": raw["pair_id"],
            "audience": raw["audience"], "config": raw["config"], "items": raw["items"], "checksum": digest,
            "created_by": SEED_ACTOR, "created_at": AT, "published_at": AT, "published_by": SEED_ACTOR,
        }])
        env = make_envelope("admin.audit.recorded.v1", {
            "record_id": str(uuid.uuid5(SEED_NS, f"audit:{ref}")),
            "occurred_at": AT.isoformat().replace("+00:00", "Z"),
            "actor_type": "system",
            "actor_id": SEED_ACTOR,
            "actor_role": None,
            "action": "diagnostics.test_published",
            "object_type": "diagnostic_test",
            "object_id": ref,
            "before": None,
            "after": {"version": raw["version"], "items": len(raw["items"]), "checksum": digest},
            "reason": "Сид спринта 11: тест узбекского",
        }, producer="diagnostics", correlation_id=f"seed-{raw['test_id']}"[:64])
        op.bulk_insert(outbox, [{"id": env.event_id, "event_type": env.event_type,
                                 "envelope": env.model_dump(mode="json")}])


def downgrade() -> None:
    # Опубликованные версии неизменяемы: триггер снимается на время удаления сида (только владелец схемы)
    ids = [raw["test_id"] for raw in load_seed()]
    if not ids:
        return
    op.execute("ALTER TABLE tests DISABLE TRIGGER tests_guard")
    op.execute(sa.text("DELETE FROM tests WHERE created_by = :a AND test_id = ANY(:ids)")
               .bindparams(a=SEED_ACTOR, ids=ids))
    op.execute("ALTER TABLE tests ENABLE TRIGGER tests_guard")
