#!/usr/bin/env python3
"""Список текстов автопрогрева узбекского (релиз 11.1): `services/tts/data/uz_texts.json` из сида узбекского курса
(`services/catalog/migrations/seed/uz/**`) и банка диагностики (`services/diagnostics/migrations/seed/uz/**`) — тем
же сбором, что `warm_uz.py` (`collect`): слова, примеры, задания, реплики сценариев (голосом персонажа: `uz-UZ` /
`uz-UZ-m`), образцы ответов, наборы, аудирование; остальное — голосом `uz-UZ`; скорость — в настройке tts
(`TTS_UZ_WARM_SPEEDS`), не в файле. Тексты — после канона апострофов, без повторов, в порядке сида.

Файл генерируется — руками не править. Сид поменяли — перегенерировать (иначе тест
`services/tts/tests/test_tts_uz_autowarm.py::test_texts_file_matches_seed` в CI упадёт):

    uv run --offline python services/tts/scripts/gen_uz_texts.py           # записать
    uv run --offline python services/tts/scripts/gen_uz_texts.py --check   # 1 — файл отстал от сида
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "data" / "uz_texts.json"
COMMENT = ("Генерируется services/tts/scripts/gen_uz_texts.py из сида catalog/diagnostics seed/uz — не править. "
           "Автопрогрев tts (TTS_UZ_AUTOWARM): [текст в каноне апострофов, голос].")


def _warm_uz() -> ModuleType:
    path = HERE / "warm_uz.py"
    spec = importlib.util.spec_from_file_location("tts_gen_warm_uz", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def build() -> str:
    warm = _warm_uz()
    items = warm.collect(warm.DEFAULT_CONTENT)
    repo = warm.REPO
    sources = [str(p.relative_to(repo)) for p in warm.DEFAULT_CONTENT]
    by_voice: dict[str, int] = {}
    for item in items:
        by_voice[item.variant] = by_voice.get(item.variant, 0) + 1
    head = {"comment": COMMENT, "sources": sources, "count": len(items), "by_voice": by_voice,
            "chars": sum(len(i.text) for i in items)}
    lines = [json.dumps([i.text, i.variant], ensure_ascii=False) for i in items]
    body = json.dumps(head, ensure_ascii=False, indent=1)[:-2]  # без закрывающей скобки — дописываем items
    return body + ',\n "items": [\n  ' + ",\n  ".join(lines) + "\n ]\n}\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="только сверить файл с сидом (1 — отстал)")
    args = ap.parse_args(argv)
    text = build()
    if args.check:
        same = OUT.exists() and OUT.read_text("utf-8") == text
        print("uz_texts.json: " + ("актуален" if same else "отстал от сида — перегенерируйте"))
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, "utf-8")
    head = json.loads(text)
    print(f"{OUT}: {head['count']} текстов, {head['chars']} знаков, голоса {head['by_voice']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
