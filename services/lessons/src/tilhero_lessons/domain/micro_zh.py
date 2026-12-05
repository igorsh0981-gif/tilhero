"""Короткий урок китайского (спринт 10, INTERNAL_API §2.1–2.2, К2, К3, К8–К10): части и шаги для пары с целевым
языком zh. Английский путь (domain/micro.py) этим модулем не затрагивается — micro.py вызывает его только при
`lang == "zh"`.

Поля контента (К1): `en` / `example_en` — иероглифы, `pinyin` / `example_pinyin` — пиньинь тоновыми знаками,
`tokens` / `example_tokens` — слова предложения (знаки препинания — отдельными элементами).

Часть «Слова»: по заданию на слово по кругу meaning_choice → tone_choice → hanzi_choice → pinyin_choice → listen_choice
(модуль A0 «Пиньинь и тоны» — в основном tone_choice и listen_choice), в каждой группе — не меньше одного тонового шага
(tone_choice / pinyin_choice), если у слов группы он строится. Невозможный для слова шаг заменяется следующим
подходящим (тоновый — нет реальных тоновых вариантов; «на слух» — все остальные слова урока звучат так же).
- tone_choice — звучит слово (speech_text — иероглифы), варианты — пиньинь слова с другим тоном ОДНОГО слога; варианты —
  только реальные слоги (pinyin.REAL); не меняются слоги 一 / 不 (их тон в контенте — как произносится, К3) и слоги
  лёгкого тона; вариант, который звучит так же из-за сандхи третьего тона (nǐ hǎo ↔ ní hǎo), не предлагается;
- pinyin_choice — иероглифы без пиньиня, варианты — пиньинь (верный, 1–2 тоновых варианта, пиньинь других слов);
- hanzi_choice — перевод (и пиньинь — prompt_pinyin, если ученик его не скрыл), варианты — иероглифы слов урока без
  пиньиня; слова с тем же переводом в варианты не берутся;
- listen_choice — варианты — иероглифы (с пиньинем options_pinyin), слова с тем же звучанием не берутся.
Часть «Фразы»: сборка — из `tokens` (знаки препинания вне сборки, склейка без пробелов), пропуск — ключевое слово в
примере подстрокой по границам токенов; перевод фразы показан в инструкции пропуска (однозначность).
Лёгкий режим: подсказка — пиньинь верного ответа или первый слог («начинается на …» для иероглифов не используется);
Mini App в лёгком режиме показывает поля пиньиня и при выключенном «Показывать пиньинь» (AT-119).
"""

from __future__ import annotations

import re
from typing import Any

from tilhero_lessons.domain import pinyin as py
from tilhero_lessons.domain.common import Localized, loc, seeded_order

LANG = "zh"
WORD_KINDS = ("meaning_choice", "tone_choice", "hanzi_choice", "pinyin_choice", "listen_choice")
A0_KINDS = ("tone_choice", "listen_choice", "tone_choice", "meaning_choice", "listen_choice")
TONAL = frozenset({"tone_choice", "pinyin_choice"})
FALLBACK: dict[str, tuple[str, ...]] = {
    "tone_choice": ("tone_choice", "pinyin_choice", "listen_choice", "meaning_choice"),
    "pinyin_choice": ("pinyin_choice", "tone_choice", "hanzi_choice", "meaning_choice"),
    "listen_choice": ("listen_choice", "meaning_choice"),
    "hanzi_choice": ("hanzi_choice", "meaning_choice"),
    "meaning_choice": ("meaning_choice",),
}
ABBR = {"tone_choice": "tc", "pinyin_choice": "pc", "hanzi_choice": "hc"}
FIXED_TONE = frozenset({"一", "不"})  # тон в контенте — как произносится (yí gè, bú shì), К3

