"""Task 19B-F (19B-D03..D05): shutdown authentication and local request helper.

Every server here is private to the test, on an ephemeral loopback port.
"""
from __future__ import annotations

import importlib.util
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests._state_isolation import IsolatedStateTestCase
from tunnelome_gui.server import create_server

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "synthetic-token-19BF-not-a-secret"
HEADER = "X-Tunnelome-Stop-Token"


def _load_launcher():
    spec = importlib.util.spec_from_file_location(
        "desktop_launcher_19bf", ROOT / "packaging" / "desktop_launcher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LAUNCHER = _load_launcher()


class ShutdownRequestTests(IsolatedStateTestCase):
    def setUp(self):
        super().setUp()
        self.server = create_server(port=0, repo_root=ROOT)
        self.stopped = threading.Event()
        LAUNCHER._attach_shutdown_route(self.server, TOKEN, self._stop)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _stop(self):
        self.stopped.set()

    def send(self, headers, body=b"", *, path="/__desktop_shutdown", host=None, close_write=False):
        """Send raw bytes so duplicate and malformed headers survive unchanged."""
        lines = [f"POST {path} HTTP/1.1", f"Host: {host or f'127.0.0.1:{self.port}'}"]
        lines += [f"{name}: {value}" for name, value in headers]
        request = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            connection.sendall(request)
            if close_write:
                connection.shutdown(socket.SHUT_WR)
            response = b""
            while chunk := connection.recv(4096):
                response += chunk
        return int(response.split(b" ", 2)[1])

    def assert_rejected(self, status):
        self.assertEqual(status, 403)
        self.assertFalse(self.stopped.wait(timeout=0.2))

    # -- 19B-D03 ---------------------------------------------------------
    def test_single_valid_header_stops(self):
        self.assertEqual(self.send([(HEADER, TOKEN)]), 200)
        self.assertTrue(self.stopped.wait(timeout=5))

    def test_header_name_is_case_insensitive(self):
        self.assertEqual(self.send([(HEADER.upper(), TOKEN)]), 200)

    def test_missing_wrong_malformed_and_query_tokens_are_rejected(self):
        self.assert_rejected(self.send([]))
        for value in ("wrong", "", f"{TOKEN} {TOKEN}", f"{TOKEN},{TOKEN}", "tök"):
            with self.subTest(value=value):
                self.assert_rejected(self.send([(HEADER, value)]))
        self.assert_rejected(self.send([], path=f"/__desktop_shutdown?token={TOKEN}"))

    def test_repeated_headers_are_rejected(self):
        for label, headers in {
            "valid then invalid": [(HEADER, TOKEN), (HEADER, "wrong")],
            "invalid then valid": [(HEADER, "wrong"), (HEADER, TOKEN)],
            "two identical valid": [(HEADER, TOKEN), (HEADER, TOKEN)],
            "mixed case names": [(HEADER.lower(), TOKEN), (HEADER.upper(), TOKEN)],
        }.items():
            with self.subTest(label):
                self.stopped.clear()
                self.assert_rejected(self.send(headers))

    # -- 19B-D04 ---------------------------------------------------------
    def test_rejected_body_is_consumed_before_answering(self):
        handler = self.server.RequestHandlerClass
        original = handler._discard_unread_body
        consumed = []

        def spy(request):
            before = request.rfile.tell() if request.rfile.seekable() else None
            consumed.append(before)
            original(request)

        with patch.object(handler, "_discard_unread_body", spy):
            body = b"x" * 4096
            self.assert_rejected(self.send([("Content-Length", str(len(body)))], body))
            self.assert_rejected(self.send(
                [("Content-Length", str(len(body)))], body, host=f"attacker.example:{self.port}"
            ))
        self.assertEqual(len(consumed), 2)

    def test_small_complete_body_never_resets_the_connection(self):
        body = b"x" * 65536
        for _ in range(10):
            self.assertEqual(self.send([("Content-Length", str(len(body)))], body), 403)
        self.assertFalse(self.stopped.is_set())

    def test_malformed_or_excessive_length_is_answered_without_reading(self):
        for length in ("abc", "-1", "65537", "999999999999"):
            with self.subTest(length=length):
                started = time.monotonic()
                self.assert_rejected(self.send([("Content-Length", length)]))
                self.assertLess(time.monotonic() - started, 1.5)

    def test_incomplete_body_is_abandoned_after_the_read_timeout(self):
        started = time.monotonic()
        self.assert_rejected(self.send([("Content-Length", "4096")], b"partial"))
        self.assertLess(time.monotonic() - started, 6.0)
        # A client that gives up sending is answered as well.
        self.assert_rejected(
            self.send([("Content-Length", "4096")], b"partial", close_write=True)
        )

    def test_legitimate_shutdown_still_works_after_rejections(self):
        self.assert_rejected(self.send([("Content-Length", "4096")], b"x" * 4096))
        url = f"http://127.0.0.1:{self.port}/"
        self.assertTrue(LAUNCHER._is_healthy(url))
        status, _body = LAUNCHER._local_request(
            url, "POST", "/__desktop_shutdown", timeout=5, headers={HEADER: TOKEN}
        )
        self.assertEqual(status, 200)
        self.assertTrue(self.stopped.wait(timeout=5))


class _HostRecorder(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.server.hosts.append(self.headers.get_all("Host"))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        return None


class LocalRequestHostTests(IsolatedStateTestCase):
    """19B-D05: callers cannot replace the validated Host header."""

    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _HostRecorder)
        self.server.hosts = []
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/"

    def request(self, headers=None):
        return LAUNCHER._local_request(self.url, "GET", "/", timeout=5, headers=headers)

    def test_ordinary_request_sends_exactly_the_loopback_host(self):
        self.assertEqual(self.request({"X-Other": "1"})[0], 200)
        self.assertEqual(self.server.hosts, [[f"127.0.0.1:{self.port}"]])

    def test_every_spelling_of_a_caller_host_is_refused_before_connecting(self):
        for headers in (
            {"Host": "override.example"}, {"host": "override.example"},
            {"hOsT": "override.example"}, {"HOST ": "override.example"},
            {b"Host": "override.example"}, {"Host": "a.example", "host": "b.example"},
        ):
            with self.subTest(headers=headers), \
                    patch.object(LAUNCHER.http.client, "HTTPConnection") as connection:
                with self.assertRaisesRegex(ValueError, "Host header"):
                    self.request(headers)
                connection.assert_not_called()
        self.assertEqual(self.server.hosts, [])
