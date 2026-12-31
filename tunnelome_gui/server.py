"""Loopback-only HTTP server for the local Tunnelome scientific GUI."""

from __future__ import annotations

import argparse
import errno
import gzip
import hashlib
import json
import mimetypes
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from . import __release_version__, __version__
from .data import DatasetError, DatasetLoader
from .folder_picker import FolderPickerBusy, FolderPickerUnavailable, pick_folder

REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_ROOT = Path(__file__).resolve().parent / "static"


_STATIC_CACHE_LOCK = threading.Lock()
# Keyed by resolved path string so obsolete (mtime_ns, size) revisions are evicted automatically.
_STATIC_CACHE: dict[str, tuple[int, int, bytes, bytes | None, str, str, str]] = {}
_GZIP_MIN_BYTES = 4096


def _accepts_gzip(handler: BaseHTTPRequestHandler) -> bool:
    """Parse RFC 9110 Accept-Encoding header respecting q-values."""
    raw = handler.headers.get("Accept-Encoding") or ""
    if not raw.strip():
        return False
    gzip_q: float | None = None
    wildcard_q: float | None = None
    for item in raw.split(","):
        parts = [p.strip() for p in item.split(";")]
        coding = parts[0].lower()
        if not coding:
            continue
        q = 1.0
        for param in parts[1:]:
            if "=" not in param:
                continue
            k, v = param.split("=", 1)
            if k.strip().lower() == "q":
                try:
                    q = float(v.strip())
                except ValueError:
                    q = 0.0
                if not (0.0 <= q <= 1.0):
                    q = 0.0
                break
        if coding == "gzip":
            gzip_q = q
        elif coding == "*":
            wildcard_q = q
    if gzip_q is not None:
        return gzip_q > 0.0
    if wildcard_q is not None:
        return wildcard_q > 0.0
    return False


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Match weak or strong single/multi-value If-None-Match against etag."""
    if not if_none_match:
        return False
    target = etag.strip().removeprefix("W/").strip()
    for token in if_none_match.split(","):
        cleaned = token.strip()
        if cleaned == "*":
            return True
        if cleaned.removeprefix("W/").strip() == target:
            return True
    return False


class WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows sockets allow a silent double-bind with SO_REUSEADDR; disable reuse
    # there so an occupied port fails loudly with an actionable diagnostic.
    allow_reuse_address = os.name != "nt"


class WorkbenchRequestHandler(BaseHTTPRequestHandler):
    loader: DatasetLoader
    static_root: Path
    # Native folder chooser used by POST /api/select-folder. It is always wrapped in
    # staticmethod so a handler instance never leaks into the picker signature. Tests inject a
    # stub here; production uses the operating system dialog.
    folder_picker: Any = staticmethod(pick_folder)
    server_version = "TunnelomeWorkbench/0.1"

    @staticmethod
    def _query_tolerances(query: dict[str, list[str]]) -> tuple[str | None, str | None]:
        def single(name: str) -> str | None:
            values = query.get(name)
            if not values:
                return None
            if len(values) != 1:
                raise DatasetError(
                    f"Provide a single numeric {name} query parameter.",
                    status=400,
                    code="invalid_tolerance",
                )
            return values[0]

        return single("absolute_tolerance"), single("relative_tolerance")

    @staticmethod
    def _query_single(query: dict[str, list[str]], name: str, default: Any = None,
                      *, required: bool = False) -> Any:
        values = query.get(name)
        if not values:
            if required:
                raise DatasetError(f"Provide one {name} query parameter.", status=400, code="invalid_query")
            return default
        if len(values) != 1:
            raise DatasetError(f"Provide only one {name} query parameter.", status=400, code="invalid_query")
        return values[0]

    def _require_loopback_host(self) -> None:
        """Reject DNS-rebinding and malformed/multi-Host requests fail closed."""
        values = self.headers.get_all("Host") or []
        if len(values) != 1:
            raise DatasetError(
                "Exactly one loopback Host header is required.",
                status=403, code="invalid_host",
            )
        host = values[0].strip().lower()
        port = int(self.server.server_address[1])
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed.update({"127.0.0.1", "localhost"})
        if host not in allowed:
            raise DatasetError(
                "Host must be 127.0.0.1 or localhost with the bound port.",
                status=403, code="invalid_host",
            )

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            self._require_loopback_host()
            if path == "/api/health":
                self._json({
                    "status": "ok", "service": "tunnelome-workbench", "schema_version": "1.1",
                    "app_version": __version__, "release_version": __release_version__,
                })
            elif path == "/api/datasets":
                self._json(self.loader.catalog())
            elif path.startswith("/api/datasets/"):
                rest = path[len("/api/datasets/"):].strip("/")
                parts = rest.split("/") if rest else []
                if len(parts) == 1:
                    absolute, relative = self._query_tolerances(query)
                    self._json(self.loader.load(
                        parts[0],
                        absolute_tolerance=absolute,
                        relative_tolerance=relative,
                    ))
                elif len(parts) == 2 and parts[1] == "physicochemistry":
                    self._json(self.loader.physicochemistry_diagnostics(parts[0]))
                elif len(parts) == 4 and parts[1] == "physicochemistry" and parts[2] == "exports":
                    body, media_type = self.loader.export_physicochemistry_document(parts[0], parts[3])
                    self._bytes(body, media_type, filename=parts[3])
                elif len(parts) == 4 and parts[1] == "physicochemistry" and parts[3] == "summary":
                    self._json(self.loader.physicochemistry_summary(parts[0], parts[2]))
                elif len(parts) == 4 and parts[1] == "physicochemistry" and parts[3] == "layers":
                    self._json(self.loader.physicochemistry_layers(
                        parts[0], parts[2], self._query_single(query, "property", required=True),
                        self._query_single(query, "start", 0), self._query_single(query, "limit", 500),
                    ))
                elif len(parts) == 5 and parts[1] == "physicochemistry" and parts[3] == "scalar-fields":
                    self._json(self.loader.physicochemistry_scalar_field(
                        parts[0], parts[2], parts[4], self._query_single(query, "view", "analytical"),
                        self._query_single(query, "start", 0), self._query_single(query, "limit", 5000),
                    ))
                elif len(parts) == 3 and parts[1] == "structures":
                    self._json(self.loader.get_structure(parts[0], parts[2]))
                elif len(parts) == 3 and parts[1] == "exports":
                    absolute, relative = self._query_tolerances(query)
                    body, media_type = self.loader.export_document(
                        parts[0],
                        parts[2],
                        absolute_tolerance=absolute,
                        relative_tolerance=relative,
                    )
                    self._bytes(body, media_type, filename=parts[2])
                else:
                    raise DatasetError("Invalid dataset endpoint.", status=404, code="dataset_not_found")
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

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        self._body_consumed = False
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            self._require_loopback_host()
            if path not in {"/api/datasets/open", "/api/genuine/configure", "/api/select-folder"}:
                raise DatasetError(
                    "Invalid POST endpoint.", status=404, code="not_found"
                )
            self._require_local_json_request()
            body = self._read_json_body()
            if path == "/api/select-folder":
                self._select_folder(body)
                return
            if path == "/api/datasets/open":
                if not isinstance(body.get("path"), str):
                    raise DatasetError(
                        'Provide the prepared dataset folder as {"path": "..."}.',
                        status=400,
                        code="invalid_request",
                    )
                result = self.loader.open_bundle(body["path"])
                self._json({"status": "opened", **result, "catalog": self.loader.catalog()})
                return
            if not isinstance(body.get("path"), str):
                raise DatasetError(
                    'Provide the genuine dataset root as {"path": "..."}.',
                    status=400,
                    code="invalid_request",
                )
            result = self.loader.configure_genuine_root(body["path"])
            self._json({"status": "configured", **result, "catalog": self.loader.catalog()})
        except DatasetError as exc:
            self._discard_unread_body()
            self._json({"error": str(exc), "code": exc.code}, status=exc.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self._discard_unread_body()
            self._json(
                {
                    "error": f"Unexpected local application error: {exc}.",
                    "code": "internal_error",
                },
                status=500,
            )

    def _discard_unread_body(self) -> None:
        """Consume a rejected request's small body before answering.

        Closing a socket with unread data resets the connection on Windows, so
        the client can lose the error response.
        """
        if getattr(self, "_body_consumed", False):
            return
        self._body_consumed = True
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= 65536:
                self.connection.settimeout(2.0)
                self.rfile.read(length)
        except (ValueError, OSError):
            pass

    def _read_json_body(self) -> dict[str, Any]:
        """Read one small JSON object from the request body (fail closed)."""
        length_header = self.headers.get("Content-Length")
        try:
            length = int(length_header) if length_header is not None else 0
        except ValueError as exc:
            raise DatasetError(
                "Invalid request body length.", status=400, code="invalid_request"
            ) from exc
        if length <= 0 or length > 16384:
            raise DatasetError(
                "Request body must be a small JSON object.",
                status=400,
                code="invalid_request",
            )
        raw = self.rfile.read(length)
        self._body_consumed = True
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetError(
                "Request body must be a valid JSON object.",
                status=400,
                code="invalid_request",
            ) from exc
        if not isinstance(body, dict):
            raise DatasetError(
                "Request body must be a valid JSON object.",
                status=400,
                code="invalid_request",
            )
        return body

    def _select_folder(self, body: dict[str, Any]) -> None:
        """Open the desktop folder chooser for an explicit user action.

        The request never carries a filesystem path: only an optional purpose selects the
        dialog title. The operating system dialog is the sole source of the returned path and
        cancelling returns ``{"status": "cancelled"}`` without touching any dataset.
        """
        unknown = set(body) - {"purpose"}
        purpose = body.get("purpose", "bundle")
        if unknown or not isinstance(purpose, str) or purpose not in {"bundle", "genuine"}:
            raise DatasetError(
                'The folder chooser accepts only an optional {"purpose": "bundle" | "genuine"}.',
                status=400,
                code="invalid_request",
            )
        try:
            selected = self.folder_picker(purpose)
        except FolderPickerBusy as exc:
            raise DatasetError(str(exc), status=409, code="folder_picker_busy") from exc
        except FolderPickerUnavailable as exc:
            raise DatasetError(str(exc), status=503, code="folder_picker_unavailable") from exc
        if selected is None:
            self._json({"status": "cancelled"})
        else:
            self._json({"status": "selected", "path": str(selected)})

    def _require_local_json_request(self) -> None:
        """Reject cross-origin or non-JSON dataset open requests (loopback CSRF guard)."""
        content_type = (
            (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        )
        if content_type != "application/json":
            raise DatasetError(
                "Use Content-Type: application/json for dataset open requests.",
                status=415,
                code="unsupported_media_type",
            )
        origin = (self.headers.get("Origin") or "").strip().rstrip("/")
        if origin:
            host = (self.headers.get("Host") or "").strip().rstrip("/")
            allowed = {f"http://{host}", f"https://{host}"} if host else set()
            if origin not in allowed:
                raise DatasetError(
                    "Cross-origin dataset open requests are not allowed.",
                    status=403,
                    code="forbidden_origin",
                )

    def _json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        encoded = (json.dumps(payload, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        compressible = len(encoded) >= _GZIP_MIN_BYTES
        use_gzip = compressible and _accepts_gzip(self)
        body = gzip.compress(encoded, compresslevel=5) if use_gzip else encoded
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if compressible:
            self.send_header("Vary", "Accept-Encoding")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, encoded: bytes, content_type: str, *, filename: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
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
        stat_info = path.stat()
        key = str(path)
        with _STATIC_CACHE_LOCK:
            cached = _STATIC_CACHE.get(key)
            if cached is not None and (cached[0] != stat_info.st_mtime_ns or cached[1] != stat_info.st_size):
                cached = None
        if cached is None:
            encoded = path.read_bytes()
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            compressible = content_type.startswith("text/") or path.suffix in {".js", ".css", ".json", ".svg"}
            if content_type.startswith("text/") or path.suffix in {".js", ".css"}:
                content_type += "; charset=utf-8"
            gz_bytes = gzip.compress(encoded, compresslevel=6) if (compressible and len(encoded) >= _GZIP_MIN_BYTES) else None
            digest = hashlib.sha256(encoded).hexdigest()[:16]
            etag_id = f'"{digest}-id"'
            etag_gz = f'"{digest}-gz"'
            with _STATIC_CACHE_LOCK:
                _STATIC_CACHE[key] = (
                    stat_info.st_mtime_ns,
                    stat_info.st_size,
                    encoded,
                    gz_bytes,
                    etag_id,
                    etag_gz,
                    content_type,
                )
        else:
            _, _, encoded, gz_bytes, etag_id, etag_gz, content_type = cached

        negotiable = gz_bytes is not None
        use_gzip = negotiable and _accepts_gzip(self)
        etag = etag_gz if use_gzip else etag_id
        is_vendor = relative.parts and relative.parts[0] == "vendor"
        cache_control = "private, max-age=3600" if is_vendor else "no-cache"

        if _etag_matches(self.headers.get("If-None-Match"), etag):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control)
            if negotiable:
                self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            return

        body = gz_bytes if use_gzip else encoded
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache_control)
        if negotiable:
            self.send_header("Vary", "Accept-Encoding")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; font-src 'self' data:; "
            "worker-src 'self' blob:; child-src 'self' blob:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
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
    datasets_dir: str | Path | None = None,
    folder_picker: Any = None,
) -> WorkbenchHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("The GUI is loopback-only; use 127.0.0.1 or localhost.")
    loader = DatasetLoader(repo_root, external_root, datasets_dir=datasets_dir)
    handler = type("ConfiguredWorkbenchHandler", (WorkbenchRequestHandler,), {
        "loader": loader,
        "static_root": STATIC_ROOT,
        "folder_picker": staticmethod(folder_picker or pick_folder),
    })
    return WorkbenchHTTPServer((host, port), handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local Tunnelome scientific workbench.")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "localhost"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--cyp3a4-root", help="Authorized Task 06 fixture root; genuine data stays local.")
    parser.add_argument(
        "--datasets-dir",
        help=(
            "Optional folder containing prepared dataset bundles (relative SHA256-pinned "
            "paths) to list at startup. Bundles can also be opened from the GUI without "
            "any command-line option."
        ),
    )
    parser.add_argument("--open-browser", action="store_true", help="Open the local URL in the default browser.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        server = create_server(
            args.host,
            args.port,
            external_root=args.cyp3a4_root,
            datasets_dir=args.datasets_dir,
        )
    except OSError as exc:
        port_busy = exc.errno in {errno.EADDRINUSE, 10048, 10013} or "already in use" in str(exc).lower()
        if port_busy:
            print(
                f"ERROR: port {args.port} on {args.host} is already in use "
                f"(another Tunnelome Workbench window or program is listening).",
                file=sys.stderr,
            )
            print(
                f"Close the other program or start on a different port, for example: "
                f"Start_Tunnelome_Workbench.bat --port {args.port + 1}",
                file=sys.stderr,
            )
        else:
            print(f"ERROR: could not start Tunnelome Workbench on {args.host}:{args.port}: {exc}", file=sys.stderr)
        print("See docs/TROUBLESHOOTING.md for guidance.", file=sys.stderr)
        return 2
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
    return 0
