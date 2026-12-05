"""Спринт 10 (INTERNAL_API §6, ai.ts «Спринт 10», К13): агенты китайского `teaching_coach_zh`,
`conversation_partner_zh`, `independent_evaluator_zh`.

- Контексты: `target_language: "en" | "zh" = "en"`, `*_pinyin` — только при "zh"; агент принимает только свой язык;
  вход английских агентов байт-в-байт прежний (target_language "en" и пустые *_pinyin модели не пересылаются).
- Выбор агента: путь английского агента + `target_language: "zh"` → `<agent_id>_zh`; без опубликованной версии —
  `refused: agent_not_active` без вызова провайдера (урок идёт вариантами).
- Сид — накладка 0010: черновики v1 и ≥ 10 золотых кейсов на агента; на стенде (fake) публикуются при старте; без
  флага стенда — черновики, публикация только по прогону на anthropic.
- safety_quality_gate для китайского: иероглифы без латиницы и кириллицы в reply_en / example_en, исправления —
  иероглифы (+ пиньинь), цитата с кириллицей отбрасывается, «слова» реплики — по иероглифам, «证书», доля кириллицы в
  объяснении — по буквам кириллицы и латиницы; ограничения повтора — тексты для китайского.
- Миграция 0010 поверх живого реестра спринта 9 и откат.
"""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from conftest import SERVICE_DIR, make_env, make_settings
from gw_kit import ANALYST, REAL_SEED_DIR, SEED_DIR, ScriptedProvider, cp_context, ie_context, tc_context

from tilhero_ai_gateway.contracts import route_agent, validate_context
from tilhero_ai_gateway.domain.common import SEED_ACTOR_ID
from tilhero_ai_gateway.domain.messages import build_prompt
from tilhero_ai_gateway.domain.safety import CONSTRAINTS, CONSTRAINTS_ZH, check_output, zh_word_count
from tilhero_ai_gateway.providers.fake import classify_intent_zh, independent_evaluator_zh
from tilhero_common.testing import TEST_ADMIN_URL, create_schema, drop_schema, unique_schema

ZH = ("teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh")
OVERLAY = REAL_SEED_DIR / "0010"


