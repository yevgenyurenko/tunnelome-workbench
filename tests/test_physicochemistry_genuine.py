"""Environment-gated genuine CYP3A4/GPCR acceptance; sequential and read-only."""
from __future__ import annotations

import json
import os
import shutil
import unittest
from pathlib import Path

from tunnelome_core.physicochemistry_bundle import create_source_bundle, verify_source_bundle
from tunnelome_core.physicochemistry_export import write_physicochemistry_outputs
from tunnelome_core.physicochemistry_source import (
    build_source_analysis, prepare_cyp3a4_source_dataset, prepare_gpcr_source_dataset,
)
from tunnelome_core.physicochemistry_model import WEIGHTED_CONTINUOUS

CYP_MANIFEST = "TUNNELOME_10PCB_P450_MANIFEST"
GPCR_RUN = "TUNNELOME_10PCB_GPCR_RUN_DIR"
GPCR_MANIFEST = "TUNNELOME_10PCB_GPCR_MANIFEST"
WORK = "TUNNELOME_10PCB_WORK_DIR"


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


class GenuineAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = os.environ.get(CYP_MANIFEST)
        cls.run_dir = os.environ.get(GPCR_RUN)
        cls.gpcr_manifest = os.environ.get(GPCR_MANIFEST)
        cls.work = os.environ.get(WORK)
        missing = [name for name, value in ((CYP_MANIFEST, cls.manifest), (GPCR_RUN, cls.run_dir),
                                            (GPCR_MANIFEST, cls.gpcr_manifest), (WORK, cls.work)) if not value]
        if missing:
            raise unittest.SkipTest("genuine acceptance requires " + ",".join(missing))
        cls.root = Path(cls.work)
        cls.root.mkdir(parents=True, exist_ok=True)
        cls.cyp_source = cls.root / "cyp_source"
        cls.gpcr_source = cls.root / "gpcr_source"
        available = available_mib()
        print(f"MemAvailable={available} MiB; sequential genuine acceptance")
        if available < 1536:
            raise RuntimeError(f"insufficient available RAM for full-run acceptance: {available} MiB")

    def test_01_cyp_full_source_acceptance(self):
        dataset = prepare_cyp3a4_source_dataset(self.manifest, self.cyp_source)
        analysis = build_source_analysis(self.cyp_source / "source_dataset.json")
        counts = analysis["counts"]
        self.assertEqual(len(dataset["records"]), 112)
        for key, expected in (("record_count", 112), ("domain_count", 11), ("pdb_count", 11),
                              ("pdb_chain_identity_count", 12), ("layer_count", 2014),
                              ("point_count", 15086), ("zero_length_layer_count", 42)):
            self.assertEqual(counts[key], expected, key)
        self.assertEqual(analysis["mapping_counts"]["unmapped_tail"], 187)
        self.assertEqual(analysis["provenance_counts"]["independently_verified_count"], 112)
        self.assertEqual(analysis["provenance_counts"]["profile_pdb_passed_count"], 112)
        self.assertEqual(counts["raw_point_charge_count"], 0)
        for level in ("summary", "layer"):
            for name, item in analysis["property_coverage"][level].items():
                self.assertEqual(item["available_count"], item["expected_count"], (level, name))
        for name in WEIGHTED_CONTINUOUS:
            item = analysis["property_coverage"]["layer_weighted"][name]
            self.assertEqual(item["available_count"], item["expected_count"], ("layer_weighted", name))
        first = dataset["records"][0]["physicochemistry"]
        self.assertEqual(first["summary"]["Hydropathy"]["raw"], "-0.05")
        self.assertEqual(first["layer_weighted"]["Hydropathy"]["raw"], "-0.13")
        (self.root / "cyp_analysis.json").write_text(json.dumps(analysis, indent=2, sort_keys=True) + "\n")

    def test_02_gpcr_full_source_acceptance(self):
        dataset = prepare_gpcr_source_dataset(self.run_dir, self.gpcr_manifest, self.gpcr_source)
        analysis = build_source_analysis(self.gpcr_source / "source_dataset.json")
        counts = analysis["counts"]
        for key, expected in (("record_count", 489), ("domain_count", 49), ("pdb_count", 25),
                              ("layer_count", 13485), ("point_count", 105561),
                              ("zero_length_layer_count", 132), ("raw_point_charge_count", 105561),
                              ("masked_analytical_charge_count", 105561)):
            self.assertEqual(counts[key], expected, key)
        self.assertEqual(analysis["mapping_counts"]["unmapped_tail"], 957)
        provenance = analysis["provenance_counts"]
        self.assertEqual(provenance["representative_member_count"], 47)
        self.assertEqual(provenance["full_run_only_count"], 442)
        self.assertEqual(provenance["curated_attested_count"], 489)
        self.assertEqual(provenance["independently_verified_count"], 0)
        self.assertEqual(provenance["profile_pdb_passed_count"], 489)
        for level in ("summary", "layer"):
            for name, item in analysis["property_coverage"][level].items():
                self.assertEqual(item["available_count"], item["expected_count"], (level, name))
        for name in WEIGHTED_CONTINUOUS:
            item = analysis["property_coverage"]["layer_weighted"][name]
            self.assertEqual(item["available_count"], item["expected_count"], ("layer_weighted", name))
        first = dataset["records"][0]["physicochemistry"]
        self.assertEqual(first["summary"]["Hydropathy"]["raw"], "0.1")
        self.assertEqual(first["layer_weighted"]["Hydropathy"]["raw"], "-0.43")
        self.assertEqual(first["scalar_fields"][0]["analytical_series"]["missing_reason"],
                         "empty_charge_source_default_zero")
        (self.root / "gpcr_analysis.json").write_text(json.dumps(analysis, indent=2, sort_keys=True) + "\n")

    def test_03_genuine_exports_and_relocated_bundles(self):
        for label, source in (("cyp", self.cyp_source), ("gpcr", self.gpcr_source)):
            dataset = source / "source_dataset.json"
            self.assertTrue(dataset.is_file(), f"run full {label} preparation first")
            hashes = write_physicochemistry_outputs(dataset, self.root / f"{label}_exports")
            self.assertEqual(len(hashes), 4)
            bundle = Path(create_source_bundle(dataset, self.root / f"{label}_bundle")["bundle_dir"])
            expected_analysis = (bundle / "physicochemistry_source.json").read_bytes()
            moved = self.root / f"{label}_bundle_relocated"
            shutil.move(str(bundle), moved)
            verified = verify_source_bundle(moved)
            self.assertEqual(verified["status"], "pass")
            self.assertEqual((moved / "physicochemistry_source.json").read_bytes(), expected_analysis)
            if label == "gpcr":
                self.assertEqual(verified["counts"]["record_count"], 489)
                scalar = (self.root / "gpcr_exports" / "physicochemistry_scalars.csv").read_text()
                self.assertIn("empty_charge_source_default_zero", scalar)


if __name__ == "__main__":
    unittest.main()
