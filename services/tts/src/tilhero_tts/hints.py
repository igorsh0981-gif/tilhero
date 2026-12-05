"""Авторский пиньинь в озвучке китайского (спринт 10, ревью фронтенда M10-2).

G2P (jieba + pypinyin) читает многочтения не так, как написано в контенте (长 cháng → zhǎng, 还 huán → hái,
教 jiāo → jiào, 只 zhī → zhǐ, 塔什干 …gān → gàn). catalog отдаёт только tts тексты опубликованного китайского контента
с авторским чтением по иероглифам (`GET /internal/v1/tts/pinyin-hints`, внутренний JWT, aud = catalog): при точном
совпадении текста (после той же нормализации пробелов, что у запроса) фонемы строятся из этих слогов тем же путём
pypinyin → таблица фонем misaki, минуя «иероглифы → пиньинь»; иначе — прежний G2P. Клиент ничего нового не шлёт, а
подсказки — только чтение текстов контента (какой вариант задания верный, в них нет).

Подсказки грузятся при старте и обновляются по ETag (If-None-Match → 304) раз в `TTS_ZH_HINTS_REFRESH_SECONDS`; сбой
catalog не мешает озвучке (последние загруженные подсказки или G2P). Ключ кеша MP3 текста с подсказкой включает её
версию (`:py<digest>`): звук, синтезированный G2P до подсказки (или по прежнему чтению), не отдаётся; у текстов без
подсказки ключ прежний.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Final

from tilhero_common.http_client import ServiceClient

log = logging.getLogger("tilhero.tts.hints")

CATALOG: Final = "catalog"
PATH: Final = "/internal/v1/tts/pinyin-hints"
# формат подсказки и способ построения фонем из неё: смена — новые ключи кеша у текстов с подсказкой
HINT_FORMAT: Final = "1"
ERHUA: Final = "r"
# иероглифы — как HANZI_RE catalog (подсказка выровнена по ним)
HANZI: Final = re.compile("[㐀-䶿一-鿿豈-﫿〇]")
_SYLLABLE: Final = re.compile(r"^[a-zü]{1,6}[1-5]$")
_SPACES: Final = re.compile(r"\s+")
MAX_ITEMS: Final = 50_000


@dataclass(frozen=True)
class Hint:
    syllables: tuple[str, ...]
    digest: str


def norm(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def valid(text: str, syllables: list[Any]) -> bool:
    """Слог на каждый иероглиф текста («основа + тон»; `r` — 儿, слитый эризацией с предыдущим слогом)."""
    hanzi = HANZI.findall(text)
    if not hanzi or len(hanzi) != len(syllables):
        return False
    for i, (ch, syl) in enumerate(zip(hanzi, syllables, strict=True)):
        if not isinstance(syl, str):
            return False
        if syl == ERHUA:
            if ch != "儿" or i == 0 or syllables[i - 1] == ERHUA:
                return False
        elif not _SYLLABLE.fullmatch(syl):
            return False
    return True


def digest(syllables: tuple[str, ...]) -> str:
    return hashlib.sha256(f"{HINT_FORMAT}|{' '.join(syllables)}".encode()).hexdigest()[:16]


class PinyinHints:
    """Подсказки чтения в памяти процесса: текст → слоги. state: off (нет CATALOG_URL или выключено), pending (ещё не
    загружены), ok, error (последняя попытка не удалась; действуют прежние подсказки, если были)."""

    def __init__(self, enabled: bool = True) -> None:
        self._by_text: dict[str, Hint] = {}
        self.etag: str | None = None
        self.version: str | None = None
        self.state = "pending" if enabled else "off"
        self.loaded_at: float | None = None
        self.skipped = 0

    def __len__(self) -> int:
        return len(self._by_text)

    def lookup(self, text: str) -> Hint | None:
        return self._by_text.get(text)

    def load(self, body: dict[str, Any], etag: str | None = None) -> int:
        """Заменить подсказки ответом catalog; неверные элементы пропускаются (`skipped`). → число подсказок."""
        items = body.get("items")
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise ValueError("pinyin hints: items is not a list")
        out: dict[str, Hint] = {}
        skipped = 0
        for item in items:
            text = item.get("text") if isinstance(item, dict) else None
            syllables = item.get("syllables") if isinstance(item, dict) else None
            if not isinstance(text, str) or not isinstance(syllables, list) or not valid(norm(text), syllables):
                skipped += 1
                continue
            syl = tuple(syllables)
            out[norm(text)] = Hint(syl, digest(syl))
        self._by_text, self.skipped = out, skipped
        self.etag, self.version = etag, str(body.get("version") or "") or None
        self.state, self.loaded_at = "ok", time.monotonic()
        return len(out)

    async def refresh(self, client: ServiceClient) -> bool:
        """Запрос к catalog с If-None-Match. → True, если подсказки сменились. Ошибка — исключение (state = error)."""
        try:
            resp = await client.get(PATH, headers={"If-None-Match": self.etag} if self.etag else None, raw=True)
            if resp.status_code == 304:
                self.state, self.loaded_at = "ok", time.monotonic()
                return False
            count = self.load(resp.json(), resp.headers.get("etag"))
        except Exception:
            self.state = "error"
            raise
        log.info("pinyin hints loaded", extra={"items": count, "skipped": self.skipped, "version": self.version})
        return True

    def status(self) -> dict[str, Any]:
        age = None if self.loaded_at is None else round(time.monotonic() - self.loaded_at)
        return {"state": self.state, "items": len(self), "version": self.version, "skipped": self.skipped,
                "age_seconds": age}