TONE_INSTRUCTION = loc("Послушайте и выберите тон.", "Tinglang va tonni tanlang.")
PINYIN_INSTRUCTION = loc("Как читается это слово? Выберите пиньинь.", "Bu soʻz qanday oʻqiladi? Pinyinni tanlang.")
TONE_HINT = loc("Тоны: ā — ровный высокий, á — восходящий, ǎ — низкий с подъёмом, à — резкий нисходящий. "
                "Послушайте ещё раз.",
                "Tonlar: ā — tekis baland, á — koʻtariluvchi, ǎ — past va koʻtariluvchi, à — keskin pasayuvchi. "
                "Yana bir bor tinglang.")
LETS_CHOOSE = "请选一个回答。"
LETS_CHOOSE_PINYIN = "Qǐng xuǎn yí gè huídá."
SAY_AGAIN = "对不起，请再说一遍。"
SAY_AGAIN_PINYIN = "Duìbuqǐ, qǐng zài shuō yí biàn."

_ELLIPSIS = re.compile(r"\s*(…|\.\.\.)\s*")
_EDGE = re.compile(r"^[\s«\"'(（“]+|[\s.,!?;:…»\"')）。，！？：；、”]+$")
_PHRASE_SPLIT = re.compile(r"(?<=[.!?])\s+(?:—\s+)?|\s+—\s+")
_PINYIN_SENT = re.compile(r"(?<=[.!?。！？])\s*")
ASSEMBLE_MIN, ASSEMBLE_MAX = 3, 12


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def gloss(entry: dict[str, Any], locale: str) -> str:
    g = entry.get("gloss") or {}
    return str(g.get(locale) or g.get("ru") or "")


# ---------------------------------------------------------------- слова и примеры


def forms(word: dict[str, Any]) -> list[str]:
    """Формы ключевого слова (иероглифы): альтернативы через «/», без многоточий и краевой пунктуации."""
    out: list[str] = []
    for part in str(word.get("en") or "").split("/"):
        form = "".join(_EDGE.sub("", _ELLIPSIS.sub("", part)).split())
        if form and py.HANZI.search(form) and form not in out:
            out.append(form)
    return out


def head(word: dict[str, Any]) -> str:
    """Первая форма слова (варианты заданий); нет иероглифов — текст как есть."""
    found = forms(word)
    return found[0] if found else str(word.get("en") or "").strip()


def word_pinyin(word: dict[str, Any]) -> str | None:
    """Пиньинь первой формы: у слова с альтернативами «/» — первая часть пиньиня (если частей столько же)."""
    raw = str(word.get("pinyin") or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("/")]
    if len(parts) > 1:
        return parts[0] if len(parts) == len(str(word.get("en") or "").split("/")) else None
    return raw


def speech_text(en: str) -> str:
    """Что озвучить (tts zh-CN): иероглифы без многоточий-заполнителей, альтернативы — через «，»."""
    text = _ELLIPSIS.sub("", en).replace(" / ", "，").replace("/", "，")
    return " ".join(text.split()).strip(" ，,")[:400] or en[:400]


def _pieces(text: str | None) -> list[py.Piece] | None:
    return py.parse(text) if text else None


def _span(pieces: list[py.Piece], first: int, last: int) -> str:
    """Пиньинь слогов first…last как написан в контенте (пробелы и апострофы между ними сохраняются); слог в начале
    предложения — со строчной буквы (заглавная выдала бы порядок при сборке фразы)."""
    out: list[str] = []
    k = -1
    before = ""
    for p in pieces:
        if isinstance(p, py.Syllable):
            k += 1
            if first <= k <= last:
                out.append(p.text)
        elif first <= k < last:
            out.append(p)
        elif k < first:
            before = p
    text = "".join(out)
    if first == 0 or any(ch in py.SENT_END or ch in ".!?" for ch in before):
        text = text[:1].lower() + text[1:]
    return text


