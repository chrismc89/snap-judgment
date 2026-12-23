import json
import os
import subprocess
import threading
from dataclasses import replace
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import polars as pl
import pytest

from snap_judgment.join import build_calls
from snap_judgment.load import read_snapshot
from snap_judgment.score import attach_outcomes

# Pinned, so a newer snapshot never moves the published numbers.
ROOT = Path(__file__).parent.parent
SNAPSHOT = ROOT / "data/snapshots/2026-12-23"
CHROMIUM = Path("/opt/pw-browsers/chromium")


@pytest.fixture(scope="session")
def tables():
    return read_snapshot(SNAPSHOT)


@pytest.fixture(scope="session")
def calls(tables):
    return build_calls(tables)


@pytest.fixture(scope="session")
def scored(calls, tables):
    return attach_outcomes(calls, tables)


@pytest.fixture(scope="session")
def season(tables):
    """2026 only, with week 15 snap counts removed as they would be before the games."""
    this = pl.col("season") == 2026
    return replace(
        tables,
        injuries=tables.injuries.filter(this),
        schedules=tables.schedules.filter(this),
        snaps=tables.snaps.filter(this & (pl.col("week") < 15)),
    )


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    return tmp_path


# Browser and local server for the page tests


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args, browser_type):
    """Use the container's Chromium if there is one, otherwise Playwright's own."""
    if CHROMIUM.exists():
        return browser_type_launch_args | {"executable_path": str(CHROMIUM)}
    if not Path(browser_type.executable_path).exists():
        message = "No browser. Run `uv run playwright install chromium` for the page tests."
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    return browser_type_launch_args


class PageServer(ThreadingHTTPServer):
    """Serves `web/`, with `body` in place of the scorecard file. None means a 404."""

    body: bytes | None = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}/"

    def serve_json(self, data):
        self.body = json.dumps(data).encode()


class PageHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args):
        super().__init__(*args, directory=ROOT / "web")

    def do_GET(self):
        if self.path != "/data/scorecard.json":
            return super().do_GET()
        if self.server.body is None:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="session")
def server():
    with PageServer(("127.0.0.1", 0), PageHandler) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield running
        running.shutdown()
