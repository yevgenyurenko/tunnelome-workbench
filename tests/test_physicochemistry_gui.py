"""Task 10-PC-C lazy API, integrity, cache and export regressions."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tests.test_import_prepare import build_prepared_cyp
from tests.test_physicochemistry import write_json_source, write_xml
from tunnelome_core.comparative import build_comparative_analysis
from tunnelome_core.dataset_bundle import create_bundle, verify_bundle
from tunnelome_core.import_prepare import prepare_dataset, write_preparation_result
from tunnelome_core.physicochemistry import read_mole_json, read_mole_xml
from tunnelome_core.physicochemistry_model import sha256_file, source_ref, write_json
from tunnelome_core.physicochemistry_source import (
    _identity, _validate_crosschecks, _write_normalized, unassociated_provenance,
)
from tunnelome_gui.data import DatasetError, DatasetLoader
from tunnelome_gui.physicochemistry import BoundedLRU
from tunnelome_gui.server import STATIC_ROOT, WorkbenchHTTPServer, WorkbenchRequestHandler

REPO_ROOT = Path(__file__).resolve().parents[1]


class ExtendedFixture:
    def __init__(self, root: Path, source_format: str = "mole_json"):
        # Temporary paths can be spelled with 8.3 short names on Windows (RUNNER~1),
        # while prepared manifests record resolved long names.
        root = root.resolve()
        self.root = root
        prepared = root / "prepared"
        build_prepared_cyp(prepared)
        result = prepare_dataset(
            dataset_kind="prepared-cyp", root=prepared, ensemble_id="synthetic-pc-gui",
            protein="SYNTHETIC", cross_member_max_rmsd=1.0, cross_member_min_matched=6,
        )
        paths = write_preparation_result(result, root / "geometry")
        original = Path(paths["manifest"]["path"])
        manifest = json.loads(original.read_text(encoding="utf-8"))

        def portable_sources(node):
            if isinstance(node, dict):
                if isinstance(node.get("path"), str) and Path(node["path"]).is_absolute():
                    relative = Path(node["path"]).relative_to(root).as_posix()
                    node["path"] = relative
                    if "origin_path" in node:
                        node["origin_path"] = relative
                for value in node.values():
                    portable_sources(value)
            elif isinstance(node, list):
                for value in node:
                    portable_sources(value)

        portable_sources(manifest)
        self.original = root / "original_manifest.json"
        write_json(self.original, manifest)
        primary = root / ("data.json" if source_format == "mole_json" else "tunnels.xml")
        reader = read_mole_json if source_format == "mole_json" else read_mole_xml
        if source_format == "mole_json":
            write_json_source(primary)
            document = json.loads(primary.read_text(encoding="utf-8"))
            profile = document["Channels"]["Tunnels"][0]["Profile"]
            extra = copy.deepcopy(profile[-1])
            extra.update(Distance=2.2, T=4.0)
            profile.append(extra)
            primary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        else:
            write_xml(primary)
            tree = ET.parse(primary)
            profile = tree.getroot().findall("Tunnel")[0].find("Profile")
            extra = copy.deepcopy(profile.findall("Node")[-1])
            extra.set("Distance", "2.200")
            extra.set("T", "4")
            profile.append(extra)
            tree.write(primary, encoding="utf-8", xml_declaration=True)
        for member in manifest["members"]:
            extension = reader(primary, member["tunnel_id"], unassociated_provenance())
            member["physicochemistry"] = _write_normalized(extension, root, member["member_id"])
        self.extended = root / "manifest.json"
        write_json(self.extended, manifest)
        self.manifest = manifest
        self.member_id = manifest["members"][0]["member_id"]


class LoaderFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.fixture = ExtendedFixture(self.root)
        self.loader = DatasetLoader(REPO_ROOT, self.root)

    def tearDown(self):
        self.temporary.cleanup()

    def test_namespaces_layers_scalars_and_independent_eligibility(self):
        payload = self.loader.load("cyp3a4")
        self.assertTrue(payload["physicochemistry"]["available"])
        self.assertNotIn("layers", payload["physicochemistry"]["members"][self.fixture.member_id])
        summary = self.loader.physicochemistry_summary("cyp3a4", self.fixture.member_id)
        self.assertEqual(summary["namespaces"]["summary"]["properties"]["Hydropathy"]["raw"], "-0.05")
        self.assertEqual(summary["namespaces"]["layer_weighted"]["properties"]["Hydropathy"]["raw"], "-0.13")
        self.assertEqual(summary["namespaces"]["layer_weighted"]["properties"]["Charge"]["missing_reason"], "not_exported")
        self.assertEqual(summary["config"]["source_pointer"], "/Config")
        self.assertEqual(summary["config_projection_omissions"], [])
        self.assertNotIn(str(self.root), json.dumps(summary))
        layers = self.loader.physicochemistry_layers("cyp3a4", self.fixture.member_id, "Charge")
        self.assertEqual(layers["layers"][0]["value"]["raw"], "1")
        self.assertTrue(layers["layers"][1]["zero_length"])
        self.assertEqual(layers["layers"][0]["residues"][0]["raw"], "ARG -2 A")
        analytical = self.loader.physicochemistry_scalar_field(
            "cyp3a4", self.fixture.member_id, "mole:Charge", "analytical",
        )
        self.assertTrue(all(point["value"] is None for point in analytical["points"]))
        self.assertTrue(all(point["missing_reason"] == "empty_charge_source_default_zero"
                            for point in analytical["points"]))
        self.assertFalse(analytical["analytical_color_scale_allowed"])
        raw = self.loader.physicochemistry_scalar_field(
            "cyp3a4", self.fixture.member_id, "mole:Charge", "raw",
        )
        self.assertEqual([point["value"]["raw"] for point in raw["points"]], ["0.0"] * raw["total"])
        self.assertEqual(raw["points"][-1]["mapping_missing_reason"], "unmapped_tail")
        self.assertIn("geometric_arc_length_angstrom", raw["points"][0])
        self.assertNotEqual(raw["points"][1]["source_distance"]["unit"], "angstrom")
        context = self.loader._physicochemistry_context("cyp3a4")
        context["analysis"]["members"][0]["qc"]["status"] = "rejected"
        rejected = self.loader.physicochemistry_summary("cyp3a4", self.fixture.member_id)
        self.assertTrue(rejected["eligibility"]["source_analysis"]["eligible"])
        self.assertFalse(rejected["eligibility"]["aligned_geometry"]["accepted_in_this_dataset"])
        self.assertEqual(rejected["namespaces"]["summary"]["properties"]["Charge"]["raw"], "1")

    def test_xml_absent_charge_and_range_contract(self):
        other = self.root / "xml"
        other.mkdir()
        fixture = ExtendedFixture(other, "mole_xml")
        loader = DatasetLoader(REPO_ROOT, other)
        loader.load("cyp3a4")
        analytical = loader.physicochemistry_scalar_field(
            "cyp3a4", fixture.member_id, "mole:Charge", "analytical",
        )
        self.assertTrue(all(point["missing_reason"] == "not_present" for point in analytical["points"]))
        raw = loader.physicochemistry_scalar_field("cyp3a4", fixture.member_id, "mole:Charge", "raw")
        self.assertTrue(all(point["value"]["missing_reason"] == "not_present" for point in raw["points"]))
        for kwargs in ({"start": -1}, {"limit": 0}, {"limit": 2001}, {"start": "1.5"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(DatasetError) as caught:
                loader.physicochemistry_layers("cyp3a4", fixture.member_id, "Hydropathy", **kwargs)
            self.assertEqual(caught.exception.code, "invalid_range")
        page = loader.physicochemistry_layers("cyp3a4", fixture.member_id, "Hydropathy", 1, 1)
        self.assertEqual(page["layers"][0]["source_index"], 1)
        self.assertTrue(page["has_more"])
        with self.assertRaises(DatasetError):
            loader.physicochemistry_layers("cyp3a4", fixture.member_id, "unknown")
        with self.assertRaises(DatasetError):
            loader.physicochemistry_summary("cyp3a4", "unknown")

    def test_exports_are_deterministic_and_legacy_geometry_is_unchanged(self):
        old_analysis = build_comparative_analysis(self.fixture.original)
        new_analysis = build_comparative_analysis(self.fixture.extended)
        self.assertEqual(old_analysis["members"], new_analysis["members"])
        self.assertEqual(old_analysis["pairwise_similarity"], new_analysis["pairwise_similarity"])
        self.assertEqual(old_analysis["analysis_configuration"], new_analysis["analysis_configuration"])
        first = {name: self.loader.export_physicochemistry_document("cyp3a4", name)[0]
                 for name in self.loader.load("cyp3a4")["physicochemistry"]["export_documents"]}
        second = {name: self.loader.export_physicochemistry_document("cyp3a4", name)[0] for name in first}
        self.assertEqual(first, second)
        self.assertIn(b"summary,Hydropathy,-0.05", first["physicochemistry_summary.csv"])
        self.assertIn(b"layer_weighted,Hydropathy,-0.13", first["physicochemistry_summary.csv"])
        self.assertIn(b"empty_charge_source_default_zero", first["physicochemistry_scalars.csv"])
        self.assertNotIn(str(self.root).encode(), first["physicochemistry_source.json"])

    def test_representative_run_evidence_hash_must_match_actual_pin(self):
        member = self.fixture.manifest["members"][0]
        identity = _identity(member)
        profile_reference = source_ref(self.root / member["mole_profile"]["path"], role="mole_profile")
        run_reference = source_ref(self.root / member["mole_run_evidence"]["path"], role="mole_run_evidence")
        representative_reference = source_ref(self.fixture.original, role="representative_manifest")
        provenance = unassociated_provenance()
        provenance["representative_manifest"].update(
            membership="member", manifest_id=self.fixture.manifest["ensemble_id"],
            manifest_sha256=sha256_file(self.fixture.original), profile_sha256_verified=True,
            run_evidence_membership="present",
        )
        provenance["geometric_association"]["profile_pdb_check"] = {
            "status": "passed", "point_count": 5, "max_coordinate_delta_angstrom": 0.0,
            "max_distance_delta_source_units": 0.0, "max_radius_delta_source_units": 0.0,
            "tolerance_basis": "self-contained test", "missing_reason": None,
        }
        provenance["geometric_association"]["run_evidence_association"] = {
            "status": "independently_verified", "run_evidence_present": True,
        }
        provenance["run_provenance"]["scope"] = "full_run_and_manifest"
        crosschecks = [profile_reference, representative_reference, run_reference]
        extension = read_mole_json(
            self.root / "data.json", member["tunnel_id"], provenance, crosscheck_sources=crosschecks,
        )
        measured = provenance["geometric_association"]["profile_pdb_check"]
        with patch("tunnelome_core.physicochemistry_source.compare_profile_to_pdb", return_value=measured):
            result = _validate_crosschecks(extension, member["tunnel_id"], self.root, identity=identity)
            self.assertEqual(len(result), 3)
            changed = json.loads(self.fixture.original.read_text(encoding="utf-8"))
            changed["members"][0]["mole_run_evidence"]["sha256"] = "0" * 64
            write_json(self.fixture.original, changed)
            extension["provenance"]["representative_manifest"]["manifest_sha256"] = sha256_file(self.fixture.original)
            extension["crosscheck_sources"][1] = source_ref(self.fixture.original, role="representative_manifest")
            with self.assertRaisesRegex(ValueError, "run-evidence SHA256 differs"):
                _validate_crosschecks(extension, member["tunnel_id"], self.root, identity=identity)


class BundleCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.fixture = ExtendedFixture(self.root)
        created = create_bundle(
            self.fixture.extended, self.root / "bundle", bundle_id="pc-gui-json",
            label="Synthetic PC GUI", verify_import=True,
        )
        self.bundle = Path(created["bundle_dir"])
        self.loader = DatasetLoader(REPO_ROOT)
        self.opened = self.loader.open_bundle(self.bundle)
        self.dataset_id = self.opened["dataset_id"]

    def tearDown(self):
        self.temporary.cleanup()

    def test_verified_reuse_lazy_io_mapping_and_concurrency(self):
        self.loader.load(self.dataset_id)
        import tunnelome_gui.data as data_module
        real_verify = data_module.verify_bundle
        with patch("tunnelome_gui.data.import_ensemble", side_effect=AssertionError("unexpected full import")), \
                patch("tunnelome_gui.data.verify_bundle", wraps=real_verify) as verified:
            for tolerance in (0.0, 0.5, 1.0, 2.0, 5.0):
                self.loader.load(self.dataset_id, absolute_tolerance=tolerance)
            self.loader.physicochemistry_layers(self.dataset_id, self.fixture.member_id, "Hydropathy")
            self.loader.physicochemistry_layers(self.dataset_id, self.fixture.member_id, "LogP")
            self.loader.physicochemistry_scalar_field(
                self.dataset_id, self.fixture.member_id, "mole:Charge", "analytical",
            )
            diagnostics = self.loader.physicochemistry.diagnostics()
            self.assertEqual(diagnostics["payload_reads"], 2)
            self.assertEqual(diagnostics["mapping_computations"], 1)
            self.loader.physicochemistry_layers(self.dataset_id, self.fixture.member_id, "Hydropathy")
            self.assertEqual(self.loader.physicochemistry.diagnostics()["payload_reads"], 2)
            self.assertEqual(verified.call_count, 0)
            with ThreadPoolExecutor(max_workers=6) as executor:
                jobs = [executor.submit(self.loader.load, self.dataset_id, absolute_tolerance=float(i))
                        for i in range(6)]
                jobs += [executor.submit(
                    self.loader.physicochemistry_layers, self.dataset_id,
                    self.fixture.member_id, "Polarity", 0, 2,
                ) for _ in range(6)]
                for job in jobs:
                    self.assertTrue(job.result(timeout=20))

    def test_cached_tamper_and_relocation_fail_closed_with_identical_exports(self):
        self.loader.load(self.dataset_id)
        documents = {name: self.loader.export_physicochemistry_document(self.dataset_id, name)[0]
                     for name in self.loader.load(self.dataset_id)["physicochemistry"]["export_documents"]}
        target = next((self.bundle / "sources").rglob("layers.json"))
        original = target.read_bytes()
        try:
            target.write_bytes(original + b"\n")
            with self.assertRaises(DatasetError):
                self.loader.physicochemistry_layers(self.dataset_id, self.fixture.member_id, "Hydropathy")
            with self.assertRaises(DatasetError):
                self.loader.load(self.dataset_id)
        finally:
            target.write_bytes(original)
        payload = self.loader.load(self.dataset_id)
        structure = payload["structures"][0]
        self.loader.get_structure(self.dataset_id, structure["structure_id"])
        structure_target = self.bundle / structure["relative_path"]
        structure_bytes = structure_target.read_bytes()
        try:
            structure_target.write_bytes(structure_bytes + b"\n")
            with self.assertRaises(DatasetError):
                self.loader.get_structure(self.dataset_id, structure["structure_id"])
        finally:
            structure_target.write_bytes(structure_bytes)
        moved = self.root / "relocated"
        shutil.move(str(self.bundle), moved)
        reopened = self.loader.open_bundle(moved)
        self.assertEqual(reopened["dataset_id"], self.dataset_id)
        for name, expected in documents.items():
            actual = self.loader.export_physicochemistry_document(self.dataset_id, name)[0]
            self.assertEqual(hashlib.sha256(actual).hexdigest(), hashlib.sha256(expected).hexdigest())

    def test_verification_reads_each_distinct_file_once_per_hit(self):
        import tunnelome_core.dataset_bundle as bundle_module
        with patch.object(bundle_module, "_sha256_file", wraps=bundle_module._sha256_file) as hashed:
            verified = verify_bundle(self.bundle)
        self.assertEqual(hashed.call_count, verified["file_count"])
        paths = [call.args[0] for call in hashed.call_args_list]
        self.assertEqual(len(paths), len(set(paths)))

    def test_bounded_lru_eviction_and_oversize_bypass(self):
        cache = BoundedLRU("test", 2, 60, 25, 40)
        self.assertFalse(cache.put("large", b"x" * 26, dataset_id="a"))
        self.assertFalse(cache.put("nested", {"document": b"x" * 26}, dataset_id="a"))
        cache.put("a1", b"x" * 20, dataset_id="a")
        cache.put("a2", b"x" * 20, dataset_id="a")
        self.assertTrue(cache.get("a1")[0])
        cache.put("a3", b"x" * 20, dataset_id="a")
        self.assertEqual(cache.diagnostics()["bytes"], 40)
        self.assertLessEqual(cache.diagnostics()["entries"], 2)
        self.assertGreaterEqual(cache.diagnostics()["evictions"], 1)
        self.assertFalse(cache.get("a2")[0])


class HttpPhysicochemistryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.fixture = ExtendedFixture(self.root)
        self.loader = DatasetLoader(REPO_ROOT, self.root)
        handler = type("PCTestHandler", (WorkbenchRequestHandler,), {
            "loader": self.loader, "static_root": STATIC_ROOT,
        })
        self.server = WorkbenchHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/api/datasets/cyp3a4"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temporary.cleanup()

    def request(self, path: str):
        try:
            with urllib.request.urlopen(self.base + path, timeout=30) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as error:
            return error.code, error.read(), dict(error.headers)

    def test_real_routes_ranges_errors_and_downloads(self):
        member = self.fixture.member_id
        status, body, _headers = self.request(f"/physicochemistry/{member}/summary")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["namespaces"]["summary"]["properties"]["LogP"]["raw"], "0.74")
        status, body, _headers = self.request(f"/physicochemistry/{member}/layers?property=Hydropathy&start=1&limit=1")
        layer_page = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(layer_page["layers"][0]["source_index"], 1)
        status, body, _headers = self.request(f"/physicochemistry/{member}/scalar-fields/mole:Charge?view=analytical")
        self.assertEqual(status, 200)
        self.assertTrue(all(item["value"] is None for item in json.loads(body)["points"]))
        for query, expected_status, expected_code in (
            ("property=Hydropathy&limit=0", 400, "invalid_range"),
            ("property=Hydropathy&limit=5000", 400, "invalid_range"),
            ("property=unknown", 404, "property_not_found"),
            ("property=Hydropathy&property=LogP", 400, "invalid_query"),
        ):
            status, body, _headers = self.request(f"/physicochemistry/{member}/layers?{query}")
            self.assertEqual(status, expected_status)
            self.assertEqual(json.loads(body)["code"], expected_code)
        status, body, _headers = self.request("/physicochemistry")
        self.assertEqual(status, 200)
        self.assertIn("cache", json.loads(body)["physicochemistry"])
        for name in self.loader.load("cyp3a4")["physicochemistry"]["export_documents"]:
            first_status, first, headers = self.request(f"/physicochemistry/exports/{name}")
            second_status, second, _ = self.request(f"/physicochemistry/exports/{name}")
            self.assertEqual((first_status, second_status), (200, 200))
            self.assertEqual(first, second)
            self.assertIn("attachment", headers["Content-Disposition"])
        status, body, _headers = self.request("/exports/physicochemistry_summary.csv")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["code"], "export_not_found")


class StaticWorkspaceTests(unittest.TestCase):
    def test_workspace_controls_and_offline_modules_are_present(self):
        html = (REPO_ROOT / "tunnelome_gui/static/index.html").read_text(encoding="utf-8")
        for element_id in (
            "pc-workspace", "pc-property", "pc-color-namespace", "pc-color-legend",
            "pc-summary-namespaces", "pc-layer-plot", "pc-layer-body", "pc-layer-detail",
            "pc-open-provenance", "pc-raw-charge", "pc-export-links",
        ):
            self.assertIn(f'id="{element_id}"', html)
        module = (REPO_ROOT / "tunnelome_gui/static/physicochemistry.js").read_text(encoding="utf-8")
        self.assertIn("class PhysicochemistryWorkspace", module)
        self.assertIn("scalar-fields/mole:Charge?view=raw", module)
        self.assertNotIn("https://", module)
        self.assertNotIn("http://", module)
        viewer = (REPO_ROOT / "tunnelome_gui/static/viewer.js").read_text(encoding="utf-8")
        self.assertIn("selectLayer", viewer)
        self.assertIn("setTunnelColors", viewer)


if __name__ == "__main__":
    unittest.main()
