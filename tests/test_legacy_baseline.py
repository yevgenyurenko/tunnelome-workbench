"""Actual frozen-baseline reader/export comparison for Task 10-PC-B."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tunnelome_core.physicochemistry_source import prepare_ensemble_extension, prepare_gpcr_ensemble_extension

BASELINE = "TUNNELOME_10PCB_BASELINE_REPO"
MANIFEST = "TUNNELOME_10PCB_P450_MANIFEST"
GPCR_RUN = "TUNNELOME_10PCB_GPCR_RUN_DIR"
GPCR_MANIFEST = "TUNNELOME_10PCB_GPCR_MANIFEST"
GPCR_SOURCE = "TUNNELOME_10PCB_GPCR_SOURCE_DATASET"
OUTPUTS = {
    "ensemble.json", "qc_report.json", "comparative_analysis.json",
    "tunnel_metrics.csv", "radius_profiles.csv", "pairwise_similarity.csv",
    "pairwise_distance_matrix.csv", "pairwise_equivalence_matrix.csv",
}
PROGRAM = """
import sys
from pathlib import Path
from tunnelome_core.ensemble import import_ensemble, write_ensemble_outputs
from tunnelome_core.comparative import build_comparative_analysis, write_comparative_outputs
manifest, output = sys.argv[1], Path(sys.argv[2])
output.mkdir(parents=True, exist_ok=True)
write_ensemble_outputs(import_ensemble(manifest), output)
write_comparative_outputs(build_comparative_analysis(manifest), output)
"""


class LegacyBaselineTests(unittest.TestCase):
    def test_original_and_extended_outputs_match_actual_baseline(self):
        baseline_value = os.environ.get(BASELINE)
        manifest_value = os.environ.get(MANIFEST)
        if not baseline_value or not manifest_value:
            self.skipTest(f"set {BASELINE} and {MANIFEST} for actual baseline comparison")
        baseline = Path(baseline_value).resolve()
        manifest = Path(manifest_value).resolve()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            extended = prepare_ensemble_extension(manifest, root / "extended")
            for label, candidate in (("original", manifest), ("extended", extended)):
                outputs = {}
                for implementation, repo in (("baseline", baseline), ("branch", Path(__file__).resolve().parents[1])):
                    destination = root / f"{label}-{implementation}"
                    environment = dict(os.environ, PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1")
                    completed = subprocess.run(
                        [sys.executable, "-c", PROGRAM, str(candidate), str(destination)],
                        cwd=repo, env=environment, capture_output=True, text=True, timeout=180,
                    )
                    self.assertEqual(completed.returncode, 0,
                                     f"{label}/{implementation}: {completed.stdout}{completed.stderr}")
                    outputs[implementation] = destination
                self.assertEqual({path.name for path in outputs["baseline"].iterdir()}, OUTPUTS)
                for name in sorted(OUTPUTS):
                    expected = (outputs["baseline"] / name).read_bytes()
                    self.assertEqual(expected, (outputs["branch"] / name).read_bytes(), f"{label}/{name}")
                    print(f"BASELINE_EXACT {label} {name} {hashlib.sha256(expected).hexdigest()}")

    def test_gpcr_representative_outputs_match_actual_baseline(self):
        baseline_value = os.environ.get(BASELINE)
        run_value = os.environ.get(GPCR_RUN)
        manifest_value = os.environ.get(GPCR_MANIFEST)
        source_value = os.environ.get(GPCR_SOURCE)
        if not all((baseline_value, run_value, manifest_value, source_value)):
            self.skipTest(f"set {BASELINE}, {GPCR_RUN}, {GPCR_MANIFEST}, {GPCR_SOURCE} for GPCR baseline comparison")
        baseline = Path(baseline_value).resolve()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = prepare_gpcr_ensemble_extension(
                run_value, manifest_value, root / "extended", source_dataset_path=source_value,
            )
            outputs = {}
            for implementation, repo in (("baseline", baseline), ("branch", Path(__file__).resolve().parents[1])):
                destination = root / implementation
                environment = dict(os.environ, PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1")
                completed = subprocess.run(
                    [sys.executable, "-c", PROGRAM, str(candidate), str(destination)],
                    cwd=repo, env=environment, capture_output=True, text=True, timeout=300,
                )
                self.assertEqual(completed.returncode, 0,
                                 f"GPCR {implementation}: {completed.stdout}{completed.stderr}")
                outputs[implementation] = destination
            self.assertEqual({path.name for path in outputs["baseline"].iterdir()}, OUTPUTS)
            for name in sorted(OUTPUTS):
                expected = (outputs["baseline"] / name).read_bytes()
                self.assertEqual(expected, (outputs["branch"] / name).read_bytes(), f"gpcr/{name}")
                print(f"GPCR_BASELINE_EXACT {name} {hashlib.sha256(expected).hexdigest()}")


if __name__ == "__main__":
    unittest.main()
