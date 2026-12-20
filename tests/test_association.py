from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import EXTERNAL_SKIP_REASON, genuine_ensemble_dir
from tunnelome_core import EnsembleImportError, import_ensemble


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
class AssociationRejectionTests(unittest.TestCase):
    def test_reproduced_f1_profile_swap_is_rejected_with_valid_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            example = _example_dir()
            manifest = absolute_manifest()
            swapped = copy.deepcopy(load_manifest()["members"][1]["mole_profile"])
            swapped["path"] = str((example / swapped["path"]).resolve())
            manifest["members"][0]["mole_profile"] = swapped
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertEqual(report["status"], "rejected")
            self.assertEqual(report["accepted_member_count"], 0)
            self.assertEqual(report["rejected_input_count"], 1)
            reason = report["rejected_inputs"][0]["reason"]
            self.assertIn("incorrect MOLE profile/structure association", reason)
            self.assertIn("tunnel 1", reason)

    def test_five_member_profile_swap_is_rejected_as_cross_entry_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest(5)
            manifest["members"][0]["mole_profile"] = copy.deepcopy(
                manifest["members"][1]["mole_profile"]
            )
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertEqual(report["status"], "rejected")
            self.assertEqual(report["accepted_member_count"], 3)
            self.assertEqual(report["rejected_input_count"], 2)
            digest = manifest["members"][1]["mole_profile"]["sha256"]
            for item in report["rejected_inputs"]:
                self.assertIn(
                    "cross-entry reuse of identical MOLE profile payload", item["reason"]
                )
                self.assertIn(digest, item["reason"])

    def test_misleading_filenames_with_foreign_run_evidence_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            example = _example_dir()
            manifest = absolute_manifest()
            member = manifest["members"][0]
            subdir = root / "1tqn"
            subdir.mkdir()
            profile = subdir / "tunnel_1.pdb"
            profile.write_bytes(
                (example / "fixtures" / "mole" / "1w0e" / "tunnel_1.pdb").read_bytes()
            )
            evidence = subdir / "complex.py"
            evidence.write_bytes(
                (example / "fixtures" / "mole" / "1w0e" / "complex.py").read_bytes()
            )
            member["mole_profile"] = {
                "path": str(profile), "sha256": sha256(profile), "origin_path": None,
            }
            member["mole_run_evidence"] = {
                "path": str(evidence), "sha256": sha256(evidence), "origin_path": None,
            }
            report = rejection_for(write_manifest(root, manifest))
            reason = report["rejected_inputs"][0]["reason"]
            self.assertIn("incorrect MOLE profile/structure association", reason)
            self.assertIn("run evidence references structure(s) 1W0E", reason)
            self.assertIn("member declares 1TQN", reason)

    def test_cross_entry_reuse_of_run_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest(2)
            manifest["members"][1]["mole_run_evidence"] = copy.deepcopy(
                manifest["members"][0]["mole_run_evidence"]
            )
            report = rejection_for(write_manifest(Path(directory), manifest))
            reasons = [item["reason"] for item in report["rejected_inputs"]]
            self.assertEqual(len(reasons), 2)
            for reason in reasons:
                self.assertIn(
                    "cross-entry reuse of identical MOLE run evidence payload", reason
                )
            self.assertEqual(report["accepted_member_count"], 0)

    def test_missing_association_evidence_is_explicitly_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            del manifest["members"][0]["mole_run_evidence"]
            report = rejection_for(write_manifest(Path(directory), manifest))
            reason = report["rejected_inputs"][0]["reason"]
            self.assertIn("unverifiable MOLE profile/structure association", reason)
            self.assertIn("genuine MOLE run evidence is absent", reason)
            self.assertEqual(report["accepted_member_count"], 0)

    def test_unbindable_run_evidence_is_rejected_as_unverifiable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = absolute_manifest()
            bogus = root / "complex.py"
            bogus.write_text("# unrelated file\nprint('hello')\n", encoding="utf-8")
            manifest["members"][0]["mole_run_evidence"] = {
                "path": str(bogus), "sha256": sha256(bogus), "origin_path": None,
            }
            report = rejection_for(write_manifest(root, manifest))
            reason = report["rejected_inputs"][0]["reason"]
            self.assertIn("unverifiable MOLE profile/structure association", reason)
            self.assertIn("no genuine MOLEonline run-export marker", reason)

    def test_curated_attested_policy_labels_unverified_association(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest()
            del manifest["members"][0]["mole_run_evidence"]
            manifest["association_policy"] = "allow_attested"
            result = import_ensemble(write_manifest(Path(directory), manifest))
            self.assertEqual(result.qc_report["status"], "warnings")
            self.assertEqual(
                result.qc_report["association_summary"],
                {
                    "policy": "allow_attested",
                    "independently_verified_count": 0,
                    "curated_attested_count": 1,
                },
            )
            association = result.ensemble["members"][0]["mole_association"]
            self.assertEqual(association["status"], "curated_attested")
            self.assertFalse(association["independently_verified"])
            self.assertIn(
                "not independently verified",
                result.ensemble["members"][0]["association_warnings"][0],
            )
            self.assertEqual(
                result.qc_report["cross_member_reference"]["status"], "not_evaluated"
            )


@unittest.skipIf(genuine_ensemble_dir() is None, EXTERNAL_SKIP_REASON)
class AssociationVerificationAndReferenceQCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = import_ensemble(_manifest_path())

    def test_genuine_members_are_independently_verified(self):
        expected = {
            "1tqn": ("1TQN", "Tunnel1", 108),
            "1w0e": ("1W0E", "Tunnel1", 144),
            "3tjs": ("3TJS", "Tunnel1", 89),
            "4d75": ("4D75", "Tunnel1", 133),
            "6da5": ("6DA5", "Tunnel1", 76),
        }
        self.assertEqual(
            self.result.qc_report["association_summary"],
            {
                "policy": "require_verified",
                "independently_verified_count": 5,
                "curated_attested_count": 0,
            },
        )
        for member in self.result.ensemble["members"]:
            pdb, function, count = expected[member["pdb_id"]]
            association = member["mole_association"]
            self.assertEqual(association["status"], "independently_verified")
            self.assertTrue(association["independently_verified"])
            self.assertEqual(association["run_evidence_structure_ids"], [pdb])
            self.assertTrue(association["structure_reference_matches_declared_pdb"])
            self.assertTrue(association["profile_geometry_matches_run_evidence"])
            self.assertEqual(association["tunnel_function"], function)
            self.assertEqual(association["embedded_point_count"], count)
            self.assertEqual(association["profile_point_count"], count)
            self.assertEqual(association["max_coordinate_deviation_angstrom"], 0.0)
            self.assertLessEqual(association["max_radius_deviation_angstrom"], 0.0055)
            self.assertEqual(member["association_warnings"], [])
            self.assertIn("mole_run_evidence", member["sources"])
            self.assertTrue(member["mole_structure_association"]["exact_source_subset"])

    def test_cross_member_reference_qc_matches_direct_no_fit_ca_rmsd(self):
        section = self.result.qc_report["cross_member_reference"]
        self.assertEqual(section["status"], "pass")
        self.assertEqual(section["method"], "direct_no_fit_matched_ca_rmsd")
        self.assertTrue(section["dataset_specific"])
        pairs = {
            frozenset((pair["member_a"], pair["member_b"])): pair
            for pair in section["pairs"]
        }
        self.assertEqual(len(pairs), 10)
        expected = {
            frozenset(("1tqn_A_01_tunnel_1", "1w0e_A_01_tunnel_1")): (447, 0.8028),
            frozenset(("1tqn_A_01_tunnel_1", "3tjs_A_01_tunnel_1")): (449, 1.4021),
            frozenset(("1tqn_A_01_tunnel_1", "4d75_A_01_tunnel_1")): (460, 0.6051),
            frozenset(("1tqn_A_01_tunnel_1", "6da5_A_01_tunnel_1")): (450, 0.7698),
        }
        for key, (count, rmsd) in expected.items():
            pair = pairs[key]
            self.assertEqual(pair["matched_residue_count"], count)
            self.assertAlmostEqual(pair["no_fit_ca_rmsd_angstrom"], rmsd, delta=0.001)
        self.assertLessEqual(section["max_observed_rmsd_angstrom"], 2.0)
        self.assertGreaterEqual(section["min_observed_matched_residues"], 400)

    def test_cross_member_reference_qc_failure_rejects_ensemble(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = absolute_manifest(2)
            manifest["analysis"]["cross_member_reference"]["max_rmsd_angstrom"] = 0.1
            report = rejection_for(write_manifest(Path(directory), manifest))
            self.assertEqual(report["status"], "rejected")
            self.assertEqual(report["accepted_member_count"], 2)
            reasons = [item["reason"] for item in report["rejected_inputs"]]
            self.assertTrue(
                any("cross-member reference QC failed" in reason for reason in reasons)
            )
            self.assertTrue(any("no-fit CA RMSD" in reason for reason in reasons))
            self.assertEqual(report["cross_member_reference"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
