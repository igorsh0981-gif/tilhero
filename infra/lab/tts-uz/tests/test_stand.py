"""Стенд целиком на заглушке-тоне: прогон, файлы, страница, сбой кандидата не валит остальных."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from lab.bench import Bench
from lab.serve import make_handler, make_server


@pytest.fixture
def stand_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LAB_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("LAB_TONE_LOAD_SECONDS", "0")
    monkeypatch.setenv("LAB_TONE_RTF", "0")
    monkeypatch.setenv("LAB_THREADS", "1")
    monkeypatch.delenv("LAB_TONE_FAIL", raising=False)
    monkeypatch.delenv("LAB_RERUN", raising=False)
    return tmp_path / "out"


def run_bench(out: Path) -> Bench:
    out.mkdir(parents=True, exist_ok=True)
    bench = Bench(out)
    bench.run()
    return bench


def test_tone_run_writes_audio_and_metrics(stand_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_CANDIDATES", "tone")
    bench = run_bench(stand_env)
    data = bench.results()
    assert data["stand"]["state"] == "done"
    [cand] = data["candidates"]
    result = cand["result"]
    assert result["status"] == "done", result
    assert result["summary"]["ok"] == 12 and result["summary"]["failed"] == 0
    assert result["load_seconds"] >= 0 and result["peak_rss_mb"] > 0
    assert result["warmup"]["audio_seconds"] > 0
    for phrase in result["phrases"]:
        assert (stand_env / "tone" / "audio" / phrase["wav"]).stat().st_size > 1000
        assert (stand_env / "tone" / "audio" / phrase["mp3"]).stat().st_size > 100
        assert phrase["rtf"] is not None and phrase["audio_seconds"] > 0
    assert cand["monitor"]["status"] == "done"


def test_failed_candidate_does_not_stop_others(stand_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_CANDIDATES", "navoiy,tone")
    monkeypatch.setenv("LAB_TONE_FAIL", "Gʻisht")
    bench = run_bench(stand_env)
    navoiy, tone = bench.results()["candidates"]
    assert navoiy["result"]["status"] == "failed"
    assert "не найден" in navoiy["result"]["error"]
    assert navoiy["monitor"]["status"] == "failed"
    assert tone["result"]["status"] == "done"
    failed = [p for p in tone["result"]["phrases"] if p["status"] == "failed"]
    assert [p["id"] for p in failed] == ["p04"]
    assert tone["result"]["summary"]["ok"] == 11


def test_fetch_failure_marker_is_reported(stand_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LAB_CANDIDATES", "speecht5-uz")
    model_dir = tmp_path / "models" / "speecht5-uz"
    model_dir.mkdir(parents=True)
    (model_dir / "speecht5-uz.FETCH_FAILED.txt").write_text("Beehzod/Uzbek_tts_model@x: HTTPError 404")
    [cand] = run_bench(stand_env).results()["candidates"]
    assert cand["result"]["status"] == "failed"
    assert "HTTPError 404" in cand["result"]["error"]


def test_load_failure_and_reuse(stand_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_CANDIDATES", "tone")
    monkeypatch.setenv("LAB_TONE_FAIL", "load")
    [cand] = run_bench(stand_env).results()["candidates"]
    assert cand["result"]["status"] == "failed" and "LAB_TONE_FAIL=load" in cand["result"]["error"]
    monkeypatch.delenv("LAB_TONE_FAIL")
    [again] = run_bench(stand_env).results()["candidates"]
    assert again["monitor"].get("reused") is True  # без LAB_RERUN=1 прошлый результат не перезапускается
    monkeypatch.setenv("LAB_RERUN", "1")
    [rerun] = run_bench(stand_env).results()["candidates"]
    assert rerun["result"]["status"] == "done"


@pytest.fixture
def server(stand_env: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("LAB_CANDIDATES", "tone")
    monkeypatch.setenv("LAB_PEERS", "https://peer.example/ , ")
    bench = run_bench(stand_env)
    httpd = make_server(0, make_handler(bench))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url: str) -> tuple[int, dict[str, str], bytes]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 — локальный тестовый сервер
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def test_http_endpoints(server: str) -> None:
    status, headers, body = get(server + "/")
    assert status == 200 and b"<title>" in body and headers["Content-Type"].startswith("text/html")
    status, headers, body = get(server + "/results.json")
    data = json.loads(body)
    assert status == 200 and headers["Access-Control-Allow-Origin"] == "*"
    assert data["stand"]["peers"] == ["https://peer.example"]
    assert data["candidates"][0]["result"]["status"] == "done"
    assert len(data["phrases"]) == 12
    status, headers, body = get(server + "/audio/tone/p01.mp3")
    assert status == 200 and headers["Content-Type"] == "audio/mpeg" and len(body) > 100
    status, _, _ = get(server + "/audio/tone/p01.wav")
    assert status == 200
    assert get(server + "/audio/tone/..%2F..%2Fetc%2Fpasswd")[0] == 400
    assert get(server + "/audio/../result.json")[0] in (400, 404)
    assert get(server + "/audio/tone/p99.mp3")[0] == 404
    status, _, body = get(server + "/health")
    assert status == 200 and json.loads(body)["ok"] is True
    status, _, body = get(server + "/log")
    assert status == 200 and "tone" in body.decode()


def test_reference_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from lab.runners.base import reference_from_env

    monkeypatch.delenv("NAVOIY_REF_URL", raising=False)
    monkeypatch.delenv("NAVOIY_REF_WAV", raising=False)
    assert reference_from_env("NAVOIY") is None
    monkeypatch.setenv("NAVOIY_REF_WAV", str(tmp_path / "voice.wav"))
    assert reference_from_env("NAVOIY") == tmp_path / "voice.wav"
    monkeypatch.setenv("NAVOIY_REF_URL", "http://example.com/voice.wav")
    with pytest.raises(ValueError, match="https"):
        reference_from_env("NAVOIY")


def test_selfcheck_yaml_and_deep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab import selfcheck

    conf = tmp_path / "model.yaml"
    conf.write_text("a: !new:collections.OrderedDict\nb: !name:json.dumps\nc: !new:nowhere_module_x.Thing\n")
    used, refs, errors = selfcheck.yaml_references([tmp_path / "missing.yaml", conf])
    assert used == conf and refs == ["collections.OrderedDict", "json.dumps", "nowhere_module_x.Thing"]
    assert errors == ["yaml nowhere_module_x.Thing: не найдено"]
    count, walk_errors = selfcheck.walk_modules(("lab",), ("lab.runners",))
    assert count >= 8 and walk_errors == []
    monkeypatch.setenv("LAB_TONE_LOAD_SECONDS", "0")
    monkeypatch.setenv("LAB_TONE_RTF", "0")
    monkeypatch.delenv("LAB_TONE_FAIL", raising=False)
    report = selfcheck.check("tone", with_deep=True)
    assert report["errors"] == [] and report["deep"]["audio_seconds"] > 0.2
    monkeypatch.setenv("LAB_TONE_FAIL", "load")
    report = selfcheck.check("tone", with_deep=True)
    assert report["errors"] and report["errors"][0].startswith("deep: RuntimeError")
    assert selfcheck.main(["--deep", "tone"]) == 1