def _spans(text: str, tokens: Any) -> list[tuple[int, int]] | None:
    """Позиции токенов в тексте (пробелы текста пропускаются); склейка не равна тексту — None."""
    if not isinstance(tokens, list) or not tokens or not all(isinstance(t, str) and t for t in tokens):
        return None
    if "".join(tokens) != "".join(text.split()):
        return None
    out: list[tuple[int, int]] = []
    pos = 0
    for tok in tokens:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        start = pos
        for ch in tok:
            while pos < len(text) and text[pos].isspace():
                pos += 1
            if pos >= len(text) or text[pos] != ch:
                return None
            pos += 1
        out.append((start, pos))
    return out


def example_parts(ex: dict[str, Any]) -> tuple[str, str | None, Any]:
    """(текст, пиньинь, токены) примера урока (Example) или примера ключевого слова (KeyWord.example_*)."""
    if "example_en" in ex:
        return str(ex.get("example_en") or ""), ex.get("example_pinyin"), ex.get("example_tokens")
    return str(ex.get("en") or ""), ex.get("pinyin"), ex.get("tokens")


def find_keyword(ex: dict[str, Any], key_words: list[dict[str, Any]]) -> tuple[int, int, int] | None:
    """Ключевое слово урока в примере подстрокой (К2) по границам токенов (если разбиение есть): (индекс слова, начало,
    конец); из нескольких — самая длинная форма, при равенстве — раньше в уроке."""
    text, _, tokens = example_parts(ex)
    spans = _spans(text, tokens)
    starts = {a for a, _ in spans} if spans else None
    ends = {b for _, b in spans} if spans else None
    best: tuple[int, int, int] | None = None
    for i, kw in enumerate(key_words):
        for form in forms(kw):
            pos = text.find(form)
            while pos >= 0:
                end = pos + len(form)
                aligned = starts is None or (ends is not None and pos in starts and end in ends)
                if aligned and (best is None or (end - pos) > (best[2] - best[1])):
                    best = (i, pos, end)
                pos = text.find(form, pos + 1)
    return best


def _gloss_sentences(g: dict[str, Any]) -> dict[str, list[str]]:
    return {lang: [p for p in _PHRASE_SPLIT.split(" ".join(str(g.get(lang) or "").split())) if p.strip()]
            for lang in ("ru", "uz")}


def assemble_source(ex: dict[str, Any]) -> dict[str, Any] | None:
    """Фраза для сборки: слова из `tokens` без знаков препинания (3–12) — пример целиком или его первое предложение
    (с первым предложением перевода, если число предложений совпадает; пиньинь — первое предложение)."""
    text, pin, tokens = example_parts(ex)
    spans = _spans(text, tokens)
    if spans is None:
        return None
    toks: list[str] = list(tokens)
    g = dict(ex.get("gloss") or {})
    words = [t for t in toks if not py.is_punct(t)]
    if ASSEMBLE_MIN <= len(words) <= ASSEMBLE_MAX:
        return _source(text, toks, words, g, str(pin) if pin else None)
    ends = [k for k, t in enumerate(toks) if _sentence_end(t)]
    sentences = len(ends) + (0 if ends and ends[-1] == len(toks) - 1 else 1)
    if sentences < 2:
        return None
    glosses = _gloss_sentences(g)
    if any(len(v) != sentences for v in glosses.values()):
        return None
    cut = ends[0]
    words = [t for t in toks[:cut + 1] if not py.is_punct(t)]
    if not ASSEMBLE_MIN <= len(words) <= ASSEMBLE_MAX:
        return None
    pins = [p.strip() for p in _PINYIN_SENT.split(str(pin or "")) if p.strip()]
    return _source(text[:spans[cut][1]], toks[:cut + 1], words, {lang: v[0] for lang, v in glosses.items()},
                   pins[0] if len(pins) == sentences else None)


def _sentence_end(token: str) -> bool:
    return py.is_punct(token) and any(ch in py.SENT_END for ch in token)


