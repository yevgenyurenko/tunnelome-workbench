"""Task 14A-R residual integration regressions (synthetic, standard library)."""
from __future__ import annotations

import http.client
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from tests.test_import_prepare import SYNTHETIC_DIR, build_sorter_run
from tests.test_physicochemistry import write_json_source
from tunnelome_core import import_ensemble
from tunnelome_core.dataset_bundle import _absolute_path_strings
from tunnelome_core.import_prepare import prepare_dataset, write_preparation_result
from tunnelome_core.physicochemistry_model import PhysicochemistryError
from tunnelome_core.physicochemistry_source import (
    build_source_analysis, prepare_gpcr_ensemble_extension, prepare_gpcr_source_dataset,
)
from tunnelome_gui.server import create_server

ROOT = Path(__file__).resolve().parents[1]


def _sorter_with_json_and_run_exports(root: Path, with_run_exports: bool = True) -> tuple[Path, Path]:
    """Build MOLE JSON from the same five points as each pinned PDB profile."""
    from tunnelome_core.mole import read_mole_profile

    build_sorter_run(root)
    for pdb_id in ("9sy1", "9sy2"):
        domain_dir = root / "tunnels" / f"{pdb_id}A00"
        (domain_dir / "json").mkdir()
        if with_run_exports:
            (domain_dir / "pymol").mkdir()
            shutil.copyfile(
                SYNTHETIC_DIR / "mole" / pdb_id / "complex.py",
                domain_dir / "pymol" / "complex.py",
            )
        primary = domain_dir / "json" / "data.json"
        write_json_source(primary, tunnel_ids=(1,))
        document = json.loads(primary.read_text(encoding="utf-8"))
        points = read_mole_profile(domain_dir / "pdb" / "profile" / "tunnel_1.pdb").points
        document["Channels"]["Tunnels"][0]["Profile"] = [{
            "Radius": point.radius, "FreeRadius": point.radius, "BRadius": point.radius,
            "T": float(index), "Distance": point.distance,
            "X": point.x, "Y": point.y, "Z": point.z, "Charge": 0.0,
        } for index, point in enumerate(points)]
        primary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    result = prepare_dataset(
        dataset_kind="channel-sorter", root=root, ensemble_id="residual-14ar",
        protein="SYNTHETIC", association_policy="allow_attested",
        cross_member_max_rmsd=1.0, cross_member_min_matched=6,
    )
    paths = write_preparation_result(result, root.parent / "geometry")
    return root, Path(paths["manifest"]["path"])


def _inventory_hashes(dataset: dict) -> set[str]:
    return {
        record["physicochemistry"]["provenance"]["run_provenance"]["source_inventory_sha256"]
        for record in dataset["records"]
    }


class RunExportAndPortableInventoryTests(unittest.TestCase):
    def test_mole_json_run_exports_are_verified_and_extend_successfully(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            run, manifest = _sorter_with_json_and_run_exports(base / "run")
            source = base / "source"
            dataset = prepare_gpcr_source_dataset(run, manifest, source)
            self.assertEqual(len(dataset["records"]), 2)
            for record in dataset["records"]:
                association = record["physicochemistry"]["provenance"]["geometric_association"]
                self.assertEqual(
                    association["run_evidence_association"],
                    {"status": "independently_verified", "run_evidence_present": True},
                )
            analysis = build_source_analysis(source / "source_dataset.json")
            self.assertEqual(analysis["provenance_counts"]["independently_verified_count"], 2)
            self.assertEqual(analysis["provenance_counts"]["curated_attested_count"], 0)
            extended = prepare_gpcr_ensemble_extension(
                run, manifest, base / "extended", source_dataset_path=source / "source_dataset.json",
            )
            self.assertEqual(len(import_ensemble(extended).physicochemistry_members), 2)

    def test_inventory_identity_is_relocatable_and_mutation_sensitive(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            datasets = []
            for parent in (base / "first location", base / "second location"):
                parent.mkdir()
                run, manifest = _sorter_with_json_and_run_exports(parent / "run", with_run_exports=False)
                output = parent / "source"
                dataset = prepare_gpcr_source_dataset(run, manifest, output)
                datasets.append((dataset, output, run))
            first, second = datasets[0][0], datasets[1][0]
            self.assertEqual(len(_inventory_hashes(first)), 1)
            self.assertEqual(_inventory_hashes(first), _inventory_hashes(second))
            self.assertEqual(
                [r["physicochemistry"]["primary_source"]["sha256"] for r in first["records"]],
                [r["physicochemistry"]["primary_source"]["sha256"] for r in second["records"]],
            )
            changed_primary = datasets[1][2] / "tunnels" / "9sy1A00" / "json" / "data.json"
            changed_primary.write_bytes(changed_primary.read_bytes() + b"\n")
            with self.assertRaisesRegex(PhysicochemistryError, "SHA256 mismatch"):
                build_source_analysis(datasets[1][1] / "source_dataset.json")
            regenerated = prepare_gpcr_source_dataset(
                datasets[1][2], datasets[1][2].parent / "geometry" / "manifest.json",
                datasets[1][2].parent / "regenerated",
            )
            self.assertNotEqual(_inventory_hashes(first), _inventory_hashes(regenerated))

    def test_scientific_json_pointers_are_not_absolute_local_paths(self):
        manifest = {"members": [{"physicochemistry": {
            "source_semantics": {"source_selector": "/Channels/Tunnels/0"},
            "config": {"source_pointer": "/Config"},
            "notes": "/tmp/a-real-local-path",
        }}]}
        violations = _absolute_path_strings(manifest)
        self.assertEqual(len(violations), 1)
        self.assertTrue(violations[0][0].endswith(".notes"))
        self.assertNotIn("/Channels/Tunnels/0", [value for _pointer, value in violations])
        self.assertNotIn("/Config", [value for _pointer, value in violations])


class VersionAndHealthTests(unittest.TestCase):
    def test_health_exposes_the_same_pep440_version(self):
        import tunnelome_gui

        server = create_server(port=0, repo_root=ROOT)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            payload = json.loads(response.read())
            connection.close()
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["app_version"], "0.1.0b4")
            self.assertEqual(payload["app_version"], tunnelome_gui.__version__)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
