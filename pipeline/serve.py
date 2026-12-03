#!/usr/bin/env python3
"""Serve the phone app from this Mac, and save puzzle answers to data/attempts.json.

    python pipeline/serve.py            # http://<your-mac>.local:8765 on your home Wi-Fi
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
ATTEMPTS = ROOT / "data" / "attempts.json"
LOCK = threading.Lock()
FIELDS = ("id", "date", "ok", "ts", "motif", "side", "src", "mode", "tried", "age")


def load() -> dict:
    try:
        return json.loads(ATTEMPTS.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(d: dict) -> None:
    ATTEMPTS.parent.mkdir(exist_ok=True)
    tmp = ATTEMPTS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d))
    os.replace(tmp, ATTEMPTS)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(APP), **k)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store" if self.path.startswith(("/data", "/api")) else "no-cache")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/attempts":
            with LOCK:
                return self._json(load())
        return super().do_GET()

    def do_POST(self):
        if self.path != "/api/attempt":
            return self.send_error(404)
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 4000:
            return self.send_error(413)
        try:
            rec = json.loads(self.rfile.read(n))
            assert isinstance(rec.get("id"), str) and isinstance(rec.get("date"), str) and isinstance(rec.get("ok"), bool)
        except Exception:
            return self.send_error(400)
        with LOCK:
            d = load()
            d.setdefault(rec["id"], []).append({k: rec[k] for k in FIELDS if k in rec})
            save(d)
        self._json({"saved": True})

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass


def phone_url(port: int) -> list:
    urls = []
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=3).stdout.strip()
        if name:
            urls.append(f"http://{name}.local:{port}")
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        urls.append(f"http://{s.getsockname()[0]}:{port}")
        s.close()
    except Exception:
        pass
    return urls or [f"http://localhost:{port}"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from your phone on the same Wi-Fi")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    urls = phone_url(a.port)
    print("Chess Coach is running. On your phone (same Wi-Fi), open:")
    for u in urls:
        print("  ", u)
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(urls[0])
        q.print_ascii(invert=True)
        print("Scan the code with your phone camera, then Share > Add to Home Screen.")
    except ImportError:
        pass
    srv.serve_forever()


if __name__ == "__main__":
    main()