def _source(text: str, toks: list[str], words: list[str], g: Localized, pin: str | None) -> dict[str, Any]:
    pieces = _pieces(pin)
    idx = py.align(text, pieces) if pieces is not None else None
    spans = _spans(text, toks)
    token_pinyin: list[str] | None = None
    if pieces is not None and idx is not None and spans is not None:
        token_pinyin = []
        for (a, b), tok in zip(spans, toks, strict=True):
            if py.is_punct(tok):
                continue
            ks = [k for k in idx[a:b] if k >= 0]
            if not ks:
                token_pinyin = None
                break
            token_pinyin.append(_span(pieces, min(ks), max(ks)))
    return {"text": text, "tokens": words, "gloss": dict(g), "pinyin": pin, "token_pinyin": token_pinyin}


def gap_pinyin(ex: dict[str, Any], start: int, end: int) -> tuple[str | None, str | None]:
    """(пиньинь примера с пропуском «___» на месте слова, пиньинь пропущенного слова в этом примере)."""
    text, pin, _ = example_parts(ex)
    pieces = _pieces(str(pin) if pin else None)
    if pieces is None:
        return None, None
    idx = py.align(text, pieces)
    if idx is None:
        return None, None
    gap = sorted({k for k in idx[start:end] if k >= 0})
    if not gap:
        return None, None
    out: list[str] = []
    k = -1
    for p in pieces:
        if isinstance(p, py.Syllable):
            k += 1
            if k == gap[0]:
                out.append("___")
            elif k not in gap:
                out.append(p.text)
        elif not (gap[0] <= k < gap[-1]):
            out.append(p)
    return "".join(out), _span(pieces, gap[0], gap[-1])


# ---------------------------------------------------------------- тоновые варианты


def tone_variants(word: dict[str, Any], *, seed: str = "", salt: str = "", count: int = 3) -> list[str]:
    """Пиньинь слова с другим тоном одного слога — только реальные слоги, без 一 / 不, лёгкого тона и вариантов,
    звучащих так же из-за сандхи третьего тона. Сначала — варианты одного слога (выбран по seed), затем другие."""
    pin = word_pinyin(word)
    pieces = _pieces(pin)
    if pieces is None:
        return []
    idx = py.align(head(word), pieces)
    if idx is None:
        return []
    text = head(word)
    fixed = {k for ch, k in zip(text, idx, strict=True) if k >= 0 and ch in FIXED_TONE}
    syls = py.syllables(pieces)
    tones = [s.tone for s in syls]
    heard = py.surface(tones)
    options: dict[int, list[int]] = {}
    for k, s in enumerate(syls):
        if k in fixed or s.tone == 0:
            continue
        alt = []
        for t in (1, 2, 3, 4):
            if t == s.tone or not py.real(s.base, t):
                continue
            if py.surface([*tones[:k], t, *tones[k + 1:]]) == heard:
                continue
            alt.append(t)
        if alt:
            options[k] = alt
    if not options:
        return []
    ranked = sorted(seeded_order(seed, f"{salt}:syl", list(options), key=str),
                    key=lambda k: -min(len(options[k]), count))
    out: list[str] = []
    correct = py.key(py.render(pieces))
    for k in ranked:
        for t in seeded_order(seed, f"{salt}:tone:{k}", options[k], key=str):
            j = -1
            variant: list[py.Piece] = []
            for p in pieces:
                if isinstance(p, py.Syllable):
                    j += 1
                    variant.append(py.retone(p, t) if j == k else p)
                else:
                    variant.append(p)
            rendered = py.render(variant)
            if py.key(rendered) != correct and rendered not in out:
                out.append(rendered)
            if len(out) >= count:
                return out
    return out


# ---------------------------------------------------------------- план части «Слова»


def _sound(word: dict[str, Any]) -> str:
    pin = word_pinyin(word)
    return py.key(pin) if pin else head(word)


