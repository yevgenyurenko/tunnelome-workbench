"""User-mediated native folder selection for the local Tunnelome Workbench.

The browser cannot read arbitrary local paths. Instead, a same-origin POST to the loopback
server asks this module to show the operating system's own folder chooser on the desktop.
Only the person sitting at the computer chooses the folder; the HTTP layer never supplies a
path, there is no directory listing endpoint and no file content is read here.

- Windows: the modern Explorer-style ``IFileDialog`` (``FOS_PICKFOLDERS``) through ctypes COM
  (standard library only; the embeddable Python runtime ships no Tkinter).
- Linux: ``zenity`` or ``kdialog`` when a graphical display is available.
- Otherwise a :class:`FolderPickerUnavailable` error is raised and the interface keeps the
  typed-path field as the advanced alternative.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

__all__ = ["FolderPickerBusy", "FolderPickerUnavailable", "pick_folder"]

_TITLES = {
    "bundle": "Select prepared dataset folder",
    "genuine": "Select genuine CYP3A4 dataset root",
}
_DEFAULT_TITLE = "Select folder"
_PICKER_LOCK = threading.Lock()
_LAST_DIRECTORY: dict[str, str] = {}


class FolderPickerUnavailable(RuntimeError):
    """No native folder chooser can be displayed in this environment."""


class FolderPickerBusy(RuntimeError):
    """A native folder chooser is already open in this Workbench instance."""


def pick_folder(purpose: str = "bundle") -> str | None:
    """Show the native folder chooser; return the selected absolute path or ``None`` on cancel."""
    if not _PICKER_LOCK.acquire(blocking=False):
        raise FolderPickerBusy("A folder chooser is already open for this Workbench window.")
    try:
        title = _TITLES.get(purpose, _DEFAULT_TITLE)
        initial = _LAST_DIRECTORY.get(purpose) or _LAST_DIRECTORY.get("*") or ""
        if not initial or not Path(initial).is_dir():
            initial = ""
        if os.name == "nt":
            selected = _pick_windows(title, initial)
        else:
            selected = _pick_posix(title, initial)
        if selected:
            chosen = Path(selected)
            if chosen.is_dir():
                resolved = str(chosen.resolve())
                _LAST_DIRECTORY[purpose] = resolved
                _LAST_DIRECTORY["*"] = resolved
                return resolved
        return None
    finally:
        _PICKER_LOCK.release()


# --------------------------------------------------------------------------- Windows (COM)
def _declare_dialog_search(user32) -> None:
    import ctypes
    from ctypes import wintypes

    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


def _find_own_dialog(user32, title: str, pid: int) -> int | None:
    """Return the dialog with ``title`` that belongs to process ``pid``, if any.

    Class and title alone can match another program's (or instance's) dialog.
    """
    import ctypes
    from ctypes import wintypes

    handle = None
    for _ in range(1000):  # bounded even if windows are reordered while walking
        handle = user32.FindWindowExW(None, handle, "#32770", title)
        if not handle:
            return None
        owner = wintypes.DWORD()
        # A zero thread id means the window has already been destroyed.
        if user32.GetWindowThreadProcessId(handle, ctypes.byref(owner)) and owner.value == pid:
            return handle
    return None


def _pick_windows(title: str, initial: str) -> str | None:
    import ctypes
    import uuid
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    def guid(text: str) -> _GUID:
        parsed = uuid.UUID(text)
        value = _GUID()
        value.Data1, value.Data2, value.Data3 = parsed.fields[0], parsed.fields[1], parsed.fields[2]
        for index, byte in enumerate(parsed.bytes[8:]):
            value.Data4[index] = byte
        return value

    CLSID_FILE_OPEN_DIALOG = guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")
    IID_IFILE_OPEN_DIALOG = guid("d57c7288-d4ad-4768-be02-9d969532d960")
    IID_ISHELL_ITEM = guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
    CLSCTX_INPROC_SERVER = 0x1
    COINIT_APARTMENTTHREADED = 0x2
    COINIT_DISABLE_OLE1DDE = 0x4
    FOS_PICKFOLDERS = 0x20
    FOS_FORCEFILESYSTEM = 0x40
    FOS_NOCHANGEDIR = 0x8
    FOS_PATHMUSTEXIST = 0x800
    SIGDN_FILESYSPATH = 0x80058000
    ERROR_CANCELLED_HRESULT = 0x800704C7
    RPC_E_CHANGED_MODE = 0x80010106

    ole32 = ctypes.WinDLL("ole32")
    shell32 = ctypes.WinDLL("shell32")

    def vtable_call(interface: int, index: int, restype, argtypes: list, *args):
        table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return prototype(table[index])(interface, *args)

    def release(interface: int) -> None:
        if interface:
            vtable_call(interface, 2, ctypes.c_ulong, [])

    def failed(hr: int) -> bool:
        return ctypes.c_long(hr).value < 0

    def bring_to_front(window_title: str) -> None:
        """Best effort: raise the modal chooser above the browser window that opened it."""
        import time

        user32 = ctypes.WinDLL("user32")
        _declare_dialog_search(user32)
        user32.ShowWindow.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            handle = _find_own_dialog(user32, window_title, os.getpid())
            if handle:
                user32.ShowWindow(handle, 5)
                user32.SetForegroundWindow(handle)
                return
            time.sleep(0.05)

    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
    shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]

    initialized = False
    dialog = ctypes.c_void_p()
    try:
        init_result = ole32.CoInitializeEx(
            None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE
        )
        initialized = init_result in (0, 1)  # S_OK / S_FALSE: balanced below
        if failed(init_result):
            # IFileDialog needs a single-threaded apartment, so a thread already
            # in another one cannot host it.
            code = init_result & 0xFFFFFFFF
            reason = (
                "This thread already uses an incompatible COM apartment"
                if code == RPC_E_CHANGED_MODE else "COM initialization failed"
            )
            raise FolderPickerUnavailable(
                f"{reason} (0x{code:08X}). Enter the folder path in the text field instead."
            )
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_FILE_OPEN_DIALOG), None, CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IFILE_OPEN_DIALOG), ctypes.byref(dialog),
        )
        if failed(hr) or not dialog.value:
            raise FolderPickerUnavailable(
                "The Windows folder chooser could not be created. Enter the folder path in the text field instead."
            )
        pointer = dialog.value
        options = wintypes.DWORD()
        hr = vtable_call(pointer, 10, ctypes.c_long, [ctypes.POINTER(wintypes.DWORD)], ctypes.byref(options))
        if failed(hr):
            raise FolderPickerUnavailable("The Windows folder chooser options could not be read.")
        flags = options.value | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_NOCHANGEDIR
        hr = vtable_call(pointer, 9, ctypes.c_long, [wintypes.DWORD], flags)
        if failed(hr):
            raise FolderPickerUnavailable("The Windows folder chooser could not be configured.")
        vtable_call(pointer, 17, ctypes.c_long, [wintypes.LPCWSTR], title)
        vtable_call(pointer, 18, ctypes.c_long, [wintypes.LPCWSTR], "Select folder")
        if initial:
            start_item = ctypes.c_void_p()
            hr = shell32.SHCreateItemFromParsingName(
                initial, None, ctypes.byref(IID_ISHELL_ITEM), ctypes.byref(start_item)
            )
            if not failed(hr) and start_item.value:
                vtable_call(pointer, 12, ctypes.c_long, [ctypes.c_void_p], start_item.value)
                release(start_item.value)
        threading.Thread(target=bring_to_front, args=(title,), daemon=True).start()
        hr = vtable_call(pointer, 3, ctypes.c_long, [wintypes.HWND], None)
        if (hr & 0xFFFFFFFF) == ERROR_CANCELLED_HRESULT:
            return None
        if failed(hr):
            raise FolderPickerUnavailable(
                f"The Windows folder chooser failed (0x{hr & 0xFFFFFFFF:08X}). "
                "Enter the folder path in the text field instead."
            )
        result_item = ctypes.c_void_p()
        hr = vtable_call(pointer, 20, ctypes.c_long, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(result_item))
        if failed(hr) or not result_item.value:
            return None
        try:
            name = ctypes.c_wchar_p()
            hr = vtable_call(
                result_item.value, 5, ctypes.c_long,
                [ctypes.c_uint, ctypes.POINTER(ctypes.c_wchar_p)],
                SIGDN_FILESYSPATH, ctypes.byref(name),
            )
            if failed(hr) or not name:
                return None
            try:
                return name.value or None
            finally:
                ole32.CoTaskMemFree(ctypes.cast(name, ctypes.c_void_p))
        finally:
            release(result_item.value)
    finally:
        if dialog.value:
            release(dialog.value)
        if initialized:
            ole32.CoUninitialize()


# --------------------------------------------------------------------------- Linux / POSIX
def _pick_posix(title: str, initial: str) -> str | None:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise FolderPickerUnavailable(
            "No graphical display is available for a native folder chooser. "
            "Enter the folder path in the text field instead."
        )
    start = initial or str(Path.home())
    if shutil.which("zenity"):
        command = ["zenity", "--file-selection", "--directory", "--title", title,
                   f"--filename={start.rstrip(os.sep)}{os.sep}"]
    elif shutil.which("kdialog"):
        command = ["kdialog", "--getexistingdirectory", start, "--title", title]
    else:
        raise FolderPickerUnavailable(
            "No native Linux folder chooser (zenity or kdialog) is installed. "
            "Enter the folder path in the text field instead."
        )
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=3600, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FolderPickerUnavailable(
            "The native folder chooser could not be started. Enter the folder path in the text field instead."
        ) from exc
    if completed.returncode == 0:
        value = completed.stdout.strip()
        return value or None
    return None  # cancelled (zenity/kdialog exit code 1)
