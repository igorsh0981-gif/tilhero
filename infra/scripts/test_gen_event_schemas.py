"""Каталог событий генератора совпадает со схемами в packages/contracts/events (CI дополнительно делает git diff)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVENTS = HERE.parents[1] / "packages" / "contracts" / "events"


def _catalog() -> dict:
    spec = importlib.util.spec_from_file_location("gen_event_schemas", HERE / "gen_event_schemas.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.CATALOG


def test_catalog_names_and_files_match():
    catalog = _catalog()
    assert all(re.fullmatch(r"[a-z_]+(\.[a-z_]+)+\.v\d+", name) for name in catalog), sorted(catalog)
    on_disk = {p.name.removesuffix(".schema.json") for p in EVENTS.glob("*.schema.json")} - {"envelope"}
    assert on_disk == set(catalog)


def test_required_fields_are_declared():
    for name in _catalog():
        schema = json.loads((EVENTS / f"{name}.schema.json").read_text(encoding="utf-8"))
        payload = schema["properties"]["payload"] if "payload" in schema.get("properties", {}) else schema
        props = set(payload.get("properties", {}))
        assert set(payload.get("required", [])) <= props, name


def test_internal_keys_cover_every_service():
    """QA D-01: ключи внутреннего JWT — для каждого сервиса с каталогом в services/ и apps/telegram-bot-gateway."""
    spec = importlib.util.spec_from_file_location("gen_internal_keys", HERE / "gen_internal_keys.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    root = HERE.parents[1]
    services = {p.name for p in (root / "services").iterdir() if (p / "Dockerfile").exists()}
    services |= {"telegram-bot-gateway"}
    assert set(mod.SERVICES) == services


def _webp_size(path: Path) -> tuple[int, int]:
    """Ширина и высота WebP (VP8 lossy, VP8L lossless, VP8X extended) по заголовку — без сторонних библиотек."""
    b = path.read_bytes()[:30]
    assert b[:4] == b"RIFF" and b[8:12] == b"WEBP", path
    chunk = b[12:16]
    if chunk == b"VP8 ":
        assert b[23:26] == b"\x9d\x01\x2a", path
        return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF
    if chunk == b"VP8L":
        bits = int.from_bytes(b[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    assert chunk == b"VP8X", path
    return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1


def test_release_notes_sprint8_moved_from_planned():
    """Спринт 8: заготовка потока 0 (`planned`) перенесена потоком I в основные списки release-notes.json вместе с
    файлами иллюстраций (WebP 16:9 1200×675 в apps/telegram-miniapp/public/whatsnew/) и списками клиентов; блока
    `planned` больше нет (клиенты сверяют основные списки целиком)."""
    root = HERE.parents[1]
    cat = json.loads((root / "packages" / "contracts" / "release-notes.json").read_text(encoding="utf-8"))
    assert "planned" not in cat
    assert {"subscription", "til_shop"} <= set(cat["routes"]) and len(set(cat["routes"])) == len(cat["routes"])
    ill = {i["key"]: (i["width"], i["height"]) for i in cat["illustrations"]}
    for key in ("s8-plus", "s8-plus-kids"):
        assert re.fullmatch(cat["limits"]["illustration_pattern"], key)
        assert ill.get(key) == (1200, 675), key
        assert _webp_size(root / "apps" / "telegram-miniapp" / "public" / "whatsnew" / f"{key}.webp") == (1200, 675)