def feasible(kind: str, i: int, words: list[dict[str, Any]]) -> bool:
    w = words[i]
    others = [x for k, x in enumerate(words) if k != i and head(x) != head(w)]
    if kind == "tone_choice":
        return len(tone_variants(w)) >= 2
    if kind == "pinyin_choice":
        if _pieces(word_pinyin(w)) is None:
            return False
        sounds = {_sound(x) for x in others if word_pinyin(x)} - {_sound(w)}
        return len(tone_variants(w)) + len(sounds) >= 2
    if kind == "listen_choice":
        return any(_sound(x) != _sound(w) for x in others)
    if kind == "hanzi_choice":
        return any(_distinct_meaning(w, x) for x in others)
    return True


def _distinct_meaning(w: dict[str, Any], x: dict[str, Any]) -> bool:
    return all(_norm(gloss(x, lang)) != _norm(gloss(w, lang)) for lang in ("ru", "uz"))


def _fit(kind: str, i: int, words: list[dict[str, Any]]) -> str:
    return next((k for k in FALLBACK[kind] if feasible(k, i, words)), "meaning_choice")


def word_kinds(lesson: dict[str, Any], groups: list[list[int]]) -> list[list[str]]:
    """Виды учебных заданий по группам слов: по кругу (A0 — в основном тон и «на слух»), невозможные заменены;
    в группе — не меньше одного тонового шага, если он строится хотя бы для одного слова группы."""
    words = lesson.get("key_words") or []
    cycle = A0_KINDS if lesson.get("level") == "A0" else WORD_KINDS
    out: list[list[str]] = []
    n = 0
    for members in groups:
        kinds = []
        for i in members:
            kinds.append(_fit(cycle[n % len(cycle)], i, words))
            n += 1
        if not any(k in TONAL for k in kinds):
            for want in ("tone_choice", "pinyin_choice"):
                pos = next((p for p in reversed(range(len(members))) if feasible(want, members[p], words)), None)
                if pos is not None:
                    kinds[pos] = want
                    break
        out.append(kinds)
    return out


# ---------------------------------------------------------------- шаги


def item_fields(prompt_pinyin: str | None = None, options_pinyin: list[str] | None = None) -> dict[str, Any]:
    """Поля StepItem спринта 10 у задания китайского (у английского их нет — тело прежнее)."""
    return {"lang": LANG, "prompt_pinyin": prompt_pinyin, "options_pinyin": options_pinyin}


def options_pinyin(options: list[str], words: list[dict[str, Any]]) -> list[str] | None:
    """Пиньинь вариантов-иероглифов (по одному на вариант); нет у какого-то варианта — None."""
    by_form: dict[str, str] = {}
    for w in words:
        pin = word_pinyin(w)
        if pin:
            by_form.setdefault(head(w), pin)
    out = [by_form.get(o) for o in options]
    return [str(x) for x in out] if all(out) else None


def first_syllable(pin: str | None, *, toneless: bool = False) -> str | None:
    pieces = _pieces(pin)
    if pieces is None:
        return None
    s = py.syllables(pieces)[0]
    text = (s.base + ("r" if s.erhua else "")) if toneless else s.text
    return text.lower() if toneless else text[:1].lower() + text[1:]


def pinyin_hint(pin: str | None) -> Localized | None:
    if not pin:
        return None
    return loc(f"Пиньинь ответа: {pin}.", f"Javobning pinyini: {pin}.")


def syllable_hint(pin: str | None) -> Localized | None:
    first = first_syllable(pin)
    if first is None:
        return None
    return loc(f"Первый слог: «{first}».", f"Birinchi boʻgʻin: «{first}».")


def with_pinyin(text: str, pin: str | None) -> str:
    return f"{text} ({pin})" if pin else text


def intro_word(w: dict[str, Any]) -> dict[str, Any]:
    """Поля знакомства со словом китайского: пиньинь слова и примера, иероглифы для «Как пишется»."""
    return {"pinyin": word_pinyin(w), "example_pinyin": w.get("example_pinyin") or None,
            "strokes": py.hanzi_of(str(w.get("en") or ""))}
