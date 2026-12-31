"""Task 19A regression tests: verification cache, launcher transport and Win32.

All data and tokens here are synthetic.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests._state_isolation import IsolatedStateTestCase
from tests.test_physicochemistry_gui import ExtendedFixture
from tunnelome_core.dataset_bundle import bundle_generation, create_bundle
from tunnelome_core.verified_io import pinned_reads, read_bytes, sha256_path
from tunnelome_gui.data import DatasetError, DatasetLoader
from tunnelome_gui.server import create_server

ROOT = Path(__file__).resolve().parents[1]


def _load_launcher():
    spec = importlib.util.spec_from_file_location(
        "desktop_launcher_19a", ROOT / "packaging" / "desktop_launcher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LAUNCHER = _load_launcher()


def _same_size_edit(payload: bytes) -> bytes:
    """Change one byte without changing the length."""
    return payload[:-1] + (b" " if payload[-1:] == b"\n" else b"\n")


def _rewrite_keeping_times(path: Path, payload: bytes, stat: os.stat_result) -> None:
    path.write_bytes(payload)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


class VerificationCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = tempfile.TemporaryDirectory()
        base = Path(cls.shared.name)
        cls.fixture = ExtendedFixture(base)
        cls.pristine = Path(create_bundle(cls.fixture.extended, base / "bundle")["bundle_dir"])

    @classmethod
    def tearDownClass(cls):
        cls.shared.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.bundle = Path(self.temporary.name) / "bundle"
        shutil.copytree(self.pristine, self.bundle)
        self.loader = DatasetLoader(ROOT)
        self.dataset_id = self.loader.open_bundle(self.bundle)["dataset_id"]
        self.loader.load(self.dataset_id)

    def _targets(self) -> dict[str, Path]:
        return {
            "index": self.bundle / "bundle.json",
            "manifest": self.bundle / "manifest.json",
            "nested payload": next((self.bundle / "sources").rglob("layers.json")),
        }

    def _assert_rejected(self):
        with self.assertRaises(DatasetError):
            self.loader.load(self.dataset_id)
        with self.assertRaises(DatasetError):
            self.loader.physicochemistry_layers(
                self.dataset_id, self.fixture.member_id, "Hydropathy"
            )

    def test_same_size_rewrite_with_restored_mtime_is_rejected_repeatedly(self):
        for label, target in self._targets().items():
            with self.subTest(label):
                original, stat = target.read_bytes(), target.stat()
                token = bundle_generation(self.bundle)
                changed = _same_size_edit(original)
                if label == "index":
                    # Alter one recorded digest; whitespace alone stays a valid index.
                    at = original.index(b'"sha256": "') + len(b'"sha256": "')
                    changed = original[:at] + (b"0" if original[at:at + 1] != b"0" else b"1") + original[at + 1:]
                _rewrite_keeping_times(target, changed, stat)
                self.assertEqual(target.stat().st_size, stat.st_size)
                self.assertEqual(target.stat().st_mtime_ns, stat.st_mtime_ns)
                self.assertNotEqual(bundle_generation(self.bundle), token)
                for _attempt in range(3):
                    self._assert_rejected()
                _rewrite_keeping_times(target, original, stat)
                self.assertEqual(bundle_generation(self.bundle), token)
                self.loader.load(self.dataset_id)

    def test_replacement_with_preserved_size_and_times_is_rejected(self):
        target = self._targets()["nested payload"]
        original, stat = target.read_bytes(), target.stat()
        substitute = Path(self.temporary.name) / "substitute"
        _rewrite_keeping_times(substitute, _same_size_edit(original), stat)
        os.replace(substitute, target)
        self.assertEqual(target.stat().st_mtime_ns, stat.st_mtime_ns)
        self._assert_rejected()

    def test_added_and_removed_nested_files_are_rejected(self):
        extra = self.bundle / "sources" / "unindexed.txt"
        extra.write_text("x", encoding="utf-8")
        self._assert_rejected()
        extra.unlink()
        self.loader.load(self.dataset_id)
        self._targets()["nested payload"].unlink()
        self._assert_rejected()

    def test_unchanged_bundle_reuses_verification(self):
        import tunnelome_gui.data as data_module

        with patch.object(data_module, "verify_bundle", wraps=data_module.verify_bundle) as verified:
            for _ in range(3):
                self.loader.load(self.dataset_id)
                self.loader.physicochemistry_layers(
                    self.dataset_id, self.fixture.member_id, "LogP"
                )
        self.assertEqual(verified.call_count, 0)

    def test_mutation_during_full_verification_is_rejected(self):
        import tunnelome_gui.data as data_module

        real = data_module.verify_bundle
        target = self._targets()["nested payload"]

        def verify_then_mutate(candidate):
            metadata = real(candidate)
            _rewrite_keeping_times(target, _same_size_edit(target.read_bytes()), target.stat())
            return metadata

        loader = DatasetLoader(ROOT)
        with patch.object(data_module, "verify_bundle", verify_then_mutate):
            with self.assertRaises(DatasetError):
                loader.open_bundle(self.bundle)
        self.assertEqual(loader._bundle_verifications.diagnostics()["entries"], 0)

    def _load_while_mutating(self, loader: DatasetLoader, dataset_id: str):
        """Load, rewriting the payload after the trust decision and before parsing."""
        import tunnelome_gui.data as data_module

        target = self._targets()["nested payload"]
        original, stat = target.read_bytes(), target.stat()
        real_import = data_module.import_ensemble
        seen: list[bytes] = []

        def mutate_then_import(*args, **kwargs):
            _rewrite_keeping_times(target, b"{" * len(original), stat)
            seen.append(read_bytes(target))
            return real_import(*args, **kwargs)

        with patch.object(data_module, "import_ensemble", mutate_then_import):
            loader.load(dataset_id)
        return original, seen

    def test_parser_sees_the_bytes_verified_in_the_same_operation(self):
        loader = DatasetLoader(ROOT)
        dataset_id = loader.open_bundle(self.bundle)["dataset_id"]
        loader._bundle_verifications.clear()  # force full verification inside load()
        original, seen = self._load_while_mutating(loader, dataset_id)
        self.assertEqual(seen, [original], "parser must see the verified bytes")
        with self.assertRaises(DatasetError):
            loader.load(dataset_id)

    def test_mutation_after_a_warm_token_check_is_never_parsed(self):
        loader = DatasetLoader(ROOT)
        dataset_id = loader.open_bundle(self.bundle)["dataset_id"]
        with self.assertRaises(DatasetError):
            self._load_while_mutating(loader, dataset_id)


class PinnedReadTests(unittest.TestCase):
    def test_pin_is_per_operation_and_per_thread(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "a.txt"
            target.write_bytes(b"first")
            other_thread: list[bytes] = []
            with pinned_reads():
                digest = sha256_path(target)
                target.write_bytes(b"other")
                with pinned_reads():
                    self.assertEqual(read_bytes(target), b"first")
                self.assertEqual(sha256_path(target), digest)
                worker = threading.Thread(target=lambda: other_thread.append(read_bytes(target)))
                worker.start()
                worker.join()
            self.assertEqual(other_thread, [b"other"])
            self.assertEqual(read_bytes(target), b"other")


class _Recorder(BaseHTTPRequestHandler):
    """Stands in for a proxy or hostile server and records what reaches it."""

    def _record(self):
        self.server.seen.append((self.command, self.path, dict(self.headers)))
        if self.path.endswith("/api/health") and self.server.healthy:
            status, body = 200, json.dumps({"status": "ok", "service": "tunnelome-workbench"}).encode()
        elif self.server.redirect_to and self.command == "POST":
            self.send_response(307)
            self.send_header("Location", self.server.redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        else:
            status, body = 403, b"{}"
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _record

    def log_message(self, *args):
        pass


def _serve(test: unittest.TestCase, server: ThreadingHTTPServer) -> int:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    test.addCleanup(stop)
    return int(server.server_address[1])


def _recorder(test: unittest.TestCase, *, healthy=False, redirect_to=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    server.seen, server.healthy, server.redirect_to = [], healthy, redirect_to
    return server, _serve(test, server)


class LauncherTransportTests(IsolatedStateTestCase):
    TOKEN = "synthetic-token-19A-not-a-secret"

    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        environment = patch.dict(os.environ, {"TUNNELOME_STATE_DIR": str(self.state)})
        environment.start()
        self.addCleanup(environment.stop)

    def _instance(self, port: int, url: str | None = None):
        LAUNCHER._write_instance_state(4242, "127.0.0.1", port, self.TOKEN)
        if url is not None:
            path = LAUNCHER.instance_file()
            data = json.loads(path.read_text(encoding="utf-8"))
            data["url"] = url
            path.write_text(json.dumps(data), encoding="utf-8")

    def _log_text(self) -> str:
        path = LAUNCHER.log_path()
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _workbench(self):
        server = create_server(port=0, repo_root=ROOT)
        stopped = threading.Event()
        LAUNCHER._attach_shutdown_route(
            server, self.TOKEN, lambda: (stopped.set(), server.shutdown())
        )
        return server, _serve(self, server), stopped

    def test_hostile_proxy_environment_receives_nothing(self):
        proxy, proxy_port = _recorder(self, healthy=True)
        address = f"http://127.0.0.1:{proxy_port}"
        for no_proxy in ("", "example.invalid"):
            with self.subTest(no_proxy=no_proxy):
                _server, port, stopped = self._workbench()
                self._instance(port)
                names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
                environment = {name: address for name in names}
                environment.update({name.lower(): address for name in names})
                environment.update(NO_PROXY=no_proxy, no_proxy=no_proxy)
                with patch.dict(os.environ, environment):
                    url = f"http://127.0.0.1:{port}/"
                    self.assertTrue(LAUNCHER._is_healthy(url))
                    self.assertIsNotNone(LAUNCHER._fetch_workbench_health(url))
                    self.assertEqual(LAUNCHER.stop_running_instance(timeout=3.0), 0)
                self.assertTrue(stopped.wait(timeout=5))
                self.assertEqual(proxy.seen, [])
        self.assertNotIn(self.TOKEN, self._log_text())

    def test_token_travels_only_in_the_header(self):
        server, port = _recorder(self, healthy=True)
        self._instance(port)
        self.assertEqual(LAUNCHER.stop_running_instance(timeout=1.0), 1)
        posts = [item for item in server.seen if item[0] == "POST"]
        self.assertEqual([item[1] for item in posts], ["/__desktop_shutdown"])
        self.assertEqual(posts[0][2].get("X-Tunnelome-Stop-Token"), self.TOKEN)
        self.assertNotIn(self.TOKEN, "".join(item[1] for item in server.seen))
        self.assertNotIn(self.TOKEN, self._log_text())

    def test_redirect_is_not_followed(self):
        target, target_port = _recorder(self)
        _server, port = _recorder(
            self, healthy=True, redirect_to=f"http://127.0.0.1:{target_port}/steal"
        )
        self._instance(port)
        self.assertEqual(LAUNCHER.stop_running_instance(timeout=1.0), 1)
        self.assertEqual(target.seen, [])

    def test_non_loopback_or_credentialed_url_gets_no_request(self):
        server, port = _recorder(self, healthy=True)
        for url in (f"http://192.0.2.1:{port}/", f"http://user@127.0.0.1:{port}/",
                    f"https://127.0.0.1:{port}/", f"http://127.0.0.1:{port}/extra"):
            with self.subTest(url=url):
                self._instance(port, url=url)
                with patch.object(http.client.HTTPConnection, "request") as request:
                    LAUNCHER.stop_running_instance(timeout=1.0)
                request.assert_not_called()
        self.assertEqual(server.seen, [])

    def test_token_is_withheld_from_a_non_workbench_listener(self):
        server, port = _recorder(self, healthy=False)
        self._instance(port)
        self.assertEqual(LAUNCHER.stop_running_instance(timeout=1.0), 0)
        self.assertEqual([item for item in server.seen if item[0] == "POST"], [])

    def test_server_rejects_missing_wrong_and_query_tokens(self):
        _server, port, stopped = self._workbench()
        attempts = (
            ("/__desktop_shutdown", {}),
            ("/__desktop_shutdown", {"X-Tunnelome-Stop-Token": "wrong"}),
            ("/__desktop_shutdown", {"X-Tunnelome-Stop-Token": "caf\u00e9"}),
            (f"/__desktop_shutdown?token={self.TOKEN}", {}),
            ("/__desktop_shutdown", {"X-Tunnelome-Stop-Token": self.TOKEN,
                                     "Host": "attacker.example"}),
        )
        for path, headers in attempts:
            with self.subTest(path=path.split("?")[0], headers=sorted(headers)):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                connection.request("POST", path, headers=headers)
                response = connection.getresponse()
                response.read()
                connection.close()
                self.assertEqual(response.status, 403)
                self.assertFalse(stopped.is_set())
        self.assertNotIn(self.TOKEN, self._log_text())


def _find_own_window(class_name: str | None, title: str | None):
    """Return a top-level window created by this test process, or None.

    A lookup by class or title alone can match an installed Workbench that the
    developer has open, and a posted message would then close it.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    handle = None
    while True:
        handle = user32.FindWindowExW(None, handle, class_name, title)
        if not handle:
            return None
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == os.getpid():
            return handle


