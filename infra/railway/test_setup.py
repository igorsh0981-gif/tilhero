"""infra/railway/setup.py: каждый сервис получает нужные переменные, секреты не повторяются и не печатаются."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import setup as rs  # infra/railway в sys.path через conftest

ROOT = Path(__file__).resolve().parents[2]


def build() -> tuple[rs.Secrets, dict[str, str]]:
    sec = rs.Secrets.new()
    return sec, rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app")


def env_of(files: dict[str, str], name: str) -> dict[str, str]:
    out = {}
    for line in files[f"{name}.env"].splitlines():
        if line and not line.startswith("#"):
            k, _, v = line.partition("=")
            out[k] = v
    return out


def test_every_dockerfile_is_a_railway_service():
    dockerfiles = {str(p.relative_to(ROOT)) for p in ROOT.glob("*/*/Dockerfile")} | {"infra/n8n/Dockerfile"}
    assert {s.dockerfile for s in rs.SERVICES} == dockerfiles
    for s in rs.SERVICES:
        assert (ROOT / s.dockerfile).exists(), s.name


def test_python_services_get_db_bus_keys_and_urls():
    _, files = build()
    pub = json.loads(env_of(files, "audit")["INTERNAL_JWT_PUBLIC_KEYS"])
    assert set(pub) == set(rs.JWT_ISSUERS)
    for s in rs.SERVICES:
        if not s.schema:
            continue
        e = env_of(files, s.name)
        assert e["ENV"] == "prod" and e["PORT"] == str(s.port)
        assert e["DATABASE_URL"].startswith(f"postgresql://{s.schema}:")
        assert e["MIGRATION_DATABASE_URL"].startswith(f"postgresql://{s.schema}_owner:")
        assert e["NATS_URL"].startswith("nats://") and e["REDIS_URL"] == "${{Redis.REDIS_URL}}"
        assert e["INTERNAL_JWT_PRIVATE_KEY"] and json.loads(e["INTERNAL_JWT_PUBLIC_KEYS"]) == pub
        for callee in s.calls:
            assert e[rs.url_var(s.name, callee)].startswith("http://${{" + callee + ".RAILWAY_PRIVATE_DOMAIN}}")
    assert env_of(files, "notifications")["BOT_GATEWAY_URL"].endswith(":8108")  # внутренний порт бота


def test_scheduler_and_service_specific_secrets():
    sec, files = build()
    for name in (*rs.SCHEDULED, "n8n"):
        assert env_of(files, name)["SCHEDULER_TOKEN"] == sec.scheduler
    assert len(sec.scheduler) >= 32  # P-8: не короче 32 символов
    social = env_of(files, "social")
    assert len(social["INVITE_TOKEN_KEY"]) >= 32 and social["TELEGRAM_APP_LINK"] == "https://t.me/TilHeroBot/app"
    bff = env_of(files, "telegram-bff")
    assert bff["TELEGRAM_APP_LINK"] == social["TELEGRAM_APP_LINK"] and len(bff["SESSION_JWT_SECRET"]) >= 32
    assert bff["IDENTITY_URL"].endswith(":8101") and bff["EXPERIENCE_URL"].endswith(":8106")
    gw = env_of(files, "telegram-bot-gateway")
    assert gw["MINIAPP_URL"].startswith("https://") and "localhost" not in gw["MINIAPP_URL"]
    n8n = env_of(files, "n8n")
    assert {k for k in n8n if k.endswith("_URL")} == {"LEARNING_PLAN_URL", "NOTIFICATIONS_URL", "SOCIAL_URL",
                                                       "USER_ADMIN_URL", "CATALOG_URL", "LESSONS_URL",
                                                       "ASSESSMENT_URL", "MEMORY_URL", "GAMIFICATION_URL",
                                                       "BILLING_URL"}
    assert n8n["RAILWAY_RUN_UID"] == "0" and len(n8n["N8N_ENCRYPTION_KEY"]) >= 32


def test_db_passwords_cover_every_role_and_secrets_are_unique():
    sec, files = build()
    roles = re.findall(r"ALTER ROLE (\w+) PASSWORD", files["db-passwords.sql"])
    bootstrap = (ROOT / "infra/db/bootstrap.sql").read_text()
    schemas = {s.schema for s in rs.SERVICES if s.schema}
    assert set(roles) == schemas | {f"{x}_owner" for x in schemas}
    assert all(f"'{x}'" in bootstrap for x in schemas)
    values = [*sec.passwords.values(), sec.scheduler, sec.session_jwt, sec.invite_key, sec.webhook, sec.internal_hmac,
              sec.n8n_key, sec.mfa_key, sec.admin_password, sec.user_ref, sec.member_key, sec.payments_edge,
              sec.web_session]
    assert len(values) == len(set(values))


def test_main_writes_files_privately_and_refuses_non_empty_dir(tmp_path, capsys):
    out = tmp_path / "rw"
    assert rs.main(["--out", str(out), "--bot-username", "TilHeroBot", "--app-name", "app"]) == 0
    assert (out / "services.md").exists() and oct(out.stat().st_mode)[-3:] == "700"
    assert all(oct(p.stat().st_mode)[-3:] == "600" for p in out.iterdir())
    printed = capsys.readouterr().out
    assert "PRIVATE_KEY" not in printed and "PASSWORD" not in printed
    assert rs.main(["--out", str(out), "--bot-username", "TilHeroBot", "--app-name", "app"]) == 2


@pytest.mark.parametrize("bad", ["@bot", "a", "bot name", "бот"])
def test_rejects_bad_bot_username(bad):
    with pytest.raises(ValueError):
        rs.build(rs.Secrets.new(), env="prod", bot_username=bad, app_name="app")


def test_dockerfile_path_bot_token_reference_and_miniapp_build_args():
    sec, files = build()
    for s in rs.SERVICES:
        e = env_of(files, s.name)
        assert e["RAILWAY_DOCKERFILE_PATH"] == s.dockerfile
        if s.schema or s.name == "telegram-bot-gateway":
            assert len(e["INTERNAL_JWT_SECRET"]) >= 32 and e["INTERNAL_JWT_SECRET"] == sec.internal_hmac
    for name in ("telegram-bff", "telegram-bot-gateway"):
        assert env_of(files, name)["BOT_TOKEN"] == "${{shared.BOT_TOKEN}}"  # noqa: S105 — ссылка Railway, не секрет
    app = env_of(files, "telegram-miniapp")
    assert app["VITE_BFF_URL"] == "https://${{telegram-bff.RAILWAY_PUBLIC_DOMAIN}}"
    assert app["VITE_BOT_USERNAME"] == "TilHeroBot"
    assert sec.internal_hmac != sec.session_jwt


def test_admin_services_sprint2():
    """Спринт 2: admin-bff без публичного домена за Caddy admin-web, admin-identity с ключом MFA и bootstrap."""
    sec = rs.Secrets.new()
    files = rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app", admin_email="owner@example.uz")
    bff = env_of(files, "admin-bff")
    assert bff["ADMIN_ORIGIN"] == "https://${{admin-web.RAILWAY_PUBLIC_DOMAIN}}" and bff["TRUST_PROXY_HOPS"] == "2"
    assert bff["NODE_ENV"] == "production" and bff["ENV"] == "prod" and "NATS_URL" not in bff
    assert "INTERNAL_JWT_SECRET" not in bff and bff["INTERNAL_JWT_PRIVATE_KEY"]
    assert {k for k in bff if k.endswith("_URL") and k != "REDIS_URL"} == {
        "ADMIN_IDENTITY_URL", "USER_ADMIN_URL", "IDENTITY_URL", "SUPPORT_URL", "AUDIT_URL", "EXPERIENCE_URL",
        "NOTIFICATIONS_URL", "CATALOG_URL", "DIAGNOSTICS_URL", "AI_GATEWAY_URL", "LESSONS_URL", "ASSESSMENT_URL",
        "MEMORY_URL", "GAMIFICATION_URL", "SOCIAL_URL", "BILLING_URL"}
    assert not rs.by_name("admin-bff").public and rs.by_name("admin-web").public
    web = env_of(files, "admin-web")
    assert web["ADMIN_BFF_URL"] == "http://${{admin-bff.RAILWAY_PRIVATE_DOMAIN}}:8002"
    aid = env_of(files, "admin-identity")
    assert len(__import__("base64").b64decode(aid["ADMIN_MFA_ENC_KEY"])) == 32
    assert aid["ADMIN_BOOTSTRAP_EMAIL"] == "owner@example.uz"
    pw = aid["ADMIN_BOOTSTRAP_PASSWORD"]
    assert len(pw) >= 12 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw)
    ua = env_of(files, "user-admin")
    assert ua["IDENTITY_CONSENT_URL"].endswith(":8101") and ua["LEARNING_PLAN_URL"].endswith(":8102")
    assert ua["SCHEDULER_TOKEN"] == sec.scheduler
    assert env_of(files, "identity-consent")["AUDIT_URL"].endswith(":8105")
    assert "ADMIN_TEST_CHAT_IDS" in env_of(files, "notifications")
    # без --admin-email bootstrap не задаётся
    plain = rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app")
    assert "ADMIN_BOOTSTRAP_EMAIL" not in env_of(plain, "admin-identity")
    with pytest.raises(ValueError):
        rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app", admin_email="not-an-email")


def test_content_services_sprint3():
    """Спринт 3: catalog и diagnostics — приватные, со своими схемами; адреса у вызывающих."""
    sec = rs.Secrets.new()
    files = rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app")
    for name, port, schema in (("catalog", 8110, "catalog"), ("diagnostics", 8111, "diagnostics")):
        svc = rs.by_name(name)
        assert not svc.public and svc.port == port and svc.schema == schema
        env = env_of(files, name)
        assert env["DATABASE_URL"].startswith(f"postgresql://{schema}:") and env["INTERNAL_JWT_PRIVATE_KEY"]
    assert env_of(files, "catalog")["SCHEDULER_TOKEN"] == sec.scheduler
    assert env_of(files, "diagnostics")["CATALOG_URL"].endswith(":8110")
    assert env_of(files, "learning-plan")["CATALOG_URL"].endswith(":8110")
    bff = env_of(files, "telegram-bff")
    assert bff["CATALOG_URL"].endswith(":8110") and bff["DIAGNOSTICS_URL"].endswith(":8111")


def test_lesson_services_sprint4():
    """Спринт 4: lessons, assessment, ai-gateway — приватные, со своими схемами; ключ провайдера ИИ — пустой
    (вводит владелец), только у ai-gateway; адреса у вызывающих."""
    sec = rs.Secrets.new()
    files = rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app")
    for name, port, schema in (("lessons", 8112, "lessons"), ("assessment", 8113, "assessment"),
                               ("ai-gateway", 8114, "ai_gateway")):
        svc = rs.by_name(name)
        assert not svc.public and svc.port == port and svc.schema == schema
        env = env_of(files, name)
        assert env["DATABASE_URL"].startswith(f"postgresql://{schema}:") and env["INTERNAL_JWT_PRIVATE_KEY"]
    gw = env_of(files, "ai-gateway")
    assert gw["AI_PROVIDER"] == "anthropic" and gw["ANTHROPIC_API_KEY"] == "${{shared.ANTHROPIC_API_KEY}}"
    assert all("ANTHROPIC_API_KEY" not in env_of(files, s.name) for s in rs.SERVICES if s.name != "ai-gateway")
    assert not any(line.startswith("ANTHROPIC_API_KEY=sk-") for f in files.values() for line in f.splitlines())
    lessons = env_of(files, "lessons")
    assert lessons["SCHEDULER_TOKEN"] == sec.scheduler
    # R2-06: секрет псевдонима ученика (HMAC user_ref) — только у lessons, ≥ 32 символов, свой
    assert lessons["USER_REF_SECRET"] == sec.user_ref and len(sec.user_ref) >= 32
    assert all("USER_REF_SECRET" not in env_of(files, s.name) for s in rs.SERVICES if s.name != "lessons")
    assert sec.user_ref != rs.Secrets.new().user_ref
    for callee, port in (("CATALOG_URL", 8110), ("AI_GATEWAY_URL", 8114), ("ASSESSMENT_URL", 8113),
                         ("LEARNING_PLAN_URL", 8102), ("DIAGNOSTICS_URL", 8111)):
        assert lessons[callee].endswith(f":{port}")
    assessment = env_of(files, "assessment")
    assert assessment["CATALOG_URL"].endswith(":8110") and assessment["AI_GATEWAY_URL"].endswith(":8114")
    bff = env_of(files, "telegram-bff")
    assert bff["LESSONS_URL"].endswith(":8112") and bff["ASSESSMENT_URL"].endswith(":8113")
    admin = env_of(files, "admin-bff")
    assert {admin["AI_GATEWAY_URL"][-5:], admin["LESSONS_URL"][-5:], admin["ASSESSMENT_URL"][-5:]} == {
        ":8114", ":8112", ":8113"}
    assert env_of(files, "n8n")["LESSONS_URL"].endswith(":8112")
    # assessment-tick (стирание текста апелляций, R1-14): адрес у n8n, общий SCHEDULER_TOKEN у assessment
    assert env_of(files, "n8n")["ASSESSMENT_URL"].endswith(":8113")
    assert assessment["SCHEDULER_TOKEN"] == sec.scheduler



def test_tts_service_release_4_1():
    """Релиз 4.1: tts — приватный, без БД и шины; TTS_URL — у telegram-bff. Спринт 10 (M10-2): tts вызывает catalog
    (подсказки чтения китайского) — CATALOG_URL у tts, его открытый ключ — в INTERNAL_JWT_PUBLIC_KEYS (catalog)."""
    sec = rs.Secrets.new()
    files = rs.build(sec, env="prod", bot_username="TilHeroBot", app_name="app")
    svc = rs.by_name("tts")
    # релиз 11.1: + tts-uz (сервис синтеза узбекского, TTS_UZ_ENGINE_URL)
    assert svc.port == 8115 and svc.schema is None and not svc.public and svc.calls == ("catalog", "tts-uz")
    tts = env_of(files, "tts")
    assert tts["PORT"] == "8115" and tts["RAILWAY_DOCKERFILE_PATH"] == "services/tts/Dockerfile"
    assert "DATABASE_URL" not in tts and "NATS_URL" not in tts and tts["REDIS_URL"]
    assert tts["INTERNAL_JWT_PRIVATE_KEY"] and len(tts["INTERNAL_JWT_SECRET"]) >= 32
    assert tts["CATALOG_URL"] == "http://${{catalog.RAILWAY_PRIVATE_DOMAIN}}:8110"
    assert "tts" in rs.JWT_ISSUERS and rs.VERIFY_ONLY == ("tts-uz",)  # релиз 11.1: tts-uz только проверяет токены
    pub = json.loads(tts["INTERNAL_JWT_PUBLIC_KEYS"])
    assert "telegram-bff" in pub and "tts" in json.loads(env_of(files, "catalog")["INTERNAL_JWT_PUBLIC_KEYS"])
    assert env_of(files, "telegram-bff")["TTS_URL"].endswith(":8115")


def test_memory_sprint5():
    sec, files = build()
    mem = env_of(files, "memory")
    assert {k for k in mem if k.endswith("_URL") and k not in ("REDIS_URL", "NATS_URL", "DATABASE_URL",
                                                                 "MIGRATION_DATABASE_URL")} == {
        "CATALOG_URL", "ASSESSMENT_URL", "AI_GATEWAY_URL", "IDENTITY_CONSENT_URL"}
    assert mem["PORT"] == "8116" and mem["SCHEDULER_TOKEN"] == sec.scheduler and mem["NATS_URL"]
    assert env_of(files, "telegram-bff")["MEMORY_URL"].endswith(":8116")
    ai = env_of(files, "ai-gateway")
    # релиз 5.1: произношение на своём сервере — ai-gateway вызывает tts, ключей Azure нет нигде
    assert ai["SPEECH_PROVIDER"] == "whisper" and ai["TTS_URL"].endswith(":8115")
    for name, text in files.items():
        if name.endswith(".env"):
            assert "AZURE_SPEECH" not in text, name
    # tts принимает токены ai-gateway (распознавание) и telegram-bff (озвучка)
    pub = json.loads(env_of(files, "tts")["INTERNAL_JWT_PUBLIC_KEYS"])
    assert {"ai-gateway", "telegram-bff"} <= set(pub)


def test_gamification_sprint6():
    sec, files = build()
    game = env_of(files, "gamification")
    # начисления — только по событиям; синхронно (спринт 7) — social и lessons для лиг и дуэлей,
    # diagnostics и identity-consent — только разовые выгрузки (уровни; возраст и согласие) для начальной загрузки
    assert {k for k in game if k.endswith("_URL") and k not in ("REDIS_URL", "NATS_URL", "DATABASE_URL",
                                                                  "MIGRATION_DATABASE_URL")} == {
        "SOCIAL_URL", "LESSONS_URL", "DIAGNOSTICS_URL", "IDENTITY_CONSENT_URL"}
    assert game["PORT"] == "8117" and game["SCHEDULER_TOKEN"] == sec.scheduler and game["NATS_URL"]
    for caller in ("telegram-bff", "admin-bff", "n8n"):
        assert env_of(files, caller)["GAMIFICATION_URL"].endswith(":8117"), caller
    assert "gamification" in json.loads(env_of(files, "learning-plan")["INTERNAL_JWT_PUBLIC_KEYS"])


def test_social_sprint7():
    """Спринт 7: синхронные вызовы социального контура и общий ключ member_id (INTERNAL_API спринта 7 §0)."""
    sec, files = build()
    urls = lambda name: {k for k in env_of(files, name) if k.endswith("_URL") and k not in (  # noqa: E731
        "REDIS_URL", "NATS_URL", "DATABASE_URL", "MIGRATION_DATABASE_URL")}
    # gamification → social (relations, members, выгрузки), lessons (duel-sets), diagnostics (выгрузка levels)
    game = env_of(files, "gamification")
    assert game["SOCIAL_URL"].endswith(":8109") and game["LESSONS_URL"].endswith(":8112")
    assert {"SOCIAL_URL", "LESSONS_URL", "DIAGNOSTICS_URL", "IDENTITY_CONSENT_URL"} <= urls("gamification")
    # lessons → social (relations, members), ai-gateway (коуч, распознавание), identity-consent (согласие на голос)
    lessons = env_of(files, "lessons")
    assert {"SOCIAL_URL", "AI_GATEWAY_URL", "IDENTITY_CONSENT_URL"} <= urls("lessons")
    assert lessons["SOCIAL_URL"].endswith(":8109") and lessons["IDENTITY_CONSENT_URL"].endswith(":8101")
    # social синхронно не вызывает ни gamification, ни lessons (только события) — без циклов
    assert urls("social") == {"IDENTITY_CONSENT_URL"}
    # админка: модерация, рефералы и друзья — в social
    assert env_of(files, "admin-bff")["SOCIAL_URL"].endswith(":8109")
    assert env_of(files, "telegram-bff")["SOCIAL_URL"].endswith(":8109")
    # MEMBER_ID_KEY — один на social, gamification, lessons; больше ни у кого
    assert len(sec.member_key) >= 32 and sec.member_key != rs.Secrets.new().member_key
    for name in rs.MEMBER_ID_SERVICES:
        assert env_of(files, name)["MEMBER_ID_KEY"] == sec.member_key, name
    assert set(rs.MEMBER_ID_SERVICES) == {"social", "gamification", "lessons"}
    for s in rs.SERVICES:
        if s.name not in rs.MEMBER_ID_SERVICES:
            assert "MEMBER_ID_KEY" not in env_of(files, s.name), s.name
    # вызываемые принимают токены вызывающих (открытые ключи — у всех)
    pub = json.loads(env_of(files, "social")["INTERNAL_JWT_PUBLIC_KEYS"])
    assert {"gamification", "lessons", "telegram-bff", "admin-bff"} <= set(pub)
    assert "gamification" in json.loads(lessons["INTERNAL_JWT_PUBLIC_KEYS"])



def test_billing_sprint8():
    """Спринт 8: billing (8118, схема billing) без публичного домена; колбэки — через payments-edge, сайт — web-pay;
    флаги продаж выключены; ключи провайдеров — только ссылки на общие переменные у billing."""
    sec, files = build()
    svc = rs.by_name("billing")
    assert svc.port == 8118 and svc.schema == "billing" and not svc.public
    bill = env_of(files, "billing")
    urls = {k for k in bill if k.endswith("_URL") and k not in ("REDIS_URL", "NATS_URL", "DATABASE_URL",
                                                                  "MIGRATION_DATABASE_URL")
            and not k.startswith(("PAYME_", "CLICK_", "UZUM_"))}  # адреса провайдеров — не соседи
    assert urls == {"IDENTITY_CONSENT_URL", "GAMIFICATION_URL", "BOTGW_URL"}
    assert bill["BOTGW_URL"] == "http://${{telegram-bot-gateway.RAILWAY_PRIVATE_DOMAIN}}:8108"  # внутренний порт
    assert bill["DATABASE_URL"].startswith("postgresql://billing:")
    assert bill["MIGRATION_DATABASE_URL"].startswith("postgresql://billing_owner:")
    assert bill["SCHEDULER_TOKEN"] == sec.scheduler and bill["NATS_URL"]
    assert bill["WEB_PAY_ORIGIN"] == "https://${{web-pay.RAILWAY_PUBLIC_DOMAIN}}"
    for flag in rs.BILLING_FLAGS:
        assert bill[flag] == "false", flag
    for name in rs.BILLING_SHARED_SECRETS:  # значения вводит владелец: в файлах только ссылки
        assert bill[name] == "${{shared." + name + "}}", name
    for s in rs.SERVICES:
        if s.name != "billing":
            e = env_of(files, s.name)
            assert not set(rs.BILLING_SHARED_SECRETS) & set(e), s.name
            assert not any(k.startswith(("PAYME_", "CLICK_", "UZUM_")) for k in e), s.name
    # payments-edge: публичный Caddy только для /pay/* → billing по приватной сети, тот же X-Edge-Token
    edge = env_of(files, "payments-edge")
    assert rs.by_name("payments-edge").public and edge["BILLING_URL"] == "http://${{billing.RAILWAY_PRIVATE_DOMAIN}}:8118"
    assert edge["PAYMENTS_EDGE_TOKEN"] == bill["PAYMENTS_EDGE_TOKEN"] == sec.payments_edge
    assert len(sec.payments_edge) >= 32
    assert {k for k in edge} == {"RAILWAY_DOCKERFILE_PATH", "PORT", "BILLING_URL", "PAYMENTS_EDGE_TOKEN"}
    assert {s.name for s in rs.SERVICES if "PAYMENTS_EDGE_TOKEN" in env_of(files, s.name)} == {"billing",
                                                                                              "payments-edge"}
    # web-pay: статика за Caddy, /api/* → telegram-bff по приватной сети; секретов нет
    web = env_of(files, "web-pay")
    assert rs.by_name("web-pay").public and web == {"RAILWAY_DOCKERFILE_PATH": "apps/web-pay/Dockerfile",
                                                    "PORT": "8080",
                                                    "BFF_URL": "http://${{telegram-bff.RAILWAY_PRIVATE_DOMAIN}}:8001"}
    # вызывающие billing: адрес и открытый ключ издателя billing (DEPLOYMENT §11 п. 8)
    for caller in ("telegram-bff", "admin-bff", "lessons", "telegram-bot-gateway", "n8n"):
        assert env_of(files, caller)["BILLING_URL"] == "http://${{billing.RAILWAY_PRIVATE_DOMAIN}}:8118", caller
    for callee in ("identity-consent", "gamification", "telegram-bot-gateway", "lessons", "telegram-bff"):
        assert "billing" in json.loads(env_of(files, callee)["INTERNAL_JWT_PUBLIC_KEYS"]), callee
    lessons = env_of(files, "lessons")
    assert lessons["BILLING_ENFORCED"] == "false" and lessons["BILLING_TIMEOUT_SECONDS"] == "2"
    # спринт 9: формат новых сессий урока (DEPLOYMENT §15: на выкладке — classic до Mini App, затем micro)
    assert lessons["LESSON_FORMAT"] == "micro"
    assert {s.name for s in rs.SERVICES if "LESSON_FORMAT" in env_of(files, s.name)} == {"lessons"}
    # пэйвол ai-gateway (авто-paid_only) выключен вместе с пэйволом lessons; переменная только у ai-gateway
    assert env_of(files, "ai-gateway")["PAYWALL_ENABLED"] == "false"
    assert {s.name for s in rs.SERVICES if "PAYWALL_ENABLED" in env_of(files, s.name)} == {"ai-gateway"}
    assert env_of(files, "telegram-bot-gateway")["TELEGRAM_TEST_ENV"] == "false"
    # telegram-bff: сайт оплаты выключен; секрет клиента OIDC — ссылка только здесь; своя подпись сессии сайта
    bff = env_of(files, "telegram-bff")
    assert bff["WEB_PAY_ENABLED"] == "false" and bff["WEB_PAY_ORIGIN"] == "https://${{web-pay.RAILWAY_PUBLIC_DOMAIN}}"
    assert bff["TELEGRAM_OIDC_BASE"] == "https://oauth.telegram.org"
    assert bff["TELEGRAM_LOGIN_CLIENT_SECRET"] == "${{shared.TELEGRAM_LOGIN_CLIENT_SECRET}}"  # noqa: S105 — ссылка
    assert bff["WEB_SESSION_SECRET"] == sec.web_session and len(sec.web_session) >= 32
    assert sec.web_session != sec.session_jwt
    for s in rs.SERVICES:
        if s.name != "telegram-bff":
            e = env_of(files, s.name)
            assert "TELEGRAM_LOGIN_CLIENT_SECRET" not in e and "WEB_SESSION_SECRET" not in e, s.name
    assert "billing" in rs.SCHEDULED and "billing" in rs.JWT_ISSUERS
    assert "| billing | `services/billing/Dockerfile` | нет | `alembic" in files["services.md"]


def test_bot_token_only_bot_gateway_and_telegram_bff():
    """INTERNAL_API спринта 8 §0.8, AT-100: ссылка на токен бота — только у telegram-bot-gateway (Bot API, Stars) и
    telegram-bff (проверка initData); billing, сайт оплаты и payments-edge токена не получают. Значения в файлах нет."""
    _, files = build()
    holders = {s.name for s in rs.SERVICES if "BOT_TOKEN" in env_of(files, s.name)}
    assert holders == set(rs.BOT_TOKEN_SERVICES) == {"telegram-bot-gateway", "telegram-bff"}
    for name in holders:
        assert env_of(files, name)["BOT_TOKEN"] == "${{shared.BOT_TOKEN}}"  # noqa: S105 — ссылка Railway
    token_like = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}")
    for name, text in files.items():
        assert not token_like.search(text), name
        for line in text.splitlines():  # ни под каким другим именем: значение ссылки — только shared.BOT_TOKEN
            if "shared.BOT_TOKEN" in line:
                assert line == "BOT_TOKEN=${{shared.BOT_TOKEN}}", (name, line)


def test_uzbek_sprint11():
    """Спринт 11 (INTERNAL_API §6, §13–14; DEPLOYMENT §17): новых сервисов и вызовов нет. tts — узбекский выключен до
    выбора модели (К7), хранилище озвучки — том /data/tts; memory — голос «на слух» узбекского; gamification — дуэли
    только по списку DUEL_PAIRS (ru-zh, ru-uz закрыты, К11), NO_DUEL_PAIRS пуст. Переменные — только у своих сервисов."""
    _, files = build()
    tts = env_of(files, "tts")
    # релиз 11.1: модель выбрана — движок tts-uz, голос сервиса включён (test_uzbek_voice_release_11_1)
    assert (tts["TTS_UZ_ENGINE"], tts["TTS_UZ_LIVE"]) == ("remote", "true")
    assert (tts["TTS_VOICE_ZH_CN"], tts["TTS_VOICE_ZH_CN_M"]) == ("zf_040", "zm_010")  # выбор владельца 07.12.2026
    assert tts["TTS_UZ_STORE_DIR"] == "/data/tts"
    assert "TTS_UZ_ENGINE=fake" not in files["tts.env"]  # fake в stage/prod запрещён (settings tts)
    assert "том `/data/tts`" in files["services.md"]
    # ревью 🟡2: том Railway монтируется от root, tts работает от app — владельца каталога меняет точка входа образа
    # (root только на подготовку тома, затем setpriv → app); RAILWAY_RUN_UID=0 у tts не задаётся
    assert "RAILWAY_RUN_UID" not in tts and env_of(files, "n8n")["RAILWAY_RUN_UID"] == "0"
    assert int(tts["TTS_UZ_STORE_MAX_MB"]) == rs.TTS_UZ_STORE_MAX_MB
    assert rs.TTS_UZ_VOLUME_GB * 1024 >= rs.TTS_UZ_STORE_MAX_MB * 1.2  # том — лимит хранилища + запас
    assert f"не меньше {rs.TTS_UZ_VOLUME_GB} ГБ" in files["services.md"]
    dockerfile = (ROOT / "services/tts/Dockerfile").read_text(encoding="utf-8")
    entrypoint = (ROOT / "services/tts/entrypoint.sh").read_text(encoding="utf-8")
    assert 'ENTRYPOINT ["/app/entrypoint.sh"]' in dockerfile and "\nUSER " not in dockerfile
    assert "COPY --chmod=0555 services/tts/entrypoint.sh /app/entrypoint.sh" in dockerfile
    assert "setpriv --reuid=" in entrypoint and "--no-new-privs" in entrypoint and "/data/?*" in entrypoint
    assert env_of(files, "memory")["REVIEW_VOICE_UZ"] == "uz-UZ"
    game = env_of(files, "gamification")
    assert json.loads(game["DUEL_PAIRS"]) == ["ru-en"] and json.loads(game["NO_DUEL_PAIRS"]) == []
    owners = {"TTS_UZ_ENABLED": {"tts"}, "TTS_UZ_STORE_DIR": {"tts"}, "TTS_UZ_STORE_MAX_MB": {"tts"},
              "REVIEW_VOICE_UZ": {"memory"},
              "DUEL_PAIRS": {"gamification"}, "NO_DUEL_PAIRS": {"gamification"}}
    for var, want in owners.items():
        assert {s.name for s in rs.SERVICES if var in env_of(files, s.name)} == want, var
    # спринт 11 — новых сервисов нет; tts-uz появился в релизе 11.1 (test_uzbek_voice_release_11_1)
    assert rs.by_name("tts").calls == ("catalog", "tts-uz")


def test_uzbek_voice_release_11_1():
    """Релиз 11.1 (решение владельца 07.12.2026, DEPLOYMENT §18): сервис синтеза tts-uz — приватный, без БД, Redis и
    шины, никого не вызывает, только проверяет токены tts (VERIFY_ONLY: свой закрытый ключ, открытый ключ tts — в общем
    наборе); tts — удалённый движок по приватному адресу tts-uz, модель — ссылкой на переменную tts-uz (одно значение),
    голоса uz-UZ / uz-UZ-m, автопрогрев хранилища; идентификатор модели совпадает с X-TTS-Model сервиса."""
    sec, files = build()
    svc = rs.by_name("tts-uz")
    assert (svc.port, svc.schema, svc.public, svc.calls, svc.health) == (8119, None, False, (), "/health/ready")
    assert svc.port not in {s.port for s in rs.SERVICES if s.name != "tts-uz"} and svc.port != rs.BOT_INTERNAL_PORT
    uz = env_of(files, "tts-uz")
    assert uz["RAILWAY_DOCKERFILE_PATH"] == "services/tts-uz/Dockerfile" and uz["PORT"] == "8119"
    assert uz["ENV"] == "prod" and len(uz["INTERNAL_JWT_SECRET"]) >= 32
    assert not {"DATABASE_URL", "REDIS_URL", "NATS_URL", "SCHEDULER_TOKEN"} & set(uz)
    assert not any(k.endswith("_URL") for k in uz)  # никого не вызывает
    # свой закрытый ключ (ServiceSettings в prod), открытый ключ tts — в наборе; ключ tts-uz никому не раздаётся
    assert uz["INTERNAL_JWT_PRIVATE_KEY"] == rs.b64e(sec.seeds["tts-uz"])
    pub = json.loads(uz["INTERNAL_JWT_PUBLIC_KEYS"])
    assert "tts" in pub and "tts-uz" not in pub and "tts-uz" not in rs.JWT_ISSUERS
    assert all("tts-uz" not in json.loads(env_of(files, s.name).get("INTERNAL_JWT_PUBLIC_KEYS", "{}"))
               for s in rs.SERVICES)
    assert (uz["TTS_UZ_ENGINE"], uz["TTS_UZ_VOICE_XVECTOR"], uz["TTS_UZ_VOICE_M_XVECTOR"]) == ("speecht5", "slt", "bdl")
    assert uz["TTS_UZ_MODEL"] == rs.TTS_UZ_MODEL
    # тот же идентификатор вычисляет сервис (коммиты весов Dockerfile и голоса) — иначе tts-uz не стартует
    uz_settings = pytest.importorskip("tilhero_tts_uz.settings")
    computed = uz_settings.Settings(env="test", tts_uz_engine="speecht5", tts_uz_voice_xvector=uz["TTS_UZ_VOICE_XVECTOR"],
                                    tts_uz_voice_m_xvector=uz["TTS_UZ_VOICE_M_XVECTOR"]).model_id
    assert computed == rs.TTS_UZ_MODEL
    tts = env_of(files, "tts")
    assert tts["TTS_UZ_ENGINE_URL"] == "http://${{tts-uz.RAILWAY_PRIVATE_DOMAIN}}:8119"
    assert tts["TTS_UZ_MODEL"] == "${{tts-uz.TTS_UZ_MODEL}}"
    assert (tts["TTS_UZ_ENABLED"], tts["TTS_UZ_ENGINE"], tts["TTS_UZ_AUTOWARM"]) == ("true", "remote", "true")
    assert (tts["TTS_VOICE_UZ_UZ"], tts["TTS_VOICE_UZ_UZ_M"]) == ("uz-UZ", "uz-UZ-m")
    assert files["tts.env"].count("TTS_UZ_ENGINE_URL=") == 1  # адрес — только по calls
    assert "TTS_UZ_ENGINE=fake" not in files["tts.env"] + files["tts-uz.env"]
    # сопутствующие переменные tts для выкладки tts-uz в действующий prod (extend.py → updates.json)
    assert set(rs.COMPANION_VARS["tts-uz"]["tts"]) <= set(tts)
    table = files["services.md"]
    assert "| tts-uz | `services/tts-uz/Dockerfile` | нет | — | `/health/ready` |" in table
    assert f"tts-uz — память {rs.TTS_UZ_MEMORY_GB} ГБ" in table and rs.TTS_UZ_MEMORY_GB == 3
