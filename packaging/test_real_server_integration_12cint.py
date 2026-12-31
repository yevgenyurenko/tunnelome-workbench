"""Real create_server HTTP integration tests for Task 12C-INTEGRATE."""

from __future__ import annotations

import http.client
import importlib.util
import json
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_LAUNCHER_PATH = Path(__file__).resolve().parent / "desktop_launcher.py"
_SPEC = importlib.util.spec_from_file_location("tunnelome_desktop_launcher_12cint", _LAUNCHER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
desktop_launcher = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = desktop_launcher
_SPEC.loader.exec_module(desktop_launcher)

from tests._state_isolation import IsolatedStateTestCase  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402


class RealServerIntegration12CINTTests(IsolatedStateTestCase):
    def test_real_create_server_post_delegation_security_and_shutdown(self) -> None:
        srv = create_server(host="127.0.0.1", port=0, repo_root=ROOT)
        port = srv.server_address[1]
        stopped = threading.Event()
        token = "integration-token-12cint"
        desktop_launcher._attach_shutdown_route(srv, token, lambda: (stopped.set(), srv.shutdown()))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Invalid Host header MUST be rejected (400 or 403)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/datasets/open", body=b"{}", headers={"Host": "evil.example.com", "Content-Type": "application/json"})
            resp = conn.getresponse()
            resp.read()
            self.assertIn(resp.status, (400, 403), f"Expected 400/403 for invalid Host, got {resp.status}")
            conn.close()

            # 2. Invalid Origin header MUST be rejected (403)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/datasets/open",
                body=b"{}",
                headers={
                    "Host": f"127.0.0.1:{port}",
                    "Origin": "https://evil.example.com",
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403, f"Expected 403 for invalid Origin, got {resp.status}")
            conn.close()

            # 3. Legitimate POST /api/datasets/open MUST delegate to real server handler (not 404 from shutdown wrapper)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            payload = json.dumps({"dataset_id": "nonexistent_for_delegation_check"}).encode("utf-8")
            conn.request(
                "POST",
                "/api/datasets/open",
                body=payload,
                headers={
                    "Host": f"127.0.0.1:{port}",
                    "Origin": f"http://127.0.0.1:{port}",
                    "Content-Type": "application/json",
                    "Content-Length": str(len(payload)),
                },
            )
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace")
            # Real handler returns JSON error (400/404) or 200 if dataset exists; never empty HTML 404 from shutdown stub
            self.assertTrue(body.strip().startswith("{"), f"Expected JSON from real /api/datasets/open handler, got status={resp.status} body={body[:200]!r}")
            conn.close()

            # 4. Invalid shutdown token MUST return 403 and NOT stop server
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/__desktop_shutdown", headers={"Host": f"127.0.0.1:{port}", "X-Tunnelome-Stop-Token": "wrong"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403)
            self.assertFalse(stopped.is_set())
            conn.close()

            # 5. Valid shutdown token stops real server cleanly
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/__desktop_shutdown", headers={"Host": f"127.0.0.1:{port}", "X-Tunnelome-Stop-Token": token})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 200)
            self.assertTrue(stopped.wait(timeout=5))
            conn.close()
        finally:
            srv.server_close()

    def test_four_binary_icon_assets_valid(self) -> None:
        assets = ROOT / "packaging" / "assets"
        png_magic = b"\x89PNG\r\n\x1a\n"
        ico_magic = b"\x00\x00\x01\x00"
        for name in ("tunnelome-64.png", "tunnelome-128.png", "tunnelome-256.png"):
            data = (assets / name).read_bytes()
            self.assertGreater(len(data), 100, f"{name} unexpectedly small")
            self.assertTrue(data.startswith(png_magic), f"{name} invalid PNG header")
        ico = (assets / "tunnelome.ico").read_bytes()
        self.assertGreater(len(ico), 100, "tunnelome.ico unexpectedly small")
        self.assertTrue(ico.startswith(ico_magic), "tunnelome.ico invalid ICO header")


if __name__ == "__main__":
    unittest.main()
