"""Lightweight static regression tests for Task 12A-F packaging remediation."""

from __future__ import annotations

import py_compile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"


class Packaging12AFTests(unittest.TestCase):
    def test_packaging_scripts_compile(self) -> None:
        for script in ("build_linux_deb.py", "build_windows_installer.py", "desktop_launcher.py", "generate_icons.py"):
            py_compile.compile(str(PACKAGING / script), doraise=True)

    def test_linux_postrm_cleans_only_opt_pycache_on_remove_or_purge(self) -> None:
        text = (PACKAGING / "build_linux_deb.py").read_text(encoding="utf-8")
        self.assertIn("remove|purge)", text)
        self.assertIn("find /opt/tunnelome-workbench -type d -name '__pycache__'", text)
        self.assertIn("find /opt/tunnelome-workbench -type f -name '*.py[co]'", text)
        self.assertIn("find /opt/tunnelome-workbench -depth -type d -empty -delete", text)
        # Ensure it never removes user home/state directories
        self.assertNotIn("rm -rf $HOME", text)
        self.assertNotIn("XDG_STATE_HOME", text)

    def test_windows_validation_script_uses_nested_synthetic_fields(self) -> None:
        text = (PACKAGING / "validate_windows_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("$syn.dataset.id", text)
        self.assertIn("$syn.analysis.schema_version", text)
        self.assertIn("$syn.analysis.tunnel_count", text)
        self.assertIn("$syn.analysis.qc.status", text)

    def test_prebuild_gate_present_in_both_builders(self) -> None:
        for builder in ("build_linux_deb.py", "build_windows_installer.py"):
            text = (PACKAGING / builder).read_text(encoding="utf-8")
            self.assertIn("Pre-build gate PASS", text)
            self.assertIn("import_ensemble", text)
            self.assertIn("sys.dont_write_bytecode = True", text)
            self.assertIn("normalize_staged_tree(stage)", text)


if __name__ == "__main__":
    unittest.main()
