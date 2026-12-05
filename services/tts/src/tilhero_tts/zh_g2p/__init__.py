"""Китайский G2P для Kokoro v1.1-zh: текст (упрощённые иероглифы) → строка фонем словаря модели.

Перенесено из misaki 0.9.4 (`misaki.zh.ZHG2P(version="1.1")`, Apache-2.0, LICENSE рядом): цифры → иероглифы (cn2an),
китайская пунктуация → латинская, сегментация jieba с частями речи, пиньинь pypinyin (+ словарь фраз pypinyin_dict),
тоновые сандхи (不, 一, третий тон, лёгкий тон), эрхуа и таблица фонем v1.1 (бопомофо и знаки тонов). Латиница
(английские вставки) misaki заменяет знаком «❓» — сервис tts её для китайского голоса не принимает (422).
Почему перенесено: misaki и misaki-fork объявляют Requires-Python < 3.13, а сервис — на Python 3.13 (uv не
разрешает зависимость); зависимости — те же, что у `misaki[zh]`.
"""

from __future__ import annotations

import re

from tilhero_tts.zh_g2p._libs import cn2an
from tilhero_tts.zh_g2p.frontend import ZHFrontend

UNKNOWN = "❓"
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

    def __call__(self, text: str) -> str:
        if not text.strip():
            return ""
        text = cn2an.transform(text, "an2cn")
        text = map_punctuation(text)
        segments = []
        for en, zh in _SEGMENTS.findall(text):
            en, zh = en.strip(), zh.strip()
            if zh:
                segments.append(self.frontend(zh)[0])
            elif en:
                segments.append(UNKNOWN)
        return " ".join(segments)
