"""Нормализация и сравнение ответов (INTERNAL_API §1.6) — правила, не ИИ; ввод ученика никуда не уходит.

- `normalize` — ключ карточки и формы словаря курса: NFC, нижний регистр, обрезка, схлопывание пробелов, апострофы
  ’ ‘ ` → ', без концевых . ! ? … и кавычек по краям;
- `canonical` — форма для сравнения ввода: normalize + без пунктуации внутри (регистр и пунктуация не важны, PLAN) +
  раскрытие сокращений (`i'm` = `i am`, `can't` = `cannot` = `can not`, …);
- `compare` → correct | almost | incorrect: «почти» — одно слово длиной ≥ 5 букв отличается на одну правку
  (Левенштейн 1), остальные совпадают; заготовка «…» в допустимом ответе («My name is …») — от 0 до 3 слов;
- `check_*` — сравнение контрольных заданий по правилам assessment: индекс; gap_fill — без регистра, лишних пробелов
  и концевой пунктуации; order_words — точный порядок.

Спринт 11 (К2, К4, INTERNAL_API спринта 11 §0, §2, §5.2, Уточнения 2–3): узбекский (`lang="uz"`) — только через общий
модуль `tilhero_common.uz` (своих правил апострофов здесь нет):
- ключ карточки и формы словаря — `uz_key` (тот же ключ у catalog: слова наборов находят свои карточки);
- сравнение ввода — `uz_key` по словам, без английских сокращений: любой апостроф (' ‘ ’ ` ´ ʻ ʼ) и регистр — верно;
  «почти» — правило Левенштейна или совпадение после `strip_apostrophes` обеих сторон (ученик пропустил ʻ / ʼ: o и oʻ —
  разные буквы, поэтому не «верно», Уточнение 2);
- слово в примере — только точное слово по границам «буквы, цифры, ' ’ ʻ ʼ» (словоформы не разбираются, Уточнение 3);
- gap_fill контрольного задания — `uz_key` (только верно / неверно, как assessment).
Английский и китайский — без изменений (параметр `lang` по умолчанию "en").
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Final, Literal

from tilhero_common import uz as uzt

Result = Literal["correct", "almost", "incorrect"]
EN: Final = "en"
UZ: Final = "uz"

_APOSTROPHES: Final = str.maketrans({"’": "'", "‘": "'", "`": "'", "ʼ": "'"})
_TRAILING: Final = ".!?…"
# спринт 10: китайский (иероглифы — К1, К2)
_TRAILING_ZH: Final = "。！？"
_HAN: Final = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_QUOTES: Final = "\"«»“”„‟‹›"
_PLACEHOLDER = re.compile(r"…|\.\.\.")
# пунктуация внутри фразы (для сравнения ввода): точки, запятые, двоеточия, скобки, кавычки, многоточие, тире
_INNER_PUNCT = re.compile(r"[.,;:!?…\"«»“”„‟‹›()\[\]{}/]|(?<!\w)['\-–—]+|['\-–—]+(?!\w)")

CONTRACTIONS: Final[dict[str, str]] = {
    "i'm": "i am", "you're": "you are", "he's": "he is", "she's": "she is", "it's": "it is", "we're": "we are",
    "they're": "they are", "don't": "do not", "doesn't": "does not", "didn't": "did not", "can't": "cannot",
    "won't": "will not", "isn't": "is not", "aren't": "are not", "i've": "i have", "i'll": "i will",
    "let's": "let us", "what's": "what is", "that's": "that is", "there's": "there is",
}
ALMOST_MIN_LEN: Final = 5


def _base(value: str) -> str:
    s = unicodedata.normalize("NFC", value).translate(_APOSTROPHES).lower()
    return " ".join(s.split())


def normalize(value: str) -> str:
    """Ключ карточки / форма словаря курса (§1.6). Спринт 10: у текста с иероглифами отбрасываются и полноширинные
    концевые знаки (。！？)."""
    s = _base(value)
    trailing = _TRAILING + _TRAILING_ZH if _HAN.search(s) else _TRAILING
    while True:
        prev = s
        s = s.strip()
        while s and s[-1] in trailing:
            s = s[:-1].rstrip()
        if len(s) >= 1 and s[0] in _QUOTES:
            s = s[1:]
        if len(s) >= 1 and s[-1] in _QUOTES:
            s = s[:-1]
        if s == prev:
            return s


def card_key(value: str, lang: str = EN) -> str:
    """Ключ карточки и формы словаря курса пары: узбекский — `uz_key` (как у catalog), остальные — `normalize`."""
    return uzt.uz_key(value) if lang == UZ else normalize(value)


def _expand(tokens: Iterable[str]) -> list[str]:
    out: list[str] = []
    for t in tokens:
        out.extend(CONTRACTIONS.get(t, t).split())
    return out


def canonical_tokens(value: str, lang: str = EN) -> list[str]:
    if lang == UZ:  # спринт 11: ключ uz_key, без английских сокращений; ʻ ʼ — буквы слова
        return _INNER_PUNCT.sub(" ", uzt.uz_key(value)).split()
    s = _INNER_PUNCT.sub(" ", normalize(value))
    tokens = _expand(s.split())
    joined = " ".join(tokens).replace("can not", "cannot")
    return joined.split()


def canonical(value: str, lang: str = EN) -> str:
    return " ".join(canonical_tokens(value, lang))


def levenshtein(a: str, b: str, limit: int = 2) -> int:
    """Расстояние правки (с ранним выходом: больше limit — возвращается limit + 1)."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def _template(answer: str, lang: str = EN) -> re.Pattern[str] | None:
    """«My name is …» → шаблон: на месте «…» — от 0 до 3 слов."""
    if not _PLACEHOLDER.search(answer):
        return None
    parts = [canonical(p, lang) for p in _PLACEHOLDER.split(answer)]
    slot = r"(?:\s*\S+(?:\s+\S+){0,2})?\s*"
    body = slot.join(re.escape(p) for p in parts)
    return re.compile(rf"^\s*{body}\s*$")


