#!/usr/bin/env python3
"""Cross-platform graphical desktop launcher for Tunnelome Workbench.

Wraps the unchanged ``tunnelome_gui.server.create_server`` without modifying
``tunnelome_core`` or ``tunnelome_gui``.

Features:
- No terminal window required on Windows (runs cleanly under ``pythonw.exe``).
- Per-user writable state & log directories (never writes to install folder).
- Safe automatic port selection when the default port is occupied (with
  ``--strict-port`` option to fail loudly for diagnostic testing).
- Automatic browser opening (disabled via ``--no-browser`` or
  ``TUNNELOME_NO_BROWSER=1``).
- Actionable native error dialogs (Win32 MessageBoxW on Windows; zenity /
  kdialog / notify-send on Linux) plus structured launcher logs.
- Clean shutdown via native Windows status window ("Stop & Exit" / window
  close), POSIX SIGTERM/SIGINT, or ``--stop`` (reads per-user ``instance.json``
  and calls a loopback shutdown endpoint authenticated by a per-session token).
- Strictly loopback-only and 100% offline operation.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import hmac
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Ensure application root is importable when launched directly via script path.
_HERE = Path(__file__).resolve().parent
APP_ROOT = _HERE.parent if _HERE.name == "packaging" else _HERE
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from tunnelome_gui import __release_version__ as APP_RELEASE_VERSION  # noqa: E402
from tunnelome_gui import __version__ as APP_VERSION  # noqa: E402
from tunnelome_gui.data import DatasetError  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402

APP_NAME = "Tunnelome Workbench"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
PORT_SCAN_RANGE = 25
STOP_TOKEN_HEADER = "X-Tunnelome-Stop-Token"
SHUTDOWN_PATH = "/__desktop_shutdown"
_STOP_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{1,256}")
_MAX_LOCAL_RESPONSE_BYTES = 65536


def state_dir() -> Path:
    """Return a per-user writable directory for logs and instance state."""
    override = os.environ.get("TUNNELOME_STATE_DIR")
    if override:
        base = Path(override).expanduser()
    elif os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local) / "TunnelomeWorkbench"
    else:
        xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        base = Path(xdg) / "tunnelome-workbench"
    base.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        base.chmod(0o700)
    return base


def log_path() -> Path:
    directory = state_dir() / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "launcher.log"


def instance_file() -> Path:
    return state_dir() / "instance.json"


def _log(message: str) -> None:
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"[{timestamp}] {message}\n"
    try:
        with log_path().open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass
    try:
        if sys.stderr is not None:
            sys.stderr.write(line)
            sys.stderr.flush()
    except OSError:
        pass


def _show_error_dialog(title: str, message: str) -> None:
    """Show a native GUI error dialog when available, without requiring tkinter."""
    if os.environ.get("TUNNELOME_NO_DIALOGS") == "1":
        return
    try:
        if os.name == "nt":
            # MB_OK | MB_ICONERROR | MB_SETFOREGROUND
            user32, _kernel32, _gdi32 = _load_win32()
            user32.MessageBoxW(None, message, title, 0x00000010 | 0x00010000)
            return
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            for cmd in (
                ["zenity", "--error", "--title", title, "--text", message],
                ["kdialog", "--title", title, "--error", message],
                ["notify-send", "--urgency=critical", title, message],
            ):
                if shutil.which(cmd[0]):
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
    except Exception:
        pass


def _is_port_busy_error(exc: OSError) -> bool:
    return (
        exc.errno in {errno.EADDRINUSE, 10048, 10013}
        or "already in use" in str(exc).lower()
        or "only one usage of each socket address" in str(exc).lower()
    )


def _bind_server_with_safe_port(
    host: str,
    requested_port: int,
    *,
    strict_port: bool,
    external_root: str | None,
) -> tuple[Any, int, bool]:
    """Bind server on requested_port, or fall back cleanly if occupied."""
    if requested_port == 0:
        server = create_server(host, 0, external_root=external_root, repo_root=APP_ROOT)
        return server, int(server.server_address[1]), False

    candidates = [requested_port] if strict_port else [requested_port + i for i in range(PORT_SCAN_RANGE)]
    last_error: OSError | None = None
    for candidate in candidates:
        if candidate > 65535:
            break
        try:
            server = create_server(host, candidate, external_root=external_root, repo_root=APP_ROOT)
            return server, int(server.server_address[1]), candidate != requested_port
        except OSError as exc:
            last_error = exc
            if _is_port_busy_error(exc):
                if strict_port:
                    raise
                continue
            raise

    # Final fallback to an OS-assigned ephemeral loopback port.
    if not strict_port:
        server = create_server(host, 0, external_root=external_root, repo_root=APP_ROOT)
        return server, int(server.server_address[1]), True
    assert last_error is not None
    raise last_error


def _write_instance_state(pid: int, host: str, port: int, stop_token: str) -> None:
    payload = {
        "pid": pid,
        "host": host,
        "port": port,
        "url": f"http://{host}:{port}/",
        "stop_token": stop_token,
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    tmp = instance_file().with_suffix(".tmp")
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())
    if os.name != "nt":
        tmp.chmod(0o600)
    tmp.replace(instance_file())
    if os.name != "nt":
        instance_file().chmod(0o600)


def _clear_instance_state(expected_pid: int) -> None:
    path = instance_file()
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("pid") == expected_pid:
            path.unlink(missing_ok=True)
    except Exception:
        pass


def _read_instance_state() -> dict[str, Any] | None:
    path = instance_file()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _local_request(
    url: str,
    method: str,
    path: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    """Send one request straight to a loopback Workbench server.

    ``http.client`` opens the socket itself, so HTTP(S)_PROXY, ALL_PROXY and the
    Windows system proxy are never consulted, and redirects are not followed.
    Anything other than a plain loopback HTTP URL is refused before connecting.
    """
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is None
    ):
        raise ValueError("not a loopback Workbench URL")
    for name in headers or {}:
        text = name.decode("latin-1") if isinstance(name, bytes) else name
        if text.strip().lower() == "host":
            raise ValueError("the Host header is set from the validated loopback URL")
    connection = http.client.HTTPConnection("127.0.0.1", parsed.port, timeout=timeout)
    try:
        connection.request(
            method, path, headers={"Host": f"{parsed.hostname}:{parsed.port}", **(headers or {})}
        )
        response = connection.getresponse()
        return response.status, response.read(_MAX_LOCAL_RESPONSE_BYTES)
    finally:
        connection.close()


def _is_healthy(url: str, timeout: float = 1.0) -> bool:
    try:
        status, _body = _local_request(url, "GET", "/api/health", timeout=timeout)
        return status == 200
    except Exception:
        return False


def _loopback_url_from_info(info: dict[str, Any] | None) -> str | None:
    """Return a validated loopback Workbench base URL from instance state, else None."""
    if not info:
        return None
    url = str(info.get("url", ""))
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port != int(info.get("port", 0))
            or parsed.path not in {"", "/"}
        ):
            return None
    except Exception:
        return None
    return url


def _fetch_workbench_health(url: str, timeout: float = 1.0) -> dict[str, Any] | None:
    """Return the /api/health payload if a Tunnelome Workbench server answers, else None."""
    try:
        status, body = _local_request(url, "GET", "/api/health", timeout=timeout)
        payload = json.loads(body.decode("utf-8"))
        if (
            status == 200
            and payload.get("status") == "ok"
            and payload.get("service") == "tunnelome-workbench"
        ):
            return payload
    except Exception:
        return None
    return None


def _payload_matches_this_build(payload: dict[str, Any]) -> bool:
    """True only when a responding server reports exactly this launcher's version."""
    return (
        payload.get("release_version") == APP_RELEASE_VERSION
        and payload.get("app_version") == APP_VERSION
    )


