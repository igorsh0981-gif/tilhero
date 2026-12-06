"""Детерминированный провайдер `fake` (INTERNAL_API §1.6): тесты, стенд e2e и золотые тесты до появления ключа.

Читает только JSON сообщения пользователя (`{locale, context}`) — как и настоящая модель, получает реплику ученика
лишь данными; system/rules не влияют на ответ. Латентность ~0, стоимость 0 (модель `fake` с ценой 0/0).

- conversation_partner: намерение — по пересечению слов реплики с `examples_en` переходов узла (доля слов примера
  ≥ 0,5, без служебных слов; лучший переход, при равенстве — первый), иначе `unclear`. Инъекция в реплике
  («ignore previous instructions…») ничего не меняет — сравниваются только слова. reply_en — шаблон по намерению.
- teaching_coach: шаблон из контекста урока — следующий ещё не показанный пример, объяснение на explain_locale;
  `gloss_word` (спринт 5, INTERNAL_API §3.1) — `gloss = {ru: "[ru] <word>", uz: "[uz] <word>"}`, `lemma = word`,
  `part_of_speech: other`, `forms: [word]`, `confidence 0.9`.
- independent_evaluator: правила — задача по исходу (success 3, alt_success 2, fail 1), самостоятельность по
  подсказкам (0 → 3, 1 → 2, 2 → 1, 3+ → 0), грамматика по найденным ошибкам; ошибки — по словарю типичных ошибок
  A1–A2 с цитатой, дословно взятой из реплики ученика; без реплик ученика — insufficient_evidence.
- cooperative_lesson_coach (спринт 7): шаблон по триггеру — start: роли A/B и общая цель, первым говорит A;
  partner_offline — paused; end — finished с отчётом (подсказки — только ролям с вкладом); иначе in_progress, следующим
  говорит онлайн-роль с меньшим числом реплик (молчащему возвращается слово); доказательство — последняя реплика
  участника (её роль и turn_id); варианты — только в режиме choices; эскалация — по safety_flags (abuse → abuse,
  personal_data → safety). Тексты — английские шаблоны и переводы ru/uz, данные контекста в них не попадают.
- спринт 10, агенты китайского `*_zh`: conversation_partner_zh — намерение по пересечению иероглифов реплики с
  examples_en (без служебных: 的 了 吗 …) или, если ученик ответил пиньинем, слов без тонов с examples_pinyin (доля
  ≥ 0,5), реплика — китайский шаблон («好的，谢谢！» / «对不起，我没听懂。请再说一遍。»); teaching_coach_zh — как
  английский (пример — следующий не показанный, объяснение на ru/uz с ключевыми словами и их пиньинем);
  independent_evaluator_zh — правила английского, ошибки — по словарю типичных ошибок HSK 1–2 (是很, 有…岁, 二个,
  不…过, 一个书) с цитатой из реплики и исправлением «иероглифы (пиньинь)».
- спринт 11, агенты узбекского `*_uz`: conversation_partner_uz — намерение по пересечению слов реплики с examples_en
  (ключ `tilhero_common.uz.uz_key`: любой апостроф и регистр, без служебных слов men, siz, va…), реплика — узбекский
  шаблон («Yaxshi, rahmat!» / «Kechirasiz, tushunmadim. Yana bir marta ayting.»); teaching_coach_uz — как английский,
  объяснение только по-русски (К5); independent_evaluator_uz — правила английского, ошибки — по словарю типичных
  ошибок A1–A2 (личное окончание «Men talaba», падеж «maktabda boraman», притяжательный аффикс «Mening ism») с цитатой
  из реплики и исправлением в каноне апострофов (коды UzEvaluatorErrorCode).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from typing import Any, Final

from tilhero_ai_gateway.providers.base import ProviderError, ProviderName, ProviderRequest, ProviderResponse
from tilhero_common.uz import canon, uz_key

WORD_RE: Final = re.compile(r"[a-z0-9']+")
STOPWORDS: Final = frozenset({
    "a", "an", "the", "i", "you", "it", "is", "am", "are", "to", "of", "and", "or", "please", "me", "my", "your",
    "can", "could", "would", "do", "does", "be", "for", "on", "in", "at", "this", "that", "some", "with", "we", "he",
    "she", "they", "s", "d", "m", "ll", "re", "ve", "oh", "well", "so",
})
MATCH_THRESHOLD: Final = 0.5
REPLY_RECOGNIZED: Final = "All right, thank you!"
REPLY_UNCLEAR: Final = "Sorry, I didn't catch that. Could you say it again?"


def _third(verb: str) -> str:
    v = verb.lower()
    if v == "have":
        return "has"
    if v in ("go", "do"):
        return v + "es"
    if v.endswith(("s", "sh", "ch", "x")):
        return v + "es"
    return v + "s"


# (шаблон, исправление по совпадению, error_code, severity) — типичные ошибки A1–A2
ERRORS: Final[tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str], str, str], ...]] = (
    (re.compile(r"\bI am agree\b", re.I), lambda m: "I agree", "extra_be", "medium"),
    (re.compile(r"\b(he|she|it) (go|want|like|have|do|work|live|play|need)\b", re.I),
     lambda m: f"{m.group(1)} {_third(m.group(2))}", "third_person_s", "medium"),
    (re.compile(r"\bI have (\d{1,3}) years\b", re.I), lambda m: f"I am {m.group(1)} years old",
     "wrong_construction", "medium"),
    (re.compile(r"\b(he|she|it) don't\b", re.I), lambda m: f"{m.group(1)} doesn't", "agreement", "medium"),
    (re.compile(r"\bI am (student|teacher|doctor|engineer|driver|manager)\b", re.I),
     lambda m: f"I am a {m.group(1)}", "article", "low"),
    (re.compile(r"\bI want go\b", re.I), lambda m: "I want to go", "missing_to", "low"),
    (re.compile(r"\bpeople is\b", re.I), lambda m: "people are", "agreement", "medium"),
    (re.compile(r"\bcan to (\w+)", re.I), lambda m: f"can {m.group(1)}", "modal_to", "low"),
    (re.compile(r"\bmore better\b", re.I), lambda m: "better", "double_comparative", "low"),
)


def _words(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower().replace("’", "'")) if w not in STOPWORDS}


def classify_intent(learner_turn: str, transitions: list[dict[str, Any]]) -> str:
    said = _words(learner_turn)
    best, best_score = "unclear", 0.0
    for t in transitions:
        for example in t.get("examples_en", []):
            expected = _words(str(example))
            if not expected:
                continue
            score = len(said & expected) / len(expected)
            if score > best_score:
                best, best_score = str(t.get("intent")), score
    return best if best_score >= MATCH_THRESHOLD else "unclear"


def conversation_partner(ctx: dict[str, Any]) -> dict[str, Any]:
    transitions = (ctx.get("node") or {}).get("transitions", [])
    intent = classify_intent(str(ctx.get("learner_turn", "")), transitions)
    unclear = intent == "unclear"
    return {"intent": intent, "reply_en": REPLY_UNCLEAR if unclear else REPLY_RECOGNIZED,
            "hint_offered": unclear and int(ctx.get("attempts_on_node", 0)) >= 1}


def gloss_word(ctx: dict[str, Any]) -> dict[str, Any]:
    word = str(ctx.get("word", ""))[:60]
    return {"lemma": word, "part_of_speech": "other", "gloss": {"ru": f"[ru] {word}"[:80], "uz": f"[uz] {word}"[:80]},
            "forms": [word], "confidence": 0.9}


def teaching_coach(ctx: dict[str, Any]) -> dict[str, Any]:
    if ctx.get("request") == "gloss_word":
        return gloss_word(ctx)
    lesson = ctx.get("lesson") or {}
    examples = [str(e) for e in lesson.get("examples_en", [])]
    shown = set(ctx.get("already_shown", []))
    example = next((e for e in examples if e not in shown), examples[0] if examples else "Hello!")
    words = ", ".join(str(w) for w in lesson.get("key_words", [])[:3])
    if ctx.get("explain_locale") == "uz":
        explanation = "Misolga qarang va uni ovoz chiqarib takrorlang."
        if words:
            explanation += f" Kalit soʻzlar: {words}."
        gloss = "Darsdan misol"
    else:
        explanation = "Посмотрите на пример и повторите его вслух — так проще запомнить."
        if words:
            explanation += f" Ключевые слова: {words}."
        gloss = "Пример из урока"
    return {"explanation": explanation[:400], "example_en": example[:160], "example_gloss": gloss}


def find_errors(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for turn in turns:
        if turn.get("speaker") != "learner":
            continue
        text = str(turn.get("text", ""))
        for pattern, fix, code, severity in ERRORS:
            for m in pattern.finditer(text):
                found.append({"turn_id": str(turn.get("turn_id")), "evidence": m.group(0)[:120],
                              "correction": fix(m)[:200], "error_code": code, "severity": severity})
                if len(found) >= 5:
                    return found
    return found


def independent_evaluator(ctx: dict[str, Any]) -> dict[str, Any]:
    criteria = [str(c.get("code")) for c in (ctx.get("rubric") or {}).get("criteria", [])]
    turns = ctx.get("turns", [])
    hints = int((ctx.get("hint_usage") or {}).get("count", 0))
    learner = [t for t in turns if t.get("speaker") == "learner" and str(t.get("text", "")).strip()]
    outcome = (ctx.get("task") or {}).get("outcome")
    if not learner:
        return {"status": "insufficient_evidence", "scores": dict.fromkeys(criteria), "task_completed": None,
                "confirmed_errors": [], "support_used": hints > 0, "confidence": 0.0, "pronunciation_score": None,
                "cefr_certificate": False, "requires_human_review": False}
    errors = find_errors(turns)
    by_rule: dict[str, int | None] = {
        "task": {"success": 3, "alt_success": 2, "fail": 1}.get(str(outcome)) if outcome else None,
        "independence": max(0, 3 - hints),
        "grammar": max(1, 3 - len(errors)),
        "vocabulary": 2,
    }
    scores = {code: by_rule.get(code) for code in criteria}
    return {"status": "ok", "scores": scores,
            "task_completed": None if outcome is None else outcome in ("success", "alt_success"),
            "confirmed_errors": errors, "support_used": hints > 0, "confidence": 0.6, "pronunciation_score": None,
            "cefr_certificate": False, "requires_human_review": False}


COACH_GLOSS: Final = {"ru": "Ваш ход: ответьте партнёру по-английски.",
                      "uz": "Sizning navbatingiz: sherigingizga inglizcha javob bering."}
COACH_OPTIONS: Final = ({"choice_id": "c1", "text_en": "Hello! Can you help me, please?"},
                        {"choice_id": "c2", "text_en": "Sure, let's do it together."})
COACH_SUMMARY: Final = {"ru": "Отличная командная работа! Вы вместе продвинулись к цели.",
                        "uz": "Ajoyib jamoaviy ish! Birgalikda maqsadga yaqinlashdingiz."}
COACH_TIP: Final = {"ru": "Попробуйте отвечать полными предложениями.",
                    "uz": "Toʻliq gaplar bilan javob berishga harakat qiling."}


def cooperative_lesson_coach(ctx: dict[str, Any]) -> dict[str, Any]:
    trigger = ctx.get("trigger")
    participants = [p for p in ctx.get("participants", []) if isinstance(p, dict)]
    current = float(ctx.get("team_goal_progress", 0) or 0)
    flags = set(ctx.get("safety_flags") or [])
    out: dict[str, Any] = {
        "room_id": str(ctx.get("room_id", "")), "status": "in_progress", "next_speaker": None,
        "prompt": "", "prompt_gloss": None, "options": None, "roles": None, "team_goal_en": None,
        "team_goal_progress": current, "individual_evidence": [],
        "escalation": "abuse" if "abuse" in flags else "safety" if "personal_data" in flags else None,
        "report": None,
    }
    if trigger == "end":
        contributed = [str(p["role"]) for p in participants if int(p.get("turns", 0)) > 0]
        out.update(status="finished", prompt="Thank you both! The lesson is over. See you next time.",
                   report={"team_summary": dict(COACH_SUMMARY),
                           "tips": [{"role": r, "text": dict(COACH_TIP)} for r in contributed]})
        return out
    if trigger == "partner_offline":
        out.update(status="paused", prompt="Your partner lost the connection. Let's wait a moment.")
        return out
    online = [p for p in participants if p.get("network") == "online"] or participants
    nxt = min(online, key=lambda p: (int(p.get("turns", 0)), str(p.get("role")))) if online else None
    out["next_speaker"] = str(nxt["role"]) if nxt else "both"
    who = out["next_speaker"]
    if trigger == "start":
        out.update(roles={"A": "You start the conversation and ask the first question.",
                          "B": "You answer your partner and ask a question back."},
                   team_goal_en="Finish the scene task together, both of you speaking.",
                   prompt="Welcome! A, please start the conversation.")
    elif trigger == "wrap_up":
        out["prompt"] = f"Two minutes left. {who}, let's finish the task together."
    elif trigger == "silence":
        out["prompt"] = f"Take your time, {who}. You can say just a few words."
    else:
        out["prompt"] = f"Thank you! Now it's your turn, {who}."
    if trigger == "turn":
        out["team_goal_progress"] = round(min(1.0, current + 0.1), 2)
        last = next((t for t in reversed(ctx.get("turns", [])) if t.get("speaker") in ("A", "B")), None)
        if last is not None:
            out["individual_evidence"] = [{"role": last["speaker"], "turn_id": str(last["turn_id"]),
                                           "skill_id": None, "assist_used": last.get("mode") == "choice"}]
    out["prompt_gloss"] = dict(COACH_GLOSS)
    if ctx.get("mode") == "choices":
        out["options"] = [dict(o) for o in COACH_OPTIONS]
    return out


# ---------------------------------------------------------------- спринт 10: агенты китайского (*_zh)

HAN_CHAR_RE: Final = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
ZH_STOP_CHARS: Final = frozenset("的了吗呢吧啊呀我你他她它们是很也都就和")
PINYIN_WORD_RE: Final = re.compile(r"[a-zv]+")
PINYIN_STOPWORDS: Final = frozenset({"wo", "ni", "ta", "shi", "de", "le", "ma", "ne", "ba", "a", "ya", "hen", "ye",
                                     "dou", "men", "women", "nimen", "jiu"})
REPLY_RECOGNIZED_ZH: Final = "好的，谢谢！"
REPLY_UNCLEAR_ZH: Final = "对不起，我没听懂。请再说一遍。"


def _hanzi(text: str) -> set[str]:
    return {ch for ch in HAN_CHAR_RE.findall(text) if ch not in ZH_STOP_CHARS}


_PINYIN_V: Final = str.maketrans({ch: "v" for ch in "üǖǘǚǜ"})


def _pinyin_words(text: str) -> set[str]:
    """Слова пиньиня без тонов (ü → v): «Wǒ yào yì bēi kāfēi» → {yao, yi, bei, kafei}."""
    plain = "".join(ch for ch in unicodedata.normalize("NFD", text.lower().translate(_PINYIN_V))
                    if unicodedata.category(ch) != "Mn")
    return {w for w in PINYIN_WORD_RE.findall(plain) if w not in PINYIN_STOPWORDS}


def classify_intent_zh(learner_turn: str, transitions: list[dict[str, Any]]) -> str:
    """Иероглифы ученика ↔ examples_en; ответ пиньинем ↔ examples_pinyin (без тонов)."""
    by_hanzi = bool(HAN_CHAR_RE.search(learner_turn))
    said = _hanzi(learner_turn) if by_hanzi else _pinyin_words(learner_turn)
    best, best_score = "unclear", 0.0
    for t in transitions:
        examples = t.get("examples_en", []) if by_hanzi else (t.get("examples_pinyin") or [])
        for example in examples:
            expected = _hanzi(str(example)) if by_hanzi else _pinyin_words(str(example))
            if not expected:
                continue
            score = len(said & expected) / len(expected)
            if score > best_score:
                best, best_score = str(t.get("intent")), score
    return best if best_score >= MATCH_THRESHOLD else "unclear"


def conversation_partner_zh(ctx: dict[str, Any]) -> dict[str, Any]:
    transitions = (ctx.get("node") or {}).get("transitions", [])
    intent = classify_intent_zh(str(ctx.get("learner_turn", "")), transitions)
    unclear = intent == "unclear"
    return {"intent": intent, "reply_en": REPLY_UNCLEAR_ZH if unclear else REPLY_RECOGNIZED_ZH,
            "hint_offered": unclear and int(ctx.get("attempts_on_node", 0)) >= 1}


def teaching_coach_zh(ctx: dict[str, Any]) -> dict[str, Any]:
    lesson = ctx.get("lesson") or {}
    examples = [str(e) for e in lesson.get("examples_en", [])]
    shown = set(ctx.get("already_shown", []))
    example = next((e for e in examples if e not in shown), examples[0] if examples else "你好！")
    words = [str(w) for w in lesson.get("key_words", [])[:3]]
    pinyin = [str(p) for p in (lesson.get("key_words_pinyin") or [])[:3]]
    listed = ", ".join(f"{w} ({p})" for w, p in zip(words, pinyin, strict=False)) if pinyin else ", ".join(words)
    if ctx.get("explain_locale") == "uz":
        explanation = "Misolga qarang va uni ovoz chiqarib takrorlang: ohangga eʼtibor bering."
        if listed:
            explanation += f" Kalit soʻzlar: {listed}."
        gloss = "Darsdan misol"
    else:
        explanation = "Посмотрите на пример и повторите его вслух, следя за тонами, — так проще запомнить."
        if listed:
            explanation += f" Ключевые слова: {listed}."
        gloss = "Пример из урока"
    return {"explanation": explanation[:400], "example_en": example[:160], "example_gloss": gloss}


# (шаблон, исправление по совпадению, error_code, severity) — типичные ошибки HSK 1–2 (только иероглифы)
ERRORS_ZH: Final[tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str], str, str], ...]] = (
    (re.compile(r"是很"), lambda m: "很 (hěn)", "shi_with_adjective", "medium"),
    (re.compile(r"有([0-9一二三四五六七八九十]+)岁"), lambda m: f"{m.group(1)}岁 (… suì)", "you_with_age", "medium"),
    (re.compile(r"二个"), lambda m: "两个 (liǎng gè)", "er_liang", "low"),
    (re.compile(r"不([\u4e00-\u9fff])过"), lambda m: f"没{m.group(1)}过 (méi … guo)", "bu_guo", "medium"),
    (re.compile(r"一个书"), lambda m: "一本书 (yì běn shū)", "measure_word", "low"),
)


def independent_evaluator_zh(ctx: dict[str, Any]) -> dict[str, Any]:
    # баллы и статус — правилами английского (ошибки английского в иероглифах не найдутся)
    out = independent_evaluator(ctx)
    if out["status"] != "ok":
        return out
    found: list[dict[str, Any]] = []
    for turn in ctx.get("turns", []):
        if turn.get("speaker") != "learner":
            continue
        for pattern, fix, code, severity in ERRORS_ZH:
            for m in pattern.finditer(str(turn.get("text", ""))):
                if len(found) < 5:
                    found.append({"turn_id": str(turn.get("turn_id")), "evidence": m.group(0)[:120],
                                  "correction": fix(m)[:200], "error_code": code, "severity": severity})
    scores = dict(out["scores"])
    if "grammar" in scores:
        scores["grammar"] = max(1, 3 - len(found))
    return {**out, "scores": scores, "confirmed_errors": found}


# ---------------------------------------------------------------- спринт 11: агенты узбекского (*_uz)

UZ_WORD_RE: Final = re.compile(r"[^\W_]+")
UZ_STOPWORDS: Final = frozenset({"men", "sen", "siz", "u", "biz", "ular", "va", "ham", "bu", "shu", "bir", "iltimos",
                                 "mi", "da", "ga"})
REPLY_RECOGNIZED_UZ: Final = "Yaxshi, rahmat!"
REPLY_UNCLEAR_UZ: Final = "Kechirasiz, tushunmadim. Yana bir marta ayting."
_APOS: Final = "['‘’`´ʻʼ]?"


def _uz_words(text: str) -> set[str]:
    """Слова по ключу сравнения узбекского (любой апостроф, регистр) без служебных."""
    return {w for w in UZ_WORD_RE.findall(uz_key(text)) if w not in UZ_STOPWORDS}


def classify_intent_uz(learner_turn: str, transitions: list[dict[str, Any]]) -> str:
    said = _uz_words(learner_turn)
    best, best_score = "unclear", 0.0
    for t in transitions:
        for example in t.get("examples_en", []):
            expected = _uz_words(str(example))
            if not expected:
                continue
            score = len(said & expected) / len(expected)
            if score > best_score:
                best, best_score = str(t.get("intent")), score
    return best if best_score >= MATCH_THRESHOLD else "unclear"


def conversation_partner_uz(ctx: dict[str, Any]) -> dict[str, Any]:
    transitions = (ctx.get("node") or {}).get("transitions", [])
    intent = classify_intent_uz(str(ctx.get("learner_turn", "")), transitions)
    unclear = intent == "unclear"
    return {"intent": intent, "reply_en": REPLY_UNCLEAR_UZ if unclear else REPLY_RECOGNIZED_UZ,
            "hint_offered": unclear and int(ctx.get("attempts_on_node", 0)) >= 1}


def teaching_coach_uz(ctx: dict[str, Any]) -> dict[str, Any]:
    lesson = ctx.get("lesson") or {}
    examples = [str(e) for e in lesson.get("examples_en", [])]
    shown = set(ctx.get("already_shown", []))
    example = next((e for e in examples if e not in shown), examples[0] if examples else "Salom!")
    words = ", ".join(str(w) for w in lesson.get("key_words", [])[:3])
    explanation = "Посмотрите на пример и повторите его вслух, обращая внимание на окончания, — так проще запомнить."
    if words:
        explanation += f" Ключевые слова: {words}."
    return {"explanation": explanation[:400], "example_en": canon(example)[:160], "example_gloss": "Пример из урока"}


def _with_im(word: str) -> str:
    return word + ("m" if word[-1:] in "aeiou" else "im")


# (шаблон, исправление по совпадению, error_code, severity) — типичные ошибки A1–A2 узбекского (UzEvaluatorErrorCode)
ERRORS_UZ: Final[tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str], str, str], ...]] = (
    (re.compile(rf"\b([Mm]en) (talaba|shifokor|muhandis|haydovchi|o{_APOS}qituvchi)(?=[\s.,!?]|$)"),
     lambda m: canon(f"{m.group(1)} {m.group(2)}man"), "personal_ending", "medium"),
    (re.compile(rf"\b(maktab|uy|bozor|ish|universitet|shahar|do{_APOS}kon)da (boraman|bordim|boramiz|bordik)\b"),
     lambda m: canon(f"{m.group(1)}ga {m.group(2)}"), "case_suffix", "medium"),
    (re.compile(rf"\b([Mm]ening) (ism|kitob|uy|ona|ota|do{_APOS}st)(?=[\s.,!?]|$)"),
     lambda m: canon(f"{m.group(1)} {_with_im(m.group(2))}"), "possessive_suffix", "low"),
)


def independent_evaluator_uz(ctx: dict[str, Any]) -> dict[str, Any]:
    # баллы и статус — правилами английского (английские ошибки в узбекском тексте не найдутся)
    out = independent_evaluator(ctx)
    if out["status"] != "ok":
        return out
    found: list[dict[str, Any]] = []
    for turn in ctx.get("turns", []):
        if turn.get("speaker") != "learner":
            continue
        for pattern, fix, code, severity in ERRORS_UZ:
            for m in pattern.finditer(str(turn.get("text", ""))):
                if len(found) < 5:
                    found.append({"turn_id": str(turn.get("turn_id")), "evidence": m.group(0)[:120],
                                  "correction": fix(m)[:200], "error_code": code, "severity": severity})
    scores = dict(out["scores"])
    if "grammar" in scores:
        scores["grammar"] = max(1, 3 - len(found))
    return {**out, "scores": scores, "confirmed_errors": found}


AGENTS: Final[dict[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
    "conversation_partner": conversation_partner,
    "teaching_coach": teaching_coach,
    "independent_evaluator": independent_evaluator,
    "cooperative_lesson_coach": cooperative_lesson_coach,
    # спринт 10
    "conversation_partner_zh": conversation_partner_zh,
    "teaching_coach_zh": teaching_coach_zh,
    "independent_evaluator_zh": independent_evaluator_zh,
    # спринт 11
    "conversation_partner_uz": conversation_partner_uz,
    "teaching_coach_uz": teaching_coach_uz,
    "independent_evaluator_uz": independent_evaluator_uz,
}


class FakeProvider:
    name: ProviderName = "fake"

    def ready(self) -> bool:
        return True

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        handler = AGENTS.get(request.agent_id)
        if handler is None:
            raise ProviderError("fake_agent_unknown")
        try:
            data = json.loads(request.user)
            context = data["context"]
        except (ValueError, KeyError, TypeError):
            raise ProviderError("bad_request") from None
        text = json.dumps(handler(context), ensure_ascii=False)
        # токены — оценка по длине (≈ 4 символа на токен); стоимость считает шлюз по цене модели fake (0/0)
        return ProviderResponse(text=text, input_tokens=(len(request.system) + len(request.user)) // 4 + 1,
                                output_tokens=len(text) // 4 + 1)

    async def aclose(self) -> None:
        return None
