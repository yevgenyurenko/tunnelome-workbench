"""Task 19B-F (19B-D02): launcher tests must not touch per-user state.

The launcher suites run in a child process with ``TUNNELOME_STATE_DIR`` unset
and every per-user location pointing at a fake, pre-seeded profile.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SENTINEL = b"sentinel owner log line\n"
_LAUNCHER_SUITES = (
    "test_desktop_launcher_12cprepf",
    "test_real_server_integration_12cint",
    "tests.test_beta_packaging_14a.LauncherHardeningTests",
    "tests.test_remediation_19a.LauncherTransportTests",
    "tests.test_launcher_hardening_19bf",
)


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else b""
        for path in sorted(root.rglob("*"))
    }


class LauncherStateIsolationTests(unittest.TestCase):
    def test_suites_leave_the_default_user_state_untouched(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            profile = Path(directory) / "profile"
            local, xdg = profile / "AppData" / "Local", profile / ".local" / "state"
            for log_dir in (local / "TunnelomeWorkbench" / "logs", xdg / "tunnelome-workbench" / "logs"):
                log_dir.mkdir(parents=True)
                (log_dir / "launcher.log").write_bytes(_SENTINEL)
            before = _snapshot(profile)

            environment = {
                name: value for name, value in os.environ.items() if name != "TUNNELOME_STATE_DIR"
            }
            environment.update(
                LOCALAPPDATA=str(local), XDG_STATE_HOME=str(xdg),
                USERPROFILE=str(profile), HOME=str(profile),
                TUNNELOME_NO_DIALOGS="1", PYTHONDONTWRITEBYTECODE="1",
                PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / "packaging")]),
            )
            suites = [
                name for name in _LAUNCHER_SUITES
                if name != "tests.test_launcher_hardening_19bf"
                or (ROOT / "tests" / "test_launcher_hardening_19bf.py").is_file()
            ]
            completed = subprocess.run(
                [sys.executable, "-m", "unittest", *suites],
                cwd=ROOT, env=environment, capture_output=True, text=True,
                errors="replace", timeout=300,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr[-4000:])
            self.assertEqual(_snapshot(profile), before)

    def test_every_launcher_test_module_uses_the_isolated_base(self):
        modules = [*(ROOT / "tests").glob("test_*.py"), *(ROOT / "packaging").glob("test_*.py")]
        loads_launcher = re.compile(r"spec_from_file_location\(|load_local\(")
        unprotected = [
            path.name for path in modules
            if path != Path(__file__).resolve()
            and "desktop_launcher.py" in (text := path.read_text(encoding="utf-8"))
            and loads_launcher.search(text)
            and "_state_isolation import" not in text
        ]
        self.assertEqual(unprotected, [])


if __name__ == "__main__":
    unittest.main()
