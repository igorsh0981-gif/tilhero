"""Текст узбекской фразы для озвучки (спринт 11, INTERNAL_API §6.2): правила письма и апострофов — только из общего
модуля `tilhero_common.uz` (своих копий нет).

Нормализация: NFC и канон апострофов `canon()` (любой апострофоподобный знак по позиции: после o/g — `ʻ`, иначе —
`ʼ`; знак в начале слова — кавычка, убирается; явный тутук `moʼjiza` сохраняется) → схлопнутые пробелы → ≤
`TTS_MAX_TEXT_CHARS`. Нужна латинская буква; кириллица и иероглифы — не узбекская латиница (422 TEXT_INVALID).
Буквы с диакритикой (имена, заимствования) не запрещены: модель прочтёт их как сумеет. Ключ кеша и хранилища — sha256
этого текста: «Oʻzbekiston», «O'zbekiston» и «O‘zbekiston» звучат одним файлом.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from tilhero_common.uz import canon, script_issue

_SPACES: Final = re.compile(r"\s+")
_LATIN: Final = re.compile(r"[A-Za-z]")
# ревью спринта 11 (🟢7): прогрев кладёт звук в постоянное хранилище — только тексты, похожие на узбекский контент
# (самый длинный текст сида uz-core — 112 знаков): узбекская латиница без чужих букв (ş ğ ç ö ü ı и пр.), ≤ 200 знаков
PREPARE_MAX_CHARS: Final = 200


def normalize_uz(text: str, max_chars: int) -> str | None:
    """Нормализованный текст или None (пусто, длиннее лимита, нет латиницы, кириллица или иероглифы).
    Управляющие символы проверяет вызывающий (общее правило API)."""
    norm = _SPACES.sub(" ", canon(text)).strip()
    if not norm or len(norm) > max_chars or not _LATIN.search(norm):
        return None
    if script_issue(norm) in ("cyrillic", "hanzi"):
        return None
    return norm


def prepare_text(text: str, max_chars: int) -> str | None:
    """Текст прогрева (`/internal/v1/speech/prepare` и автопрогрев, релиз 11.1) — те же правила, что у маршрута: без
    управляющих символов, нормализация `normalize_uz` с лимитом min(max_chars, 200), узбекская латиница без чужих букв.
    None — текст не прогревается (маршрут ответил бы 422 TEXT_INVALID)."""
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\t\r" for ch in text):
        return None
    norm = normalize_uz(text, min(max_chars, PREPARE_MAX_CHARS))
    if norm is None or script_issue(norm) is not None:
        return None
    return norm