def _healthy_workbench_url(info: dict[str, Any] | None) -> str | None:
    """Return a verified existing Workbench URL suitable for second-launch reuse.

    Only a server reporting the *same* application version is reused. A still-running
    instance of a different (typically older) version is deliberately not reused,
    because reusing it would silently serve stale application assets after an upgrade.
    """
    url = _loopback_url_from_info(info)
    if not url:
        return None
    payload = _fetch_workbench_health(url)
    if payload and _payload_matches_this_build(payload):
        return url
    return None


def _incompatible_running_workbench(info: dict[str, Any] | None) -> bool:
    """True if instance state points at a live Tunnelome server of a *different* version."""
    url = _loopback_url_from_info(info)
    if not url:
        return False
    payload = _fetch_workbench_health(url)
    if not payload:
        return False
    return not _payload_matches_this_build(payload)


def stop_running_instance(timeout: float = 5.0) -> int:
    """Request authenticated clean shutdown of a running Tunnelome Workbench instance.

    Never terminates arbitrary processes by PID alone (a stale ``instance.json``
    may reference an unrelated recycled PID).
    """
    info = _read_instance_state()
    if not info:
        _log("Stop requested, but no running instance state file was found.")
        return 0
    pid = int(info.get("pid", 0))
    url = _loopback_url_from_info(info) or ""
    token = str(info.get("stop_token", ""))
    if not url:
        _log("Instance state does not name a loopback Workbench URL; no request sent.")
    elif not _STOP_TOKEN_RE.fullmatch(token):
        _log(f"Instance state for PID {pid} has no usable stop token; no request sent.")
    elif _fetch_workbench_health(url, timeout=1.0) is None:
        _log(f"No Tunnelome Workbench answers at {url}; the stop token was not sent.")
    else:
        try:
            status, _body = _local_request(
                url, "POST", SHUTDOWN_PATH, timeout=2.0,
                headers={STOP_TOKEN_HEADER: token},
            )
        except Exception as exc:
            _log(f"Loopback stop endpoint unreachable for PID {pid}: {type(exc).__name__}")
        else:
            if status != 200:
                _log(
                    f"Authenticated shutdown rejected (HTTP {status}) for {url}; refusing PID-only "
                    "termination. A Workbench started by an earlier build does not accept the "
                    "header token: close its window to stop it."
                )
                return 1
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and _is_healthy(url, timeout=0.4):
                time.sleep(0.15)
            if _is_healthy(url, timeout=0.4):
                _log(
                    f"Shutdown timeout: server at {url} (PID {pid}) is still healthy "
                    f"after {timeout:.1f}s; preserving instance state and refusing PID-only kill."
                )
                return 1
            instance_file().unlink(missing_ok=True)
            _log(f"Cleanly stopped running instance (PID {pid}).")
            return 0

    # Stale or unreachable state file: never kill by PID alone.
    if url and _is_healthy(url, timeout=0.4):
        _log(f"Server at {url} is still healthy but authenticated shutdown failed; refusing PID-only kill.")
        return 1

    instance_file().unlink(missing_ok=True)
    _log(f"Removed stale instance state for PID {pid} without signaling any process.")
    return 0


