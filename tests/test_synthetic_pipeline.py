"""Self-contained end-to-end tests using the original synthetic ensemble.

These tests exercise ensemble import, association verification, cross-member
C-alpha QC, comparative analysis, schema 1.1 unit-label contracts, and CLIs
without requiring external genuine CYP3A4 fixtures.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import REPO_ROOT, SYNTHETIC_MANIFEST_PATH
from tunnelome_core import (
    COMPARATIVE_SCHEMA_VERSION,
    EnsembleImportError,
    build_comparative_analysis,
    comparative_csv_documents,
    import_ensemble,
    write_comparative_outputs,
)


SYNTHETIC_DIR = SYNTHETIC_MANIFEST_PATH.parent
SOURCE_KEYS = (
    "structure", "aligned_structure", "mole_profile", "mole_structure",
    "transform", "domain_metadata", "mole_run_evidence",
)
ALIGNMENT_SOURCE_KEYS = (
    "member_list", "alignment_log", "alignment_pir", "alignment_matrix", "consensus"
)


def _load_synthetic_manifest() -> dict:
    return json.loads(SYNTHETIC_MANIFEST_PATH.read_text(encoding="utf-8"))


def _absolute_synthetic_manifest() -> dict:
    manifest = _load_synthetic_manifest()
    for key in ALIGNMENT_SOURCE_KEYS:
        manifest["alignment"][key]["path"] = str(
            (SYNTHETIC_DIR / manifest["alignment"][key]["path"]).resolve()
        )
    for member in manifest["members"]:
        for key in SOURCE_KEYS:
            member[key]["path"] = str(
                (SYNTHETIC_DIR / member[key]["path"]).resolve()
            )
    return manifest


def _write_manifest(directory: Path, manifest: dict) -> Path:
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


class SyntheticPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.imported = import_ensemble(SYNTHETIC_MANIFEST_PATH)
        cls.analysis = build_comparative_analysis(SYNTHETIC_MANIFEST_PATH)

    def test_synthetic_ensemble_import_passes_all_qc_gates(self):
        self.assertEqual(self.imported.qc_report["status"], "pass")
        self.assertEqual(self.imported.qc_report["accepted_member_count"], 2)
        self.assertEqual(self.imported.qc_report["rejected_input_count"], 0)
        self.assertEqual(
            self.imported.qc_report["association_summary"],
            {
                "policy": "require_verified",
                "independently_verified_count": 2,
                "curated_attested_count": 0,
            },
        )
        cross = self.imported.qc_report["cross_member_reference"]
        self.assertEqual(cross["status"], "pass")
        self.assertAlmostEqual(cross["max_observed_rmsd_angstrom"], 0.25, places=6)
        self.assertEqual(cross["min_observed_matched_residues"], 6)

    def test_synthetic_comparative_metrics_and_pairwise_distance(self):
        analysis = self.analysis
        self.assertEqual(analysis["schema_version"], "1.1")
        self.assertEqual(analysis["schema_version"], COMPARATIVE_SCHEMA_VERSION)
        self.assertEqual(analysis["tunnel_count"], 2)
        self.assertEqual(analysis["point_count_total"], 9)
        members = {m["tunnel_id"]: m for m in analysis["members"]}
        m1 = members["9sy1_A_01_tunnel_1"]
        m2 = members["9sy2_A_01_tunnel_1"]
        self.assertAlmostEqual(m1["centerline_length_angstrom"], 8.0, places=9)
        self.assertAlmostEqual(m2["centerline_length_angstrom"], 6.0, places=9)
        self.assertEqual(m1["bottleneck"]["radius_source_units"], 1.35)
        self.assertEqual(m1["bottleneck"]["point_index"], 2)
        self.assertEqual(m1["bottleneck"]["stored_distance_source_units"], 4.0)
        self.assertEqual(m2["bottleneck"]["radius_source_units"], 1.50)
        self.assertEqual(m2["bottleneck"]["point_index"], 2)
        # Vertex (8, 0, 0) in 9SY1 has nearest vertex (6, 1, 0) in 9SY2 -> sqrt(5)
        pair = analysis["pairwise_similarity"]["pairs"][0]
        self.assertAlmostEqual(
            pair["symmetric_hausdorff_distance_angstrom"], 5.0 ** 0.5, places=9
        )
        self.assertFalse(pair["geometrically_equivalent"])

    def test_schema_1_1_unit_labeling_contract_json_and_csv(self):
        analysis = self.analysis
        # Generic angstrom string replaced by structured unit declaration
        units = analysis["conventions"]["units"]
        self.assertIsInstance(units, dict)
        self.assertIn("angstrom", units["geometric_coordinates_and_lengths"])
        self.assertIn("unverified_source_units", units["stored_mole_values"])
        self.assertIn("dimensionless", units["relative_tolerance"])
        self.assertFalse(units["unit_conversion_performed"])

        # Configuration and pairwise labels
        config = analysis["analysis_configuration"]
        self.assertEqual(config["omit_start_source_units"], 1.0)
        self.assertNotIn("omit_start_angstrom", config)
        self.assertEqual(config["absolute_tolerance_angstrom"], 2.0)
        self.assertEqual(config["relative_tolerance"], 0.0)

        pairwise = analysis["pairwise_similarity"]
        self.assertEqual(pairwise["relative_tolerance"], 0.0)
        self.assertEqual(pairwise["relative_tolerance_units"], "dimensionless")
        self.assertNotIn("relative_tolerance_angstrom", pairwise)
        self.assertIn("unverified", pairwise["effective_tolerance_definition"])
        for pair in pairwise["pairs"]:
            self.assertNotIn("relative_tolerance_angstrom", pair)
            self.assertEqual(pair["relative_tolerance"], 0.0)

        # Member JSON keys
        for member in analysis["members"]:
            bottleneck = member["bottleneck"]
            self.assertIn("radius_source_units", bottleneck)
            self.assertIn("stored_distance_source_units", bottleneck)
            self.assertIn("omit_start_source_units", bottleneck)
            self.assertIn("geometric_arc_length_angstrom", bottleneck)
            self.assertNotIn("radius_angstrom", bottleneck)
            self.assertNotIn("stored_distance_angstrom", bottleneck)
            self.assertNotIn("omit_start_angstrom", bottleneck)
            stats = member["radius_statistics"]
            self.assertEqual(
                set(stats),
                {
                    "count",
                    "min_source_units",
                    "max_source_units",
                    "mean_source_units",
                    "median_source_units",
                    "population_std_dev_source_units",
                },
            )

        # CSV column headers
        docs = comparative_csv_documents(analysis)
        radius_header = next(csv.reader(io.StringIO(docs["radius_profiles.csv"])))
        self.assertIn("geometric_arc_length_angstrom", radius_header)
        self.assertIn("stored_distance_source_units", radius_header)
        self.assertIn("radius_source_units", radius_header)
        self.assertNotIn("stored_distance_angstrom", radius_header)
        self.assertNotIn("radius_angstrom", radius_header)

        metrics_header = next(csv.reader(io.StringIO(docs["tunnel_metrics.csv"])))
        self.assertIn("centerline_length_angstrom", metrics_header)
        self.assertIn("bottleneck_arc_length_angstrom", metrics_header)
        self.assertIn("bottleneck_radius_source_units", metrics_header)
        self.assertIn("bottleneck_stored_distance_source_units", metrics_header)
        self.assertIn("omit_start_source_units", metrics_header)
        self.assertNotIn("bottleneck_radius_angstrom", metrics_header)
        self.assertNotIn("omit_start_angstrom", metrics_header)

        pair_header = next(csv.reader(io.StringIO(docs["pairwise_similarity.csv"])))
        self.assertIn("absolute_tolerance_angstrom", pair_header)
        self.assertIn("relative_tolerance", pair_header)
        self.assertNotIn("relative_tolerance_angstrom", pair_header)

    def test_synthetic_f1_profile_swap_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = _absolute_synthetic_manifest()
            manifest["members"][0]["mole_profile"] = copy.deepcopy(
                manifest["members"][1]["mole_profile"]
            )
            path = _write_manifest(Path(directory), manifest)
            with self.assertRaises(EnsembleImportError) as ctx:
                import_ensemble(path)
            assert ctx.exception.report is not None
            reasons = [r["reason"] for r in ctx.exception.report["rejected_inputs"]]
            self.assertTrue(
                any("cross-entry reuse of identical MOLE profile payload" in r for r in reasons)
            )

    def test_synthetic_allow_attested_marks_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = _absolute_synthetic_manifest()
            del manifest["members"][0]["mole_run_evidence"]
            manifest["association_policy"] = "allow_attested"
            analysis = build_comparative_analysis(
                _write_manifest(Path(directory), manifest)
            )
            self.assertEqual(analysis["qc"]["status"], "warnings")
            self.assertEqual(
                analysis["member_association_status"]["9sy1_A_01_tunnel_1"],
                "curated_attested",
            )
            self.assertEqual(
                analysis["member_association_status"]["9sy2_A_01_tunnel_1"],
                "independently_verified",
            )

    def test_synthetic_comparative_cli_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as directory:
            out_a = Path(directory) / "a"
            out_b = Path(directory) / "b"
            for out_dir in (out_a, out_b):
                completed = subprocess.run(
                    [
                        sys.executable, "-m", "tunnelome_core.comparative_cli",
                        str(SYNTHETIC_MANIFEST_PATH),
                        "--output-dir", str(out_dir),
                    ],
                    cwd=REPO_ROOT, capture_output=True, text=True, check=False,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                summary = json.loads(completed.stdout)
                self.assertEqual(summary["schema_version"], "1.1")
                self.assertEqual(summary["status"], "pass")
                self.assertEqual(summary["tunnel_count"], 2)
                self.assertFalse(summary["biological_equivalence_claimed"])
            for filename in (
                "comparative_analysis.json",
                "tunnel_metrics.csv",
                "radius_profiles.csv",
                "pairwise_similarity.csv",
                "pairwise_distance_matrix.csv",
                "pairwise_equivalence_matrix.csv",
            ):
                self.assertEqual(
                    (out_a / filename).read_bytes(), (out_b / filename).read_bytes()
                )
            hashes = write_comparative_outputs(self.analysis, out_a)
            self.assertEqual(len(hashes), 6)


if __name__ == "__main__":
    unittest.main()
