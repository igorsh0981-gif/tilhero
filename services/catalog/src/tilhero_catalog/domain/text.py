"""Нормализация и токены текста контента на изучаемом языке (INTERNAL_API §1.6, §2.2, §2.3). Чистые функции.

- `normalize` — как сравнение ответа в memory (§1.6): NFC, нижний регистр, апострофы ’ ‘ ` → ', схлопнутые пробелы,
  без концевых . ! ? … и кавычек по краям.
- `normalize_form` — форма статьи словаря (content.ts GlossaryEntry.forms): то же + без концевой пунктуации
  (, ; : тоже) и без многоточия-«места для слова» («My name is …» → «my name is»).
- `tokens` — слова по границам (буквы и цифры, внутренний апостроф: i'm, don't, o'clock); `form_key` — токены через
  пробел: ключ уникальности формы в паре и поиска («Excuse me, where…» и «excuse me where» — одна форма).
- `forms_of` — формы элемента контента: варианты через « / » («Goodbye! / Bye!» → goodbye, bye).
- `contains` — есть ли последовательность токенов запроса в тексте подряд (дефис разделяет: check-in / check).

Спринт 10 (китайский, INTERNAL_API спринта 10 §1.3): функции получают язык `lang` ("en" по умолчанию — английское
поведение не меняется). Для `zh` пробелов между словами нет (К2): `form_key` — строка без пробелов и знаков
(«我叫……» → «我叫»), `contains` — подстрокой по ключам, `word_count` — число иероглифов, формы и леммы — без
концевых китайских знаков (。！？，…) и пробелов. Разбиение предложения на слова — из контента (`tokens`), не здесь.

Спринт 11 (узбекский, INTERNAL_API §3.4, §3.5): для `uz` нормализация — через общий модуль `tilhero_common.uz`
(своих правил апострофов здесь нет): `normalize` — `uz_key` (канон апострофов по позиции, `ʻ ʼ` — не `'`), формы
словаря — `uz_key` без многоточия-места и концевых , ; :; слова — буквы (с `ʻ ʼ`) и цифры, дефис внутри слова
(`tez-tez` — одно слово); `contains` — точное совпадение слов подряд (слово с учётом аффиксов — `uz.contains_word`,
только проверка контента и перевод по тапу); лемма для показа — `canon` (регистр сохраняется).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final, Literal

from tilhero_common import uz as uz_text

Lang = Literal["en", "zh", "uz"]

APOSTROPHES: Final = str.maketrans({"’": "'", "‘": "'", "`": "'", "ʼ": "'"})
_SPACES: Final = re.compile(r"\s+")
_EDGE_QUOTES: Final = "\"'«»“”„"
_TRAILING: Final = ".!?…"
_FORM_TRAILING: Final = ".!?…,;:"
_ELLIPSIS: Final = re.compile(r"…|\.{3,}")
_TOKEN: Final = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
_HYPHEN_TOKEN: Final = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")
MAX_FORMS: Final = 8
MAX_FORM_LEN: Final = 120
# китайский (спринт 10): иероглифы — основной блок CJK, расширение A, совместимые; 〇 — «ноль»
HANZI_RE: Final = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007]")
_ZH_TRAILING: Final = ".!?…,;:。！？，；：、"
_ZH_EDGE_QUOTES: Final = _EDGE_QUOTES + "「」『』‘’"


def _base(text: str) -> str:
    out = unicodedata.normalize("NFC", text).translate(APOSTROPHES).lower()
    return _SPACES.sub(" ", out).strip()


def _strip_edges(text: str, trailing: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = text.strip()
        if text and text[-1] in trailing:
            text = text[:-1]
        if len(text) >= 1 and text[0] in _EDGE_QUOTES:
            text = text[1:]
        if len(text) >= 1 and text[-1] in _EDGE_QUOTES:
            text = text[:-1]
    return text


def _strip_zh_edges(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = text.strip()
        while text and text[-1] in _ZH_TRAILING:
            text = text[:-1].rstrip()
        if text and text[0] in _ZH_EDGE_QUOTES:
            text = text[1:]
        if text and text[-1] in _ZH_EDGE_QUOTES:
            text = text[:-1]
    return text


def _uz_words(text: str) -> list[str]:
    """Слова узбекского текста по ключу uz_key: буквы (с ʻ ʼ) и цифры, дефис внутри слова."""
    return _HYPHEN_TOKEN.findall(uz_text.uz_key(text))


def normalize(text: str, lang: Lang = "en") -> str:
    """§1.6: NFC, нижний регистр, апострофы, пробелы, без концевых . ! ? … и кавычек по краям (zh — и 。！？;
    uz — ключ uz_key)."""
    if lang == "zh":
        return _strip_zh_edges(_base(text))
    if lang == "uz":
        return uz_text.uz_key(text)
    return _strip_edges(_base(text), _TRAILING)


def normalize_form(text: str, lang: Lang = "en") -> str:
    """Форма статьи: §1.6 + без многоточия-места и концевой пунктуации , ; : (zh — и без пробелов, «我叫……» →
    «我叫»)."""
    if lang == "zh":
        return _strip_zh_edges(_SPACES.sub("", _ELLIPSIS.sub("", _base(text))))
    out = _ELLIPSIS.sub(" ", uz_text.uz_key(text) if lang == "uz" else _base(text))
    return _strip_edges(_SPACES.sub(" ", out).strip(), _FORM_TRAILING)


def tokens(text: str) -> list[str]:
    """Слова по границам: дефис разделяет (check-in → check, in)."""
    return _TOKEN.findall(_base(text))


def hyphen_tokens(text: str) -> list[str]:
    """Слова с дефисом как одно слово (check-in)."""
    return _HYPHEN_TOKEN.findall(_base(text))


def form_key(text: str, lang: Lang = "en") -> str:
    """Ключ формы: en — слова через пробел; zh — буквы и цифры без пробелов и знаков; uz — слова ключа uz_key через
    пробел (дефисное слово — одно)."""
    if lang == "zh":
        return "".join(ch for ch in _base(text) if ch.isalnum())
    if lang == "uz":
        return " ".join(_uz_words(text))
    return " ".join(tokens(text))


def hanzi_count(text: str) -> int:
    return len(HANZI_RE.findall(text))


def has_hanzi(text: str) -> bool:
    return HANZI_RE.search(text) is not None


def word_count(text: str, lang: Lang = "en") -> int:
    """Число слов предложения (дефисное слово — одно: well-known, tez-tez); zh — число иероглифов."""
    if lang == "zh":
        return hanzi_count(text)
    if lang == "uz":
        return len(_uz_words(text))
    return len(hyphen_tokens(text))


def split_alternatives(text: str) -> list[str]:
    """«Goodbye! / Bye!» → ["Goodbye!", "Bye!"]; «his / her» → ["his", "her"]."""
    return [p.strip() for p in re.split(r"\s+/\s+", text) if p.strip()]


def forms_of(text: str, lang: Lang = "en") -> list[str]:
    """Нормализованные формы элемента контента (варианты через « / »), без повторов по ключу, не больше 8."""
    out: list[str] = []
    keys: set[str] = set()
    for alt in split_alternatives(text):
        form = normalize_form(alt, lang)
        key = form_key(form, lang)
        if not key or key in keys or len(form) > MAX_FORM_LEN:
            continue
        keys.add(key)
        out.append(form)
        if len(out) == MAX_FORMS:
            break
    return out


def clean_lemma(text: str, lang: Lang = "en") -> str:
    """Лемма для показа: варианты без концевой . ! ? , через « / », пробелы схлопнуты, регистр сохранён (zh — и без
    концевых 。！？，; uz — апострофы в каноне `canon`, а не `'`)."""
    trailing = _ZH_TRAILING if lang == "zh" else ".!?,;:"
    parts = []
    for alt in split_alternatives(text):
        clean = uz_text.canon(alt) if lang == "uz" else unicodedata.normalize("NFC", alt).translate(APOSTROPHES)
        alt = _SPACES.sub(" ", clean).strip()
        while alt and alt[-1] in trailing:
            alt = alt[:-1].rstrip()
        if alt:
            parts.append(alt)
    return " / ".join(parts)


def _contains_seq(hay: list[str], needle: list[str]) -> bool:
    n = len(needle)
    if n == 0 or n > len(hay):
        return False
    first = needle[0]
    return any(hay[i] == first and hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def contains(text: str, query: str, lang: Lang = "en") -> bool:
    """Запрос встречается в тексте подряд по границам слов (без учёта регистра и пунктуации): «meet you» в «Nice to
    meet you, Tom.» — да; «eet» — нет. Дефис разделяет слова: «check» и «check-in» оба находятся в «check-in».
    zh — подстрокой без пробелов и знаков (К2): «学生» в «我是学生。» — да. uz — слова ключа uz_key подряд, точно
    (`kitobni` в «Men kitobni oʻqidim.» — да, `kitob` — нет: с аффиксами — `uz.contains_word`)."""
    if lang == "zh":
        needle = form_key(query, "zh")
        return bool(needle) and needle in form_key(text, "zh")
    if lang == "uz":
        return _contains_seq(_uz_words(text), _uz_words(query))
    return _contains_seq(tokens(text), tokens(query))


def join_tokens(items: list[str]) -> str:
    """Склейка разбиения (К2): слова и знаки подряд, без пробелов."""
    return "".join(unicodedata.normalize("NFC", t) for t in items)


def without_spaces(text: str) -> str:
    return _SPACES.sub("", unicodedata.normalize("NFC", text))
