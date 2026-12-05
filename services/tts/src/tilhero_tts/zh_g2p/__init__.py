"""Китайский G2P для Kokoro v1.1-zh: текст (упрощённые иероглифы) → строка фонем словаря модели.

Перенесено из misaki 0.9.4 (`misaki.zh.ZHG2P(version="1.1")`, Apache-2.0, LICENSE рядом): цифры → иероглифы (cn2an),
китайская пунктуация → латинская, сегментация jieba с частями речи, пиньинь pypinyin (+ словарь фраз pypinyin_dict),
тоновые сандхи (不, 一, третий тон, лёгкий тон), эрхуа и таблица фонем v1.1 (бопомофо и знаки тонов). Латиница
(английские вставки) misaki заменяет знаком «❓» — сервис tts её для китайского голоса не принимает (422).
Спринт 10 (ревью фронтенда M10-2): `syllables` — авторский пиньинь текста (слог на иероглиф, `r` — 儿 эризации, см.
tilhero_tts.hints): чтение иероглифов берётся из него, а не из pypinyin; сегментация, сандхи третьего тона и таблица
фонем — те же. Подсказка, которая не выравнивается с текстом, не применяется (прежний G2P).
Почему перенесено: misaki и misaki-fork объявляют Requires-Python < 3.13, а сервис — на Python 3.13 (uv не
разрешает зависимость); зависимости — те же, что у `misaki[zh]`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from tilhero_tts.zh_g2p._libs import cn2an
from tilhero_tts.zh_g2p.frontend import ZHFrontend

UNKNOWN = "❓"
# иероглифы — как HANZI_RE catalog и tilhero_tts.hints (подсказка выровнена по ним)
_HANZI = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007]")
_SEGMENTS = re.compile(r"([A-Za-z \'-]*[A-Za-z][A-Za-z \'-]*)|([^A-Za-z]+)")
_PUNCTUATION = (("、", ", "), ("，", ", "), ("。", ". "), ("．", ". "), ("！", "! "), ("：", ": "), ("；", "; "),
                ("？", "? "), ("«", " “"), ("»", "” "), ("《", " “"), ("》", "” "), ("「", " “"), ("」", "” "),
                ("【", " “"), ("】", "” "), ("（", " ("), ("）", ") "))


def map_punctuation(text: str) -> str:
    for src, dst in _PUNCTUATION:
        text = text.replace(src, dst)
    return text.strip()


class ZHG2P:
    """misaki.zh.ZHG2P(version="1.1") без английского: латинский фрагмент → UNKNOWN."""

    def __init__(self, large_dict: bool = True) -> None:
        """large_dict — словарь фраз pypinyin_dict large_pinyin (как в misaki; ~200 МБ памяти): точнее пиньинь
        многозначных иероглифов в редких сочетаниях."""
        self.frontend = ZHFrontend(unk=UNKNOWN, large_dict=large_dict)

    def __call__(self, text: str, syllables: Sequence[str] | None = None) -> str:
        if not text.strip():
            return ""
        source = text
        text = cn2an.transform(text, "an2cn")
        text = map_punctuation(text)
        overrides = _align(source, text, syllables) if syllables is not None else None
        segments = []
        for m in _SEGMENTS.finditer(text):
            en, zh = m.group(1) or "", m.group(2) or ""
            if zh.strip():
                start = m.start(2) + len(zh) - len(zh.lstrip())
                own = None
                if overrides:
                    end = start + len(zh.strip())
                    own = {i - start: syl for i, syl in overrides.items() if start <= i < end}
                segments.append(self.frontend(zh.strip(), overrides=own)[0])
            elif en.strip():
                segments.append(UNKNOWN)
        return " ".join(segments)


def _align(source: str, text: str, syllables: Sequence[str]) -> dict[int, str] | None:
    """{позиция иероглифа в text: слог} — иероглифы текста те же, что в исходном (нормализация их не меняла), и их
    столько же, сколько слогов; иначе None (подсказка не применяется)."""
    positions = [m.start() for m in _HANZI.finditer(text)]
    if _HANZI.findall(source) != [text[i] for i in positions] or len(positions) != len(syllables):
        return None
    return dict(zip(positions, syllables, strict=True))
