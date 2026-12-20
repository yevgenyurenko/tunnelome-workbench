"""Loopback-only HTTP server for the local Tunnelome scientific GUI."""

from __future__ import annotations

import argparse
import json
import mimetypes
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .data import DatasetError, DatasetLoader

REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_ROOT = Path(__file__).resolve().parent / "static"


class WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True


class WorkbenchRequestHandler(BaseHTTPRequestHandler):
    loader: DatasetLoader
    static_root: Path
    server_version = "TunnelomeWorkbench/0.1"

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/health":
                self._json({"status": "ok", "service": "tunnelome-workbench", "schema_version": "1.1"})
            elif path == "/api/datasets":
                self._json(self.loader.catalog())
            elif path.startswith("/api/datasets/"):
                dataset_id = path.removeprefix("/api/datasets/")
                if not dataset_id or "/" in dataset_id:
                    raise DatasetError("Invalid dataset endpoint.", status=404, code="dataset_not_found")
                self._json(self.loader.load(dataset_id))
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif path == "/" or path == "/index.html":
                self._static("index.html")
            elif path.startswith("/static/"):
                self._static(path.removeprefix("/static/"))
            else:
                self._json({"error": "Route not found.", "code": "not_found"}, status=404)
        except DatasetError as exc:
            self._json({"error": str(exc), "code": exc.code}, status=exc.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self._json({
                "error": f"Unexpected local application error: {exc}. Reload the dataset; if it persists, check the terminal log.",
                "code": "internal_error",
            }, status=500)

    def _json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        encoded = (json.dumps(payload, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def _static(self, relative_name: str) -> None:
        root = self.static_root.resolve()
        relative = Path(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            self._json({"error": "Invalid static path.", "code": "invalid_path"}, status=400)
            return
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            self._json({"error": "Interface asset not found.", "code": "asset_not_found"}, status=404)
            return
        encoded = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or path.suffix in {".js", ".css"}:
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(encoded)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def log_message(self, message: str, *args: Any) -> None:
        # Keep local logs concise; dataset responses and source paths are not logged.
        print(f"[gui] {self.address_string()} - {message % args}")


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    *,
    external_root: str | Path | None = None,
    repo_root: str | Path = REPO_ROOT,
) -> WorkbenchHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("The GUI is loopback-only; use 127.0.0.1 or localhost.")
    loader = DatasetLoader(repo_root, external_root)
    handler = type("ConfiguredWorkbenchHandler", (WorkbenchRequestHandler,), {
        "loader": loader,
        "static_root": STATIC_ROOT,
    })
    return WorkbenchHTTPServer((host, port), handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local Tunnelome scientific workbench.")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "localhost"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--cyp3a4-root", help="Authorized Task 06 fixture root; genuine data stays local.")
    parser.add_argument("--open-browser", action="store_true", help="Open the local URL in the default browser.")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    server = create_server(args.host, args.port, external_root=args.cyp3a4_root)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print("Tunnelome Workbench — local scientific GUI")
    print(f"Serving loopback only at {url}")
    print("Press Ctrl+C to stop. No dataset is uploaded by this application.")
    if args.open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Tunnelome Workbench.")
    finally:
        server.server_close()
