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
        for structure in payload["structures"]:
            self.assertEqual(hashlib.sha256(structure["data"].encode("utf-8")).hexdigest(), structure["sha256"])
        self.assertFalse(payload["validation"]["unit_conversion_performed"])

    def test_catalog_and_unconfigured_genuine_error_are_actionable(self) -> None:
        catalog = self.loader.catalog()
        self.assertTrue(catalog["datasets"][0]["available"])
        self.assertFalse(catalog["datasets"][1]["available"])
        with self.assertRaises(DatasetError) as caught:
            self.loader.load("cyp3a4")
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(caught.exception.code, "genuine_data_not_configured")
        self.assertIn("--cyp3a4-root", str(caught.exception))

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
        with urllib.request.urlopen(self.base + "/static/app.js", timeout=10) as response:
            self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()
