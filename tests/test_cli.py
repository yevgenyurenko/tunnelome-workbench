from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def mole_line(serial: int, x: float, distance: float, radius: float) -> str:
    prefix = f"HETATM{serial:5d}  X   TUN H   1".ljust(30)
    return f"{prefix}{x:8.3f}{0.0:8.3f}{0.0:8.3f}{distance:6.2f}{radius:6.2f}\n"


def write_synthetic_rotation(directory: Path) -> Path:
    path = directory / "synthetic_A_01-rotation.json"
    payload = {
        "rotation": [
            [0.0, -1.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0],
        ],
        "translation": [[1.0], [2.0], [3.0]],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


class CLITests(unittest.TestCase):
    def test_import_analysis_qc_and_equivalence_json(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "sample.pdb"
            fixture.write_text(
                mole_line(1, 0, 0, 2.0)
                + mole_line(2, 1, 1, 1.5)
                + mole_line(3, 2, 2, 1.2),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--compare-to",
                    str(fixture),
                    "--omit-start",
                    "1",
                    "--start-boundary",
                    "exclusive",
                    "--absolute-tolerance",
                    "0.25",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(completed.stdout)
            self.assertEqual(report["profile"]["point_count"], 3)
            self.assertEqual(report["bottleneck"]["radius"], 1.2)
            self.assertEqual(report["bottleneck"]["considered_points"], 1)
            self.assertEqual(report["bottleneck"]["omitted_points"], 2)
            self.assertEqual(report["qc"]["status"], "pass")
            self.assertTrue(report["equivalence"]["equivalent"])
            self.assertEqual(
                report["equivalence"]["criterion"], "vertex_hausdorff_centerline"
            )
            self.assertFalse(report["equivalence"]["radius_considered"])
            self.assertEqual(report["equivalence"]["absolute_tolerance"], 0.25)

    def test_invalid_input_returns_nonzero_and_stderr(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "invalid.pdb"
            fixture.write_text("REMARK no profile\n", encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "-m", "tunnelome_core", str(fixture)],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("no HETATM profile points", completed.stderr)

    def test_overprot_transform_reports_provenance_and_invariants(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rotation = write_synthetic_rotation(root)
            fixture = root / "sample.pdb"
            fixture.write_text(
                mole_line(1, 0, 0, 2.0)
                + mole_line(2, 1, 1, 1.5)
                + mole_line(3, 2, 2, 1.2),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--overprot-transform",
                    str(rotation),
                    "--transform-reference-id",
                    "synthetic_A_01",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(completed.stdout)
            self.assertEqual(report["profile"]["frame"], "overprot_aligned")
            transformation = report["transformation"]
            self.assertTrue(transformation["applied"])
            self.assertEqual(transformation["direction"], "forward")
            self.assertEqual(transformation["source_frame"]["name"], "original")
            self.assertEqual(transformation["source_frame"]["kind"], "structure")
            self.assertEqual(transformation["target_frame"]["name"], "overprot_aligned")
            self.assertEqual(transformation["target_frame"]["kind"], "reference")
            self.assertEqual(transformation["target_frame"]["reference_id"], "synthetic_A_01")
            self.assertTrue(transformation["transform_id"].startswith("sha256:"))
            self.assertIn("synthetic_A_01-rotation.json", transformation["provenance"])
            invariants = transformation["invariants"]
            self.assertTrue(invariants["radii_unchanged"])
            self.assertTrue(invariants["stored_distances_unchanged"])
            self.assertTrue(invariants["bottleneck_radius_unchanged"])
            self.assertTrue(invariants["pairwise_distances_preserved"])
            self.assertEqual(report["bottleneck"]["radius"], 1.2)

    def test_overprot_transform_with_compare_to_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rotation = write_synthetic_rotation(root)
            fixture = root / "sample.pdb"
            fixture.write_text(mole_line(1, 0, 0, 2.0), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--compare-to",
                    str(fixture),
                    "--overprot-transform",
                    str(rotation),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("cannot be combined with --compare-to", completed.stderr)

    def test_transform_only_options_without_transform_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "sample.pdb"
            fixture.write_text(mole_line(1, 0, 0, 2.0), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--transform-reference-id",
                    "some-reference",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("transform-only options require --overprot-transform", completed.stderr)

    def test_overprot_transform_requires_reference_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rotation = write_synthetic_rotation(root)
            fixture = root / "sample.pdb"
            fixture.write_text(mole_line(1, 0, 0, 2.0), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--overprot-transform",
                    str(rotation),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("--transform-reference-id is required", completed.stderr)

    def test_inverse_on_raw_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rotation = write_synthetic_rotation(root)
            fixture = root / "sample.pdb"
            fixture.write_text(mole_line(1, 0, 0, 2.0), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tunnelome_core",
                    str(fixture),
                    "--overprot-transform",
                    str(rotation),
                    "--transform-reference-id",
                    "shared-reference",
                    "--transform-inverse",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("wrong-direction", completed.stderr)


if __name__ == "__main__":
    unittest.main()
