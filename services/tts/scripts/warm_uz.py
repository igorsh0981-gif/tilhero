#!/usr/bin/env python3
"""Прогрев озвучки узбекского контента (спринт 11, INTERNAL_API §6.3, К6, уточнение 5): все тексты узбекского курса
(слова и примеры уроков, контрольные задания, реплики сценариев и образцы ответов, слова и примеры наборов, аудирование
диагностики) → `POST /internal/v1/speech/prepare` сервиса tts: синтез без живого лимита, звук ложится в постоянное
хранилище (том tts) и в Redis. Ученик получает готовый звук сразу, а тяжёлая модель не синтезирует контент на лету.

Источник — сид узбекского контента в репозитории (тот, что публикует миграция catalog 0010_seed_uz), по умолчанию
`services/catalog/migrations/seed/uz` и банк диагностики `services/diagnostics/migrations/seed/uz` (если есть);
`--content` — другие каталоги или файлы JSON. Берутся только тексты на узбекском (как проверяет tts: латиница, нет
кириллицы и иероглифов, ≤ 400 знаков после канона апострофов). Голос: реплики персонажа сценария — голос персонажа
(`voice`), остальное — `--voice` (по умолчанию uz-UZ); `--all-voices` — каждый текст обоими голосами (у модели с одним
диктором второй голос — тот же звук: tts ответит hit). Скорость — `--speeds` (normal; slow — только если хватает
времени). Правка контента в админке после прогрева — повторный прогрев (иначе новый текст звучит живым синтезом или не
звучит при TTS_UZ_LIVE=false); тексты, правленные только в админке, скрипт из сида не увидит (TECH_DEBT: маршрут
catalog с текстами опубликованного узбекского контента).

Доступ: tts принимает только telegram-bff, токен живёт ≤ 120 с — поэтому скрипт выпускает токен на каждый запрос:
- `--private-key` (или переменная INTERNAL_JWT_PRIVATE_KEY) — закрытый ключ telegram-bff (stage/prod);
- `--secret` (или INTERNAL_JWT_SECRET) — общий секрет стенда dev/test;
- `--token` — готовый токен (короткий прогон, < 2 минут).

Запуск после выкладки (приватная сеть Railway, переменные telegram-bff), вне пиковых часов, по одному синтезу:
    railway run --service telegram-bff -- uv run --offline python services/tts/scripts/warm_uz.py \\
        --url http://tts.railway.internal:8115 --concurrency 1
`--dry-run` — только посчитать тексты. Перед прогревом — `GET /health/voices`: голос uz не `ok` (выключен,
движок не готов) или хранилище `uz_store` не `ok` — выход 2. Итог — число текстов, hit (уже было в хранилище или
Redis), miss (синтезировано), ошибки по кодам, время и объём хранилища после прогрева. Повторный запуск безопасен:
уже озвученное — hit. Текст фраз в вывод не пишется. Код выхода: 0 — без ошибок, 1 — были ошибки, 2 — tts не готов.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from tilhero_common.internal_auth import HEADER, KeyRing, issue_token, private_from_seed
from tilhero_tts.uz.text import normalize_uz

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CONTENT = (REPO / "services/catalog/migrations/seed/uz",
                   REPO / "services/diagnostics/migrations/seed/uz")
UZ_VOICES = ("uz-UZ", "uz-UZ-m")
MAX_CHARS = 400
ISSUER, AUDIENCE = "telegram-bff", "tts"
PREPARE = "/internal/v1/speech/prepare"
# поля с текстом на изучаемом языке (content.ts, INTERNAL_API §3.4): строки и списки строк
TEXT_FIELDS = frozenset({"en", "example_en", "line_en", "prompt_en", "audio_text_en"})
LIST_FIELDS = frozenset({"examples_en", "options"})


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
    synth_ms: int = 0  # сумма времени синтеза промахов (для оценки следующего прогрева)

    def error(self, code: str) -> None:
        self.errors[code] = self.errors.get(code, 0) + 1


def uzbek(text: Any) -> str | None:
    """Текст для узбекского голоса — как его нормализует tts (канон апострофов, латиница, ≤ 400 знаков)."""
    if not isinstance(text, str):
        return None
    return normalize_uz(text, MAX_CHARS)


def _voices(characters: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in characters if isinstance(characters, list) else []:
        if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("voice") in UZ_VOICES:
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
            text = uzbek(value)
            if text is not None:
                yield text, own if key == "line_en" else voice
        elif key in LIST_FIELDS and isinstance(value, list):
            for v in value:
                text = uzbek(v)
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


def collect(paths: Iterable[Path], *, voice: str = "uz-UZ", all_voices: bool = False,
            speeds: Iterable[str] = ("normal",)) -> list[Item]:
    """Уникальные (нормализованный текст, голос, скорость) в порядке первого появления."""
    seen: dict[Item, None] = {}
    for path in json_files(paths):
        data = json.loads(path.read_text("utf-8"))
        for text, own in walk(data, voice):
            for v in (UZ_VOICES if all_voices else (own,)):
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


def _code(r: httpx.Response) -> str:
    try:
        code = r.json().get("code")
    except ValueError:
        code = None
    return f"{r.status_code} {code}" if code else str(r.status_code)


async def warm(items: list[Item], client: httpx.AsyncClient, tokens: Tokens, *, concurrency: int = 1,
               progress: bool = False, stop_on_full: bool = True) -> Report:
    report = Report(texts=len(items))
    started = time.monotonic()
    queue: asyncio.Queue[Item] = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    full = asyncio.Event()

    async def worker() -> None:
        while not full.is_set():
            try:
                item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                r = await client.post(PREPARE, headers=tokens.header(),
                                      json={"text": item.text, "variant": item.variant, "speed": item.speed})
            except httpx.HTTPError as exc:
                report.error(type(exc).__name__)
                continue
            if r.status_code == 200:
                body = r.json()
                if body.get("cache") == "hit":
                    report.hit += 1
                else:
                    report.miss += 1
                    report.synth_ms += int(body.get("ms") or 0)
            else:
                report.error(_code(r))
                if r.status_code == 507 and stop_on_full:  # хранилище полно — дальше бессмысленно
                    full.set()
            done = report.hit + report.miss + sum(report.errors.values())
            if progress and done % 50 == 0:
                print(f"… {done}/{report.texts}", file=sys.stderr, flush=True)

    await asyncio.gather(*(worker() for _ in range(max(1, concurrency))))
    report.seconds = round(time.monotonic() - started, 1)
    return report


async def voices(client: httpx.AsyncClient) -> dict[str, Any] | str:
    try:
        r = await client.get("/health/voices")
    except httpx.HTTPError as exc:
        return f"tts недоступен: {type(exc).__name__}"
    if r.status_code != 200:
        return f"tts /health/voices ответил {r.status_code}"
    status: dict[str, Any] = r.json()
    return status


async def preflight(client: httpx.AsyncClient) -> str | None:
    """Готов ли tts к прогреву: None — да, иначе причина (выход 2)."""
    status = await voices(client)
    if isinstance(status, str):
        return status
    if status.get("uz") != "ok":
        return (f"узбекский голос tts недоступен (uz: {status.get('uz')}) — TTS_UZ_ENABLED, TTS_UZ_ENGINE, "
                "сервис синтеза, логи tts")
    store = status.get("uz_store") or {}
    if store.get("state") != "ok":
        return f"хранилище озвучки tts недоступно (uz_store: {store.get('state')}) — TTS_UZ_STORE_DIR, том"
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
                    help="каталоги и файлы JSON с узбекским контентом")
    ap.add_argument("--voice", choices=UZ_VOICES, default="uz-UZ", help="голос слов, примеров и заданий")
    ap.add_argument("--all-voices", action="store_true", help="каждый текст обоими голосами")
    ap.add_argument("--speeds", default="normal", help="normal,slow")
    ap.add_argument("--concurrency", type=int, default=1, help="одновременных запросов (по умолчанию 1: очередь "
                                                               "синтеза узбекского делится с учениками)")
    ap.add_argument("--timeout", type=float, default=150.0, help="таймаут запроса, с (очередь + синтез)")
    ap.add_argument("--limit", type=int, default=None, help="не больше N текстов")
    ap.add_argument("--dry-run", action="store_true", help="только посчитать тексты")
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
    print(json.dumps({"texts": len(items), "by_voice": by_voice,
                      "chars": sum(len(i.text) for i in items)}, ensure_ascii=False))
    if args.dry_run or not items:
        return 0
    if not args.url:
        raise SystemExit("нужен --url (или TTS_URL)")
    tokens = Tokens(token=args.token, private_key=args.private_key, secret=args.secret)
    async with httpx.AsyncClient(base_url=args.url, timeout=args.timeout) as client:
        problem = await preflight(client)
        if problem is not None:
            print(problem, file=sys.stderr)
            return 2
        report = await warm(items, client, tokens, concurrency=args.concurrency, progress=True)
        after = await voices(client)
    store = after.get("uz_store") if isinstance(after, dict) else None
    print(json.dumps({"texts": report.texts, "hit": report.hit, "miss": report.miss, "errors": report.errors,
                      "seconds": report.seconds, "synth_ms": report.synth_ms, "store": store}, ensure_ascii=False))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
