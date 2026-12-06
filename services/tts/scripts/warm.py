#!/usr/bin/env python3
"""Прогрев озвучки контента по языку (спринт 11, INTERNAL_API §6.3): `--lang zh` — `warm_zh.py` (кеш Redis через
`/internal/v1/speech`, флаги прежние), `--lang uz` — `warm_uz.py` (постоянное хранилище через
`/internal/v1/speech/prepare`). Остальные аргументы передаются скрипту языка как есть:

    uv run --offline python services/tts/scripts/warm.py --lang uz --dry-run
    railway run --service telegram-bff -- uv run --offline python services/tts/scripts/warm.py --lang uz \\
        --url http://tts.railway.internal:8115 --concurrency 1
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPTS = {"zh": "warm_zh.py", "uz": "warm_uz.py"}


def load(lang: str) -> ModuleType:
    path = Path(__file__).resolve().with_name(SCRIPTS[lang])
    spec = importlib.util.spec_from_file_location(f"tts_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 add_help=False)
    ap.add_argument("--lang", choices=sorted(SCRIPTS), required=True)
    args, rest = ap.parse_known_args(argv)
    code: int = asyncio.run(load(args.lang).main(rest))
    return code


if __name__ == "__main__":
    sys.exit(main())
