"""Постоянное хранилище озвученного звука (спринт 11, INTERNAL_API §6.2, уточнение 5): узбекские фразы контента
синтезирует тяжёлая модель, поэтому заранее озвученный звук (прогрев, `POST /internal/v1/speech/prepare`) хранится
на томе Railway без срока жизни, а Redis остаётся горячим кешем (TTL 30 дней, вытеснение).

Раскладка: `<TTS_UZ_STORE_DIR>/<модель>/<голос>/<скорость>/<sha256[:2]>/<sha256>.mp3` — ключ = голос + скорость +
нормализованный текст + модель (версия движка), как ключ Redis: смена модели или голоса — новый каталог, звук прежней
модели не отдаётся. Запись атомарна: временный файл в том же каталоге → fsync → rename (читатель видит либо весь
файл, либо ничего; сбой посреди записи оставляет только `*.tmp`, их уборка — при старте). Лимит объёма —
`TTS_UZ_STORE_MAX_MB`: запись сверх лимита — `StoreFull` (507 STORE_FULL у prepare). Счётчики (файлы, байты) —
подсчёт при открытии и учёт записей; текстов в хранилище нет (только sha256).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Final, Literal

log = logging.getLogger("tilhero.tts.store")

StoreState = Literal["ok", "off", "error"]
_SAFE: Final = re.compile(r"[^A-Za-z0-9._-]")
_DIGEST: Final = re.compile(r"^[0-9a-f]{64}$")
SPEEDS: Final = frozenset({"normal", "slow"})
SUFFIX: Final = ".mp3"


class StoreFull(RuntimeError):
    """Запись превысила бы TTS_UZ_STORE_MAX_MB — 507 STORE_FULL."""


class StoreUnavailable(RuntimeError):
    """Хранилища нет (TTS_UZ_STORE_DIR не задан) или каталог недоступен для записи."""


def _part(value: str) -> str:
    """Часть пути из голоса или модели: только [A-Za-z0-9._-] (идентификаторы и так ограничены настройками)."""
    safe = _SAFE.sub("_", value).strip(".") or "_"
    return safe[:64]


class AudioStore:
    def __init__(self, root: str | None, max_mb: int) -> None:
        self.root = Path(root) if root else None
        self.max_bytes = max_mb * 1024 * 1024
        self.state: StoreState = "off" if self.root is None else "error"
        self.files = 0
        self.bytes = 0
        self._lock = threading.Lock()

    # ---------- жизненный цикл (при старте, в потоке)

    def open(self) -> None:
        """Каталог создаётся, проверяется запись, считаются файлы; недописанные `*.tmp` удаляются. Сбой — state error
        (озвучка работает без хранилища: Redis и живой синтез)."""
        if self.root is None:
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / f".probe-{uuid.uuid4().hex}"
            probe.write_bytes(b"ok")
            probe.unlink()
            files = size = 0
            for path in self.root.rglob("*"):
                if not path.is_file():
                    continue
                if path.name.endswith(".tmp"):
                    path.unlink(missing_ok=True)
                elif path.suffix == SUFFIX:
                    files += 1
                    size += path.stat().st_size
            with self._lock:
                self.files, self.bytes = files, size
            self.state = "ok"
            log.info("tts store opened", extra={"files": files, "bytes": size})
        except OSError as exc:
            self.state = "error"
            log.error("tts store unavailable", extra={"error_type": type(exc).__name__})

    # ---------- ключ → путь

    def path(self, voice_key: str, speed: str, digest: str) -> Path:
        if self.root is None:
            raise StoreUnavailable("store is off")
        if speed not in SPEEDS or not _DIGEST.match(digest):
            raise ValueError("bad store key")
        parts = [_part(p) for p in voice_key.split(":")]
        return self.root.joinpath(*parts, speed, digest[:2], digest + SUFFIX)

    # ---------- чтение и запись (файловый ввод-вывод — вызывать через asyncio.to_thread)

    def get(self, voice_key: str, speed: str, digest: str) -> bytes | None:
        if self.state != "ok":
            return None
        try:
            return self.path(voice_key, speed, digest).read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:  # том недоступен — как промах: Redis или живой синтез
            log.warning("tts store read failed", extra={"error_type": type(exc).__name__})
            return None

    def has(self, voice_key: str, speed: str, digest: str) -> bool:
        return self.state == "ok" and self.path(voice_key, speed, digest).is_file()

    def put(self, voice_key: str, speed: str, digest: str, data: bytes) -> bool:
        """Атомарная запись; True — файл новый, False — уже был. StoreFull — сверх лимита, StoreUnavailable — нет
        хранилища."""
        if self.state != "ok":
            raise StoreUnavailable(f"store is {self.state}")
        if not data:
            raise ValueError("empty audio")
        target = self.path(voice_key, speed, digest)
        if target.is_file():
            return False
        with self._lock:
            if self.bytes + len(data) > self.max_bytes:
                raise StoreFull(f"{self.bytes + len(data)} > {self.max_bytes}")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{digest}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        with self._lock:
            self.files += 1
            self.bytes += len(data)
        return True

    def full(self) -> bool:
        with self._lock:
            return self.bytes >= self.max_bytes

    def status(self, model: str) -> dict[str, object]:
        """Для /health/voices: состояние, число файлов и объём (без текстов), модель ключа."""
        with self._lock:
            return {"state": self.state, "files": self.files, "bytes": self.bytes, "model": model}
