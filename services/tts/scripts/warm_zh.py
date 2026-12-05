#!/usr/bin/env python3
"""Прогрев кеша озвучки китайского контента (спринт 10, К19): после выкладки — все тексты китайского курса (слова и
примеры уроков, контрольные задания, реплики сценариев и образцы ответов, слова и примеры наборов, аудирование
диагностики) → `POST /internal/v1/speech` сервиса tts, чтобы первая озвучка у ученика не ждала синтеза Kokoro.

Источник — сид китайского контента в репозитории (тот, что публикует миграция catalog 0008_seed_zh), по умолчанию
`services/catalog/migrations/seed/zh` и банк диагностики `services/diagnostics/migrations/seed/dx-zh-adult.v1.json`
(если есть); `--content` — другие каталоги или файлы JSON. Берутся только тексты на китайском (иероглифы без латиницы и
кириллицы, ≤ 400 знаков — как проверяет tts). Голос: реплики персонажа сценария — голос персонажа (`voice`), остальное —
`--voice` (по умолчанию zh-CN); `--all-voices` — каждый текст обоими голосами. Скорость — `--speeds` (normal).

Доступ: tts принимает только telegram-bff, токен живёт ≤ 120 с — поэтому скрипт выпускает токен на каждый запрос:
- `--private-key` (или переменная INTERNAL_JWT_PRIVATE_KEY) — закрытый ключ telegram-bff (stage/prod);
- `--secret` (или INTERNAL_JWT_SECRET) — общий секрет стенда dev/test;
- `--token` — готовый токен (короткий прогон, < 2 минут).

Запуск после выкладки (приватная сеть Railway, переменные telegram-bff):
    railway run --service telegram-bff -- uv run --offline python services/tts/scripts/warm_zh.py \\
        --url http://tts.railway.internal:8115
Локально (стенд): uv run --offline python services/tts/scripts/warm_zh.py --url http://localhost:8115 --secret …
`--dry-run` — только посчитать тексты. Итог — число текстов, попаданий в кеш (hit), синтезов (miss), ошибок, время,
чтение (`reading`: content — по авторскому пиньиню, g2p — по G2P). Повторный запуск безопасен: уже озвученное отдаётся
из кеша (hit). Текст фраз в вывод не пишется.

Ревью фронтенда M10-2: tts читает тексты контента по авторскому пиньиню из catalog, и ключ кеша такого текста — с
версией подсказки. Поэтому перед прогревом скрипт смотрит `GET /health/voices`: китайский голос недоступен
(disabled / failed) — выход 2; подсказки ещё не загружены или catalog не ответил (pending / error) — выход 2 (иначе
прогрев положит звук G2P, который ученику не понадобится), повторить позже или `--allow-g2p`; подсказки выключены
(off: у tts нет CATALOG_URL, стенд) — предупреждение и прогрев по G2P.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from tilhero_common.internal_auth import HEADER, KeyRing, issue_token, private_from_seed

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CONTENT = (REPO / "services/catalog/migrations/seed/zh",
                   REPO / "services/diagnostics/migrations/seed/dx-zh-adult.v1.json")
ZH_VOICES = ("zh-CN", "zh-CN-m")
MAX_CHARS = 400
ISSUER, AUDIENCE = "telegram-bff", "tts"
# поля с текстом на изучаемом языке (content.ts, INTERNAL_API §1.2): строки и списки строк
TEXT_FIELDS = frozenset({"en", "example_en", "line_en", "prompt_en", "audio_text_en"})
LIST_FIELDS = frozenset({"examples_en", "options"})
HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
NOT_ZH = re.compile(r"[A-Za-zÀ-ɏḀ-ỿЀ-ӿ]")
SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Item:
    text: str
    variant: str
    speed: str


@dataclass
class Report:
    texts: int = 0
    hit: int = 0
    miss: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0
    reading: dict[str, int] = field(default_factory=dict)  # content | g2p (заголовок X-TTS-Reading)

    def error(self, code: str) -> None:
        self.errors[code] = self.errors.get(code, 0) + 1


def chinese(text: Any) -> str | None:
    """Текст для китайского голоса (как normalize tts): иероглифы, без латиницы и кириллицы, ≤ 400 знаков."""
    if not isinstance(text, str):
        return None
    norm = SPACES.sub(" ", text).strip()
    if not norm or len(norm) > MAX_CHARS or not HAN.search(norm) or NOT_ZH.search(norm):
        return None
    return norm


def _voices(characters: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in characters if isinstance(characters, list) else []:
        if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("voice") in ZH_VOICES:
            out[c["id"]] = str(c["voice"])
    return out


def walk(node: Any, voice: str, speakers: dict[str, str] | None = None) -> Iterator[tuple[str, str]]:
    """(текст, голос) из JSON контента: сценарий — реплика узла голосом персонажа-говорящего; остальное — voice."""
    if isinstance(node, list):
        for item in node:
            yield from walk(item, voice, speakers)
        return
    if not isinstance(node, dict):
        return
    if isinstance(node.get("nodes"), dict) and "characters" in node:  # сценарий
        speakers = _voices(node["characters"])
    own = voice
    if speakers is not None and isinstance(node.get("speaker"), str):
        own = speakers.get(node["speaker"], voice)
    for key, value in node.items():
        if key in TEXT_FIELDS:
            text = chinese(value)
            if text is not None:
                yield text, own if key == "line_en" else voice
        elif key in LIST_FIELDS and isinstance(value, list):
            for v in value:
                text = chinese(v)
                if text is not None:
                    yield text, voice
        else:
            yield from walk(value, voice, speakers)


def json_files(paths: Iterable[Path]) -> Iterator[Path]:
    for path in paths:
        if path.is_dir():
            yield from sorted(p for p in path.rglob("*.json") if p.is_file())
        elif path.is_file():
            yield path


def collect(paths: Iterable[Path], *, voice: str = "zh-CN", all_voices: bool = False,
            speeds: Iterable[str] = ("normal",)) -> list[Item]:
    """Уникальные (текст, голос, скорость) в порядке первого появления."""
    seen: dict[Item, None] = {}
    for path in json_files(paths):
        data = json.loads(path.read_text("utf-8"))
        for text, own in walk(data, voice):
            for v in (ZH_VOICES if all_voices else (own,)):
                for speed in speeds:
                    seen.setdefault(Item(text, v, speed), None)
    return list(seen)


class Tokens:
    """Внутренний JWT telegram-bff → tts на каждый запрос (токен живёт ≤ 120 с)."""

    def __init__(self, *, token: str | None = None, private_key: str | None = None,
                 secret: str | None = None) -> None:
        self.static = token
        self.ring: KeyRing | str | None = None
        if private_key:
            seed = base64.urlsafe_b64decode(private_key + "=" * (-len(private_key) % 4))
            self.ring = KeyRing(ISSUER, private_from_seed(seed), {})
        elif secret:
            self.ring = secret
        if self.static is None and self.ring is None:
            raise SystemExit("нужен --private-key, --secret или --token (см. --help)")

    def header(self) -> dict[str, str]:
        if self.ring is None:
            assert self.static is not None
            return {HEADER: self.static}
        return {HEADER: issue_token(self.ring, issuer=ISSUER, audience=AUDIENCE, subject=str(uuid.uuid4()))}


async def warm(items: list[Item], client: httpx.AsyncClient, tokens: Tokens, *, concurrency: int = 2,
               progress: bool = False) -> Report:
    report = Report(texts=len(items))
    started = time.monotonic()
    queue: asyncio.Queue[Item] = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)

    async def worker() -> None:
        while True:
            try:
                item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                r = await client.post("/internal/v1/speech", headers=tokens.header(),
                                      json={"text": item.text, "variant": item.variant, "speed": item.speed})
            except httpx.HTTPError as exc:
                report.error(type(exc).__name__)
                continue
            if r.status_code == 200:
                if r.headers.get("x-tts-cache") == "hit":
                    report.hit += 1
                else:
                    report.miss += 1
                how = r.headers.get("x-tts-reading")
                if how:
                    report.reading[how] = report.reading.get(how, 0) + 1
            else:
                report.error(str(r.status_code))
            done = report.hit + report.miss + sum(report.errors.values())
            if progress and done % 100 == 0:
                print(f"… {done}/{report.texts}", file=sys.stderr, flush=True)

    await asyncio.gather(*(worker() for _ in range(max(1, concurrency))))
    report.seconds = round(time.monotonic() - started, 1)
    return report


async def preflight(client: httpx.AsyncClient, *, allow_g2p: bool = False) -> str | None:
    """Готов ли tts к прогреву: None — да, иначе причина (выход 2). Старый tts без /health/voices — да."""
    try:
        r = await client.get("/health/voices")
    except httpx.HTTPError as exc:
        return f"tts недоступен: {type(exc).__name__}"
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        return f"tts /health/voices ответил {r.status_code}"
    status = r.json()
    if status.get("zh") != "ok":
        return f"китайский голос tts недоступен (zh: {status.get('zh')}) — см. логи tts, TTS_ZH_ENABLED"
    state = (status.get("zh_pinyin_hints") or {}).get("state", "off")
    if state == "off":
        print("предупреждение: подсказки чтения выключены (у tts нет CATALOG_URL) — прогрев по G2P", file=sys.stderr)
        return None
    if state != "ok" and not allow_g2p:
        return (f"подсказки чтения tts не загружены (state: {state}) — повторите позже; --allow-g2p — прогреть "
                "по G2P")
    return None


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("TTS_URL"), help="адрес tts (TTS_URL), например "
                                                                    "http://tts.railway.internal:8115")
    ap.add_argument("--private-key", default=os.environ.get("INTERNAL_JWT_PRIVATE_KEY"),
                    help="закрытый ключ telegram-bff (INTERNAL_JWT_PRIVATE_KEY)")
    ap.add_argument("--secret", default=os.environ.get("INTERNAL_JWT_SECRET"), help="секрет стенда dev/test")
    ap.add_argument("--token", default=None, help="готовый токен telegram-bff → tts (короткий прогон)")
    ap.add_argument("--content", type=Path, nargs="*", default=list(DEFAULT_CONTENT),
                    help="каталоги и файлы JSON с китайским контентом")
    ap.add_argument("--voice", choices=ZH_VOICES, default="zh-CN", help="голос слов, примеров и заданий")
    ap.add_argument("--all-voices", action="store_true", help="каждый текст обоими голосами")
    ap.add_argument("--speeds", default="normal", help="normal,slow")
    ap.add_argument("--concurrency", type=int, default=2, help="одновременных запросов (по умолчанию 2)")
    ap.add_argument("--timeout", type=float, default=60.0, help="таймаут запроса, с")
    ap.add_argument("--limit", type=int, default=None, help="не больше N текстов")
    ap.add_argument("--dry-run", action="store_true", help="только посчитать тексты")
    ap.add_argument("--allow-g2p", action="store_true",
                    help="прогревать, даже если подсказки чтения tts ещё не загружены (звук G2P)")
    return ap.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    speeds = [s for s in args.speeds.split(",") if s in ("normal", "slow")] or ["normal"]
    items = collect(args.content, voice=args.voice, all_voices=args.all_voices, speeds=speeds)
    if args.limit is not None:
        items = items[:args.limit]
    by_voice: dict[str, int] = {}
    for item in items:
        by_voice[item.variant] = by_voice.get(item.variant, 0) + 1
    print(json.dumps({"texts": len(items), "by_voice": by_voice}, ensure_ascii=False))
    if args.dry_run or not items:
        return 0
    if not args.url:
        raise SystemExit("нужен --url (или TTS_URL)")
    tokens = Tokens(token=args.token, private_key=args.private_key, secret=args.secret)
    async with httpx.AsyncClient(base_url=args.url, timeout=args.timeout) as client:
        problem = await preflight(client, allow_g2p=args.allow_g2p)
        if problem is not None:
            print(problem, file=sys.stderr)
            return 2
        report = await warm(items, client, tokens, concurrency=args.concurrency, progress=True)
    print(json.dumps({"texts": report.texts, "hit": report.hit, "miss": report.miss, "errors": report.errors,
                      "reading": report.reading, "seconds": report.seconds}, ensure_ascii=False))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
