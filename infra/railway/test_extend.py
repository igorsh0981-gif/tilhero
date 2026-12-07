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


def test_extend_sprint10_tts_becomes_issuer(tmp_path: Path) -> None:
    """Спринт 10: tts (релиз 4.1 — VERIFY_ONLY) вызывает catalog. Открытый ключ — из его действующего закрытого ключа
    (`--issuer-env`, ключ tts не меняется), INTERNAL_JWT_PUBLIC_KEYS — всем издателям (catalog проверяет токены tts),
    самому tts — CATALOG_URL; новых сервисов и паролей нет."""
    env, keys, sec, pub = _prod(tmp_path)
    old = {**pub, **{n: "k" for n in NEW}}
    old.pop("tts")
    keys.write_text(json.dumps(old))
    tts_env = tmp_path / "tts.env"
    tts_env.write_text(f"PORT=8115\nINTERNAL_JWT_PRIVATE_KEY={rs.b64e(sec.seeds['tts'])}\n")
    out = tmp_path / "s10"
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out)]) == 2
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out),
                        "--issuer-env", f"tts={tts_env}"]) == 0
    tts_pub = rs.b64e(rs.public_raw(rs.private_from_seed(sec.seeds["tts"])))
    new_pub = json.loads((out / "public-keys.json").read_text())
    assert new_pub == {**old, "tts": tts_pub} and set(new_pub) == set(rs.JWT_ISSUERS)
    upd = json.loads((out / "updates.json").read_text())
    assert set(upd) == set(rs.JWT_ISSUERS) and json.loads(upd["catalog"]["INTERNAL_JWT_PUBLIC_KEYS"]) == new_pub
    assert upd["tts"]["CATALOG_URL"] == "http://${{catalog.RAILWAY_PRIVATE_DOMAIN}}:8110"
    assert "INTERNAL_JWT_PRIVATE_KEY" not in json.dumps(upd)
    assert not list(out.glob("*.env")) and (out / "db-passwords.sql").read_text() == ""
    # в наборе уже другой ключ tts — ошибка (ключ не подменяется молча)
    keys.write_text(json.dumps({**old, "tts": "other"}))
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(tmp_path / "x"),
                        "--issuer-env", f"tts={tts_env}"]) == 2
    # не издатель или нет закрытого ключа в env-файле — ошибка
    empty = tmp_path / "empty.env"
    empty.write_text("PORT=1\n")
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(tmp_path / "y"),
                        "--issuer-env", f"tts={empty}"]) == 2
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(tmp_path / "z"),
                        "--issuer-env", f"admin-web={tts_env}"]) == 2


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


def test_extend_release_11_1_tts_uz(tmp_path: Path) -> None:
    """Релиз 11.1: tts-uz (VERIFY_ONLY) — свой закрытый ключ, действующий набор открытых ключей (в нём ключ tts) без
    изменений; действующему tts — адрес сервиса синтеза и переменные движка (модель — ссылкой на tts-uz, автопрогрев);
    остальным сервисам ничего (ключ tts-uz не раздаётся), паролей нет."""
    sec = rs.Secrets.new()
    env = tmp_path / "learning-plan.env"
    env.write_text(f"SCHEDULER_TOKEN={sec.scheduler}\nINTERNAL_JWT_SECRET={sec.internal_hmac}\n")
    pub = {n: rs.b64e(rs.public_raw(rs.private_from_seed(sec.seeds[n]))) for n in rs.JWT_ISSUERS}
    keys = tmp_path / "public-keys.json"
    keys.write_text(json.dumps(pub))
    out = tmp_path / "s11-1"
    assert extend.main(["--env-from", str(env), "--public-keys", str(keys), "--out", str(out),
                        "--only", "tts-uz"]) == 0
    uz = extend.env_of(out / "tts-uz.env")
    assert json.loads(uz["INTERNAL_JWT_PUBLIC_KEYS"]) == pub and uz["INTERNAL_JWT_SECRET"] == sec.internal_hmac
    assert uz["INTERNAL_JWT_PRIVATE_KEY"] and uz["TTS_UZ_MODEL"] == rs.TTS_UZ_MODEL
    assert json.loads((out / "public-keys.json").read_text()) == pub
    upd = json.loads((out / "updates.json").read_text())
    assert set(upd) == {"tts"}
    assert upd["tts"] == {"TTS_UZ_ENGINE_URL": "http://${{tts-uz.RAILWAY_PRIVATE_DOMAIN}}:8119",
                          "TTS_UZ_ENABLED": "true", "TTS_UZ_ENGINE": "remote",
                          "TTS_UZ_MODEL": "${{tts-uz.TTS_UZ_MODEL}}", "TTS_VOICE_UZ_UZ": "uz-UZ",
                          "TTS_VOICE_UZ_UZ_M": "uz-UZ-m", "TTS_UZ_AUTOWARM": "true"}
    assert (out / "db-passwords.sql").read_text() == ""
