"""Окружение замера: CPU и память контейнера (лимиты cgroup), версии. Railway показывает процессу ядра хоста, а
лимит vCPU задаёт квотой cgroup — без поправки torch запустит потоков больше, чем есть ядер, и замер исказится."""

from __future__ import annotations

import math
import os
import platform
import resource
from pathlib import Path


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def cgroup_cpus() -> float | None:
    """Квота CPU контейнера (cgroup v2 cpu.max или v1 cfs_quota/cfs_period); None — без квоты."""
    v2 = _read("/sys/fs/cgroup/cpu.max")
    if v2:
        quota, _, period = v2.partition(" ")
        if quota != "max" and period:
            return int(quota) / int(period)
        return None
    quota_v1, period_v1 = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"), _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    if quota_v1 and period_v1 and int(quota_v1) > 0:
        return int(quota_v1) / int(period_v1)
    return None


def visible_cpus() -> int:
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def default_threads() -> int:
    """LAB_THREADS, иначе min(видимые ядра, квота cgroup с округлением вверх)."""
    env = os.environ.get("LAB_THREADS", "").strip()
    if env:
        return max(1, int(env))
    cpus = visible_cpus()
    quota = cgroup_cpus()
    if quota:
        cpus = min(cpus, max(1, math.ceil(quota)))
    return cpus


def memory_limit_bytes() -> int | None:
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        raw = _read(path)
        if raw and raw != "max" and int(raw) < 1 << 60:
            return int(raw)
    return None


def memory_total_bytes() -> int | None:
    raw = _read("/proc/meminfo")
    if not raw:
        return None
    for line in raw.splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    return None


def cgroup_memory_peak_bytes() -> int | None:
    raw = _read("/sys/fs/cgroup/memory.peak")
    return int(raw) if raw and raw.isdigit() else None


def cpu_model() -> str | None:
    raw = _read("/proc/cpuinfo")
    if not raw:
        return platform.processor() or None
    model, flags = None, ""
    for line in raw.splitlines():
        if model is None and line.startswith("model name"):
            model = line.split(":", 1)[1].strip()
        if not flags and line.startswith("flags"):
            flags = line
    extras = [f for f in ("avx2", "avx512f", "avx512_vnni", "amx_tile") if f" {f}" in flags]
    return f"{model} [{' '.join(extras)}]" if model and extras else model


def proc_status(pid: int | str = "self") -> dict[str, int]:
    """VmRSS / VmHWM процесса в байтах (VmHWM — пик RSS)."""
    out: dict[str, int] = {}
    raw = _read(f"/proc/{pid}/status")
    if raw:
        for line in raw.splitlines():
            key, _, value = line.partition(":")
            if key in ("VmRSS", "VmHWM"):
                out[key] = int(value.split()[0]) * 1024
    return out


def peak_rss_bytes() -> int:
    """Пик RSS текущего процесса: VmHWM, иначе ru_maxrss (КиБ в Linux)."""
    status = proc_status()
    if "VmHWM" in status:
        return status["VmHWM"]
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


def rss_bytes() -> int:
    return proc_status().get("VmRSS", 0)


def snapshot() -> dict[str, object]:
    mib = 1024 * 1024
    limit, total = memory_limit_bytes(), memory_total_bytes()
    return {
        "python": platform.python_version(),
        "cpu_model": cpu_model(),
        "cpus_visible": visible_cpus(),
        "cpus_cgroup_quota": cgroup_cpus(),
        "threads": default_threads(),
        "memory_limit_mb": round(limit / mib) if limit else None,
        "memory_total_mb": round(total / mib) if total else None,
        "railway_region": os.environ.get("RAILWAY_REPLICA_REGION") or os.environ.get("RAILWAY_REGION"),
        "railway_service": os.environ.get("RAILWAY_SERVICE_NAME"),
        "git_commit": os.environ.get("RAILWAY_GIT_COMMIT_SHA") or os.environ.get("LAB_GIT_COMMIT"),
    }
