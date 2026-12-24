from __future__ import annotations

import copy
import csv
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import EXTERNAL_SKIP_REASON, REPO_ROOT, genuine_ensemble_dir
from tunnelome_core import (
    COMPARATIVE_SCHEMA_VERSION,
    EnsembleImportError,
    FrameIdentity,
    ProfilePoint,
    TunnelProfile,
    build_comparative_analysis,
    centerline_length,
    comparative_csv_documents,
    geometric_arc_lengths,
    import_ensemble,
    radius_statistics,
    write_comparative_outputs,
)


SOURCE_KEYS = (
    "structure", "aligned_structure", "mole_profile", "mole_structure",
    "transform", "domain_metadata", "mole_run_evidence",
)
ALIGNMENT_SOURCE_KEYS = (
    "member_list", "alignment_log", "alignment_pir", "alignment_matrix", "consensus"
)


def _example_dir() -> Path:
    directory = genuine_ensemble_dir()
    assert directory is not None
    return directory


def _manifest_path() -> Path:
    return _example_dir() / "manifest.json"


def load_manifest() -> dict:
    return json.loads(_manifest_path().read_text(encoding="utf-8"))


def absolute_manifest(member_count: int = 1) -> dict:
    example = _example_dir()
    manifest = load_manifest()
    manifest["members"] = copy.deepcopy(manifest["members"][:member_count])
    for key in ALIGNMENT_SOURCE_KEYS:
        source = manifest["alignment"][key]
        source["path"] = str((example / source["path"]).resolve())
    for member in manifest["members"]:
        for key in SOURCE_KEYS:
            if key in member:
                member[key]["path"] = str((example / member[key]["path"]).resolve())
    return manifest


def write_manifest(directory: Path, manifest: dict) -> Path:
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def synthetic_profile(points: list[ProfilePoint]) -> TunnelProfile:
    return TunnelProfile(
        points=tuple(points),
        profile_id="synthetic",
        frame=FrameIdentity.structure_frame("raw", "synthetic-structure"),
    )