def _almost(expected: Sequence[str], given: Sequence[str]) -> bool:
    if len(expected) != len(given) or not expected:
        return False
    diffs = [i for i, (e, g) in enumerate(zip(expected, given, strict=True)) if e != g]
    if len(diffs) != 1:
        return False
    e, g = expected[diffs[0]], given[diffs[0]]
    return sum(ch.isalpha() for ch in e) >= ALMOST_MIN_LEN and levenshtein(e, g, 1) == 1


def _almost_apostrophe(expected: Sequence[str], given: Sequence[str]) -> bool:
    """Спринт 11 (Уточнение 2): узбекский ответ совпал после удаления ʻ / ʼ обеих сторон — ученик пропустил апостроф
    (`on` вместо `oʻn`)."""
    return bool(expected) and uzt.strip_apostrophes(" ".join(expected)) == uzt.strip_apostrophes(" ".join(given))


def compare(given: str, answers: Iterable[str], lang: str = EN) -> Result:
    g_tokens = canonical_tokens(given, lang)
    if not g_tokens:
        return "incorrect"
    g = " ".join(g_tokens)
    answers = [a for a in answers if a and a.strip()]
    for a in answers:
        if canonical(a, lang) == g:
            return "correct"
        tpl = _template(a, lang)
        if tpl is not None and tpl.match(g):
            return "correct"
    for a in answers:
        expected = canonical_tokens(a, lang)
        if _almost(expected, g_tokens) or (lang == UZ and _almost_apostrophe(expected, g_tokens)):
            return "almost"
    return "incorrect"


def word_count(value: str, lang: str = EN) -> int:
    return len(canonical_tokens(value, lang))


def split_alternatives(text_en: str) -> list[str]:
    """«Goodbye! / Bye!» → ["Goodbye!", "Bye!"] — варианты ключевого слова как допустимые ответы."""
    parts = [p.strip() for p in re.split(r"\s+/\s+", text_en) if p.strip()]
    return parts or [text_en]


def letters_of(value: str) -> list[str]:
    """Буквы слова для сборки (без пунктуации, нижний регистр)."""
    return [ch for ch in normalize(value) if ch.isalpha() or ch == "'"]


