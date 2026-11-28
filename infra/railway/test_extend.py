"""extend.py: дозаполнение prod новыми сервисами сохраняет действующие секреты и ключи (DEPLOYMENT.md §5)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extend  # noqa: E402
import setup as rs  # noqa: E402

NEW = ("lessons", "assessment", "ai-gateway")


def _prod(tmp: Path) -> tuple[Path, Path, rs.Secrets, dict[str, str]]:
    sec = rs.Secrets.new()
    env = tmp / "learning-plan.env"
    env.write_text(f"SCHEDULER_TOKEN={sec.scheduler}\nINTERNAL_JWT_SECRET={sec.internal_hmac}\nOTHER=1\n")
    pub = {n: rs.b64e(rs.public_raw(rs.private_from_seed(sec.seeds[n]))) for n in rs.JWT_ISSUERS if n not in NEW}
    keys = tmp / "public-keys.json"
    keys.write_text(json.dumps(pub))
    return env, keys, sec, pub


def test_extend_keeps_existing_secrets_and_adds_new_services(tmp_path: Path) -> None:
    env, keys, sec, pub = _prod(tmp_path)
    out = tmp_path / "s4"
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out),
                        "--only", ",".join(NEW)]) == 0
    new_pub = json.loads((out / "public-keys.json").read_text())
    assert {k: new_pub[k] for k in pub} == pub and set(new_pub) == set(rs.JWT_ISSUERS)
    for name in NEW:
        e = extend.env_of(out / f"{name}.env")
        assert e["INTERNAL_JWT_SECRET"] == sec.internal_hmac
        assert json.loads(e["INTERNAL_JWT_PUBLIC_KEYS"]) == new_pub
        if name in rs.SCHEDULED:
            assert e["SCHEDULER_TOKEN"] == sec.scheduler
    ai = extend.env_of(out / "ai-gateway.env")
    assert ai["ANTHROPIC_API_KEY"] == "${{shared.ANTHROPIC_API_KEY}}" and ai["AI_PROVIDER"] == "anthropic"
    assert len(extend.env_of(out / "lessons.env")["USER_REF_SECRET"]) >= 32
    pw = (out / "db-passwords.sql").read_text()
    assert all(f"ALTER ROLE {r} PASSWORD" in pw for r in ("lessons", "lessons_owner", "assessment",
                                                            "assessment_owner", "ai_gateway", "ai_gateway_owner"))
    assert "learning_plan" not in pw
    upd = json.loads((out / "updates.json").read_text())
    assert upd["n8n"]["LESSONS_URL"].endswith(":8112") and upd["n8n"]["ASSESSMENT_URL"].endswith(":8113")
    assert {"LESSONS_URL", "ASSESSMENT_URL"} <= set(upd["telegram-bff"])
    assert json.loads(upd["learning-plan"]["INTERNAL_JWT_PUBLIC_KEYS"]) == new_pub
    assert all(oct(p.stat().st_mode & 0o777) == "0o600" for p in out.iterdir())
    # повторный запуск в заполненный каталог — отказ (сменил бы пароли и ключи)
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out),
                        "--only", ",".join(NEW)]) == 2


def test_extend_refuses_already_deployed_service(tmp_path: Path) -> None:
    env, keys, _, pub = _prod(tmp_path)
    keys.write_text(json.dumps({**pub, "lessons": "x"}))
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(tmp_path / "o"),
                        "--only", "lessons"]) == 2
    with pytest.raises(Exception):  # noqa: B017 — неизвестный сервис
        extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(tmp_path / "p"),
                     "--only", "nope"])


def test_extend_verify_only_service_touches_only_callers(tmp_path: Path) -> None:
    """Релиз 4.1: tts (VERIFY_ONLY) — свой закрытый ключ, открытые ключи остальных не меняются; обновить нужно только
    вызывающих (TTS_URL у telegram-bff)."""
    env, keys, _, pub = _prod(tmp_path)
    keys.write_text(json.dumps({**pub, **{n: "k" for n in NEW}}))  # спринт 4 уже в prod
    out = tmp_path / "s41"
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out), "--only", "tts"]) == 0
    tts = extend.env_of(out / "tts.env")
    assert tts["INTERNAL_JWT_PRIVATE_KEY"] and "NATS_URL" not in tts and "DATABASE_URL" not in tts
    assert json.loads((out / "public-keys.json").read_text()) == json.loads(keys.read_text())
    upd = json.loads((out / "updates.json").read_text())
    url = {"TTS_URL": "http://${{tts.RAILWAY_PRIVATE_DOMAIN}}:8115"}
    assert upd == {"telegram-bff": url, "ai-gateway": url}  # релиз 5.1: ai-gateway — распознавание речи
    assert (out / "db-passwords.sql").read_text() == ""


def test_extend_sprint8_billing_edge_web_pay(tmp_path: Path) -> None:
    """Спринт 8: billing, payments-edge и web-pay одним запуском — общий PAYMENTS_EDGE_TOKEN; действующим сервисам —
    BILLING_URL, открытый ключ billing и сопутствующие переменные (сайт оплаты у telegram-bff, пэйвол у lessons)."""
    new = ("billing", "payments-edge", "web-pay")
    sec = rs.Secrets.new()
    env = tmp_path / "learning-plan.env"
    env.write_text(f"SCHEDULER_TOKEN={sec.scheduler}\nINTERNAL_JWT_SECRET={sec.internal_hmac}\n")
    pub = {n: rs.b64e(rs.public_raw(rs.private_from_seed(sec.seeds[n]))) for n in rs.JWT_ISSUERS if n != "billing"}
    keys = tmp_path / "public-keys.json"
    keys.write_text(json.dumps(pub))
    out = tmp_path / "s8"
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out),
                        "--only", ",".join(new)]) == 0
    bill, edge = extend.env_of(out / "billing.env"), extend.env_of(out / "payments-edge.env")
    assert bill["PAYMENTS_EDGE_TOKEN"] == edge["PAYMENTS_EDGE_TOKEN"] and len(edge["PAYMENTS_EDGE_TOKEN"]) >= 32
    assert bill["SCHEDULER_TOKEN"] == sec.scheduler and bill["INTERNAL_JWT_SECRET"] == sec.internal_hmac
    assert bill["PAYME_KEY"] == "${{shared.PAYME_KEY}}" and bill["PAYMENTS_ENABLED"] == "false"
    for name in new:
        assert "BOT_TOKEN" not in extend.env_of(out / f"{name}.env"), name
    assert set(json.loads((out / "public-keys.json").read_text())) == set(rs.JWT_ISSUERS)
    pw = (out / "db-passwords.sql").read_text()
    assert "ALTER ROLE billing PASSWORD" in pw and "ALTER ROLE billing_owner PASSWORD" in pw
    assert "'billing'" in (out / "bootstrap.sql").read_text()
    upd = json.loads((out / "updates.json").read_text())
    billing_url = "http://${{billing.RAILWAY_PRIVATE_DOMAIN}}:8118"
    for caller in ("telegram-bff", "admin-bff", "lessons", "telegram-bot-gateway", "n8n"):
        assert upd[caller]["BILLING_URL"] == billing_url, caller
    assert upd["lessons"]["BILLING_ENFORCED"] == "false" and upd["lessons"]["BILLING_TIMEOUT_SECONDS"] == "2"
    assert upd["ai-gateway"]["PAYWALL_ENABLED"] == "false"  # действующему ai-gateway — флаг пэйвола (выключен)
    assert upd["telegram-bot-gateway"]["TELEGRAM_TEST_ENV"] == "false"
    bff = upd["telegram-bff"]
    assert bff["WEB_PAY_ENABLED"] == "false" and bff["TELEGRAM_OIDC_BASE"] == "https://oauth.telegram.org"
    assert bff["TELEGRAM_LOGIN_CLIENT_SECRET"] == "${{shared.TELEGRAM_LOGIN_CLIENT_SECRET}}"  # noqa: S105 — ссылка
    assert len(bff["WEB_SESSION_SECRET"]) >= 32 and "BOT_TOKEN" not in bff and "SESSION_JWT_SECRET" not in bff
    assert "billing" in json.loads(upd["identity-consent"]["INTERNAL_JWT_PUBLIC_KEYS"])
