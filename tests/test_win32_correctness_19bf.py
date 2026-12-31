"""Task 19B-F (19B-D06..D08): message loop, COM apartment and dialog ownership.

Mocked tests never create windows. Native tests only create hidden windows of
their own, or fail before any dialog is shown.
"""
from __future__ import annotations

import ctypes
import importlib.util
import os
import subprocess
import sys
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from tests._state_isolation import IsolatedStateTestCase
from tunnelome_gui import folder_picker

ROOT = Path(__file__).resolve().parents[1]


def _load_launcher():
    spec = importlib.util.spec_from_file_location(
        "desktop_launcher_19bf_win32", ROOT / "packaging" / "desktop_launcher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LAUNCHER = _load_launcher()


@unittest.skipUnless(os.name == "nt", "ctypes.WinError exists only on Windows")
class MessageLoopTests(IsolatedStateTestCase):
    """19B-D06."""

    def pump(self, *results, last_error=1400):
        user32 = MagicMock()
        user32.GetMessageW.side_effect = list(results)
        msg = LAUNCHER.ctypes.wintypes.MSG()
        with patch.object(LAUNCHER.ctypes, "get_last_error", return_value=last_error):
            LAUNCHER._pump_messages(user32, 1234, msg)
        return user32

    def test_positive_results_are_dispatched_until_quit(self):
        user32 = self.pump(1, 1, 0)
        self.assertEqual(user32.TranslateMessage.call_count, 2)
        self.assertEqual(user32.DispatchMessageW.call_count, 2)
        user32.DestroyWindow.assert_not_called()

    def test_quit_returns_without_dispatching(self):
        user32 = self.pump(0)
        user32.DispatchMessageW.assert_not_called()
        user32.DestroyWindow.assert_not_called()

    def test_failure_raises_the_windows_error_and_destroys_the_window(self):
        user32 = MagicMock()
        user32.GetMessageW.side_effect = [1, -1]
        msg = LAUNCHER.ctypes.wintypes.MSG()
        with patch.object(LAUNCHER.ctypes, "get_last_error", return_value=1400), \
                self.assertRaises(OSError) as caught:
            LAUNCHER._pump_messages(user32, 1234, msg)
        self.assertEqual(caught.exception.winerror, 1400)
        self.assertEqual(user32.DispatchMessageW.call_count, 1)
        user32.DestroyWindow.assert_called_once_with(1234)

    def test_control_window_still_unregisters_its_class_when_the_loop_fails(self):
        user32, kernel32, gdi32 = MagicMock(), MagicMock(), MagicMock()
        user32.RegisterClassW.return_value = 1
        user32.CreateWindowExW.return_value = 1234
        user32.LoadImageW.return_value = 99
        user32.LoadCursorW.return_value = 1
        user32.GetMessageW.return_value = -1
        kernel32.GetModuleHandleW.return_value = 0x10000
        with patch.object(LAUNCHER, "_load_win32", return_value=(user32, kernel32, gdi32)), \
                patch.object(LAUNCHER.ctypes, "get_last_error", return_value=5), \
                self.assertRaises(OSError):
            LAUNCHER._run_windows_control_window("http://127.0.0.1:1/", False, lambda: None)
        user32.DestroyWindow.assert_called_once_with(1234)
        user32.UnregisterClassW.assert_called_once()
        user32.DestroyIcon.assert_called_once_with(99)


@unittest.skipUnless(os.name == "nt", "COM apartments exist only on Windows")
class ComApartmentTests(unittest.TestCase):
    """19B-D07."""

    def run_picker(self, init_result: int):
        ole32, shell32 = MagicMock(), MagicMock()
        ole32.CoInitializeEx.return_value = init_result
        # REGDB_E_CLASSNOTREG: stop before any dialog would be created.
        ole32.CoCreateInstance.return_value = -2147221164
        libraries = {"ole32": ole32, "shell32": shell32}
        with patch.object(ctypes, "WinDLL", side_effect=lambda name, *a, **k: libraries[name]), \
                self.assertRaises(folder_picker.FolderPickerUnavailable) as caught:
            folder_picker._pick_windows("synthetic", "")
        return ole32, str(caught.exception)

    def test_successful_initialization_is_balanced_once(self):
        for result in (0, 1):  # S_OK, S_FALSE
            with self.subTest(result=result):
                ole32, message = self.run_picker(result)
                self.assertIn("could not be created", message)
                ole32.CoCreateInstance.assert_called_once()
                ole32.CoUninitialize.assert_called_once_with()

    def test_failed_initialization_is_reported_and_never_uninitialized(self):
        cases = {
            "RPC_E_CHANGED_MODE": (-2147417850, "incompatible COM apartment (0x80010106)"),
            "CO_E_NOTINITIALIZED": (-2147221008, "COM initialization failed (0x800401F0)"),
            "E_OUTOFMEMORY": (-2147024882, "COM initialization failed (0x8007000E)"),
        }
        for label, (result, expected) in cases.items():
            with self.subTest(label):
                ole32, message = self.run_picker(result)
                self.assertIn(expected, message)
                ole32.CoCreateInstance.assert_not_called()
                ole32.CoUninitialize.assert_not_called()

    def test_native_multithreaded_apartment_uses_the_error_path(self):
        outcome: list[BaseException | str | None] = []

        def in_mta_thread():
            ole32 = ctypes.WinDLL("ole32")
            if ole32.CoInitializeEx(None, 0) < 0:  # COINIT_MULTITHREADED
                outcome.append("setup failed")
                return
            try:
                outcome.append(folder_picker._pick_windows("synthetic", ""))
            except folder_picker.FolderPickerUnavailable as exc:
                outcome.append(exc)
            finally:
                ole32.CoUninitialize()

        thread = threading.Thread(target=in_mta_thread, daemon=True)
        thread.start()
        thread.join(timeout=20)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(outcome[0], folder_picker.FolderPickerUnavailable)
        self.assertIn("0x80010106", str(outcome[0]))


class _FakeWindows:
    """Top-level dialogs as ``(handle, owner_pid)``; pid ``None`` means destroyed."""

    def __init__(self, *windows):
        self.windows = list(windows)

    def FindWindowExW(self, _parent, after, class_name, _title):  # noqa: N802
        assert class_name == "#32770"
        handles = [handle for handle, _pid in self.windows]
        start = 0 if after is None else handles.index(after) + 1
        return handles[start] if start < len(handles) else None

    def GetWindowThreadProcessId(self, handle, owner):  # noqa: N802
        pid = dict(self.windows)[handle]
        if pid is None:
            return 0
        owner._obj.value = pid
        return 1


class DialogOwnershipTests(unittest.TestCase):
    """19B-D08."""

    def find(self, *windows, pid=100):
        return folder_picker._find_own_dialog(_FakeWindows(*windows), "title", pid)

    def test_own_dialog_is_selected(self):
        self.assertEqual(self.find((11, 100)), 11)

    def test_foreign_dialog_is_ignored(self):
        self.assertIsNone(self.find((11, 200)))

    def test_own_dialog_is_picked_from_several_with_the_same_title(self):
        self.assertEqual(self.find((11, 200), (12, 300), (13, 100), (14, 200)), 13)

    def test_no_dialog(self):
        self.assertIsNone(self.find())

    def test_destroyed_handle_is_skipped(self):
        self.assertIsNone(self.find((11, None)))
        self.assertEqual(self.find((11, None), (12, 100)), 12)


_FOREIGN_WINDOW = """
import ctypes, sys
from ctypes import wintypes
user32 = ctypes.WinDLL("user32")
user32.CreateWindowExW.restype = wintypes.HWND
handle = user32.CreateWindowExW(0, "#32770", sys.argv[1], 0, 0, 0, 0, 0, None, None, None, None)
print(int(bool(handle)), flush=True)
sys.stdin.readline()
"""


@unittest.skipUnless(os.name == "nt", "native Win32 windows")
class NativeDialogOwnershipTests(unittest.TestCase):
    """Hidden windows only; nothing is shown, raised or closed."""

    def setUp(self):
        from ctypes import wintypes

        self.user32 = ctypes.WinDLL("user32")
        folder_picker._declare_dialog_search(self.user32)
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.DestroyWindow.argtypes = [wintypes.HWND]
        self.title = f"T19BF_{os.getpid()}_{uuid.uuid4().hex}"

    def own_window(self):
        handle = self.user32.CreateWindowExW(
            0, "#32770", self.title, 0, 0, 0, 0, 0, None, None, None, None
        )
        self.assertTrue(handle)
        self.addCleanup(self.user32.DestroyWindow, handle)
        return handle

    def foreign_window(self):
        child = subprocess.Popen(
            [sys.executable, "-c", _FOREIGN_WINDOW, self.title],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )

        def finish():
            child.communicate("\n", timeout=30)

        self.addCleanup(finish)
        self.assertEqual(child.stdout.readline().strip(), "1")
        return child

    def find(self, pid):
        return folder_picker._find_own_dialog(self.user32, self.title, pid)

    def test_only_the_dialog_of_the_requested_process_matches(self):
        self.assertIsNone(self.find(os.getpid()))
        child = self.foreign_window()
        self.assertIsNone(self.find(os.getpid()))
        own = self.own_window()
        self.assertEqual(self.find(os.getpid()), own)
        foreign = self.find(child.pid)
        if foreign is not None:  # a venv launcher may own a different pid
            self.assertNotEqual(foreign, own)
        self.user32.DestroyWindow(own)
        self.assertIsNone(self.find(os.getpid()))
