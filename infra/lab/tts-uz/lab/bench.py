"""Оркестратор замера: кандидаты по очереди, каждый — в своём процессе (lab.worker).

Следит за процессом: пик RSS (VmHWM из /proc), тайм-аут, код выхода. Процесс убит сигналом 9 — почти всегда нехватка
памяти контейнера (OOM): это пишется на страницу как причина, а следующий кандидат запускается.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from lab import env
from lab.candidates import Candidate, selected
from lab.worker import now

MIB = 1024 * 1024
LOG_TAIL = 60


class Bench:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.candidates: list[Candidate] = selected()
        self.state = "pending"
        self.started_at: str | None = None
        self.finished_at: str | None = None
        self.monitor: dict[str, dict[str, Any]] = {c.name: {"status": "pending"} for c in self.candidates}
        self.log = collections.deque(maxlen=2000)
        self._lock = threading.Lock()

    # ---- журнал ----
    def say(self, line: str) -> None:
        print(line, flush=True)
        with self._lock:
            self.log.append(line)

    def log_text(self) -> str:
        with self._lock:
            return "\n".join(self.log)

    # ---- прогон ----
    def run(self) -> None:
        self.state, self.started_at = "running", now()
        self.say(f"[lab] старт: кандидаты {[c.name for c in self.candidates]}, окружение {json.dumps(env.snapshot())}")
        rerun = os.environ.get("LAB_RERUN", "0") == "1"
        for candidate in self.candidates:
            target = self.out_dir / candidate.name
            previous = self._read_result(candidate.name)
            if previous and previous.get("status") in ("done", "failed") and not rerun:
                self.monitor[candidate.name] = {"status": previous["status"], "reused": True}
                self.say(
                    f"[lab] {candidate.name}: результат прошлого прогона ({previous['status']}), LAB_RERUN=1 — заново"
                )
                continue
            shutil.rmtree(target, ignore_errors=True)
            target.mkdir(parents=True, exist_ok=True)
            self._run_one(candidate, target)
        self.state, self.finished_at = "done", now()
        peak = env.cgroup_memory_peak_bytes()
        self.say(
            "[lab] готово: "
            + json.dumps(
                {
                    name: {k: m.get(k) for k in ("status", "peak_rss_mb", "wall_seconds", "reason")}
                    for name, m in self.monitor.items()
                },
                ensure_ascii=False,
            )
            + (f"; пик памяти контейнера {round(peak / MIB)} МБ" if peak else "")
        )

    def _run_one(self, candidate: Candidate, target: Path) -> None:
        timeout = float(os.environ.get("LAB_TIMEOUT_SECONDS", "5400"))
        threads = env.default_threads()
        child_env = dict(os.environ)
        for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
            child_env.setdefault(key, str(threads))
        cmd = [sys.executable, "-m", "lab.worker", "--candidate", candidate.name, "--out", str(target)]
        monitor: dict[str, Any] = {"status": "running", "started_at": now(), "threads": threads, "log_tail": []}
        self.monitor[candidate.name] = monitor
        self.say(f"[lab] {candidate.name}: запуск ({threads} потоков, тайм-аут {int(timeout)} с)")
        t0 = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            cwd=str(Path(__file__).resolve().parent.parent),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        tail: collections.deque[str] = collections.deque(maxlen=LOG_TAIL)

        def pump() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                tail.append(line)
                self.say(f"[{candidate.name}] {line}")

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        peak = rss = 0
        timed_out = False
        while proc.poll() is None:
            status = env.proc_status(proc.pid)
            rss = status.get("VmRSS", rss)
            peak = max(peak, status.get("VmHWM", 0), rss)
            monitor.update(rss_mb=round(rss / MIB), peak_rss_mb=round(peak / MIB))
            if time.monotonic() - t0 > timeout:
                timed_out = True
                self.say(f"[lab] {candidate.name}: тайм-аут {int(timeout)} с — останавливаю")
                proc.kill()
                break
            time.sleep(0.5)
        code = proc.wait()
        reader.join(timeout=5)
        wall = round(time.monotonic() - t0, 1)
        monitor.update(exit_code=code, wall_seconds=wall, peak_rss_mb=round(peak / MIB), log_tail=list(tail))
        result = self._read_result(candidate.name) or {}
        peak = max(peak, int(result.get("peak_rss_mb") or 0) * MIB)  # быстрый процесс мог закончиться между опросами
        monitor["peak_rss_mb"] = round(peak / MIB)
        status = result.get("status")
        if status == "done":
            monitor["status"] = "done"
        else:
            monitor["status"] = "failed"
            monitor["reason"] = self._reason(code, timed_out, timeout, peak, result)
            self._mark_failed(target, candidate, monitor["reason"], result)
        self.say(
            f"[lab] {candidate.name}: {monitor['status']} за {wall} с, пик RSS {monitor['peak_rss_mb']} МБ"
            + (f", причина: {monitor.get('reason')}" if monitor.get("reason") else "")
        )

    @staticmethod
    def _reason(code: int, timed_out: bool, timeout: float, peak: int, result: dict[str, Any]) -> str:
        if timed_out:
            return f"не уложился в LAB_TIMEOUT_SECONDS={int(timeout)} с"
        if result.get("error"):
            return str(result["error"])
        if code == -signal.SIGKILL or code == 137:
            limit = env.memory_limit_bytes()
            limit_text = f" при лимите {round(limit / MIB)} МБ" if limit else ""
            return f"процесс убит (SIGKILL) — вероятно, не хватило памяти: пик RSS ≈ {round(peak / MIB)} МБ{limit_text}"
        if code < 0:
            return f"процесс завершён сигналом {signal.Signals(-code).name}"
        return f"процесс завершился с кодом {code} до конца прогона"

    def _mark_failed(self, target: Path, candidate: Candidate, reason: str, result: dict[str, Any]) -> None:
        result = {"candidate": candidate.name, **result, "status": "failed", "error": result.get("error") or reason}
        result.setdefault("finished_at", now())
        (target / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))

    def _read_result(self, name: str) -> dict[str, Any] | None:
        path = self.out_dir / name / "result.json"
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    # ---- для страницы ----
    def results(self) -> dict[str, Any]:
        from lab.phrases import PHRASES

        peers = [p.strip().rstrip("/") for p in os.environ.get("LAB_PEERS", "").split(",") if p.strip()]
        return {
            "generated_at": now(),
            "stand": {
                "state": self.state,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "env": env.snapshot(),
                "container_memory_peak_mb": (round(peak / MIB) if (peak := env.cgroup_memory_peak_bytes()) else None),
                "peers": peers,
                "title": os.environ.get("LAB_TITLE", ""),
            },
            "phrases": [{"id": p.id, "text": p.text, "kind": p.kind, "note": p.note} for p in PHRASES],
            "candidates": [
                {
                    **c.info(),
                    "monitor": {k: v for k, v in self.monitor.get(c.name, {}).items()},
                    "result": self._read_result(c.name),
                }
                for c in self.candidates
            ],
        }
