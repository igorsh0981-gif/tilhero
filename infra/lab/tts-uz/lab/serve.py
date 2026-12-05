"""HTTP-сервер стенда: python -m lab.serve (порт — PORT, по умолчанию 8080).

GET /               — страница: модель → фраза → плеер + цифры; сравнение по фразам (в т. ч. со стендами LAB_PEERS)
GET /results.json   — все замеры (CORS открыт: страница одного стенда показывает и соседние)
GET /audio/<кандидат>/<файл>  — WAV / MP3
GET /log            — хвост общего лога (то же, что в логах Railway)
GET /health         — 200, пока процесс жив (healthcheck Railway); замер идёт в фоне
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from lab.bench import Bench

STATIC = Path(__file__).resolve().parent / "static"
SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


def make_handler(bench: Bench) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "tilhero-tts-lab"

        def log_message(self, format: str, *args: object) -> None:
            if os.environ.get("LAB_ACCESS_LOG") == "1":
                super().log_message(format, *args)

        def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/results.json":
                body = json.dumps(bench.results(), ensure_ascii=False).encode()
                self._send(200, body, "application/json; charset=utf-8")
            elif path == "/health":
                body = json.dumps({"ok": True, "state": bench.state}).encode()
                self._send(200, body, "application/json")
            elif path == "/log":
                self._send(200, bench.log_text().encode(), "text/plain; charset=utf-8")
            elif path.startswith("/audio/"):
                self._audio(path)
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")

        def _audio(self, path: str) -> None:
            parts = path.split("/")
            if len(parts) != 4 or not all(SAFE_NAME.match(p) for p in parts[2:]):
                self._send(400, b"bad path", "text/plain; charset=utf-8")
                return
            file = bench.out_dir / parts[2] / "audio" / parts[3]
            if not file.is_file():
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            self._send(200, file.read_bytes(), content_type, cache="public, max-age=3600")

    return Handler


class DualStackServer(ThreadingHTTPServer):
    """Слушает :: с IPv4 (как сервисы TilHero): healthcheck Railway — IPv4, приватная сеть — IPv6."""

    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def make_server(port: int, handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    """Dual-stack (::), а где IPv6 нет — IPv4."""
    try:
        return DualStackServer(("::", port), handler)
    except OSError:
        return ThreadingHTTPServer(("0.0.0.0", port), handler)  # noqa: S104 — сервис в контейнере


def main() -> None:
    out_dir = Path(os.environ.get("LAB_OUT_DIR", "/tmp/lab-out"))  # noqa: S108 — временный стенд
    out_dir.mkdir(parents=True, exist_ok=True)
    bench = Bench(out_dir)
    port = int(os.environ.get("PORT", "8080"))
    server = make_server(port, make_handler(bench))
    bench.say(f"[lab] страница на порту {port}, результаты в {out_dir}")
    if os.environ.get("LAB_BENCH", "1") != "0":
        threading.Thread(target=bench.run, name="bench", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
