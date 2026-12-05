"""Тесты стенда: python -m pytest infra/lab/tts-uz/tests (нужны numpy и lameenc; torch — только для test_runners)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
