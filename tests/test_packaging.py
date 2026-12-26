"""Task 07B packaging, launcher and release-allowlist tests."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = load_module("build_release_package", REPO_ROOT / "scripts" / "build_release_package.py")
VERIFY = load_module("verify_package", REPO_ROOT / "verify_package.py")


class PackagingMetadataTests(unittest.TestCase):
    def test_version_metadata_is_consistent(self) -> None:
        import tunnelome_gui

        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["version"], "0.1.0b5")
        self.assertEqual(tunnelome_gui.__version__, "0.1.0b5")
        self.assertEqual(tunnelome_gui.__release_version__, "0.1.0-beta.5")
        self.assertEqual(BUILD.PEP440_VERSION, "0.1.0b5")
        self.assertEqual(BUILD.VERSION, "0.1.0-beta.5")
        sys.path.insert(0, str(REPO_ROOT / "packaging"))
        try:
            deb_build = load_module("build_linux_deb_14ar", REPO_ROOT / "packaging" / "build_linux_deb.py")
        finally:
            sys.path.pop(0)
        self.assertEqual(deb_build._deb_version(BUILD.VERSION), "0.1.0~beta4-1")
        inno = (REPO_ROOT / "packaging" / "windows" / "tunnelome_workbench.iss").read_text(encoding="utf-8")
        self.assertIn('#define AppVersion "0.1.0-beta.5"', inno)
        self.assertIn('#define OutputBaseFilename "Tunnelome_Workbench_0.1.0-beta.5_Setup"', inno)
        self.assertIn("tunnelome_gui*", pyproject["tool"]["setuptools"]["packages"]["find"]["include"])
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## [v0.1.0-alpha.3]", changelog)

    def test_launchers_exist_and_delegate_to_tunnelome_gui(self) -> None:
        batch = (REPO_ROOT / "Start_Tunnelome_Workbench.bat").read_text(encoding="utf-8")
        shell = (REPO_ROOT / "start_tunnelome_workbench.sh").read_text(encoding="utf-8")
        self.assertIn(r"runtime\python\python.exe", batch)
        self.assertIn("-m tunnelome_gui", batch)
        self.assertIn("TUNNELOME_NO_BROWSER", batch)
        self.assertIn("-m tunnelome_gui", shell)
        self.assertIn("TUNNELOME_NO_BROWSER", shell)
        self.assertIn("version_info >= (3, 11)", shell)
        bash = shutil.which("bash") if os.name == "posix" else None
        if bash:
            completed = subprocess.run(
                [bash, "-n", str(REPO_ROOT / "start_tunnelome_workbench.sh")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_release_allowlist_includes_app_and_excludes_genuine_data(self) -> None:
        selected = BUILD.collect_files(REPO_ROOT)
        for required in BUILD.REQUIRED_FILES:
            self.assertIn(required, selected)
        for relative in selected:
            lowered = relative.lower()
            self.assertNotIn("cyp3a4", lowered)
            self.assertNotIn("tests/data/", lowered)
            self.assertNotIn("__pycache__", lowered)
            self.assertFalse(lowered.endswith((".pyc", ".pyo", ".zip", ".sha256")))


class VerifyPackageTests(unittest.TestCase):
    def test_verify_accepts_matching_manifest_and_rejects_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = b"tunnelome package content\n"
            (root / "sample.txt").write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            (root / "SHA256SUMS.txt").write_text(f"{digest}  sample.txt\n", encoding="utf-8")
            self.assertEqual(VERIFY.verify(root), 0)
            (root / "sample.txt").write_bytes(b"tampered\n")
            self.assertEqual(VERIFY.verify(root), 1)

    def test_missing_manifest_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(VERIFY.verify(Path(temporary)), 1)


if __name__ == "__main__":
    unittest.main()