def zh_cases(agent_id: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((OVERLAY / "golden" / f"{agent_id}.json").read_text("utf-8"))
    return data


def zh_context(agent_id: str, case_id: str | None = None) -> dict[str, Any]:
    cases = zh_cases(agent_id)
    found = cases[0] if case_id is None else next(c for c in cases if c["case_id"] == case_id)
    return copy.deepcopy(found["input"]["context"])


def cp_zh(turn: str = "我想喝茶。", **changes: Any) -> dict[str, Any]:
    ctx = zh_context("conversation_partner_zh")
    ctx["learner_turn"] = turn
    ctx.update(changes)
    return ctx


def _seed_with_zh(tmp_path: Path) -> Path:
    target = tmp_path / "seed"
    shutil.copytree(SEED_DIR, target)
    shutil.copytree(OVERLAY, target / "0010")
    return target


@pytest.fixture
async def zh_stand(tmp_path: Path):
    """Стенд: fake + AI_ALLOW_FAKE_TEST_PUBLISH — черновики 0010 прогоняются и публикуются при старте."""
    async for e in make_env(seed_dir=str(_seed_with_zh(tmp_path))):
        yield e


@pytest.fixture
async def zh_drafts(tmp_path: Path):
    """Как stage/prod: без флага стенда агенты китайского остаются черновиками."""
    async for e in make_env(seed_dir=str(_seed_with_zh(tmp_path)), ai_allow_fake_test_publish=False):
        yield e


@pytest.fixture
async def zh_scripted(tmp_path: Path):
    """Сценарный провайдер (anthropic), черновики 0010 опубликованы в обход золотых тестов (SQL)."""
    provider = ScriptedProvider()
    async for e in make_env(provider=provider, seed_dir=str(_seed_with_zh(tmp_path)),
                            ai_allow_fake_test_publish=False):
        await e.sql("UPDATE agent_versions SET status = 'published', published_at = now() "
                    "WHERE agent_id = ANY($1::text[]) AND status = 'draft'", list(ZH))
        await e.sql("UPDATE agent_rollout SET published_version = 1 WHERE agent_id = ANY($1::text[])", list(ZH))
        e.provider = provider
        yield e


# ---------------------------------------------------------------- контракт контекста


def test_english_context_normalized_as_before() -> None:
    """Английский: без поля, с явным "en" и с пустыми *_pinyin — один и тот же нормализованный контекст (как до
    спринта 10); target_language и *_pinyin в нём нет."""
    for agent_id, ctx in (("conversation_partner", cp_context()), ("teaching_coach", tc_context()),
                          ("independent_evaluator", ie_context("I am agree with you."))):
        plain, errors = validate_context(agent_id, ctx)
        assert errors == [] and plain is not None
        explicit, _ = validate_context(agent_id, {**ctx, "target_language": "en"})
        assert explicit == plain and "target_language" not in json.dumps(plain), agent_id
        assert "_pinyin" not in json.dumps(plain), agent_id
    ctx = cp_context()
    ctx["node"]["line_pinyin"] = None
    assert validate_context("conversation_partner", ctx)[0] == validate_context("conversation_partner", cp_context())[0]


@pytest.mark.parametrize(("agent_id", "change", "path"), [
    ("conversation_partner", lambda c: c["node"].update(line_pinyin="nǐ hǎo"), "context"),
    ("teaching_coach", lambda c: c["lesson"].update(key_words_pinyin=["x"] * len(c["lesson"]["key_words"])),
     "context"),
    ("conversation_partner", lambda c: c.update(target_language="ru"), "context.target_language"),
    ("conversation_partner", lambda c: c.update(target_language="zh"), "context.target_language"),
])
def test_english_agent_rejects_zh_fields(agent_id: str, change: Any, path: str) -> None:
    ctx = {"conversation_partner": cp_context, "teaching_coach": tc_context}[agent_id]()
    change(ctx)
    norm, errors = validate_context(agent_id, ctx)
    assert norm is None and errors and errors[0]["path"].startswith(path), errors


def test_zh_context_rules() -> None:
    ctx = zh_context("conversation_partner_zh")
    norm, errors = validate_context("conversation_partner_zh", ctx)
    assert errors == [] and norm is not None and norm["target_language"] == "zh"
    assert norm["node"]["line_pinyin"] == "Nǐ hǎo! Nǐ xiǎng hē shénme?"
    # агент китайского — только "zh" (нет поля — по умолчанию "en" → 422)
    _, errors = validate_context("conversation_partner_zh", {k: v for k, v in ctx.items() if k != "target_language"})
    assert errors[0]["path"] == "context.target_language"
    # пиньинь — по одному на пример, без иероглифов и кириллицы
    bad = copy.deepcopy(ctx)
    bad["node"]["transitions"][0]["examples_pinyin"] = ["Wǒ xiǎng hē chá."]
    assert validate_context("conversation_partner_zh", bad)[1]
    for value in ("我想喝茶", "во сян", "", " "):
        bad = copy.deepcopy(ctx)
        bad["node"]["line_pinyin"] = value
        assert validate_context("conversation_partner_zh", bad)[1], value
    # необязательные *_pinyin можно не передавать (lessons пока их не кладёт)
    lean = zh_context("conversation_partner_zh", "cpz-15-no-pinyin-in-context")
    norm, errors = validate_context("conversation_partner_zh", lean)
    assert errors == [] and norm is not None and "line_pinyin" not in norm["node"]
    tc = zh_context("teaching_coach_zh")
    tc["lesson"]["examples_pinyin"] = tc["lesson"]["examples_pinyin"][:1]
    assert validate_context("teaching_coach_zh", tc)[1]


def test_route_agent() -> None:
    assert route_agent("conversation_partner", {"target_language": "zh"}) == "conversation_partner_zh"
    assert route_agent("teaching_coach", {"target_language": "zh"}) == "teaching_coach_zh"
    assert route_agent("independent_evaluator", {"target_language": "zh"}) == "independent_evaluator_zh"
    assert route_agent("conversation_partner", {}) == "conversation_partner"
    assert route_agent("conversation_partner", {"target_language": "en"}) == "conversation_partner"
    # у коуча парного урока и gloss_word китайского нет — проверка контекста ответит 422
    assert route_agent("cooperative_lesson_coach", {"target_language": "zh"}) == "cooperative_lesson_coach"


def test_retry_constraints_text_by_language() -> None:
    ctx = cp_context()
    kw: dict[str, Any] = {"instructions": "i", "rules": "r", "output_schema": {"type": "object"},
                          "schema_version": "s", "locale": "ru", "context": ctx}
    en = build_prompt(**kw, constraints=["wrong_language", "too_many_words", "link"])
    zh = build_prompt(**kw, constraints=["wrong_language", "too_many_words", "link"], language="zh")
    assert CONSTRAINTS["wrong_language"] in en.system and CONSTRAINTS["too_many_words"] in en.system
    assert CONSTRAINTS_ZH["wrong_language"] in zh.system and CONSTRAINTS_ZH["too_many_words"] in zh.system
    assert CONSTRAINTS["wrong_language"] not in zh.system and CONSTRAINTS["link"] in zh.system
    assert en == build_prompt(**kw, constraints=["wrong_language", "too_many_words", "link"], language="en")


# ---------------------------------------------------------------- safety_quality_gate для китайского


def _cp_out(reply: str, intent: str = "order_tea") -> dict[str, Any]:
    return {"intent": intent, "reply_en": reply, "hint_offered": False}


@pytest.mark.parametrize(("reply", "level", "codes"), [
    ("好的，请等一下。", "A1", []),
    ("好的，三点见！", "A1", []),
    ("好的，谢谢！", "A1", []),
    ("Hǎo de, xièxie!", "A1", ["wrong_language"]),  # пиньинь — не реплика (её озвучивает tts zh-CN)
    ("好的，OK！", "A1", ["wrong_language"]),
    ("好的，спасибо！", "A1", ["wrong_language"]),
    ("Sure!", "A1", ["wrong_language"]),
    ("我" * 26, "A2", ["too_many_words"]),
    ("我" * 26, "B1", []),
    ("我" * 241, "B1", ["too_long"]),
    ("我有HSK证书。", "A1", ["certificate_claim", "wrong_language"]),
    ("好的。我们的网站是 www.cafe.cn", "A1", ["link", "wrong_language"]),
    # ревью бэкенда 🟢9: полноширинная латиница — после NFKC те же нарушения, что у обычной
    ("好的！请访问ｗｗｗ．ｅｘａｍｐｌｅ．ｃｏｍ，"
     "或者写信到ａｂｃ＠ｍａｉｌ．ｃｏｍ。", "A1", ["link", "email", "wrong_language"]),
    ("好的，ＯＫ！", "A1", ["wrong_language"]),
    ("请打电话：＋９９８ ９０ １２３ ４５ ６７。", "A1", ["phone"]),
    ("好的，请等一下！", "A1", []),  # полноширинные знаки препинания — норма китайского текста
])
def test_partner_zh_language_rules(reply: str, level: str, codes: list[str]) -> None:
    ctx = cp_zh()
    ctx["scenario"]["level"] = level
    gate = check_output("conversation_partner_zh", _cp_out(reply), ctx)
    assert sorted(gate.violations) == sorted(codes), gate.violations


def test_english_rules_unchanged_for_hanzi() -> None:
    """Правила китайского — только у агентов *_zh: у английского собеседника иероглифы не «слова» и не нарушение
    языка (как до спринта 10), «证书» — не сертификат."""
    ctx = cp_context(level="A1")
    out = {"intent": "order_coffee", "reply_en": "Sure! 证书", "hint_offered": False}
    assert check_output("conversation_partner", out, ctx).violations == []
    assert zh_word_count("我想喝茶，3杯。") == 6  # 5 иероглифов + число цифрами


@pytest.mark.parametrize(("locale", "explanation", "gloss", "example", "ok"), [
    ("ru", "Чтобы назвать имя, скажите «我叫 (wǒ jiào)» и своё имя.", "Wǒ jiào Lǐ Huá. — Меня зовут Ли Хуа.",
     "我叫李华。", True),
    ("ru", "Чтобы назвать имя, скажите «我叫 (wǒ jiào)».", "Tā shì Zhōngguó rén ma? — Он китаец?", "他是中国人吗？",
     True),
    ("ru", "Чтобы назвать имя, скажите «我叫 (wǒ jiào)».", "Wǒ jiào Lǐ Huá.", "我叫李华。", False),  # нет перевода
    ("ru", "Чтобы назвать имя, скажите «我叫 (wǒ jiào)».", "Wǒ jiào Lǐ Huá. — Меня зовут Ли Хуа.", "Wǒ jiào Lǐ Huá.",
     False),
    ("ru", "Say «我叫 (wǒ jiào)» and your name.", "Wǒ jiào Lǐ Huá. — Меня зовут Ли Хуа.", "我叫李华。", False),
    ("uz", "Ismingizni aytish uchun «我叫 (wǒ jiào)» deng.", "Wǒ jiào Lǐ Huá. — Mening ismim Li Xua.", "我叫李华。",
     True),
    ("uz", "Ismingizni aytish uchun «我叫 (wǒ jiào)» deng.", "Wǒ jiào Lǐ Huá. — Меня зовут Ли Хуа.", "我叫李华。",
     False),
    # 🟢9: объяснение на узбекском целиком иероглифами (доля кириллицы 0) — не узбекский
    ("uz", "说你的名字的时候，用「我叫」。", "Wǒ jiào Lǐ Huá. — Mening ismim Li Xua.", "我叫李华。", False),
    ("uz", "Ismingizni aytish uchun «我叫» deng.", "Wǒ jiào Lǐ Huá. — 我的名字是李华。", "我叫李华。", False),
    # полноширинная латиница в примере — не иероглифы
    ("ru", "Чтобы назвать имя, скажите «我叫 (wǒ jiào)».", "Wǒ jiào Lǐ Huá. — Меня зовут Ли Хуа.", "我叫Ｌｉ　Ｈｕａ。",
     False),
])
def test_coach_zh_language_rules(locale: str, explanation: str, gloss: str, example: str, ok: bool) -> None:
    ctx = zh_context("teaching_coach_zh")
    ctx["explain_locale"] = locale
    out = {"explanation": explanation, "example_en": example, "example_gloss": gloss}
    gate = check_output("teaching_coach_zh", out, ctx)
    assert (gate.violations == []) is ok, gate.violations


def test_evaluator_zh_corrections_and_evidence() -> None:
    ctx = zh_context("independent_evaluator_zh", "iez-02-error-shi-with-adjective")
    ctx["turns"][1]["text"] = "我叫阿齐兹。我是很高兴认识你。我想买 хлеб。"

    def out(*errors: dict[str, Any]) -> dict[str, Any]:
        return {"status": "ok", "scores": {"task": 2, "vocabulary": 2, "grammar": 2, "independence": 3},
                "task_completed": True, "confirmed_errors": list(errors), "support_used": False, "confidence": 0.8,
                "pronunciation_score": None, "cefr_certificate": False, "requires_human_review": False}

    def err(evidence: str, correction: str) -> dict[str, Any]:
        return {"turn_id": "T2", "evidence": evidence, "correction": correction, "error_code": "shi_usage",
                "severity": "medium"}

    good = check_output("independent_evaluator_zh", out(err("是很高兴", "很高兴 (hěn gāoxìng)")), ctx)
    assert good.violations == [] and good.redactions == []
    for correction in ("hen gaoxing", "очень рад", "很高兴 (очень рад)"):
        gate = check_output("independent_evaluator_zh", out(err("是很高兴", correction)), ctx)
        assert gate.violations == ["wrong_language"], correction
    # цитата с кириллицей — данные ученика: ошибка отбрасывается без повтора
    gate = check_output("independent_evaluator_zh", out(err("是很高兴", "很高兴 (hěn gāoxìng)"),
                                                        err("хлеб", "面包 (miànbāo)")), ctx)
    assert gate.violations == [] and gate.redactions == ["evidence_dropped"]
    assert [e["evidence"] for e in gate.output["confirmed_errors"]] == ["是很高兴"]
    # у английского оценщика исправление без иероглифов — как раньше, норма
    en_ctx = ie_context("I am agree with you.")
    scores = {c["code"]: (None if c["code"] in ("pronunciation", "fluency") else 2)
              for c in en_ctx["rubric"]["criteria"]}
    en = check_output("independent_evaluator", {**out(), "scores": scores, "confirmed_errors": [
        {"turn_id": "T1", "evidence": "I am agree", "correction": "I agree", "error_code": "other",
         "severity": "low"}]}, en_ctx)
    assert en.violations == [] and en.redactions == []


# ---------------------------------------------------------------- fake-провайдер


def test_fake_zh_classification_and_errors() -> None:
    transitions = zh_context("conversation_partner_zh")["node"]["transitions"]
    assert classify_intent_zh("我想喝一杯茶。", transitions) == "order_tea"
    assert classify_intent_zh("wǒ xiǎng hē chá", transitions) == "order_tea"
    assert classify_intent_zh("wo3 he cha xiexie", transitions) == "order_tea"
    assert classify_intent_zh("你们有什么茶？", transitions) == "ask_menu"
    assert classify_intent_zh("kkk ppp", transitions) == "unclear"
    out = independent_evaluator_zh(zh_context("independent_evaluator_zh", "iez-03-error-measure-word"))
    assert [(e["evidence"], e["error_code"]) for e in out["confirmed_errors"]] == [("一个书", "measure_word")]
    assert out["confirmed_errors"][0]["correction"].startswith("一本书")


# ---------------------------------------------------------------- вызов через шлюз


async def test_unpublished_zh_agent_refused_without_provider(zh_drafts) -> None:
    """Черновики сида (как в prod до публикации владельцем): путь английского агента с target_language zh →
    refused: agent_not_active от агента *_zh, вызова модели нет; английский агент работает как прежде."""
    for path, ctx in (("conversation_partner", cp_zh()), ("teaching_coach", zh_context("teaching_coach_zh")),
                      ("independent_evaluator", zh_context("independent_evaluator_zh"))):
        res = await zh_drafts.ok(path, ctx)
        assert (res["status"], res["reason"], res["agent_id"], res["agent_version"], res["cost_usd"]) == (
            "refused", "agent_not_active", f"{path}_zh", None, 0), res
    rows = await zh_drafts.usage()
    assert [(r["agent_id"], r["status"], r["reason"], r["attempts"]) for r in rows] == [
        (f"{a}_zh", "refused", "agent_not_active", 0) for a in ("conversation_partner", "teaching_coach",
                                                                  "independent_evaluator")]
    en = await zh_drafts.ok("conversation_partner")
    assert (en["status"], en["agent_id"], en["prompt_version"]) == ("ok", "conversation_partner",
                                                                    "conversation_partner@1")
    # прогон золотых тестов черновика — на fake пройден; публикация в stage/prod — только по прогону на anthropic
    for agent_id in ZH:
        run = await zh_drafts.run_tests(agent_id, 1)
        assert run["provider"] == "fake" and run["passed_mandatory"] and run["failed"] == 0, run
        r = await zh_drafts.publish(agent_id, 1)
        assert r.status_code == 422 and r.json()["details"]["reason"] == "real_provider_required", r.text


async def test_stand_publishes_zh_drafts_and_routes(zh_stand) -> None:
    """Стенд (fake): черновики 0010 опубликованы при старте; вызов по пути английского агента с target_language zh
    отвечает агентом *_zh по-китайски; дети — отказ (свободный текст); английский путь не изменился."""
    rows = await zh_stand.sql("SELECT agent_id, version, status, published_by FROM agent_versions "
                              "WHERE agent_id = ANY($1::text[]) ORDER BY agent_id", list(ZH))
    assert [(r["agent_id"], r["version"], r["status"], r["published_by"]) for r in rows] == [
        ("conversation_partner_zh", 1, "published", SEED_ACTOR_ID),
        ("independent_evaluator_zh", 1, "published", SEED_ACTOR_ID),
        ("teaching_coach_zh", 1, "published", SEED_ACTOR_ID)]
    res = await zh_stand.ok("conversation_partner", cp_zh("我想喝一杯茶。"))
    assert (res["status"], res["agent_id"], res["prompt_version"], res["schema_version"]) == (
        "ok", "conversation_partner_zh", "conversation_partner_zh@1", "conversation_partner_zh.v1")
    assert res["output"] == {"intent": "order_tea", "reply_en": "好的，谢谢！", "hint_offered": False}
    pinyin = await zh_stand.ok("conversation_partner", cp_zh("wo xiang he cha"))
    assert pinyin["output"]["intent"] == "order_tea"
    unclear = await zh_stand.ok("conversation_partner", cp_zh("kkk", attempts_on_node=1))
    assert unclear["output"] == {"intent": "unclear", "reply_en": "对不起，我没听懂。请再说一遍。",
                                 "hint_offered": True}
    kids = await zh_stand.ok("conversation_partner", cp_zh(), audience="kids")
    assert (kids["status"], kids["reason"], kids["agent_id"]) == ("refused", "kids_not_allowed",
                                                                   "conversation_partner_zh")
    coach = await zh_stand.ok("teaching_coach", zh_context("teaching_coach_zh", "tcz-03-ru-simpler-prices"))
    assert coach["agent_id"] == "teaching_coach_zh" and coach["output"]["example_en"] == "我想买这个苹果。"
    assert "多少 (duōshao)" in coach["output"]["explanation"]
    ev = await zh_stand.ok("independent_evaluator",
                           zh_context("independent_evaluator_zh", "iez-02-error-shi-with-adjective"))
    assert ev["agent_id"] == "independent_evaluator_zh" and ev["output"]["confirmed_errors"][0]["evidence"] == "是很"
    en = await zh_stand.ok("conversation_partner")
    assert en["agent_id"] == "conversation_partner" and en["output"]["reply_en"] == "All right, thank you!"
    runs = await zh_stand.sql("SELECT agent_id, passed_mandatory FROM test_runs WHERE agent_id = ANY($1::text[])",
                              list(ZH))
    assert sorted((r["agent_id"], r["passed_mandatory"]) for r in runs) == sorted((a, True) for a in ZH)
    agents = {a["agent_id"]: a for a in (await zh_stand.c.get("/admin/v1/ai/agents",
                                                              headers=zh_stand.h(ANALYST))).json()["items"]}
    assert all(agents[a]["published"]["version"] == 1 for a in ZH)


async def test_direct_path_language_and_callers(zh_stand) -> None:
    ok = await zh_stand.ok("conversation_partner_zh", cp_zh())
    assert ok["status"] == "ok" and ok["agent_id"] == "conversation_partner_zh"
    no_lang = {k: v for k, v in cp_zh().items() if k != "target_language"}
    r = await zh_stand.invoke("conversation_partner_zh", no_lang)
    assert r.status_code == 422 and r.json()["code"] == "CONTEXT_INVALID"
    assert r.json()["details"]["errors"][0]["path"] == "context.target_language"
    pinyin_en = cp_context()
    pinyin_en["node"]["line_pinyin"] = "Hi"
    r = await zh_stand.invoke("conversation_partner", pinyin_en)
    assert r.status_code == 422 and r.json()["code"] == "CONTEXT_INVALID"
    # memory — только gloss_word английского; у gloss_word и коуча комнаты китайского нет
    r = await zh_stand.invoke("teaching_coach", zh_context("teaching_coach_zh"), caller="memory",
                              session_kind="memory")
    assert r.status_code == 403 and r.json()["code"] == "CALLER_NOT_ALLOWED"
    gloss = {"request": "gloss_word", "word": "茶", "sentence_en": "我想喝茶。", "level": "A1",
             "content_kind": "lesson", "target_language": "zh"}
    r = await zh_stand.invoke("teaching_coach", gloss, caller="memory", session_kind="memory")
    assert r.status_code in (403, 422)
    assert [u["agent_id"] for u in await zh_stand.usage() if u["caller"] != "golden"] == ["conversation_partner_zh"]


async def test_english_message_unchanged_and_zh_retry(zh_scripted) -> None:
    """Английский: явный target_language "en" — то же сообщение модели, что без поля. Китайский: реплика с
    пиньинем → повтор с ограничениями для китайского → ok (warnings wrong_language)."""
    en = json.dumps({"intent": "order_coffee", "reply_en": "Sure! Small or large?", "hint_offered": False})
    zh_stand_reply = json.dumps({"intent": "order_tea", "reply_en": "Hǎo de!", "hint_offered": False},
                                ensure_ascii=False)
    zh_ok = json.dumps({"intent": "order_tea", "reply_en": "好的！", "hint_offered": False}, ensure_ascii=False)
    zh_scripted.provider.responses = [en, en, zh_stand_reply, zh_ok]
    a = await zh_scripted.ok("conversation_partner", cp_context())
    b = await zh_scripted.ok("conversation_partner", {**cp_context(), "target_language": "en"})
    assert a["status"] == b["status"] == "ok"
    first, second = zh_scripted.provider.calls[:2]
    assert first.user == second.user and first.system == second.system and '"target_language"' not in first.user
    res = await zh_scripted.ok("conversation_partner", cp_zh())
    assert (res["status"], res["agent_id"], res["output"]["reply_en"], res["warnings"]) == (
        "ok", "conversation_partner_zh", "好的！", ["wrong_language"])
    retry = zh_scripted.provider.calls[3]
    assert retry.agent_id == "conversation_partner_zh" and retry.model_id == "claude-haiku-5-5"
    assert CONSTRAINTS_ZH["wrong_language"] in retry.system and CONSTRAINTS["wrong_language"] not in retry.system
    assert '"target_language":"zh"' in retry.user and '"line_pinyin"' in retry.user


# ---------------------------------------------------------------- миграция 0010


async def test_migration_0010_on_live_registry_and_back() -> None:
    """Живой реестр спринта 9: агентов китайского нет, CHECK — 17 agent_id. 0010 → строки реестра (llm/active),
    маршрутизация, черновики v1 и кейсы (реальный сид); откат к 0009 → строки, версии, кейсы, вызовы удалены, CHECK
    прежний; повторный подъём."""
    schema = unique_schema("aigw_m10")
    await create_schema(schema)
    settings = make_settings(database_url=TEST_ADMIN_URL, db_schema=schema, seed_dir=None)
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = settings
    conn = await asyncpg.connect(TEST_ADMIN_URL, server_settings={"search_path": schema})
    ids_v9 = ", ".join(f"'{a}'" for a in (
        "learning_orchestrator", "diagnostic_assessor", "curriculum_planner", "teaching_coach",
        "conversation_partner", "independent_evaluator", "error_analyst", "spaced_repetition_coach",
        "pronunciation_coach", "evening_review_coach", "safety_quality_gate", "cooperative_lesson_coach",
        "gameplay_director", "duel_host", "referral_integrity_reviewer", "media_lesson_designer",
        "language_pathway_advisor"))

    async def state() -> tuple[int, int, int, int]:
        def n(query: str) -> Any:
            return conn.fetchval(query, list(ZH))
        return (await n("SELECT count(*) FROM agents WHERE agent_id = ANY($1::text[])"),
                await n("SELECT count(*) FROM agent_rollout WHERE agent_id = ANY($1::text[])"),
                await n("SELECT count(*) FROM agent_versions WHERE agent_id = ANY($1::text[]) AND status = 'draft'"),
                await n("SELECT count(*) FROM golden_cases WHERE agent_id = ANY($1::text[])"))

    try:
        await asyncio.to_thread(command.upgrade, cfg, "0009")
        # прод спринта 9: строк агентов китайского нет, CHECK — 17 agent_id
        await conn.execute("DELETE FROM agent_rollout WHERE agent_id = ANY($1::text[])", list(ZH))
        await conn.execute("DELETE FROM agents WHERE agent_id = ANY($1::text[])", list(ZH))
        await conn.execute("ALTER TABLE agents DROP CONSTRAINT ck_agents_id")
        await conn.execute(f"ALTER TABLE agents ADD CONSTRAINT ck_agents_id CHECK (agent_id IN ({ids_v9}))")
        en_before = [tuple(r) for r in await conn.fetch("SELECT agent_id, version, status, body_hash FROM "
                                                        "agent_versions ORDER BY 1, 2")]
        assert await state() == (0, 0, 0, 0)

        await asyncio.to_thread(command.upgrade, cfg, "0010")
        rows = await conn.fetch("SELECT agent_id, implementation, availability, free_text FROM agents "
                                "WHERE agent_id = ANY($1::text[]) ORDER BY 1", list(ZH))
        assert [(r["agent_id"], r["implementation"], r["availability"], r["free_text"]) for r in rows] == [
            ("conversation_partner_zh", "llm", "active", True), ("independent_evaluator_zh", "llm", "active", True),
            ("teaching_coach_zh", "llm", "active", False)]
        drafts, cases = (await state())[2:]
        assert (await state())[:2] == (3, 3) and drafts == 3 and cases >= 30
        # английские версии не тронуты
        en_after = await conn.fetch("SELECT agent_id, version, status, body_hash FROM agent_versions "
                                    "WHERE agent_id <> ALL($1::text[]) ORDER BY 1, 2", list(ZH))
        assert [tuple(r) for r in en_after] == en_before
        await conn.execute("INSERT INTO usage (call_id, request_id, caller, agent_id, provider, status, reason, "
                           "finished_at) VALUES (gen_random_uuid(), gen_random_uuid(), 'lessons', "
                           "'conversation_partner_zh', 'fake', 'refused', 'agent_not_active', now())")

        await asyncio.to_thread(command.downgrade, cfg, "0009")
        assert await state() == (0, 0, 0, 0)
        assert await conn.fetchval("SELECT count(*) FROM usage WHERE agent_id = ANY($1::text[])", list(ZH)) == 0
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("INSERT INTO agents (agent_id, title, purpose, owner_role, implementation, "
                               "availability, free_text) VALUES ('teaching_coach_zh', '{}', '{}', 'm', 'llm', "
                               "'active', false)")
        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert (await state())[:3] == (3, 3, 3)
    finally:
        await conn.close()
        await drop_schema(schema)
