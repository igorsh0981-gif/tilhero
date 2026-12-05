"""Подсказки чтения китайского для озвучки (спринт 10, ревью фронтенда M10-2): авторский пиньинь опубликованного
контента → tts.

G2P tts (jieba + pypinyin) читает многочтения не так, как в контенте (长 cháng → zhǎng, 还 huán → hái, 教 jiāo → jiào,
只 zhī → zhǐ, 塔什干 Tǎshígān → …gàn): ученик видит одно, слышит другое. Здесь — пары «текст → слоги по иероглифам» из
полей §1.2 INTERNAL_API спринта 10 (у каждого текста на изучаемом языке китайского курса есть авторский пиньинь, К3):
слова и примеры уроков, примеры, контрольные задания (вопрос и варианты), реплики сценариев и образцы ответов, слова
и примеры наборов, статьи словаря курса (источник course / methodist). tts берёт их маршрутом
`GET /internal/v1/tts/pinyin-hints` (только tts) и при точном совпадении текста строит фонемы из этих слогов.

Ключей ответов нет: только тексты контента и их чтение (какой вариант задания верный — не передаётся); ученику tts
ничего нового не отдаёт.

Слог — «основа + тон» (`chang2`, `lü4`, `sheng5` — лёгкий тон), по одному на иероглиф текста в порядке текста; 儿,
слитый с предыдущим слогом эризацией (`yìdiǎnr` для 一点儿), — `r`. Не попадают: текст с арабскими цифрами (число
слогов цифр не выводится), пиньинь не по формату или не совпадающий по числу слогов (это ошибки проверки §1.3), один и
тот же текст с разным чтением в разных местах контента (неоднозначно — tts оставит свой G2P; число — `ambiguous`).
Версия — sha256 содержимого (одинакова на всех репликах catalog): ETag ответа, If-None-Match → 304. Отпечаток
опубликованного (указатели версий и словарь) кешируется в процессе: пока ничего не опубликовано, сборка не повторяется.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_catalog.domain import pinyin as py
from tilhero_catalog.domain.text import HANZI_RE
from tilhero_catalog.domain.versions import published_rows
from tilhero_catalog.models import ContentPointer, GlossaryEntryRow

KINDS: Final = ("lesson", "scenario", "word_set")
GLOSSARY_SOURCES: Final = ("course", "methodist")
ERHUA: Final = "r"


@dataclass(frozen=True)
class Hints:
    version: str
    body: dict[str, Any]


_cache: dict[str, Hints] = {}  # отпечаток опубликованного → подсказки (одна запись)


def _norm(text: str) -> str:
    """Как normalize tts: пробелы схлопываются, края обрезаются."""
    return " ".join(text.split())


def syllables(text: str, pinyin_text: str) -> list[str] | None:
    """Слоги по иероглифам текста («основа + тон»; 儿 эризации — `r`) или None, если пиньинь не выравнивается."""
    if any(ch.isdigit() for ch in text) or py.count_problem(text, pinyin_text) is not None:
        return None
    try:
        parsed = py.parse(pinyin_text)
    except py.PinyinError:
        return None
    hanzi = HANZI_RE.findall(text)
    out: list[str] = []
    for s in parsed:
        out.append(f"{s.base}{s.tone}")
        if s.erhua:
            if len(out) >= len(hanzi) or hanzi[len(out)] != "儿":
                return None
            out.append(ERHUA)
    return out if out and len(out) == len(hanzi) else None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _zip(texts: Any, pins: Any) -> Iterator[tuple[Any, Any]]:
    if isinstance(texts, list) and isinstance(pins, list) and len(texts) == len(pins):
        yield from zip(texts, pins, strict=True)


def text_pairs(kind: str, payload: dict[str, Any]) -> Iterator[tuple[Any, Any]]:
    """(текст на изучаемом языке, его пиньинь) из полей §1.2; у английского контента пиньиня нет — пар нет."""
    if kind == "lesson":
        for kw in payload.get("key_words") or []:
            yield kw.get("en"), kw.get("pinyin")
            yield kw.get("example_en"), kw.get("example_pinyin")
        for ex in payload.get("examples") or []:
            yield ex.get("en"), ex.get("pinyin")
        for item in payload.get("control_items") or []:
            yield item.get("prompt_en"), item.get("prompt_pinyin")
            yield from _zip(item.get("options"), item.get("options_pinyin"))
    elif kind == "scenario":
        for node in (payload.get("nodes") or {}).values():
            yield node.get("line_en"), node.get("line_pinyin")
            for t in node.get("transitions") or []:
                yield from _zip(t.get("examples_en"), t.get("examples_pinyin"))
    elif kind == "word_set":
        for w in payload.get("words") or []:
            yield w.get("en"), w.get("pinyin")
            yield w.get("example_en"), w.get("example_pinyin")


def build(pairs: Iterator[tuple[Any, Any]]) -> dict[str, Any]:
    """{version, items: [{text, syllables}], ambiguous} — тексты по порядку, без неоднозначных."""
    found: dict[str, set[tuple[str, ...]]] = {}
    for text, pinyin_text in pairs:
        t, p = _str(text), _str(pinyin_text)
        if t is None or p is None or not HANZI_RE.search(t):
            continue
        syl = syllables(t, p)
        if syl is not None:
            found.setdefault(_norm(t), set()).add(tuple(syl))
    items = [{"text": t, "syllables": list(next(iter(v)))} for t, v in sorted(found.items()) if len(v) == 1]
    ambiguous = sum(1 for v in found.values() if len(v) > 1)
    canon = json.dumps(items, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    version = hashlib.sha256(canon.encode()).hexdigest()[:32]
    return {"version": version, "items": items, "ambiguous": ambiguous}


async def _fingerprint(session: AsyncSession) -> str:
    pointers = (await session.execute(
        select(ContentPointer.kind, ContentPointer.key, ContentPointer.published_version)
        .where(ContentPointer.kind.in_(KINDS), ContentPointer.published_version.is_not(None))
        .order_by(ContentPointer.kind, ContentPointer.key))).all()
    glossary = (await session.execute(
        select(func.count(), func.max(GlossaryEntryRow.seq), func.max(GlossaryEntryRow.updated_at))
        .where(GlossaryEntryRow.pinyin.is_not(None)))).one()
    raw = "|".join(f"{k}:{key}:{v}" for k, key, v in pointers) + f"#{glossary[0]}:{glossary[1]}:{glossary[2]}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def _pairs(session: AsyncSession) -> list[tuple[Any, Any]]:
    out: list[tuple[Any, Any]] = []
    for kind in KINDS:
        for row in await published_rows(session, kind):
            out.extend(text_pairs(kind, row.payload))
    glossary = (await session.execute(
        select(GlossaryEntryRow.lemma, GlossaryEntryRow.pinyin)
        .where(GlossaryEntryRow.pinyin.is_not(None), GlossaryEntryRow.archived_at.is_(None),
               GlossaryEntryRow.source.in_(GLOSSARY_SOURCES)))).all()
    out.extend((lemma, pin) for lemma, pin in glossary)
    return out


async def current(session: AsyncSession) -> Hints:
    """Подсказки опубликованного контента (кеш по отпечатку указателей версий и словаря)."""
    fp = await _fingerprint(session)
    hit = _cache.get(fp)
    if hit is not None:
        return hit
    body = build(iter(await _pairs(session)))
    hints = Hints(body["version"], body)
    _cache.clear()
    _cache[fp] = hints
    return hints
