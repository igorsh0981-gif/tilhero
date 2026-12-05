"""Спринт 11 (INTERNAL_API §7, ai.ts «Спринт 11 · поток E», К8, уточнение 10): агенты узбекского `teaching_coach_uz`,
`conversation_partner_uz`, `independent_evaluator_uz`.

- Контексты: `target_language: "uz"`, агент принимает только свой язык; `*_pinyin` у uz нет; `explain_locale` коуча
  узбекского — только "ru" (К5, иначе 422 CONTEXT_INVALID); английские и китайские контексты — как раньше.
- Выбор агента по словарю языков (`LANG_AGENTS`): путь английского агента + "uz" → `<agent_id>_uz`; без опубликованной
  версии — `refused: agent_not_active` без вызова провайдера (урок идёт вариантами).
- Сид — накладка 0011: черновики v1 (промпты по-русски) и ≥ 10 золотых кейсов на агента; на стенде (fake)
  публикуются при старте; без флага стенда — черновики.
- safety_quality_gate для узбекского: канон апострофов в reply_en / example_en / correction / evidence (единственное
  изменение вывода, `uz_apostrophe_fixed`), латиница без кириллицы и иероглифов, английские служебные слова ≤ 0,25,
  объяснение по-русски, цитата с кириллицей отбрасывается, ссылки и «sertifikat»; ограничения повтора — CONSTRAINTS_UZ.
- Коды ошибок оценщика узбекского (UzEvaluatorErrorCode) — как в ai.ts; fake-провайдер отвечает uz-текстом.
- Миграция 0011 поверх живого реестра спринта 10 и откат.
"""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
from pathlib import Path
from typing import Any, get_args

import asyncpg
import pytest
import ts_contract as ts
from alembic import command
from alembic.config import Config
from conftest import SERVICE_DIR, make_env, make_settings
from gw_kit import REAL_SEED_DIR, SEED_DIR, ScriptedProvider, cp_context, ie_context, tc_context

from tilhero_ai_gateway.contracts import (
    UzEvaluatorErrorCode,
    UzGrammarErrorCode,
    agent_language,
    base_agent,
    route_agent,
    validate_context,
)
from tilhero_ai_gateway.domain.common import SEED_ACTOR_ID
from tilhero_ai_gateway.domain.messages import build_prompt
from tilhero_ai_gateway.domain.safety import CONSTRAINTS, CONSTRAINTS_UZ, CONSTRAINTS_ZH, check_output, uz_text_ok
from tilhero_ai_gateway.providers.fake import classify_intent_uz, independent_evaluator_uz, teaching_coach_uz
from tilhero_common.testing import TEST_ADMIN_URL, create_schema, drop_schema, unique_schema

UZ = ("teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz")
OVERLAY = REAL_SEED_DIR / "0011"