_UZ_APOS: Final = re.escape(uzt.APOSTROPHE_LIKE)
# слово узбекского текста: буквы и цифры, апострофы внутри и по краям, дефис внутри (tez-tez — одно слово)
_UZ_WORD: Final = re.compile(rf"[\w{_UZ_APOS}]+(?:-[\w{_UZ_APOS}]+)*")


def _uz_words(text: str) -> list[tuple[int, int, str]]:
    """Слова текста (начало, конец в исходной строке, ключ uz_key): знак в начале слова — кавычка (канон К2), в конце
    после буквы не o/g — закрывающая кавычка (слов на ʼ нет; `togʻ` — сохраняется)."""
    out: list[tuple[int, int, str]] = []
    for m in _UZ_WORD.finditer(text):
        s, e = m.start(), m.end()
        while s < e and text[s] in uzt.APOSTROPHE_LIKE:
            s += 1
        while e - 1 > s and text[e - 1] in uzt.APOSTROPHE_LIKE and text[e - 2] not in "oOgG":
            e -= 1
        key = uzt.uz_key(text[s:e])
        if key:
            out.append((s, e, key))
    return out


def _locate_uz(sentence: str, candidates: Iterable[str]) -> tuple[int, int] | None:
    """Спринт 11 (Уточнение 3): точное слово (или фраза) по словам с ключом uz_key — без разбора аффиксов."""
    words = _uz_words(sentence)
    keys = [w[2] for w in words]
    for cand in candidates:
        want = [w[2] for w in _uz_words(_PLACEHOLDER.sub(" ", cand))]
        if not want:
            continue
        for i in range(len(keys) - len(want) + 1):
            if keys[i:i + len(want)] == want:
                return words[i][0], words[i + len(want) - 1][1]
    return None


def locate(sentence: str, candidates: Iterable[str], lang: str = EN) -> tuple[int, int] | None:
    """Позиция первой из форм в предложении по границам слов (без регистра; апострофы ’ ‘ ` ʼ = ') — индексы
    в ИСХОДНОЙ строке: замена апострофов посимвольная, длина не меняется. Спринт 10 (К2): форма с иероглифами —
    подстрокой (в китайском нет пробелов между словами). Спринт 11: узбекский — по словам с ключом uz_key."""
    if lang == UZ:
        return _locate_uz(sentence, candidates)
    base = sentence.translate(_APOSTROPHES)
    for cand in candidates:
        c = _PLACEHOLDER.sub("", normalize(cand)).strip()
        if not c:
            continue
        if _HAN.search(c):
            i = base.find(c)
            if i >= 0:
                return i, i + len(c)
            continue
        m = re.search(rf"(?<![\w']){re.escape(c)}(?![\w'])", base, flags=re.IGNORECASE)
        if m:
            return m.start(), m.end()
    return None


def find_in_sentence(sentence: str, candidates: Iterable[str], lang: str = EN) -> str | None:
    """Фрагмент предложения (как в исходной строке), совпавший с одной из форм."""
    span = locate(sentence, candidates, lang)
    return sentence[span[0]:span[1]] if span else None


# ---------------------------------------------------------------- контрольные задания (правила assessment)


def normalize_gap(value: str) -> str:
    """gap_fill: NFC, типографские апострофы → ', пробелы схлопнуты, без регистра, без концевой пунктуации."""
    s = unicodedata.normalize("NFC", value).translate(_APOSTROPHES)
    s = " ".join(s.split()).casefold()
    while s and (s[-1] in ".!?…,;:" or s[-1].isspace()):
        s = s[:-1]
    return s.strip()


def ws(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def check_gap(given: str, answers: Iterable[str], lang: str = EN) -> bool:
    """Спринт 11: узбекский — ключ uz_key (любой апостроф и регистр — верно; пропущенный апостроф — неверно)."""
    if lang == UZ:
        key = uzt.uz_key(given)
        return bool(key) and any(uzt.uz_key(a) == key for a in answers)
    g = normalize_gap(given)
    return bool(g) and any(normalize_gap(a) == g for a in answers)


def check_order(given: Sequence[str], expected: Sequence[str]) -> bool:
    return len(given) == len(expected) and all(ws(a) == ws(b) for a, b in zip(given, expected, strict=True))