@unittest.skipUnless(os.name == "nt", "native Win32 behaviour")
class NativeWin32Tests(IsolatedStateTestCase):
    def test_prototypes_are_declared_and_pointer_sized(self):
        import ctypes
        from ctypes import wintypes

        user32, kernel32, gdi32 = LAUNCHER._load_win32()
        self.assertIs(user32.CreateWindowExW.restype, wintypes.HWND)
        self.assertEqual(len(user32.CreateWindowExW.argtypes), 12)
        for function in (kernel32.GetModuleHandleW, user32.LoadCursorW,
                         user32.LoadImageW, user32.GetSysColorBrush):
            self.assertEqual(ctypes.sizeof(function.restype), ctypes.sizeof(ctypes.c_void_p))
            self.assertIsNotNone(function.argtypes)
        self.assertEqual(kernel32.GetModuleHandleW(None) & 0xFFFF, 0)
        self.assertTrue(user32.LoadCursorW(None, 32512))
        self.assertTrue(user32.GetSysColorBrush(15))
        self.assertIsNone(user32.LoadImageW(None, "Z:\\missing.ico", 1, 0, 0, 0x10))

    def _drive_window(self, message: int, wparam: int) -> int:
        user32, _kernel32, _gdi32 = LAUNCHER._load_win32()
        from ctypes import wintypes

        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        class_name = f"TunnelomeWorkbenchControlWindowTest{os.getpid()}"
        renamed = patch.object(LAUNCHER, "CONTROL_WINDOW_CLASS", class_name)
        renamed.start()
        self.addCleanup(renamed.stop)
        stops: list[int] = []
        failures: list[BaseException] = []

        def run():
            try:
                LAUNCHER._run_windows_control_window(
                    "http://127.0.0.1:1/", False, lambda: stops.append(1)
                )
            except BaseException as exc:  # reported to the test thread
                failures.append(exc)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        deadline = time.monotonic() + 10
        handle = None
        while not handle and worker.is_alive() and time.monotonic() < deadline:
            handle = _find_own_window(class_name, None)
            time.sleep(0.05)
        self.assertTrue(handle, f"control window did not appear: {failures}")
        time.sleep(0.2)
        user32.PostMessageW(handle, message, wparam, 0)
        worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        return len(stops)

    def test_control_window_closes_and_can_be_reopened(self):
        WM_CLOSE, WM_COMMAND, ID_STOP = 0x0010, 0x0111, 102
        self.assertEqual(self._drive_window(WM_CLOSE, 0), 1)
        self.assertEqual(self._drive_window(WM_COMMAND, ID_STOP), 1)

    @unittest.skipUnless(os.environ.get("TUNNELOME_NATIVE_UI") == "1",
                         "set TUNNELOME_NATIVE_UI=1 to open the real folder chooser")
    def test_native_folder_chooser_cancel_twice(self):
        from ctypes import wintypes

        from tunnelome_gui.folder_picker import _pick_windows

        user32, _kernel32, _gdi32 = LAUNCHER._load_win32()
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        for round_number in range(2):
            title = f"Tunnelome 19A chooser test {round_number}"
            results: list[object] = []
            worker = threading.Thread(
                target=lambda: results.append(_pick_windows(title, str(ROOT))), daemon=True
            )
            worker.start()
            deadline = time.monotonic() + 15
            handle = None
            while not handle and worker.is_alive() and time.monotonic() < deadline:
                handle = _find_own_window("#32770", title)
                time.sleep(0.05)
            self.assertTrue(handle, "folder chooser did not appear")
            time.sleep(0.5)
            user32.PostMessageW(handle, 0x0111, 2, 0)  # WM_COMMAND, IDCANCEL
            worker.join(timeout=15)
            self.assertFalse(worker.is_alive())
            self.assertEqual(results, [None])


if __name__ == "__main__":
    unittest.main()