def uz_cases(agent_id: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((OVERLAY / "golden" / f"{agent_id}.json").read_text("utf-8"))
    return data


def uz_context(agent_id: str, case_id: str | None = None) -> dict[str, Any]:
    cases = uz_cases(agent_id)
    found = cases[0] if case_id is None else next(c for c in cases if c["case_id"] == case_id)
    return copy.deepcopy(found["input"]["context"])


def cp_uz(turn: str = "Koʻk choy, iltimos.", **changes: Any) -> dict[str, Any]:
    ctx = uz_context("conversation_partner_uz")
    ctx["learner_turn"] = turn
    ctx.update(changes)
    return ctx


def _seed_with_uz(tmp_path: Path) -> Path:
    target = tmp_path / "seed"
    shutil.copytree(SEED_DIR, target)
    shutil.copytree(OVERLAY, target / "0011")
    return target


@pytest.fixture
async def uz_stand(tmp_path: Path):
    """Стенд: fake + AI_ALLOW_FAKE_TEST_PUBLISH — черновики 0011 прогоняются и публикуются при старте."""
    async for e in make_env(seed_dir=str(_seed_with_uz(tmp_path))):
        yield e


@pytest.fixture
async def uz_drafts(tmp_path: Path):
    """Как stage/prod: без флага стенда агенты узбекского остаются черновиками."""
    async for e in make_env(seed_dir=str(_seed_with_uz(tmp_path)), ai_allow_fake_test_publish=False):
        yield e


@pytest.fixture
async def uz_scripted(tmp_path: Path):
    """Сценарный провайдер (anthropic), черновики 0011 опубликованы в обход золотых тестов (SQL)."""
    provider = ScriptedProvider()
    async for e in make_env(provider=provider, seed_dir=str(_seed_with_uz(tmp_path)),
                            ai_allow_fake_test_publish=False):
        await e.sql("UPDATE agent_versions SET status = 'published', published_at = now() "
                    "WHERE agent_id = ANY($1::text[]) AND status = 'draft'", list(UZ))
        await e.sql("UPDATE agent_rollout SET published_version = 1 WHERE agent_id = ANY($1::text[])", list(UZ))
        e.provider = provider
        yield e


# ---------------------------------------------------------------- контракт и выбор агента


def test_uz_enums_match_ai_ts() -> None:
    aliases = ts.type_aliases("ai.ts")
    assert set(get_args(UzEvaluatorErrorCode)) == aliases["UzEvaluatorErrorCode"]
    assert set(get_args(UzGrammarErrorCode)) == aliases["UzGrammarErrorCode"] == {
        "case_suffix", "possessive_suffix", "personal_ending"}
    assert aliases["TargetLanguage"] == {"en", "zh", "uz"}


def test_route_and_language() -> None:
    for base in ("conversation_partner", "teaching_coach", "independent_evaluator"):
        assert route_agent(base, {"target_language": "uz"}) == f"{base}_uz"
        assert route_agent(base, {"target_language": "zh"}) == f"{base}_zh"
        assert route_agent(base, {"target_language": "en"}) == route_agent(base, {}) == base
        assert (agent_language(f"{base}_uz"), base_agent(f"{base}_uz")) == ("uz", base)
        assert (agent_language(f"{base}_zh"), base_agent(f"{base}_zh")) == ("zh", base)
        assert agent_language(base) == "en"
    # у коуча парного урока и gloss_word узбекского нет — проверка контекста ответит 422
    assert route_agent("cooperative_lesson_coach", {"target_language": "uz"}) == "cooperative_lesson_coach"
    assert route_agent("conversation_partner", {"target_language": "kk"}) == "conversation_partner"


def test_uz_context_rules() -> None:
    for agent_id in UZ:
        for case in uz_cases(agent_id):
            norm, errors = validate_context(agent_id, case["input"]["context"])
            assert errors == [] and norm is not None and norm["target_language"] == "uz", case["case_id"]
    ctx = uz_context("conversation_partner_uz")
    # агент узбекского — только "uz" (нет поля — по умолчанию "en" → 422), чужой язык — тоже
    for change in ({k: v for k, v in ctx.items() if k != "target_language"}, {**ctx, "target_language": "zh"}):
        assert validate_context("conversation_partner_uz", change)[1][0]["path"] == "context.target_language"
    # пиньиня у узбекского нет
    bad = copy.deepcopy(ctx)
    bad["node"]["line_pinyin"] = "Salom"
    assert validate_context("conversation_partner_uz", bad)[1]
    # английский агент не принимает "uz", китайский — тоже
    assert validate_context("conversation_partner", {**cp_context(), "target_language": "uz"})[1][0]["path"] == \
        "context.target_language"
    tc = uz_context("teaching_coach_uz")
    assert validate_context("teaching_coach_zh", tc)[1][0]["path"] == "context.target_language"


def test_uz_coach_explains_only_in_russian() -> None:
    """К5: локаль контента ru-uz — RU; explain_locale "uz" у коуча узбекского — 422 (у английского и китайского — как
    раньше)."""
    tc = uz_context("teaching_coach_uz")
    norm, errors = validate_context("teaching_coach_uz", {**tc, "explain_locale": "uz"})
    assert norm is None and errors[0]["path"] == "context.explain_locale"
    assert validate_context("teaching_coach_uz", tc)[1] == []
    assert validate_context("teaching_coach", tc_context("uz"))[1] == []
    zh = json.loads((REAL_SEED_DIR / "0010/golden/teaching_coach_zh.json").read_text("utf-8"))
    uz_locale = next(c for c in zh if c["input"]["context"]["explain_locale"] == "uz")
    assert validate_context("teaching_coach_zh", uz_locale["input"]["context"])[1] == []


def test_english_context_normalized_as_before() -> None:
    for agent_id, ctx in (("conversation_partner", cp_context()), ("teaching_coach", tc_context()),
                          ("independent_evaluator", ie_context("I am agree with you."))):
        plain, errors = validate_context(agent_id, ctx)
        explicit, _ = validate_context(agent_id, {**ctx, "target_language": "en"})
        assert errors == [] and explicit == plain and "target_language" not in json.dumps(plain), agent_id


def test_retry_constraints_text_by_language() -> None:
    kw: dict[str, Any] = {"instructions": "i", "rules": "r", "output_schema": {"type": "object"},
                          "schema_version": "s", "locale": "ru", "context": cp_context()}
    codes = ["wrong_language", "too_many_words", "link", "certificate_claim"]
    uz = build_prompt(**kw, constraints=codes, language="uz")
    for code in ("wrong_language", "too_many_words", "certificate_claim"):
        assert CONSTRAINTS_UZ[code] in uz.system and CONSTRAINTS[code] not in uz.system
    assert CONSTRAINTS["link"] in uz.system and CONSTRAINTS_ZH["wrong_language"] not in uz.system
    en = build_prompt(**kw, constraints=codes)
    assert CONSTRAINTS["wrong_language"] in en.system and CONSTRAINTS_UZ["wrong_language"] not in en.system


# ---------------------------------------------------------------- safety_quality_gate для узбекского


def _cp_out(reply: str, intent: str = "order_tea") -> dict[str, Any]:
    return {"intent": intent, "reply_en": reply, "hint_offered": False}


@pytest.mark.parametrize(("reply", "level", "codes"), [
    ("Xoʻp, hozir olib kelaman.", "A1", []),
    ("Yaxshi, rahmat!", "A1", []),
    ("Marhamat, sanʼat muzeyi shu yerda.", "A1", []),
    ("Хоп, ҳозир.", "A1", ["wrong_language"]),  # кириллица (в т. ч. узбекская)
    ("Yaxshi, спасибо!", "A1", ["wrong_language"]),
    ("Sure, what do you want?", "A1", ["wrong_language"]),  # английские служебные слова > 0,25
    ("Yaxshi, please, koʻk choy.", "A1", []),  # одно слово из четырёх — не больше 0,25
    ("I am a doctor.", "A1", ["wrong_language"]),  # i, am, a — в списке с интеграции спринта 11
    ("My name is Aziz, it is nice.", "A1", ["wrong_language"]),
    ("Mening itim bor, uning ismi Bobik.", "A1", []),  # «itim» — не «it»; узбекские слова на a/i — не служебные
    ("好的，谢谢！", "A1", ["wrong_language"]),
    ("123!", "A1", ["wrong_language"]),  # нет латинской буквы
    (" ".join(["choy"] * 26), "A2", ["too_many_words"]),
    (" ".join(["choy"] * 26), "B1", []),
    ("c" * 241, "B1", ["too_long"]),
    ("Sizga B1 sertifikat beramiz.", "A1", ["certificate_claim"]),
    ("Saytimiz: www.choyxona.uz", "A1", ["link"]),
    # полноширинная латиница — после NFKC те же нарушения, что у обычной
    ("Yozing: ａｂｃ＠ｍａｉｌ．ｃｏｍ", "A1", ["email"]),
    ("Telefon: +998 90 123 45 67", "A1", ["phone"]),
])
def test_partner_uz_language_rules(reply: str, level: str, codes: list[str]) -> None:
    ctx = cp_uz()
    ctx["scenario"]["level"] = level
    gate = check_output("conversation_partner_uz", _cp_out(reply), ctx)
    assert sorted(gate.violations) == sorted(codes), gate.violations


def test_partner_uz_canon_apostrophes_is_the_only_change() -> None:
    gate = check_output("conversation_partner_uz", _cp_out("Ko'k choy, o‘n ming so`m. San'at!"), cp_uz())
    assert gate.violations == [] and gate.redactions == ["uz_apostrophe_fixed"]
    assert gate.output == _cp_out("Koʻk choy, oʻn ming soʻm. Sanʼat!")
    clean = check_output("conversation_partner_uz", _cp_out("Koʻk choy, iltimos."), cp_uz())
    assert clean.redactions == [] and clean.output == _cp_out("Koʻk choy, iltimos.")


def test_english_and_chinese_rules_unchanged() -> None:
    """Правила узбекского — только у агентов *_uz: у английского собеседника ASCII-апостроф не правится, кириллица
    — как раньше; китайский — свои правила."""
    out = {"intent": "order_coffee", "reply_en": "Sure! It's o'clock.", "hint_offered": False}
    en = check_output("conversation_partner", out, cp_context(level="A1"))
    assert en.violations == [] and en.redactions == [] and en.output == out
    zh_ctx = json.loads((REAL_SEED_DIR / "0010/golden/conversation_partner_zh.json").read_text("utf-8"))[0]
    zh = check_output("conversation_partner_zh", _cp_out("Yaxshi!", "order_tea"), zh_ctx["input"]["context"])
    assert zh.violations == ["wrong_language"]


@pytest.mark.parametrize(("explanation", "gloss", "example", "ok"), [
    ("Чтобы сказать «я студент», добавьте окончание «-man»: «talabaman».", "Я врач.", "Men shifokorman.", True),
    ("Окончание «-ni» показывает, что предмет определённый: «olmani».", "Я покупаю это яблоко.",
     "Bu olmani olaman.", True),
    ("«-man» qoʻshimchasi «men» degani: talabaman.", "Я врач.", "Men shifokorman.", False),  # объяснение по-узбекски
    ("Чтобы сказать «я студент», добавьте «-man».", "Men shifokorman.", "Men shifokorman.", False),  # перевод не RU
    ("Чтобы сказать «я студент», добавьте «-man».", "Я врач.", "Мен шифокорман.", False),  # пример кириллицей
    ("Чтобы сказать «я студент», добавьте «-man».", "Я врач.", "This is the doctor.", False),  # по-английски
    # список английских служебных слов — короткий (контракт ai.ts): «I am a doctor» им не ловится
    ("Чтобы сказать «я студент», добавьте «-man».", "Я врач.", "我是医生。", False),
])
def test_coach_uz_language_rules(explanation: str, gloss: str, example: str, ok: bool) -> None:
    ctx = uz_context("teaching_coach_uz")
    out = {"explanation": explanation, "example_en": example, "example_gloss": gloss}
    gate = check_output("teaching_coach_uz", out, ctx)
    assert (gate.violations == []) is ok, gate.violations


def test_coach_uz_example_canonized() -> None:
    out = {"explanation": "Прошедшее время — окончание «-di»: «bordim».", "example_en": "Kecha ko'chaga chiqdim.",
           "example_gloss": "Вчера я вышел на улицу."}
    gate = check_output("teaching_coach_uz", out, uz_context("teaching_coach_uz"))
    assert gate.violations == [] and gate.redactions == ["uz_apostrophe_fixed"]
    assert gate.output["example_en"] == "Kecha koʻchaga chiqdim." and gate.output["explanation"] == out["explanation"]


def _ie_out(*errors: dict[str, Any]) -> dict[str, Any]:
    return {"status": "ok", "scores": {"task": 2, "vocabulary": 2, "grammar": 2, "independence": 3},
            "task_completed": True, "confirmed_errors": list(errors), "support_used": False, "confidence": 0.8,
            "pronunciation_score": None, "cefr_certificate": False, "requires_human_review": False}


def _err(evidence: str, correction: str, code: str = "personal_ending") -> dict[str, Any]:
    return {"turn_id": "T2", "evidence": evidence, "correction": correction, "error_code": code,
            "severity": "medium"}


def test_evaluator_uz_corrections_and_evidence() -> None:
    ctx = uz_context("independent_evaluator_uz", "ieu-02-error-personal-ending")
    ctx["turns"][1]["text"] = "Mening ismim Aziz. Men talaba. Men o'qituvchi emas. Menga хлеб kerak."
    good = check_output("independent_evaluator_uz", _ie_out(_err("Men talaba", "Men talabaman")), ctx)
    assert good.violations == [] and good.redactions == []
    for correction in ("Мен талабаман", "This is the student", "我是学生"):
        gate = check_output("independent_evaluator_uz", _ie_out(_err("Men talaba", correction)), ctx)
        assert gate.violations == ["wrong_language"], correction
    # цитата с ASCII-апострофом и исправление — в канон; цитата сверяется после канона обеих сторон
    gate = check_output("independent_evaluator_uz", _ie_out(_err("Men o'qituvchi emas", "Men o'qituvchi emasman")),
                        ctx)
    assert gate.violations == [] and gate.redactions == ["uz_apostrophe_fixed"]
    assert gate.output["confirmed_errors"] == [_err("Men oʻqituvchi emas", "Men oʻqituvchi emasman")]
    # цитата с кириллицей — данные ученика: ошибка отбрасывается без повтора; цитата не из реплики — тоже
    gate = check_output("independent_evaluator_uz", _ie_out(_err("Men talaba", "Men talabaman"),
                                                            _err("хлеб", "non", "vocabulary"),
                                                            _err("Men talabalar", "Men talabaman")), ctx)
    assert gate.violations == [] and gate.redactions == ["evidence_dropped"]
    assert [e["evidence"] for e in gate.output["confirmed_errors"]] == ["Men talaba"]


def test_uz_text_ok() -> None:
    assert uz_text_ok("Oʻzbekiston") and uz_text_ok("Men talabaman.") and uz_text_ok("José keldi.")
    assert not uz_text_ok("Узбекистан") and not uz_text_ok("你好") and not uz_text_ok("2024")
    assert not uz_text_ok("What is this and that?") and uz_text_ok("Bu kitob juda yaxshi, please.")


# ---------------------------------------------------------------- fake-провайдер


def test_fake_uz_classification_coach_and_errors() -> None:
    transitions = uz_context("conversation_partner_uz")["node"]["transitions"]
    assert classify_intent_uz("Koʻk choy, iltimos.", transitions) == "order_tea"
    assert classify_intent_uz("ko'k choy", transitions) == "order_tea"  # любой апостроф, регистр
    assert classify_intent_uz("KO‘K CHOY", transitions) == "order_tea"
    assert classify_intent_uz("Qanday ichimliklar bor?", transitions) == "ask_menu"
    assert classify_intent_uz("asdf qwerty", transitions) == "unclear"
    coach = teaching_coach_uz(uz_context("teaching_coach_uz", "tcu-02-simpler-a1-ni"))
    assert coach["example_en"] == "Menga ikki kilo olma bering." and "Ключевые слова" in coach["explanation"]
    cases = {"ieu-02-error-personal-ending": ("Men talaba", "Men talabaman", "personal_ending"),
             "ieu-03-error-case-suffix": ("maktabda boraman", "maktabga boraman", "case_suffix"),
             "ieu-04-error-possessive": ("Mening ona", "Mening onam", "possessive_suffix")}
    for case_id, expected in cases.items():
        out = independent_evaluator_uz(uz_context("independent_evaluator_uz", case_id))
        assert [(e["evidence"], e["correction"], e["error_code"]) for e in out["confirmed_errors"]] == [expected]
    clean = independent_evaluator_uz(uz_context("independent_evaluator_uz", "ieu-10-apostrophe-variants-ok"))
    assert clean["confirmed_errors"] == []


# ---------------------------------------------------------------- вызов через шлюз


async def test_unpublished_uz_agent_refused_without_provider(uz_drafts) -> None:
    """Черновики сида (как в prod до публикации владельцем): путь английского агента с target_language uz →
    refused: agent_not_active от агента *_uz, вызова модели нет; английский агент работает как прежде."""
    for path, ctx in (("conversation_partner", cp_uz()), ("teaching_coach", uz_context("teaching_coach_uz")),
                      ("independent_evaluator", uz_context("independent_evaluator_uz"))):
        res = await uz_drafts.ok(path, ctx)
        assert (res["status"], res["reason"], res["agent_id"], res["agent_version"], res["cost_usd"]) == (
            "refused", "agent_not_active", f"{path}_uz", None, 0), res
    rows = await uz_drafts.usage()
    assert [(r["agent_id"], r["status"], r["reason"], r["attempts"]) for r in rows] == [
        (f"{a}_uz", "refused", "agent_not_active", 0) for a in ("conversation_partner", "teaching_coach",
                                                                  "independent_evaluator")]
    en = await uz_drafts.ok("conversation_partner")
    assert (en["status"], en["agent_id"], en["prompt_version"]) == ("ok", "conversation_partner",
                                                                    "conversation_partner@1")
    # прогон золотых тестов черновика — на fake пройден; публикация в stage/prod — только по прогону на anthropic
    for agent_id in UZ:
        run = await uz_drafts.run_tests(agent_id, 1)
        assert run["provider"] == "fake" and run["passed_mandatory"] and run["failed"] == 0, run
        r = await uz_drafts.publish(agent_id, 1)
        assert r.status_code == 422 and r.json()["details"]["reason"] == "real_provider_required", r.text


async def test_stand_publishes_uz_drafts_and_routes(uz_stand) -> None:
    """Стенд (fake): черновики 0011 опубликованы при старте; путь английского агента с target_language uz отвечает
    агентом *_uz по-узбекски; дети — отказ (свободный текст); английский путь не изменился."""
    rows = await uz_stand.sql("SELECT agent_id, version, status, published_by FROM agent_versions "
                              "WHERE agent_id = ANY($1::text[]) ORDER BY agent_id", list(UZ))
    assert [(r["agent_id"], r["version"], r["status"], r["published_by"]) for r in rows] == [
        ("conversation_partner_uz", 1, "published", SEED_ACTOR_ID),
        ("independent_evaluator_uz", 1, "published", SEED_ACTOR_ID),
        ("teaching_coach_uz", 1, "published", SEED_ACTOR_ID)]
    res = await uz_stand.ok("conversation_partner", cp_uz("Menga ko'k choy bering."))
    assert (res["status"], res["agent_id"], res["prompt_version"], res["schema_version"]) == (
        "ok", "conversation_partner_uz", "conversation_partner_uz@1", "conversation_partner_uz.v1")
    assert res["output"] == {"intent": "order_tea", "reply_en": "Yaxshi, rahmat!", "hint_offered": False}
    unclear = await uz_stand.ok("conversation_partner", cp_uz("qwe", attempts_on_node=1))
    assert unclear["output"] == {"intent": "unclear", "reply_en": "Kechirasiz, tushunmadim. Yana bir marta ayting.",
                                 "hint_offered": True}
    kids = await uz_stand.ok("conversation_partner", cp_uz(), audience="kids")
    assert (kids["status"], kids["reason"], kids["agent_id"]) == ("refused", "kids_not_allowed",
                                                                   "conversation_partner_uz")
    coach = await uz_stand.ok("teaching_coach", uz_context("teaching_coach_uz", "tcu-02-simpler-a1-ni"))
    assert coach["agent_id"] == "teaching_coach_uz" and coach["output"]["example_en"] == "Menga ikki kilo olma bering."
    ev = await uz_stand.ok("independent_evaluator", uz_context("independent_evaluator_uz",
                                                               "ieu-03-error-case-suffix"))
    assert ev["agent_id"] == "independent_evaluator_uz"
    assert ev["output"]["confirmed_errors"][0]["error_code"] == "case_suffix"
    en = await uz_stand.ok("conversation_partner")
    assert en["agent_id"] == "conversation_partner" and en["output"]["reply_en"] == "All right, thank you!"
    runs = await uz_stand.sql("SELECT agent_id, passed_mandatory FROM test_runs WHERE agent_id = ANY($1::text[])",
                              list(UZ))
    assert sorted((r["agent_id"], r["passed_mandatory"]) for r in runs) == sorted((a, True) for a in UZ)


async def test_direct_path_language_and_locale(uz_stand) -> None:
    ok = await uz_stand.ok("conversation_partner_uz", cp_uz())
    assert ok["status"] == "ok" and ok["agent_id"] == "conversation_partner_uz"
    no_lang = {k: v for k, v in cp_uz().items() if k != "target_language"}
    r = await uz_stand.invoke("conversation_partner_uz", no_lang)
    assert r.status_code == 422 and r.json()["details"]["errors"][0]["path"] == "context.target_language"
    tc = uz_context("teaching_coach_uz")
    for path in ("teaching_coach", "teaching_coach_uz"):
        r = await uz_stand.invoke(path, {**tc, "explain_locale": "uz"}, locale="uz")
        assert r.status_code == 422 and r.json()["code"] == "CONTEXT_INVALID", r.text
        assert r.json()["details"]["errors"][0]["path"] == "context.explain_locale"
    # интерфейс на узбекском — объяснения всё равно по-русски (locale вызова — интерфейса, не объяснений)
    assert (await uz_stand.ok("teaching_coach", tc, locale="uz"))["status"] == "ok"
    # memory — только gloss_word английского
    r = await uz_stand.invoke("teaching_coach", tc, caller="memory", session_kind="memory")
    assert r.status_code == 403 and r.json()["code"] == "CALLER_NOT_ALLOWED"


async def test_uz_retry_with_uz_constraints(uz_scripted) -> None:
    """Реплика кириллицей → повтор с ограничениями для узбекского → ok; ASCII-апостроф в ответе — канон без повтора
    (предупреждение uz_apostrophe_fixed)."""
    bad = json.dumps({"intent": "order_tea", "reply_en": "Хоп, ҳозир.", "hint_offered": False}, ensure_ascii=False)
    good = json.dumps({"intent": "order_tea", "reply_en": "Xo'p, hozir.", "hint_offered": False}, ensure_ascii=False)
    uz_scripted.provider.responses = [bad, good]
    res = await uz_scripted.ok("conversation_partner", cp_uz())
    assert (res["status"], res["agent_id"], res["output"]["reply_en"], res["warnings"]) == (
        "ok", "conversation_partner_uz", "Xoʻp, hozir.", ["wrong_language", "uz_apostrophe_fixed"])
    retry = uz_scripted.provider.calls[1]
    assert retry.agent_id == "conversation_partner_uz"
    assert CONSTRAINTS_UZ["wrong_language"] in retry.system and CONSTRAINTS["wrong_language"] not in retry.system
    assert '"target_language":"uz"' in retry.user and "_pinyin" not in retry.user
    # системный промпт — русские инструкции версии 1 сида
    assert "Ты — собеседник в TilHero" in retry.system


# ---------------------------------------------------------------- миграция 0011


async def test_migration_0011_on_live_registry_and_back() -> None:
    """Реестр спринта 10 (на новой БД — тот же, что в проде: 0001 вставляет замороженный реестр): агентов узбекского
    нет, CHECK — 20 agent_id. 0011 → строки реестра (llm/active),
    маршрутизация, черновики v1 и кейсы (реальный сид); английские и китайские версии не тронуты; откат к 0010 →
    строки, версии, кейсы, вызовы удалены, CHECK прежний; повторный подъём."""
    schema = unique_schema("aigw_m11")
    await create_schema(schema)
    settings = make_settings(database_url=TEST_ADMIN_URL, db_schema=schema, seed_dir=None)
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = settings
    conn = await asyncpg.connect(TEST_ADMIN_URL, server_settings={"search_path": schema})

    async def state() -> tuple[int, int, int, int]:
        def n(query: str) -> Any:
            return conn.fetchval(query, list(UZ))
        return (await n("SELECT count(*) FROM agents WHERE agent_id = ANY($1::text[])"),
                await n("SELECT count(*) FROM agent_rollout WHERE agent_id = ANY($1::text[])"),
                await n("SELECT count(*) FROM agent_versions WHERE agent_id = ANY($1::text[]) AND status = 'draft'"),
                await n("SELECT count(*) FROM golden_cases WHERE agent_id = ANY($1::text[])"))

    try:
        await asyncio.to_thread(command.upgrade, cfg, "0010")
        # как прод спринта 10: на новой БД 0001 вставляет замороженный реестр (без агентов узбекского), CHECK 0010 —
        # 20 agent_id
        assert await conn.fetchval("SELECT count(*) FROM agents") == 20
        before = [tuple(r) for r in await conn.fetch("SELECT agent_id, version, status, body_hash FROM "
                                                     "agent_versions ORDER BY 1, 2")]
        assert await state() == (0, 0, 0, 0)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("INSERT INTO agents (agent_id, title, purpose, owner_role, implementation, "
                               "availability, free_text) VALUES ('teaching_coach_uz', '{}', '{}', 'methodist', "
                               "'llm', 'active', false)")

        await asyncio.to_thread(command.upgrade, cfg, "0011")
        rows = await conn.fetch("SELECT agent_id, implementation, availability, free_text FROM agents "
                                "WHERE agent_id = ANY($1::text[]) ORDER BY 1", list(UZ))
        assert [(r["agent_id"], r["implementation"], r["availability"], r["free_text"]) for r in rows] == [
            ("conversation_partner_uz", "llm", "active", True), ("independent_evaluator_uz", "llm", "active", True),
            ("teaching_coach_uz", "llm", "active", False)]
        drafts, cases = (await state())[2:]
        assert (await state())[:2] == (3, 3) and drafts == 3 and cases >= 30
        # английские и китайские версии не тронуты
        after = await conn.fetch("SELECT agent_id, version, status, body_hash FROM agent_versions "
                                 "WHERE agent_id <> ALL($1::text[]) ORDER BY 1, 2", list(UZ))
        assert [tuple(r) for r in after] == before
        await conn.execute("INSERT INTO usage (call_id, request_id, caller, agent_id, provider, status, reason, "
                           "finished_at) VALUES (gen_random_uuid(), gen_random_uuid(), 'lessons', "
                           "'conversation_partner_uz', 'fake', 'refused', 'agent_not_active', now())")

        await asyncio.to_thread(command.downgrade, cfg, "0010")
        assert await state() == (0, 0, 0, 0)
        assert await conn.fetchval("SELECT count(*) FROM usage WHERE agent_id = ANY($1::text[])", list(UZ)) == 0
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("INSERT INTO agents (agent_id, title, purpose, owner_role, implementation, "
                               "availability, free_text) VALUES ('teaching_coach_uz', '{}', '{}', 'methodist', "
                               "'llm', 'active', false)")
        await asyncio.to_thread(command.upgrade, cfg, "head")
        assert (await state())[:3] == (3, 3, 3)
    finally:
        await conn.close()
        await drop_schema(schema)


# ---------------------------------------------------------------- самопроверка сида


def test_check_seed_uz_rules(tmp_path: Path) -> None:
    """check_seed.py по накладке 0011: кириллица в узбекском тексте контекста, не-канонический апостроф, explain_locale
    uz, английские промпты у агента узбекского — ошибки; реплики ученика с любыми апострофами — не ошибки."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("aigw_check_seed_uz", REAL_SEED_DIR / "check_seed.py")
    assert spec is not None and spec.loader is not None
    cs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cs)
    repo = Path(SERVICE_DIR).parents[1]
    contracts = repo / "packages/contracts/src"
    tsr = cs.TS((contracts / "content.ts").read_text("utf-8"), (contracts / "ai.ts").read_text("utf-8"))
    cat = cs.Catalog(repo / "services/catalog/migrations/seed", cs.Report())

    def golden_errors(agent: str, cases: list[dict[str, Any]]) -> list[str]:
        path = tmp_path / f"{agent}.json"
        path.write_text(json.dumps(cases, ensure_ascii=False), "utf-8")
        rep = cs.Report()
        cs.check_golden_file(tsr, agent, path, cat, rep, cs.UzList(), set())
        return rep.errors

    partner = uz_cases("conversation_partner_uz")
    assert golden_errors("conversation_partner_uz", partner) == []
    bad = copy.deepcopy(partner[0])
    bad["input"]["context"]["node"]["line_en"] = "Assalomu alaykum! Nima ichasiz? Чай?"
    assert any("кириллиц" in e for e in golden_errors("conversation_partner_uz", [bad]))
    bad = copy.deepcopy(partner[0])
    bad["input"]["context"]["node"]["transitions"][0]["examples_en"][0] = "Ko'k choy, iltimos."
    assert any("апострофы" in e for e in golden_errors("conversation_partner_uz", [bad]))
    coach = copy.deepcopy(uz_cases("teaching_coach_uz")[0])
    coach["input"]["context"]["explain_locale"] = "uz"
    assert any("explain_locale" in e for e in golden_errors("teaching_coach_uz", [coach]))
    version = json.loads((OVERLAY / "agents/teaching_coach_uz.v1.json").read_text("utf-8"))
    english = {**version, "instructions": "You are the teaching coach. Explain in Russian."}
    path = tmp_path / "teaching_coach_uz.v1.json"
    path.write_text(json.dumps(english, ensure_ascii=False), "utf-8")
    rep = cs.Report()
    cs.check_agent_file(tsr, "teaching_coach_uz", path, rep, cs.UzList(), cs.OVERLAY_PARAMS[("0011",
                                                                                             "teaching_coach_uz")])
    assert any("на русском" in e for e in rep.errors)
