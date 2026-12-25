"""Task 07A local dataset and HTTP tests; scientific core tests remain unchanged."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from tests._fixtures import external_fixtures_root
from tests.gui_verification import verify_comparative_payload
from tunnelome_gui.data import DatasetError, DatasetLoader
from tunnelome_gui.server import create_server

REPO_ROOT = Path(__file__).resolve().parents[1]


class DatasetLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.loader = DatasetLoader(REPO_ROOT)

    def tearDown(self) -> None:
        self.environment.stop()

    def test_synthetic_payload_matches_independent_scientific_recomputation(self) -> None:
        payload = self.loader.load("synthetic")
        result = verify_comparative_payload(payload)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(payload["analysis"]["tunnel_count"], 2)
        self.assertEqual(payload["analysis"]["point_count_total"], 9)
        self.assertEqual(len(payload["structures"]), 2)
        self.assertFalse(payload["validation"]["unit_conversion_performed"])
        self.assertFalse(payload["validation"]["structures_embedded_in_dataset_payload"])
        self.assertTrue(payload["validation"]["lazy_structure_endpoint"])
        for structure in payload["structures"]:
            self.assertNotIn("data", structure)
            fetched = self.loader.get_structure("synthetic", structure["structure_id"])
            encoded = fetched["data"].encode("utf-8")
            self.assertEqual(hashlib.sha256(encoded).hexdigest(), structure["sha256"])
            self.assertEqual(len(encoded), structure["size_bytes"])
            self.assertEqual(fetched["frame_reference_id"], payload["analysis"]["alignment_reference"]["reference_id"])
        self.assertEqual(
            set(payload["structure_associations"].values()),
            {item["structure_id"] for item in payload["structures"]},
        )

    def test_identical_aligned_representations_are_deduplicated_with_associations(self) -> None:
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(REPO_ROOT / "examples" / "synthetic_ensemble" / "fixtures", root / "fixtures")
            aligned = root / "fixtures" / "aligned" / "9SY1_overprot.pdb"
            encoded = aligned.read_bytes()
            digest = hashlib.sha256(encoded).hexdigest()
            analysis = {
                "alignment_reference": {"reference_id": "synthetic-shared-reference"},
                "members": [
                    {
                        "tunnel_id": f"9sy1_A_01_tunnel_{number}",
                        "pdb_id": "9sy1",
                        "chain_id": "A",
                        "domain_id": "9sy1_A_01",
                        "provenance": {"sources": {"aligned_structure": {
                            "path": "fixtures/aligned/9SY1_overprot.pdb",
                            "sha256": digest,
                            "size_bytes": len(encoded),
                        }}},
                    }
                    for number in (1, 2)
                ],
            }
            structures, data_by_structure, associations = self.loader._deduplicate_structures(root, analysis)
            self.assertEqual(len(structures), 1)
            structure = structures[0]
            self.assertEqual(structure["structure_id"], "9SY1")
            self.assertEqual(structure["tunnel_ids"], ["9sy1_A_01_tunnel_1", "9sy1_A_01_tunnel_2"])
            self.assertEqual(structure["tunnel_count"], 2)
            self.assertEqual(structure["chain_ids"], ["A"])
            self.assertEqual(structure["domain_ids"], ["9sy1_A_01"])
            self.assertEqual(associations, {
                "9sy1_A_01_tunnel_1": "9SY1",
                "9sy1_A_01_tunnel_2": "9SY1",
            })
            self.assertEqual(list(data_by_structure), ["9SY1"])
            self.assertEqual(data_by_structure["9SY1"]["sha256"], digest)

    def test_tolerance_validation_and_distance_invariance(self) -> None:
        default = self.loader.load("synthetic")
        self.assertEqual(default["analysis"]["analysis_configuration"]["absolute_tolerance_angstrom"], 2.0)
        self.assertEqual(default["analysis"]["analysis_configuration"]["relative_tolerance"], 0.0)
        custom = self.loader.load("synthetic", absolute_tolerance=1_000_000.0, relative_tolerance=0.0)
        self.assertEqual(custom["analysis"]["analysis_configuration"]["absolute_tolerance_angstrom"], 1_000_000.0)
        self.assertEqual(
            custom["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"],
            default["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"],
        )
        self.assertTrue(all(
            pair["absolute_tolerance_angstrom"] == 1_000_000.0
            for pair in custom["analysis"]["pairwise_similarity"]["pairs"]
        ))
        self.assertTrue(all(
            value for row in custom["analysis"]["pairwise_similarity"]["equivalent_matrix"] for value in row
        ))
        for kwargs in ({"absolute_tolerance": -1}, {"relative_tolerance": "nan"}, {"absolute_tolerance": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(DatasetError) as caught:
                self.loader.load("synthetic", **kwargs)
            self.assertEqual(caught.exception.status, 400)
            self.assertEqual(caught.exception.code, "invalid_tolerance")

    def test_deterministic_exports_match_unchanged_core_exporter(self) -> None:
        import tempfile

        from tunnelome_core.comparative import comparative_csv_documents, write_comparative_outputs

        payload = self.loader.load("synthetic")
        with tempfile.TemporaryDirectory() as temporary:
            hashes = write_comparative_outputs(payload["analysis"], temporary)
            self.assertEqual(
                set(hashes),
                {"comparative_analysis.json", "tunnel_metrics.csv", "radius_profiles.csv",
                 "pairwise_similarity.csv", "pairwise_distance_matrix.csv", "pairwise_equivalence_matrix.csv"},
            )
            for name, digest in hashes.items():
                body, media_type = self.loader.export_document("synthetic", name)
                self.assertEqual(hashlib.sha256(body).hexdigest(), digest, name)
                self.assertTrue(media_type.startswith("application/json" if name.endswith(".json") else "text/csv"))
        custom = self.loader.load("synthetic", absolute_tolerance=1_000_000.0, relative_tolerance=0.0)
        expected = comparative_csv_documents(custom["analysis"])["pairwise_similarity.csv"].encode("utf-8")
        actual, _ = self.loader.export_document(
            "synthetic", "pairwise_similarity.csv",
            absolute_tolerance=1_000_000.0, relative_tolerance=0.0,
        )
        self.assertEqual(actual, expected)
        with self.assertRaises(DatasetError) as caught:
            self.loader.export_document("synthetic", "unknown.csv")
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(caught.exception.code, "export_not_found")

    def test_catalog_and_unconfigured_genuine_error_are_actionable(self) -> None:
        catalog = self.loader.catalog()
        self.assertTrue(catalog["datasets"][0]["available"])
        self.assertFalse(catalog["datasets"][1]["available"])
        with self.assertRaises(DatasetError) as caught:
            self.loader.load("cyp3a4")
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(caught.exception.code, "genuine_data_not_configured")
        # Task 14A-P-UX: genuine data is configured from the GUI, not by restarting with a CLI flag.
        self.assertIn("Configure genuine dataset", str(caught.exception))
        self.assertNotIn("--cyp3a4-root", str(caught.exception))

    def test_schema_frame_and_matrix_contracts_fail_closed(self) -> None:
        analysis = self.loader.load("synthetic")["analysis"]
        for mutation in ("schema", "frame", "matrix"):
            candidate = copy.deepcopy(analysis)
            if mutation == "schema":
                candidate["schema_version"] = "1.0"
            elif mutation == "frame":
                candidate["members"][0]["provenance"]["aligned_profile_frame"]["reference_id"] = "unrelated"
            else:
                candidate["pairwise_similarity"]["symmetric_distance_matrix"] = [[0.0]]
            with self.subTest(mutation=mutation), self.assertRaises(DatasetError):
                self.loader._validate_analysis(candidate)

    def test_structure_path_traversal_is_rejected(self) -> None:
        payload = self.loader.load("synthetic")
        member = copy.deepcopy(payload["analysis"]["members"][0])
        member["provenance"]["sources"]["aligned_structure"]["path"] = "../outside.pdb"
        with self.assertRaisesRegex(DatasetError, "Unsafe aligned-structure path"):
            self.loader._load_structure(self.loader.synthetic_dir, member, payload["analysis"])

    def test_unknown_dataset_is_not_found(self) -> None:
        with self.assertRaises(DatasetError) as caught:
            self.loader.load("unknown")
        self.assertEqual(caught.exception.status, 404)

    def test_unconfigured_catalog_guidance_names_gui_workflow(self) -> None:
        reason = self.loader.catalog()["datasets"][1]["reason"]
        self.assertIn("Configure genuine dataset", reason)
        self.assertIn("examples/cyp3a4_ensemble/manifest.json", reason)
        self.assertNotIn("--cyp3a4-root", reason)
        self.assertNotIn("Start_Tunnelome_Workbench.bat", reason)

    def test_tampered_fixture_error_is_sanitized_and_names_file_and_sha256(self) -> None:
        import tempfile

        def first_pdb_paths(node):
            if isinstance(node, dict):
                path = node.get("path")
                if isinstance(path, str) and path.endswith(".pdb"):
                    yield path
                for value in node.values():
                    yield from first_pdb_paths(value)
            elif isinstance(node, list):
                for value in node:
                    yield from first_pdb_paths(value)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target_dir = root / "examples" / "cyp3a4_ensemble"
            import shutil

            shutil.copytree(REPO_ROOT / "examples" / "synthetic_ensemble", target_dir)
            manifest = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))
            changed = None
            for relative in first_pdb_paths(manifest):
                candidate = target_dir / relative
                if not candidate.is_file():
                    continue
                lines = candidate.read_bytes().split(b"\n")
                for index, line in enumerate(lines):
                    if line.startswith(b"ATOM") and len(line) > 30:
                        replacement = b"9" if line[30:31] != b"9" else b"8"
                        lines[index] = line[:30] + replacement + line[31:]
                        candidate.write_bytes(b"\n".join(lines))
                        changed = relative
                        break
                if changed:
                    break
            self.assertIsNotNone(changed)
            loader = DatasetLoader(REPO_ROOT, root)
            with self.assertRaises(DatasetError) as caught:
                loader.load("cyp3a4")
            message = str(caught.exception)
            self.assertIn("SHA256 mismatch", message)
            self.assertIn(changed, message)
            self.assertIn("expected", message)
            self.assertIn("got", message)
            self.assertIn("no partial dataset was loaded", message)
            self.assertNotIn(str(root), message)
            self.assertNotIn(temporary, message)


class GenuineDatasetTests(unittest.TestCase):
    def test_authorized_cyp3a4_payload_and_numerics(self) -> None:
        root = external_fixtures_root()
        if root is None:
            self.skipTest("Authorized external CYP3A4 fixtures are not configured")
        payload = DatasetLoader(REPO_ROOT, root).load("cyp3a4")
        result = verify_comparative_payload(payload)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(payload["analysis"]["tunnel_count"], 5)
        self.assertEqual(payload["analysis"]["point_count_total"], 550)
        self.assertEqual(payload["analysis"]["qc"]["status"], "pass")
        expected = [13.419456, 18.000034, 11.053345, 16.587870, 9.456680]
        for member, length in zip(payload["analysis"]["members"], expected):
            self.assertAlmostEqual(member["centerline_length_angstrom"], length, places=6)
            self.assertTrue(member["independently_verified"])


class HttpApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.environment = patch.dict(os.environ, {}, clear=True)
        cls.environment.start()
        cls.server = create_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.environment.stop()

    def request(self, path: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def fetch(self, path: str) -> tuple[int, bytes, dict]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=60) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as error:
            return error.code, error.read(), dict(error.headers)

    def test_lazy_structure_route_and_dedup_metadata(self) -> None:
        status, payload = self.request("/api/datasets/synthetic")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["structures"]), 2)
        structure = payload["structures"][0]
        self.assertNotIn("data", structure)
        self.assertFalse(payload["validation"]["structures_embedded_in_dataset_payload"])
        status, body = self.request(f"/api/datasets/synthetic/structures/{structure['structure_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(hashlib.sha256(body["data"].encode("utf-8")).hexdigest(), structure["sha256"])
        self.assertEqual(body["structure_id"], structure["structure_id"])
        status, error = self.request("/api/datasets/synthetic/structures/UNKNOWN")
        self.assertEqual(status, 404)
        self.assertEqual(error["code"], "structure_not_found")

    def test_tolerance_query_and_validation_over_http(self) -> None:
        _, default = self.request("/api/datasets/synthetic")
        status, custom = self.request("/api/datasets/synthetic?absolute_tolerance=1000000&relative_tolerance=0")
        self.assertEqual(status, 200)
        self.assertEqual(custom["analysis"]["analysis_configuration"]["absolute_tolerance_angstrom"], 1_000_000.0)
        self.assertEqual(
            custom["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"],
            default["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"],
        )
        self.assertTrue(all(value for row in custom["analysis"]["pairwise_similarity"]["equivalent_matrix"] for value in row))
        self.assertTrue(all(
            pair["absolute_tolerance_angstrom"] == 1_000_000.0
            for pair in custom["analysis"]["pairwise_similarity"]["pairs"]
        ))
        for query in ("absolute_tolerance=-1", "relative_tolerance=nan", "absolute_tolerance=abc"):
            status, error = self.request(f"/api/datasets/synthetic?{query}")
            self.assertEqual(status, 400, query)
            self.assertEqual(error["code"], "invalid_tolerance")

    def test_export_downloads_are_byte_identical_core_outputs(self) -> None:
        import tempfile

        from tunnelome_core.comparative import write_comparative_outputs

        _, payload = self.request("/api/datasets/synthetic")
        with tempfile.TemporaryDirectory() as temporary:
            hashes = write_comparative_outputs(payload["analysis"], temporary)
            for name, digest in hashes.items():
                status, body, headers = self.fetch(
                    f"/api/datasets/synthetic/exports/{name}?absolute_tolerance=2&relative_tolerance=0"
                )
                self.assertEqual(status, 200, name)
                self.assertEqual(hashlib.sha256(body).hexdigest(), digest, name)
                self.assertIn("attachment", headers.get("Content-Disposition", "").lower())
                self.assertIn(name, headers.get("Content-Disposition", ""))
                self.assertIn("no-store", headers.get("Cache-Control", "").lower())
        status, error = self.request("/api/datasets/synthetic/exports/unknown.csv")
        self.assertEqual(status, 404)
        self.assertEqual(error["code"], "export_not_found")

    def test_health_catalog_and_synthetic_routes(self) -> None:
        self.assertEqual(self.request("/api/health")[0], 200)
        self.assertEqual(self.request("/api/datasets")[0], 200)
        status, payload = self.request("/api/datasets/synthetic")
        self.assertEqual(status, 200)
        self.assertEqual(payload["analysis"]["schema_version"], "1.1")

    def test_error_route_and_loopback_guard(self) -> None:
        status, payload = self.request("/api/datasets/cyp3a4")
        self.assertEqual(status, 409)
        self.assertEqual(payload["code"], "genuine_data_not_configured")
        with self.assertRaises(ValueError):
            create_server(host="0.0.0.0", port=0)

    def test_real_interface_assets_are_served(self) -> None:
        with urllib.request.urlopen(self.base + "/", timeout=10) as response:
            html = response.read().decode("utf-8")
        self.assertIn("Tunnelome Workbench", html)
        self.assertIn("/static/vendor/molstar/molstar.js", html)
        self.assertIn('id="genuine-setup-hint"', html)
        for expected_id in ("search-input", "filter-structure", "filter-association", "filter-qc",
                            "show-filtered", "hide-filtered", "tol-absolute", "tol-relative",
                            "apply-tolerance", "export-links", "open-qc", "stat-structures"):
            self.assertIn(f'id="{expected_id}"', html)
        with urllib.request.urlopen(self.base + "/static/app.js", timeout=10) as response:
            app_js = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("genuine-setup-hint", app_js)
        with urllib.request.urlopen(self.base + "/static/provenance.js", timeout=10) as response:
            provenance_js = response.read().decode("utf-8")
        # Task 14A-P-UX: help text describes the guided GUI workflow instead of CLI flags.
        self.assertIn("Configure genuine dataset", provenance_js)
        self.assertIn("Bundled demonstrations", provenance_js)
        self.assertNotIn("Start_Tunnelome_Workbench.bat --cyp3a4-root", provenance_js)
        self.assertNotIn("TUNNELOME_EXTERNAL_FIXTURES_DIR", provenance_js)

    def test_occupied_port_returns_actionable_diagnostic(self) -> None:
        import contextlib
        import io
        import socket

        from tunnelome_gui import server as gui_server

        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        captured = io.StringIO()
        try:
            with contextlib.redirect_stderr(captured):
                code = gui_server.main(["--port", str(port)])
        finally:
            blocker.close()
        message = captured.getvalue()
        self.assertEqual(code, 2, message)
        self.assertIn("already in use", message)
        self.assertIn("--port", message)
        self.assertIn("TROUBLESHOOTING.md", message)


if __name__ == "__main__":
    unittest.main()