class SyntheticGeometryTests(unittest.TestCase):
    def test_geometric_arc_length_is_independent_of_stored_distance(self):
        profile = synthetic_profile(
            [
                ProfilePoint(0.0, 0.0, 0.0, 0.0, 1.0),
                ProfilePoint(3.0, 4.0, 0.0, 99.0, 2.0),
                ProfilePoint(3.0, 8.0, 0.0, 0.5, 4.0),
            ]
        )
        self.assertEqual(geometric_arc_lengths(profile), [0.0, 5.0, 9.0])
        self.assertEqual(centerline_length(profile), 9.0)
        self.assertEqual([p.distance for p in profile.points], [0.0, 99.0, 0.5])
        self.assertEqual([p.radius for p in profile.points], [1.0, 2.0, 4.0])

    def test_radius_statistics_use_parsed_values_unmodified(self):
        profile = synthetic_profile(
            [
                ProfilePoint(0.0, 0.0, 0.0, 0.0, 1.0),
                ProfilePoint(1.0, 0.0, 0.0, 1.0, 2.0),
                ProfilePoint(2.0, 0.0, 0.0, 2.0, 6.0),
            ]
        )
        statistics = radius_statistics(profile)
        self.assertEqual(statistics["count"], 3)
        self.assertEqual(statistics["min_source_units"], 1.0)
        self.assertEqual(statistics["max_source_units"], 6.0)
        self.assertEqual(statistics["mean_source_units"], 3.0)
        self.assertEqual(statistics["median_source_units"], 2.0)
        self.assertAlmostEqual(
            statistics["population_std_dev_source_units"], math.sqrt(14.0 / 3.0)
        )
        for key in statistics:
            self.assertNotIn("angstrom", key)

    def test_single_point_profile_has_zero_length(self):
        profile = synthetic_profile([ProfilePoint(1.0, 2.0, 3.0, 4.0, 1.0)])
        self.assertEqual(geometric_arc_lengths(profile), [0.0])
        self.assertEqual(centerline_length(profile), 0.0)


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class GenuineComparativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.imported = import_ensemble(_manifest_path())
        cls.analysis = build_comparative_analysis(_manifest_path())
        cls.members = {m["tunnel_id"]: m for m in cls.analysis["members"]}

    def test_per_tunnel_metrics_and_bottlenecks_are_pinned(self):
        analysis = self.analysis
        self.assertEqual(analysis["schema_version"], COMPARATIVE_SCHEMA_VERSION)
        self.assertEqual(analysis["schema_version"], "1.1")
        self.assertEqual(analysis["qc"]["status"], "pass")
        self.assertEqual(
            analysis["ensemble_id"],
            "cyp3a4-overprot-mapsci-five-structure-tunnel-1-v1",
        )
        self.assertEqual(analysis["tunnel_count"], 5)
        self.assertEqual(analysis["point_count_total"], 550)
        self.assertEqual(
            analysis["tunnel_order"],
            [
                "1tqn_A_01_tunnel_1", "1w0e_A_01_tunnel_1", "3tjs_A_01_tunnel_1",
                "4d75_A_01_tunnel_1", "6da5_A_01_tunnel_1",
            ],
        )
        expected = {
            "1tqn_A_01_tunnel_1": (13.41945643527492, 1.85, 95, 10.73, 2.2),
            "1w0e_A_01_tunnel_1": (18.000033997661983, 1.42, 14, 1.24, 2.2),
            "3tjs_A_01_tunnel_1": (11.053344888982252, 1.79, 13, 1.0, 2.09),
            "4d75_A_01_tunnel_1": (16.587870001821216, 1.82, 6, 1.14, 2.54),
            "6da5_A_01_tunnel_1": (9.456679782581215, 1.80, 69, 6.88, 2.48),
        }
        for tunnel_id, (length, radius, index, stored, median) in expected.items():
            member = self.members[tunnel_id]
            self.assertAlmostEqual(
                member["centerline_length_angstrom"], length, places=9
            )
            self.assertAlmostEqual(
                member["raw_centerline_length_angstrom"], length, places=9
            )
            self.assertLess(
                member["raw_aligned_centerline_length_difference_angstrom"], 1e-9
            )
            bottleneck = member["bottleneck"]
            self.assertEqual(bottleneck["radius_source_units"], radius)
            self.assertEqual(bottleneck["point_index"], index)
            self.assertEqual(bottleneck["stored_distance_source_units"], stored)
            self.assertEqual(bottleneck["omit_start_source_units"], 1.0)
            self.assertEqual(bottleneck["start_boundary"], "inclusive")
            self.assertEqual(member["radius_statistics"]["median_source_units"], median)
            self.assertEqual(member["association_status"], "independently_verified")
            self.assertTrue(member["independently_verified"])
            self.assertEqual(member["qc"]["status"], "pass")
            self.assertEqual(member["qc"]["warning_count"], 0)
            self.assertIn("sources", member["provenance"])
            self.assertEqual(
                member["provenance"]["alignment_reference_id"],
                analysis["alignment_reference"]["reference_id"],
            )

    def test_profiles_preserve_order_coordinates_distances_and_radii(self):
        ensemble_members = {
            member["member_id"]: member
            for member in self.imported.ensemble["members"]
        }
        for tunnel_id, member in self.members.items():
            source_member = ensemble_members[tunnel_id]
            raw_points = source_member["raw_profile"]["points"]
            aligned_points = source_member["transformed_profile"]["points"]
            self.assertEqual(member["point_count"], len(raw_points))
            self.assertEqual(
                [p["index"] for p in member["points"]],
                list(range(len(member["points"]))),
            )
            previous_arc = -1.0
            for point, raw, aligned in zip(
                member["points"], raw_points, aligned_points
            ):
                self.assertEqual(point["stored_distance"], raw["distance"])
                self.assertEqual(point["radius"], raw["radius"])
                self.assertEqual(
                    [point["raw_x"], point["raw_y"], point["raw_z"]],
                    [raw["x"], raw["y"], raw["z"]],
                )
                self.assertEqual(
                    [point["aligned_x"], point["aligned_y"], point["aligned_z"]],
                    [aligned["x"], aligned["y"], aligned["z"]],
                )
                self.assertGreaterEqual(point["geometric_arc_length"], previous_arc)
                previous_arc = point["geometric_arc_length"]
            self.assertEqual(member["points"][0]["geometric_arc_length"], 0.0)
            bottleneck_flags = [
                p["index"] for p in member["points"] if p["is_bottleneck"]
            ]
            self.assertEqual(
                bottleneck_flags, [member["bottleneck"]["point_index"]]
            )

    def test_pairwise_similarity_is_symmetric_and_pinned(self):
        pairwise = self.analysis["pairwise_similarity"]
        self.assertEqual(pairwise["absolute_tolerance_angstrom"], 2.0)
        self.assertEqual(pairwise["relative_tolerance"], 0.0)
        self.assertEqual(pairwise["relative_tolerance_units"], "dimensionless")
        self.assertNotIn("relative_tolerance_angstrom", pairwise)
        self.assertEqual(len(pairwise["pairs"]), 10)
        expected_distances = {
            ("1tqn_A_01_tunnel_1", "1w0e_A_01_tunnel_1"): 4.973381991568326,
            ("1tqn_A_01_tunnel_1", "3tjs_A_01_tunnel_1"): 12.908623315457161,
            ("1tqn_A_01_tunnel_1", "4d75_A_01_tunnel_1"): 10.711896908572566,
            ("1tqn_A_01_tunnel_1", "6da5_A_01_tunnel_1"): 15.733150268742595,
            ("1w0e_A_01_tunnel_1", "3tjs_A_01_tunnel_1"): 11.85641326360495,
            ("1w0e_A_01_tunnel_1", "4d75_A_01_tunnel_1"): 12.802683721096395,
            ("1w0e_A_01_tunnel_1", "6da5_A_01_tunnel_1"): 14.018074410202756,
            ("3tjs_A_01_tunnel_1", "4d75_A_01_tunnel_1"): 13.860055732127528,
            ("3tjs_A_01_tunnel_1", "6da5_A_01_tunnel_1"): 8.89124540362514,
            ("4d75_A_01_tunnel_1", "6da5_A_01_tunnel_1"): 17.1308580624385,
        }
        for pair in pairwise["pairs"]:
            key = (pair["tunnel_a"], pair["tunnel_b"])
            self.assertNotIn("relative_tolerance_angstrom", pair)
            self.assertEqual(pair["relative_tolerance"], 0.0)
            self.assertAlmostEqual(
                pair["symmetric_hausdorff_distance_angstrom"],
                expected_distances[key],
                places=9,
            )
            self.assertEqual(
                pair["symmetric_hausdorff_distance_angstrom"],
                max(
                    pair["max_nearest_a_to_b_angstrom"],
                    pair["max_nearest_b_to_a_angstrom"],
                ),
            )
            self.assertFalse(pair["geometrically_equivalent"])
            self.assertFalse(pair["radius_considered"])
            self.assertEqual(pair["effective_tolerance_angstrom"], 2.0)
            self.assertGreater(pair["uncovered_a"], 0)
            self.assertGreater(pair["uncovered_b"], 0)
        matrix = pairwise["symmetric_distance_matrix"]
        equivalent = pairwise["equivalent_matrix"]
        for i in range(5):
            self.assertEqual(matrix[i][i], 0.0)
            self.assertTrue(equivalent[i][i])
            for j in range(5):
                self.assertEqual(matrix[i][j], matrix[j][i])
                self.assertEqual(equivalent[i][j], equivalent[j][i])
        self.assertEqual(self.analysis["pairwise_summary"]["pair_count"], 10)
        self.assertEqual(
            self.analysis["pairwise_summary"]["geometrically_equivalent_pair_count"],
            0,
        )
        self.assertIn(
            "not biological equivalence",
            self.analysis["conventions"]["biological_equivalence"],
        )
        scope = self.analysis["scientific_scope"]
        self.assertFalse(scope["biological_equivalence_claimed"])
        self.assertFalse(scope["unit_conversion_performed"])
        self.assertFalse(scope["profile_resampling_performed"])
        self.assertFalse(scope["original_profiles_modified"])

    def test_explicit_tolerance_changes_equivalence_matrix(self):
        relaxed = build_comparative_analysis(
            _manifest_path(), absolute_tolerance=20.0, relative_tolerance=0.0
        )
        self.assertEqual(
            relaxed["pairwise_summary"]["geometrically_equivalent_pair_count"], 10
        )
        self.assertTrue(
            relaxed["pairwise_summary"]["all_pairs_geometrically_equivalent"]
        )
        self.assertTrue(
            all(all(row) for row in relaxed["pairwise_similarity"]["equivalent_matrix"])
        )
        for pair in relaxed["pairwise_similarity"]["pairs"]:
            self.assertEqual(pair["effective_tolerance_angstrom"], 20.0)
            self.assertTrue(pair["geometrically_equivalent"])
        relative = build_comparative_analysis(
            _manifest_path(), absolute_tolerance=2.0, relative_tolerance=0.1
        )
        for pair in relative["pairwise_similarity"]["pairs"]:
            a = self.imported.transformed_profiles[pair["tunnel_a"]].max_distance
            b = self.imported.transformed_profiles[pair["tunnel_b"]].max_distance
            self.assertAlmostEqual(
                pair["effective_tolerance_angstrom"], 2.0 + 0.1 * max(a, b, 1.0)
            )
            self.assertEqual(pair["relative_tolerance"], 0.1)
        for invalid in (-1.0, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                build_comparative_analysis(_manifest_path(), absolute_tolerance=invalid)

    def test_csv_documents_are_deterministic_and_complete(self):
        documents = comparative_csv_documents(self.analysis)
        self.assertEqual(
            sorted(documents),
            [
                "pairwise_distance_matrix.csv", "pairwise_equivalence_matrix.csv",
                "pairwise_similarity.csv", "radius_profiles.csv", "tunnel_metrics.csv",
            ],
        )
        rows = list(csv.reader(io.StringIO(documents["radius_profiles.csv"])))
        self.assertEqual(len(rows), 551)
        header = rows[0]
        self.assertEqual(header[0], "tunnel_id")
        self.assertIn("geometric_arc_length_angstrom", header)
        self.assertIn("stored_distance_source_units", header)
        self.assertIn("radius_source_units", header)
        self.assertNotIn("stored_distance_angstrom", header)
        self.assertNotIn("radius_angstrom", header)
        self.assertIn("aligned_x_angstrom", header)
        self.assertIn("raw_x_angstrom", header)
        bottleneck_rows = [row for row in rows[1:] if row[-1] == "true"]
        self.assertEqual(len(bottleneck_rows), 5)
        metric_rows = list(csv.reader(io.StringIO(documents["tunnel_metrics.csv"])))
        self.assertEqual(len(metric_rows), 6)
        metric_header = metric_rows[0]
        for expected_col in (
            "bottleneck_radius_source_units",
            "bottleneck_stored_distance_source_units",
            "radius_min_source_units",
            "radius_max_source_units",
            "radius_mean_source_units",
            "radius_median_source_units",
            "radius_population_std_dev_source_units",
            "omit_start_source_units",
        ):
            self.assertIn(expected_col, metric_header)
        for forbidden_col in (
            "bottleneck_radius_angstrom",
            "bottleneck_stored_distance_angstrom",
            "radius_min_angstrom",
            "radius_max_angstrom",
            "radius_mean_angstrom",
            "radius_median_angstrom",
            "radius_population_std_dev_angstrom",
            "omit_start_angstrom",
        ):
            self.assertNotIn(forbidden_col, metric_header)
        pair_rows = list(csv.reader(io.StringIO(documents["pairwise_similarity.csv"])))
        self.assertEqual(len(pair_rows), 11)
        pair_header = pair_rows[0]
        self.assertIn("relative_tolerance", pair_header)
        self.assertNotIn("relative_tolerance_angstrom", pair_header)
        self.assertTrue(all(row[-1] == "not_assessed" for row in pair_rows[1:]))
        matrix_rows = list(
            csv.reader(io.StringIO(documents["pairwise_distance_matrix.csv"]))
        )
        self.assertEqual(len(matrix_rows), 6)
        for i in range(5):
            for j in range(5):
                self.assertEqual(matrix_rows[i + 1][j + 1], matrix_rows[j + 1][i + 1])

    def test_written_outputs_are_byte_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            first_hashes = write_comparative_outputs(self.analysis, first)
            second_hashes = write_comparative_outputs(self.analysis, second)
            self.assertEqual(first_hashes, second_hashes)
            for name in first_hashes:
                self.assertEqual(
                    (first / name).read_bytes(), (second / name).read_bytes()
                )
            payload = json.loads(
                (first / "comparative_analysis.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["schema_version"], "1.1")
            self.assertEqual(payload["tunnel_count"], 5)
            self.assertEqual(payload["qc"]["status"], "pass")

    def test_unit_label_metadata_distinguishes_angstrom_source_units_and_dimensionless(self):
        units = self.analysis["conventions"]["units"]
        self.assertIsInstance(units, dict)
        self.assertIn("angstrom", units["geometric_coordinates_and_lengths"])
        self.assertIn("unverified_source_units", units["stored_mole_values"])
        self.assertIn("dimensionless", units["relative_tolerance"])
        self.assertFalse(units["unit_conversion_performed"])
        config = self.analysis["analysis_configuration"]
        self.assertIn("omit_start_source_units", config)
        self.assertNotIn("omit_start_angstrom", config)
        self.assertIn("absolute_tolerance_angstrom", config)
        self.assertIn("relative_tolerance", config)


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class AssociationAndRejectionTests(unittest.TestCase):
    def test_curated_attested_status_and_warnings_are_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            del manifest["members"][0]["mole_run_evidence"]
            manifest["association_policy"] = "allow_attested"
            analysis = build_comparative_analysis(
                write_manifest(Path(directory), manifest)
            )
            member = analysis["members"][0]
            self.assertEqual(member["association_status"], "curated_attested")
            self.assertFalse(member["independently_verified"])
            self.assertEqual(member["qc"]["status"], "warnings")
            self.assertGreater(member["qc"]["warning_count"], 0)
            self.assertEqual(
                member["provenance"]["association"]["status"], "curated_attested"
            )
            self.assertEqual(analysis["qc"]["status"], "warnings")
            self.assertEqual(
                analysis["member_association_status"][member["tunnel_id"]],
                "curated_attested",
            )

    def test_rejected_ensemble_is_not_silently_compared(self):
        with tempfile.TemporaryDirectory() as directory:
            example = _example_dir()
            manifest = absolute_manifest()
            swapped = copy.deepcopy(load_manifest()["members"][1]["mole_profile"])
            swapped["path"] = str((example / swapped["path"]).resolve())
            manifest["members"][0]["mole_profile"] = swapped
            path = write_manifest(Path(directory), manifest)
            with self.assertRaises(EnsembleImportError):
                build_comparative_analysis(path)


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class ComparativeCliTests(unittest.TestCase):
    def test_cli_exports_summary_and_files(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [
                    sys.executable, "-m", "tunnelome_core.comparative_cli",
                    str(_manifest_path()), "--output-dir", directory,
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            self.assertEqual(summary["schema_version"], "1.1")
            self.assertEqual(summary["status"], "pass")
            self.assertEqual(summary["tunnel_count"], 5)
            self.assertEqual(summary["point_count_total"], 550)
            self.assertEqual(summary["pair_count"], 10)
            self.assertFalse(summary["biological_equivalence_claimed"])
            for name in summary["output_files"]:
                self.assertTrue((Path(directory) / name).is_file(), name)
            self.assertIn("comparative_analysis.json", summary["output_files"])

    def test_cli_rejects_invalid_tolerance(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [
                    sys.executable, "-m", "tunnelome_core.comparative_cli",
                    str(_manifest_path()), "--output-dir", directory,
                    "--absolute-tolerance", "-1",
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("absolute_tolerance", result.stderr)
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
