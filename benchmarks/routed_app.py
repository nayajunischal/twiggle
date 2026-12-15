#!/usr/bin/env python3
"""Local fixture: one settings loader for a probe and an application unaware of Twiggle."""

import json
import os
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def settings():
    return {"APP_HOST": os.getenv("APP_HOST", "127.0.0.1"), "APP_PORT": str(int(os.getenv("APP_PORT", "8000"))),
            "APP_DB": os.getenv("APP_DB", "developer.db"), "APP_CACHE_DIR": os.getenv("APP_CACHE_DIR", ".cache"),
            "APP_PORT_FILE": os.getenv("APP_PORT_FILE", "port"), "JOBS_NAMESPACE": os.getenv("JOBS_NAMESPACE", "shared")}


def serve(config):
    cache = Path(config["APP_CACHE_DIR"]) / "latest"
    namespace = config["JOBS_NAMESPACE"]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            rows = db.execute("SELECT name FROM jobs WHERE namespace = ?", (namespace,))
            data = {"jobs": [name for name, in rows], "cache": cache.read_text() if cache.exists() else None,
                    "namespace": namespace}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_POST(self):
            name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["name"]
            with db:
                db.execute("INSERT INTO jobs VALUES (?, ?)", (namespace, name))
            cache.write_text(name)
            self.do_GET()

    with HTTPServer((config["APP_HOST"], int(config["APP_PORT"])), Handler) as server:
        db = sqlite3.connect(config["APP_DB"])
        db.execute("CREATE TABLE jobs(namespace TEXT, name TEXT)")
        Path(config["APP_PORT_FILE"]).write_text(str(server.server_port))
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        serve(settings())
    else:
        print(json.dumps(settings()))
