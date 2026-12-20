from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import EXTERNAL_SKIP_REASON, REPO_ROOT, genuine_ensemble_dir
from tunnelome_core import EnsembleImportError, import_ensemble, write_ensemble_outputs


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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
            member[key]["path"] = str((example / member[key]["path"]).resolve())
    return manifest


def write_manifest(directory: Path, manifest: dict) -> Path:
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def rejection_for(path: Path) -> dict:
    try:
        import_ensemble(path)
    except EnsembleImportError as exc:
        if exc.report is None:
            raise AssertionError("rejection did not carry structured QC") from exc
        return exc.report
    raise AssertionError("invalid ensemble was accepted")


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class GenuineEnsembleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = import_ensemble(_manifest_path())

    def test_five_structure_import_preserves_scientific_values(self):
        result = self.result
        self.assertEqual(result.qc_report["status"], "pass")
        self.assertEqual(result.qc_report["accepted_member_count"], 5)
        self.assertEqual(result.qc_report["rejected_input_count"], 0)
        self.assertEqual(result.ensemble["raw_point_count_total"], 550)
        self.assertEqual(result.ensemble["transformed_point_count_total"], 550)
        replication = result.ensemble["replication"]
        self.assertEqual(replication["independent_pdb_count"], 5)
        self.assertEqual(replication["domain_count"], 5)
        self.assertEqual(replication["tunnel_count"], 5)
        expected = {
            "1tqn": (108, 1.85, 95), "1w0e": (144, 1.42, 14),
            "3tjs": (89, 1.79, 13), "4d75": (133, 1.82, 6),
            "6da5": (76, 1.80, 69),
        }
        reference_ids = set()
        for member in result.ensemble["members"]:
            pdb_id = member["pdb_id"]
            count, radius, index = expected[pdb_id]
            raw = member["raw_profile"]
            aligned = member["transformed_profile"]
            self.assertEqual(raw["point_count"], count)
            self.assertEqual(aligned["point_count"], count)
            self.assertEqual([point["index"] for point in raw["points"]], list(range(count)))
            self.assertEqual(member["bottleneck_before"]["radius"], radius)
            self.assertEqual(member["bottleneck_after"]["radius"], radius)
            self.assertEqual(member["bottleneck_before"]["point_index"], index)
            self.assertEqual(member["bottleneck_after"]["point_index"], index)
            for before, after in zip(raw["points"], aligned["points"]):
                self.assertEqual(before["index"], after["index"])
                self.assertEqual(before["distance"], after["distance"])
                self.assertEqual(before["radius"], after["radius"])
            invariants = member["transformation"]["invariants"]
            self.assertTrue(invariants["point_order_preserved"])
            self.assertTrue(invariants["pairwise_distances_preserved"])
            self.assertLess(invariants["max_pairwise_distance_residual"], 1e-9)
            self.assertTrue(member["mole_structure_association"]["exact_source_subset"])
            self.assertEqual(member["mole_tunnel_association"]["tunnel_record_count"], count)
            self.assertLess(member["transform_association"]["rms_residual_angstrom"], 0.001)
            self.assertLess(member["transform_association"]["max_residual_angstrom"], 0.0015)
            reference_ids.add(aligned["frame"]["reference_id"])
        self.assertEqual(len(reference_ids), 1)
        first = result.ensemble["members"][0]["raw_profile"]["points"][0]
        self.assertEqual(
            first,
            {"index": 0, "x": -23.335, "y": -12.144, "z": -11.072, "distance": 0.0, "radius": 2.51},
        )

    def test_outputs_are_byte_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            write_ensemble_outputs(self.result, first)
            write_ensemble_outputs(import_ensemble(_manifest_path()), second)
            for name in ("ensemble.json", "qc_report.json"):
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
                self.assertGreater((first / name).stat().st_size, 1000)


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class EnsembleRejectionTests(unittest.TestCase):
    def test_manually_assigned_reference_label_is_not_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            manifest["alignment"]["reference_id"] = "overprot_aligned"
            path = write_manifest(Path(directory), manifest)
            report = rejection_for(path)
            self.assertEqual(report["status"], "rejected")
            reason = report["rejected_inputs"][0]["reason"]
            self.assertIn("incompatible alignment reference", reason)
            self.assertIn("actual MapSci matrix identity", reason)

    def test_domain_absent_from_common_alignment_matrix_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = absolute_manifest()
            source = manifest["alignment"]["alignment_matrix"]
            original = Path(source["path"]).read_text(encoding="utf-8")
            filtered = "".join(
                line for line in original.splitlines(keepends=True)
                if not line.startswith("1tqn_A_01.pdb")
            )
            replacement = root / "alignment.mat"
            replacement.write_text(filtered, encoding="utf-8")
            source["path"] = str(replacement)
            source["sha256"] = sha256(replacement)
            manifest["alignment"]["reference_id"] = "overprot-mapsci-sha256:" + source["sha256"]
            report = rejection_for(write_manifest(root, manifest))
            reasons = [item["reason"] for item in report["rejected_inputs"]]
            self.assertTrue(any("incompatible alignment reference for domain" in reason for reason in reasons))
            self.assertTrue(any("alignment_matrix" in reason for reason in reasons))

    def test_wrong_transform_under_correct_filename_is_rejected_by_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = absolute_manifest()
            wrong_bytes = (
                _example_dir() / "fixtures" / "overprot" / "rotations" / "1w0e_A_01-rotation.json"
            ).read_bytes()
            wrong = root / "1tqn_A_01-rotation.json"
            wrong.write_bytes(wrong_bytes)
            manifest["members"][0]["transform"]["path"] = str(wrong)
            manifest["members"][0]["transform"]["sha256"] = sha256(wrong)
            report = rejection_for(write_manifest(root, manifest))
            reasons = [item["reason"] for item in report["rejected_inputs"]]
            self.assertTrue(any("incorrect structure-transform association" in reason for reason in reasons))
            self.assertEqual(report["accepted_member_count"], 0)

    def test_missing_profile_is_rejected_with_explicit_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = absolute_manifest()
            missing = root / "does-not-exist.pdb"
            manifest["members"][0]["mole_profile"]["path"] = str(missing)
            report = rejection_for(write_manifest(root, manifest))
            rejected = report["rejected_inputs"][0]
            self.assertEqual(rejected["stage"], "member_validation")
            self.assertIn("missing input file", rejected["reason"])
            self.assertIn("mole_profile", rejected["reason"])

    def test_duplicate_member_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            manifest["members"].append(copy.deepcopy(manifest["members"][0]))
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertEqual(report["accepted_member_count"], 1)
            self.assertEqual(report["rejected_input_count"], 1)
            self.assertIn("duplicate member_id", report["rejected_inputs"][0]["reason"])

    def test_duplicate_structure_domain_tunnel_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            duplicate = copy.deepcopy(manifest["members"][0])
            duplicate["member_id"] = "different-member-name"
            manifest["members"].append(duplicate)
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertIn(
                "duplicate structure/chain/domain/tunnel identifier",
                report["rejected_inputs"][0]["reason"],
            )

    def test_source_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            manifest["members"][0]["structure"]["sha256"] = "0" * 64
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertIn("SHA256 mismatch", report["rejected_inputs"][0]["reason"])


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class EnsembleReplicationAndCLITests(unittest.TestCase):
    def test_two_tunnels_from_one_pdb_do_not_inflate_independent_count(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            second = copy.deepcopy(manifest["members"][0])
            second["member_id"] = "1tqn_A_01_tunnel_2"
            second["tunnel_id"] = "2"
            for key, filename in (
                ("mole_profile", "tunnel_2.pdb"),
                ("mole_structure", "tunnel_2_structure.pdb"),
            ):
                fixture = _example_dir() / "fixtures" / "mole" / "1tqn" / filename
                second[key] = {
                    "path": str(fixture), "sha256": sha256(fixture), "origin_path": None
                }
            manifest["members"].append(second)
            result = import_ensemble(write_manifest(Path(directory), manifest))
            replication = result.ensemble["replication"]
            self.assertEqual(replication["independent_pdb_count"], 1)
            self.assertEqual(replication["domain_count"], 1)
            self.assertEqual(replication["tunnel_count"], 2)
            self.assertEqual(replication["pdb_entries"]["1tqn"]["tunnel_count"], 2)
            self.assertEqual(len(result.raw_profiles), 2)
            self.assertEqual(
                result.ensemble["raw_point_count_total"],
                sum(len(profile) for profile in result.raw_profiles.values()),
            )

    def test_cli_rejection_writes_qc_but_no_partial_ensemble(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = absolute_manifest()
            manifest["members"][0]["mole_profile"]["path"] = str(root / "missing.pdb")
            path = write_manifest(root, manifest)
            output = root / "output"
            completed = subprocess.run(
                [sys.executable, "-m", "tunnelome_core.ensemble_cli", str(path), "--output-dir", str(output)],
                cwd=REPO_ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("missing input file", completed.stderr)
            self.assertTrue((output / "qc_report.json").is_file())
            self.assertFalse((output / "ensemble.json").exists())
            report = json.loads((output / "qc_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "rejected")
            self.assertEqual(report["rejected_input_count"], 1)


if __name__ == "__main__":
    unittest.main()