def _attach_shutdown_route(server: Any, stop_token: str, request_stop: callable) -> None:
    """Attach a token-protected loopback POST /__desktop_shutdown handler.

    All other POST requests (for example ``/api/datasets/open``) are delegated
    to ``super().do_POST()`` so existing application routes and Host/Origin
    checks remain intact.
    """
    base_cls = server.RequestHandlerClass

    class DesktopWorkbenchHandler(base_cls):  # type: ignore[valid-type,misc]
        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            parsed = urlsplit(self.path)
            if parsed.path == SHUTDOWN_PATH:
                if hasattr(self, "_require_loopback_host"):
                    try:
                        self._require_loopback_host()
                    except DatasetError as exc:
                        self._discard_rejected_body()
                        self._json({"error": str(exc), "code": exc.code}, status=exc.status)
                        return
                # The header is the only accepted carrier: a token in the URL would
                # reach logs and proxies, and a web page cannot set this header
                # cross-origin without a CORS preflight that is never granted.
                # Exactly one: a repeated header is ambiguous, whatever its values.
                values = self.headers.get_all(STOP_TOKEN_HEADER) or []
                supplied = values[0] if len(values) == 1 else ""
                if not supplied or not hmac.compare_digest(
                    supplied.encode("utf-8"), stop_token.encode("utf-8")
                ):
                    self._discard_rejected_body()
                    body = b'{"error":"invalid_shutdown_token"}\n'
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = b'{"status":"stopping"}\n'
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                threading.Thread(target=request_stop, daemon=True).start()
                return
            if hasattr(super(), "do_POST"):
                super().do_POST()  # type: ignore[misc]
                return
            self.send_response(404)
            self.end_headers()

        def _discard_rejected_body(self) -> None:
            # The application handler's bounded discard; simple handlers lack it.
            discard = getattr(self, "_discard_unread_body", None)
            if discard is not None:
                discard()

        def log_message(self, message: str, *args: Any) -> None:
            # Avoid printing to None stderr under pythonw.exe and redact shutdown tokens.
            rendered = message % args
            rendered = re.sub(r"([?&]token=)[^&\s\"']+", r"\1[REDACTED]", rendered, flags=re.IGNORECASE)
            _log(f"[http] {self.address_string()} - {rendered}")

    server.RequestHandlerClass = DesktopWorkbenchHandler


