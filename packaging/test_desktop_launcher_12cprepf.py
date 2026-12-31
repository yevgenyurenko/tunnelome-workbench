"""Lightweight HTTP and stale-PID regression tests for Task 12C-PREP-F."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import importlib.util
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_LAUNCHER_PATH = Path(__file__).resolve().parent / "desktop_launcher.py"
_SPEC = importlib.util.spec_from_file_location("tunnelome_desktop_launcher", _LAUNCHER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
desktop_launcher = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = desktop_launcher
_SPEC.loader.exec_module(desktop_launcher)


if str(_LAUNCHER_PATH.parents[1]) not in sys.path:
    sys.path.insert(0, str(_LAUNCHER_PATH.parents[1]))
from tests._state_isolation import IsolatedStateTestCase  # noqa: E402


class _MockWorkbenchHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/health":
            body = b'{"status":"ok"}\n'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/api/datasets/open":
            body = b'{"delegated":true,"route":"/api/datasets/open"}\n'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        return


class DesktopLauncher12CPREPFTests(IsolatedStateTestCase):
    def test_post_delegates_non_shutdown_and_guards_shutdown_token(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockWorkbenchHandler)
        port = srv.server_address[1]
        stopped = threading.Event()
        desktop_launcher._attach_shutdown_route(srv, "secret-token-123", lambda: (stopped.set(), srv.shutdown()))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # 1. Unrelated POST /api/datasets/open MUST delegate to super().do_POST()
            req = urllib.request.Request(base + "/api/datasets/open", method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read())
                self.assertTrue(payload["delegated"])
                self.assertEqual(payload["route"], "/api/datasets/open")

            # 2. Invalid shutdown token MUST return 403 and NOT stop server
            bad_req = urllib.request.Request(base + "/__desktop_shutdown", method="POST", headers={"X-Tunnelome-Stop-Token": "wrong"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)
            self.assertFalse(stopped.is_set())

            # 3. Valid shutdown token stops server cleanly
            good_req = urllib.request.Request(base + "/__desktop_shutdown", method="POST", headers={"X-Tunnelome-Stop-Token": "secret-token-123"})
            with urllib.request.urlopen(good_req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
            self.assertTrue(stopped.wait(timeout=5))
        finally:
            srv.server_close()

    def test_stop_refuses_pid_kill_on_stale_unreachable_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            inst = state / "instance.json"
            inst.write_text(json.dumps({
                "pid": 999999,
                "host": "127.0.0.1",
                "port": 19999,
                "url": "http://127.0.0.1:19999/",
                "stop_token": "stale",
            }), encoding="utf-8")
            with mock.patch.dict(os.environ, {"TUNNELOME_STATE_DIR": str(state), "TUNNELOME_NO_DIALOGS": "1"}), \
                 mock.patch.object(desktop_launcher.subprocess, "run") as mock_run, \
                 mock.patch.object(desktop_launcher.os, "kill") as mock_kill:
                rc = desktop_launcher.stop_running_instance(timeout=0.5)
                self.assertEqual(rc, 0)
                mock_run.assert_not_called()
                mock_kill.assert_not_called()
                self.assertFalse(inst.exists())

    def test_stop_refuses_pid_kill_on_invalid_token_live_server(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockWorkbenchHandler)
        port = srv.server_address[1]
        desktop_launcher._attach_shutdown_route(srv, "real-token", lambda: srv.shutdown())
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp)
                inst = state / "instance.json"
                inst.write_text(json.dumps({
                    "pid": os.getpid(),
                    "host": "127.0.0.1",
                    "port": port,
                    "url": f"http://127.0.0.1:{port}/",
                    "stop_token": "wrong-token",
                }), encoding="utf-8")
                with mock.patch.dict(os.environ, {"TUNNELOME_STATE_DIR": str(state), "TUNNELOME_NO_DIALOGS": "1"}), \
                     mock.patch.object(desktop_launcher.subprocess, "run") as mock_run, \
                     mock.patch.object(desktop_launcher.os, "kill") as mock_kill:
                    rc = desktop_launcher.stop_running_instance(timeout=0.5)
                    self.assertEqual(rc, 1)
                    mock_run.assert_not_called()
                    mock_kill.assert_not_called()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_stop_timeout_preserves_state_and_returns_nonzero(self) -> None:
        """If authenticated shutdown returns 200 but server stays healthy past deadline,
        stop_running_instance() must return nonzero, keep instance.json, and never PID-kill.
        """
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockWorkbenchHandler)
        port = srv.server_address[1]
        # Intentionally do NOT shut down the server on the shutdown callback to simulate a hang.
        desktop_launcher._attach_shutdown_route(srv, "timeout-token", lambda: None)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp)
                inst = state / "instance.json"
                inst.write_text(json.dumps({
                    "pid": os.getpid(),
                    "host": "127.0.0.1",
                    "port": port,
                    "url": f"http://127.0.0.1:{port}/",
                    "stop_token": "timeout-token",
                }), encoding="utf-8")
                with mock.patch.dict(os.environ, {"TUNNELOME_STATE_DIR": str(state), "TUNNELOME_NO_DIALOGS": "1"}), \
                     mock.patch.object(desktop_launcher.subprocess, "run") as mock_run, \
                     mock.patch.object(desktop_launcher.os, "kill") as mock_kill:
                    rc = desktop_launcher.stop_running_instance(timeout=0.3)
                    self.assertEqual(rc, 1)
                    self.assertTrue(inst.exists(), "instance.json must be preserved on shutdown timeout")
                    mock_run.assert_not_called()
                    mock_kill.assert_not_called()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_shutdown_token_is_redacted_from_http_logs(self) -> None:
        """Shutdown authentication tokens must never appear in HTTP request logs."""
        secret = "super-secret-shutdown-token-F08"
        wrong = "wrong-token-attempt-F08"
        captured: list[str] = []
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockWorkbenchHandler)
        port = srv.server_address[1]
        stopped = threading.Event()
        desktop_launcher._attach_shutdown_route(srv, secret, lambda: (stopped.set(), srv.shutdown()))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with mock.patch.object(desktop_launcher, "_log", side_effect=captured.append):
                bad_req = urllib.request.Request(f"http://127.0.0.1:{port}/__desktop_shutdown", method="POST", headers={"X-Tunnelome-Stop-Token": wrong})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

                # An older client still puts the token in the URL: refused, and redacted in logs.
                legacy = urllib.request.Request(f"http://127.0.0.1:{port}/__desktop_shutdown?token={secret}", method="POST")
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(legacy, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()
                self.assertFalse(stopped.is_set())

                ok_req = urllib.request.Request(f"http://127.0.0.1:{port}/__desktop_shutdown", method="POST", headers={"X-Tunnelome-Stop-Token": secret})
                with urllib.request.urlopen(ok_req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertTrue(stopped.wait(timeout=5))
        finally:
            srv.server_close()

        joined = "\n".join(captured)
        self.assertNotIn(secret, joined, "Valid shutdown token leaked into HTTP logs!")
        self.assertNotIn(wrong, joined, "Invalid shutdown token leaked into HTTP logs!")
        self.assertIn("token=[REDACTED]", joined, "Expected redacted token marker in HTTP logs")


if __name__ == "__main__":
    unittest.main()
