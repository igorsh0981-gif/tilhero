"""Прогон одного кандидата в отдельном процессе: python -m lab.worker --candidate <имя> --out <каталог>.

Отдельный процесс — чтобы сбой или нехватка памяти одной модели не валили стенд, и чтобы пик RSS мерился
для модели, а не для сервера. Итог — <каталог>/result.json (переписывается после каждой фразы) и строки
`LAB {...}` в stdout (их видно в логах Railway).
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import statistics
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab import env
from lab.audio import stats, to_mono_float, write_mp3, write_wav
from lab.candidates import CANDIDATES
from lab.phrases import PHRASES, WARMUP_TEXT
from lab.textnorm import describe_chars, oov_chars

MIB = 1024 * 1024


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def emit(event: str, **data: Any) -> None:
    print("LAB " + json.dumps({"event": event, **data}, ensure_ascii=False), flush=True)


def write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def read_manifests(model_dir: Path) -> list[dict[str, Any]]:
    manifests = []
    for path in sorted(model_dir.glob("*MANIFEST.json")):
        try:
            manifests.append(json.loads(path.read_text()))
        except (OSError, ValueError) as exc:
            manifests.append({"file": path.name, "error": str(exc)})
    return manifests


def fetch_failure(model_dir: Path) -> str | None:
    markers = sorted(model_dir.glob("*FETCH_FAILED.txt"))
    if not markers:
        return None
    return "; ".join(f"{m.name}: {m.read_text().strip()[:600]}" for m in markers)


def summarize(phrases: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [p for p in phrases if p.get("status") == "ok"]
    rtfs = [p["rtf"] for p in ok if p.get("rtf") is not None]
    synth = sum(p["synth_seconds"] for p in ok)
    audio = sum(p["audio_seconds"] for p in ok)
    cpu = sum(p.get("cpu_seconds", 0.0) for p in ok)
    return {
        "ok": len(ok),
        "failed": len([p for p in phrases if p.get("status") == "failed"]),
        "rtf_mean": round(statistics.fmean(rtfs), 3) if rtfs else None,
        "rtf_median": round(statistics.median(rtfs), 3) if rtfs else None,
        "rtf_max": round(max(rtfs), 3) if rtfs else None,
        "rtf_total": round(synth / audio, 3) if audio else None,
        "synth_total_seconds": round(synth, 2),
        "audio_total_seconds": round(audio, 2),
        "cpu_utilization": round(cpu / synth, 2) if synth else None,
        "word_synth_seconds_max": max((p["synth_seconds"] for p in ok if p["kind"] == "word"), default=None),
        "sentence_synth_seconds_max": max(
            (p["synth_seconds"] for p in ok if p["kind"] in ("sentence", "question", "number")), default=None
        ),
    }


def run(candidate_name: str, out_dir: Path) -> int:
    candidate = CANDIDATES[candidate_name]
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "result.json"
    threads = env.default_threads()
    seed = int(os.environ.get("LAB_SEED", "20261205"))
    result: dict[str, Any] = {
        "candidate": candidate.name,
        "status": "loading",
        "started_at": now(),
        "threads": threads,
        "seed": seed,
        "env": env.snapshot(),
        "fetch": read_manifests(candidate.model_dir),
        "fetch_warnings": [m.read_text().strip()[:600] for m in sorted(candidate.model_dir.glob("*FETCH_WARNING.txt"))],
        "phrases": [],
    }
    write_json(result_path, result)
    emit("start", candidate=candidate.name, threads=threads)

    failure = None
    if candidate.name != "tone":
        failure = fetch_failure(candidate.model_dir)
        if failure is None and not candidate.model_dir.is_dir():
            failure = f"каталог {candidate.model_dir} не найден (образ собран без этого кандидата?)"
    if failure:
        result.update(status="failed", error=f"веса не скачаны при сборке: {failure}", finished_at=now())
        write_json(result_path, result)
        emit("failed", candidate=candidate.name, error=result["error"])
        return 3

    module_name, _, class_name = candidate.runner.partition(":")
    t0 = time.perf_counter()
    try:
        runner_cls = getattr(importlib.import_module(module_name), class_name)
        runner = runner_cls(candidate, threads)
        info = runner.load()
    except BaseException as exc:  # любой сбой загрузки: причина на страницу, стенд живёт
        result.update(
            status="failed",
            error=f"{type(exc).__name__}: {exc}"[:2000],
            traceback=traceback.format_exc()[-6000:],
            load_seconds=round(time.perf_counter() - t0, 2),
            peak_rss_mb=round(env.peak_rss_bytes() / MIB),
            finished_at=now(),
        )
        write_json(result_path, result)
        emit("failed", candidate=candidate.name, stage="load", error=result["error"])
        return 2

    result.update(
        status="running",
        load_seconds=round(time.perf_counter() - t0, 2),
        rss_after_load_mb=round(env.rss_bytes() / MIB),
        peak_rss_after_load_mb=round(env.peak_rss_bytes() / MIB),
        sample_rate=runner.sample_rate,
        runner=info,
    )
    normalized = {p.id: runner.normalize(p.text) for p in PHRASES}
    if runner.known_char("a") is not None:  # модель умеет сказать, какие символы знает
        missing = oov_chars(normalized.values(), lambda ch: bool(runner.known_char(ch)))
        result["oov_chars"] = describe_chars(missing)
    write_json(result_path, result)
    emit(
        "loaded",
        candidate=candidate.name,
        load_seconds=result["load_seconds"],
        rss_after_load_mb=result["rss_after_load_mb"],
        oov=result.get("oov_chars"),
        info=info,
    )

    try:
        runner.seed(seed)
        w0, c0 = time.perf_counter(), time.process_time()
        warm = to_mono_float(runner.synth(runner.normalize(WARMUP_TEXT)))
        result["warmup"] = {
            "text": WARMUP_TEXT,
            "synth_seconds": round(time.perf_counter() - w0, 3),
            "cpu_seconds": round(time.process_time() - c0, 3),
            **stats(warm, runner.sample_rate),
        }
    except Exception as exc:
        result["warmup"] = {"text": WARMUP_TEXT, "error": f"{type(exc).__name__}: {exc}"[:500]}
    emit("warmup", candidate=candidate.name, **result["warmup"])

    for index, phrase in enumerate(PHRASES):
        text = normalized[phrase.id]
        entry: dict[str, Any] = {"id": phrase.id, "kind": phrase.kind, "text": phrase.text, "normalized": text}
        try:
            runner.seed(seed + index)
            s0, c0 = time.perf_counter(), time.process_time()
            audio = to_mono_float(runner.synth(text))
            synth_seconds = time.perf_counter() - s0
            cpu_seconds = time.process_time() - c0
            info_audio = stats(audio, runner.sample_rate)
            wav_name, mp3_name = f"{phrase.id}.wav", f"{phrase.id}.mp3"
            write_wav(audio_dir / wav_name, audio, runner.sample_rate)
            has_mp3 = write_mp3(audio_dir / mp3_name, audio, runner.sample_rate)
            entry.update(
                status="ok",
                synth_seconds=round(synth_seconds, 3),
                cpu_seconds=round(cpu_seconds, 3),
                rtf=round(synth_seconds / info_audio["audio_seconds"], 3) if info_audio["audio_seconds"] else None,
                wav=wav_name,
                mp3=mp3_name if has_mp3 else None,
                **info_audio,
            )
        except Exception as exc:  # сбой фразы не останавливает остальные
            entry.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:1000])
            traceback.print_exc()
        entry["rss_mb"] = round(env.rss_bytes() / MIB)
        result["phrases"].append(entry)
        result["summary"] = summarize(result["phrases"])
        write_json(result_path, result)
        emit("phrase", candidate=candidate.name, **{k: v for k, v in entry.items() if k not in ("wav", "mp3")})

    result.update(
        status="done",
        finished_at=now(),
        peak_rss_mb=round(env.peak_rss_bytes() / MIB),
        summary=summarize(result["phrases"]),
    )
    write_json(result_path, result)
    emit(
        "done",
        candidate=candidate.name,
        load_seconds=result["load_seconds"],
        peak_rss_mb=result["peak_rss_mb"],
        **result["summary"],
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, choices=sorted(CANDIDATES))
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    sys.exit(run(args.candidate, args.out))


if __name__ == "__main__":
    main()
