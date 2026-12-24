"""Task 14A launcher, frontend and package-staging regression checks."""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.build_release_package import normalize_staged_tree
from tunnelome_gui.server import create_server

ROOT = Path(__file__).resolve().parents[1]


def load_local(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LAUNCHER = load_local("desktop_launcher_14a", ROOT / "packaging" / "desktop_launcher.py")
CORE_VALIDATOR = load_local("core_validator_14a", ROOT / "packaging" / "validate_bundled_core.py")


class LauncherHardeningTests(unittest.TestCase):
    def test_token_state_is_private_and_second_launch_reuses_server(self):
        server = create_server(port=0, repo_root=ROOT)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            with tempfile.TemporaryDirectory() as temporary, patch.dict(
                os.environ, {"TUNNELOME_STATE_DIR": temporary, "TUNNELOME_NO_DIALOGS": "1"}
            ):
                LAUNCHER._write_instance_state(os.getpid(), "127.0.0.1", port, "secret")
                instance = Path(temporary) / "instance.json"
                if os.name != "nt":
                    self.assertEqual(instance.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(Path(temporary).stat().st_mode & 0o777, 0o700)
                with patch.object(
                    LAUNCHER, "_bind_server_with_safe_port",
                    side_effect=AssertionError("second server must not be created"),
                ):
                    self.assertEqual(LAUNCHER.main(["--headless", "--no-browser"]), 0)
                self.assertTrue(instance.exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_shutdown_still_requires_loopback_host_and_valid_token(self):
        server = create_server(port=0, repo_root=ROOT)
        stopped = threading.Event()
        LAUNCHER._attach_shutdown_route(server, "secret-14a", lambda: (stopped.set(), server.shutdown()))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.putrequest("POST", "/__desktop_shutdown?token=secret-14a", skip_host=True)
            connection.putheader("Host", f"attacker.example:{port}")
            connection.endheaders()
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 403)
            self.assertFalse(stopped.is_set())
            connection.close()
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("POST", "/__desktop_shutdown?token=secret-14a")
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 200)
            self.assertTrue(stopped.wait(timeout=5))
            connection.close()
        finally:
            server.server_close()
            thread.join(timeout=5)


class PackagingHygieneTests(unittest.TestCase):
    def test_modes_bytecode_and_manifest_path_validation(self):
        result = CORE_VALIDATOR.validate_bundled_core(
            ROOT / "examples" / "synthetic_ensemble" / "manifest.json"
        )
        self.assertEqual(result, {"schema_version": "1.1", "tunnels": 2, "points": 9, "qc": "pass"})
        with tempfile.TemporaryDirectory() as temporary:
            stage = Path(temporary)
            launcher = stage / "packaging" / "desktop_launcher.py"
            launcher.parent.mkdir()
            launcher.write_text("# launcher\n", encoding="utf-8")
            launcher.chmod(0o777)
            payload = stage / "payload.txt"
            payload.write_text("data\n", encoding="utf-8")
            payload.chmod(0o777)
            normalize_staged_tree(stage)
            self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)
            self.assertEqual(payload.stat().st_mode & 0o777, 0o644)
            bytecode = stage / "tunnelome_core" / "__pycache__" / "models.pyc"
            bytecode.parent.mkdir(parents=True)
            bytecode.write_bytes(b"generated")
            with self.assertRaisesRegex(SystemExit, "bytecode"):
                normalize_staged_tree(stage)

    def test_frontend_uses_safe_options_effective_tolerance_and_synced_harness(self):
        app = (ROOT / "tunnelome_gui" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("$('dataset-select').replaceChildren", app)
        self.assertNotIn("$('dataset-select').innerHTML", app)
        plots = (ROOT / "tunnelome_gui" / "static" / "plots.js").read_text(encoding="utf-8")
        self.assertIn("pair?.effective_tolerance_angstrom", plots)
        self.assertIn("relativeNote", plots)
        help_source = (ROOT / "tunnelome_gui" / "static" / "provenance.js").read_text(encoding="utf-8")
        self.assertNotIn("ABOUT TASK 07A", help_source)
        harness = (ROOT / "tests" / "browser_gui.py").read_text(encoding="utf-8")
        self.assertIn('self.page.evaluate("() => window.tunnelomeApp.state.plotQueue")', harness)


if __name__ == "__main__":
    unittest.main()
