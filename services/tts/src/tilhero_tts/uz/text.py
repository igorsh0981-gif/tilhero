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
from typing import Final

from tilhero_common.uz import canon, script_issue

_SPACES: Final = re.compile(r"\s+")
_LATIN: Final = re.compile(r"[A-Za-z]")


def normalize_uz(text: str, max_chars: int) -> str | None:
    """Нормализованный текст или None (пусто, длиннее лимита, нет латиницы, кириллица или иероглифы).
    Управляющие символы проверяет вызывающий (общее правило API)."""
    norm = _SPACES.sub(" ", canon(text)).strip()
    if not norm or len(norm) > max_chars or not _LATIN.search(norm):
        return None
    if script_issue(norm) in ("cyrillic", "hanzi"):
        return None
    return norm