CONTROL_WINDOW_CLASS = "TunnelomeWorkbenchControlWindow"


def _load_win32() -> tuple[Any, Any, Any]:
    """Return private user32/kernel32/gdi32 handles with declared prototypes.

    Without ``argtypes``/``restype`` ctypes passes and returns C ``int``, which
    truncates pointer-sized handles on 64-bit Windows. Private ``WinDLL``
    instances keep these prototypes from leaking into ``ctypes.windll``.
    """
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    def declare(function: Any, restype: Any, *argtypes: Any) -> None:
        function.restype = restype
        function.argtypes = list(argtypes)

    declare(kernel32.GetModuleHandleW, wintypes.HMODULE, wintypes.LPCWSTR)
    declare(user32.MessageBoxW, ctypes.c_int,
            wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    # System resources are named by MAKEINTRESOURCE integers, hence LPVOID.
    declare(user32.LoadCursorW, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID)
    declare(user32.LoadImageW, wintypes.HANDLE,
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT)
    declare(user32.DestroyIcon, wintypes.BOOL, wintypes.HICON)
    declare(user32.GetSysColorBrush, wintypes.HBRUSH, ctypes.c_int)
    declare(user32.CreateWindowExW, wintypes.HWND,
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
    declare(user32.DefWindowProcW, wintypes.LPARAM,
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    declare(user32.DestroyWindow, wintypes.BOOL, wintypes.HWND)
    declare(user32.UnregisterClassW, wintypes.BOOL, wintypes.LPCWSTR, wintypes.HINSTANCE)
    declare(user32.PostQuitMessage, None, ctypes.c_int)
    declare(user32.GetMessageW, wintypes.BOOL,
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    declare(user32.TranslateMessage, wintypes.BOOL, ctypes.POINTER(wintypes.MSG))
    declare(user32.DispatchMessageW, wintypes.LPARAM, ctypes.POINTER(wintypes.MSG))
    declare(gdi32.SetBkMode, ctypes.c_int, wintypes.HDC, ctypes.c_int)
    return user32, kernel32, gdi32


def _pump_messages(user32: Any, hwnd: Any, msg: Any) -> None:
    """Dispatch messages until WM_QUIT; raise ``OSError`` if the API fails."""
    while True:
        result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if result == 0:  # WM_QUIT
            return
        if result == -1:
            # Read the error before another API call can replace it. The window
            # must go before its class can be unregistered.
            error = ctypes.WinError(ctypes.get_last_error())
            user32.DestroyWindow(hwnd)
            raise error
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def _run_windows_control_window(url: str, port_changed: bool, stop_callback: callable) -> None:
    """Minimal native Win32 control window (zero console, zero external deps)."""
    user32, kernel32, gdi32 = _load_win32()
    from ctypes import wintypes

    WNDPROC = ctypes.WINFUNCTYPE(
        wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_COMMAND = 0x0111
    WM_CTLCOLORSTATIC = 0x0138
    WS_OVERLAPPED = 0x00000000
    WS_CAPTION = 0x00C00000
    WS_SYSMENU = 0x00080000
    WS_MINIMIZEBOX = 0x00020000
    WS_VISIBLE = 0x10000000
    WS_CHILD = 0x40000000
    BS_PUSHBUTTON = 0x00000000
    ID_OPEN = 101
    ID_STOP = 102

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", ctypes.c_uint),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", ctypes.c_wchar_p),
            ("lpszClassName", ctypes.c_wchar_p),
        ]

    MSG = wintypes.MSG

    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == WM_COMMAND:
            cmd_id = wparam & 0xFFFF
            if cmd_id == ID_OPEN:
                webbrowser.open(url)
                return 0
            if cmd_id == ID_STOP:
                user32.DestroyWindow(hwnd)
                return 0
        elif msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            stop_callback()
            user32.PostQuitMessage(0)
            return 0
        elif msg == WM_CTLCOLORSTATIC:
            gdi32.SetBkMode(wparam, 1)
            return user32.GetSysColorBrush(15)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    user32.RegisterClassW.restype = wintypes.ATOM
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]

    proc = WNDPROC(wnd_proc)
    hinst = kernel32.GetModuleHandleW(None)
    class_name = CONTROL_WINDOW_CLASS

    wc = WNDCLASSW()
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.lpszClassName = class_name
    wc.hbrBackground = 16  # COLOR_BTNFACE + 1
    wc.hCursor = user32.LoadCursorW(None, 32512)  # IDC_ARROW
    ico_path = APP_ROOT / "packaging" / "assets" / "tunnelome.ico"
    if ico_path.is_file():
        wc.hIcon = user32.LoadImageW(None, str(ico_path), 1, 0, 0, 0x00000010 | 0x00000040)

    if not user32.RegisterClassW(ctypes.byref(wc)):
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE
        hwnd = user32.CreateWindowExW(
            0, class_name, "Tunnelome Workbench", style,
            200, 200, 430, 180, None, None, hinst, None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

        note = " (default port was busy)" if port_changed else ""
        label = f"Local server running offline at:\n{url}{note}\nClose this window or click Stop && Exit to shut down cleanly."
        children = (
            ("STATIC", label, 0, 18, 16, 382, 58, None),
            ("BUTTON", "Open in Browser", BS_PUSHBUTTON, 18, 88, 180, 34, ID_OPEN),
            ("BUTTON", "Stop & Exit", BS_PUSHBUTTON, 214, 88, 180, 34, ID_STOP),
        )
        for kind, text, extra, x, y, width, height, control_id in children:
            child = user32.CreateWindowExW(
                0, kind, text, WS_CHILD | WS_VISIBLE | extra,
                x, y, width, height, hwnd, control_id, hinst, None,
            )
            if not child:
                error = ctypes.WinError(ctypes.get_last_error())
                user32.DestroyWindow(hwnd)
                raise error

        msg = MSG()
        _pump_messages(user32, hwnd, msg)
    finally:
        # The class holds a pointer to ``proc``; unregister before it is freed.
        user32.UnregisterClassW(class_name, hinst)
        if wc.hIcon:
            user32.DestroyIcon(wc.hIcon)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Tunnelome Workbench desktop launcher.")
    parser.add_argument("--host", default=DEFAULT_HOST, choices=("127.0.0.1", "localhost"))
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--strict-port", action="store_true", help="Fail loudly if the requested port is busy.")
    parser.add_argument("--cyp3a4-root", help="Optional authorized local CYP3A4 fixture root.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the system web browser.")
    parser.add_argument("--headless", action="store_true", help="Run without a native desktop control window.")
    parser.add_argument("--stop", action="store_true", help="Cleanly stop any running Tunnelome Workbench instance.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.stop:
        return stop_running_instance()

    no_browser = args.no_browser or os.environ.get("TUNNELOME_NO_BROWSER") == "1"
    no_window = args.headless or os.environ.get("TUNNELOME_NO_WINDOW") == "1"

    existing_info = _read_instance_state()
    existing_url = _healthy_workbench_url(existing_info)
    if existing_url:
        _log(f"Reusing healthy {APP_NAME} instance at {existing_url}; no second server started.")
        if not no_browser:
            try:
                webbrowser.open(existing_url)
            except Exception as exc:
                _log(f"Failed to open existing Workbench URL automatically: {exc}")
        return 0

    # An older/incompatible Tunnelome instance (for example a leftover beta.3 server
    # from a previous installation) may still be running on the remembered port. Stop
    # it through the authenticated loopback shutdown before starting this build so the
    # browser is never left pointed at stale assets from a different version.
    if _incompatible_running_workbench(existing_info):
        _log(
            "Detected a running Tunnelome Workbench instance of a different version; "
            "requesting clean shutdown before starting this build."
        )
        stop_running_instance()

    try:
        server, bound_port, port_changed = _bind_server_with_safe_port(
            args.host,
            args.port,
            strict_port=args.strict_port,
            external_root=args.cyp3a4_root,
        )
    except OSError as exc:
        if _is_port_busy_error(exc):
            msg = (
                f"Port {args.port} on {args.host} is already in use.\n\n"
                f"Another Tunnelome Workbench window or program is listening on port {args.port}.\n"
                f"Close the other program, or launch without --strict-port to pick a free port automatically.\n\n"
                f"Log: {log_path()}"
            )
        else:
            msg = (
                f"Could not start Tunnelome Workbench on {args.host}:{args.port}.\n\n"
                f"Error: {exc}\n\n"
                f"Log: {log_path()}"
            )
        _log(f"STARTUP ERROR: {msg.replace(chr(10), ' ')}")
        _show_error_dialog(f"{APP_NAME} — Startup Error", msg)
        return 2
    except Exception as exc:
        msg = (
            f"Unexpected error starting Tunnelome Workbench.\n\n"
            f"Error: {exc}\n\n"
            f"Log: {log_path()}"
        )
        _log(f"STARTUP ERROR: {msg.replace(chr(10), ' ')}")
        _show_error_dialog(f"{APP_NAME} — Startup Error", msg)
        return 1

    url = f"http://{args.host}:{bound_port}/"
    stop_token = secrets.token_urlsafe(24)
    stop_event = threading.Event()

    def request_stop() -> None:
        if not stop_event.is_set():
            stop_event.set()
            try:
                server.shutdown()
            except Exception:
                pass

    _attach_shutdown_route(server, stop_token, request_stop)
    _write_instance_state(os.getpid(), args.host, bound_port, stop_token)
    _log(f"Started {APP_NAME} PID={os.getpid()} URL={url} port_changed={port_changed} app_root={APP_ROOT}")

    def _signal_handler(signum: int, _frame: Any) -> None:
        _log(f"Received signal {signum}; shutting down cleanly.")
        threading.Thread(target=request_stop, daemon=True).start()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _signal_handler)
            except (OSError, ValueError):
                pass

    if not no_browser:
        def _open_when_ready() -> None:
            for _ in range(20):
                if _is_healthy(url, timeout=0.4):
                    break
                time.sleep(0.1)
            try:
                webbrowser.open(url)
            except Exception as exc:
                _log(f"Failed to open browser automatically: {exc}")

        threading.Thread(target=_open_when_ready, daemon=True).start()

    try:
        if os.name == "nt" and not no_window:
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                _run_windows_control_window(url, port_changed, request_stop)
            except OSError as exc:
                _log(f"Control window failed: {exc}")
                _show_error_dialog(
                    f"{APP_NAME} — Startup Error",
                    f"The Workbench control window failed.\n\nLog: {log_path()}",
                )
                request_stop()
                return 1
            server_thread.join(timeout=3.0)
        else:
            server.serve_forever()
    except KeyboardInterrupt:
        _log("KeyboardInterrupt received; stopping.")
    finally:
        stop_event.set()
        try:
            server.server_close()
        except Exception:
            pass
        _clear_instance_state(os.getpid())
        _log(f"Stopped {APP_NAME} PID={os.getpid()} cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
