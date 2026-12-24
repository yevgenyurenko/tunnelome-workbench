"""Task 14A scientific identity, bundle, server and cache regressions."""
from __future__ import annotations

import csv
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_dataset_bundle import _prepared_manifest
from tests import test_import_prepare as chain_fixtures
from tests.test_import_prepare import add_chain_b_tunnel, build_prepared_cyp
from tests.test_physicochemistry_gui import ExtendedFixture
from tunnelome_core.comparative import build_comparative_analysis, comparative_csv_documents
from tunnelome_core.dataset_bundle import DatasetBundleError, create_bundle, verify_bundle
from tunnelome_core.ensemble import EnsembleImportError, import_ensemble
from tunnelome_core.import_prepare import prepare_dataset, write_preparation_result
from tunnelome_gui.data import DatasetError, DatasetLoader
from tunnelome_gui.server import create_server

ROOT = Path(__file__).resolve().parents[1]


class ChainIdentityExportTests(unittest.TestCase):
    def test_cross_chain_identity_is_preserved_in_json_and_csv(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "prepared"
            build_prepared_cyp(root)
            add_chain_b_tunnel(root)
            result = prepare_dataset(
                root=root, ensemble_id="chain-export-14a",
                **chain_fixtures.CrossChainTransformCoverageTests.COMMON,
            )
            paths = write_preparation_result(result, Path(temporary) / "out")
            analysis = build_comparative_analysis(paths["manifest"]["path"])
            member = next(item for item in analysis["members"] if item["tunnel_id"].endswith("_2"))
            self.assertEqual(member["chain_id"], "A")
            self.assertEqual(member["mole_structure_chain_id"], "B")
            self.assertTrue(member["cross_chain_mole_subset"])
            self.assertEqual(member["provenance"]["identity"]["mole_structure_chain_id"], "B")
            cross_pairs = [pair for pair in analysis["pairwise_similarity"]["pairs"]
                           if member["tunnel_id"] in {pair["tunnel_a"], pair["tunnel_b"]}]
            self.assertTrue(cross_pairs)
            self.assertTrue(all(pair["cross_chain_mole_pair"] for pair in cross_pairs))
            documents = comparative_csv_documents(analysis)
            for name in ("tunnel_metrics.csv", "radius_profiles.csv"):
                rows = [row for row in csv.DictReader(io.StringIO(documents[name]))
                        if row["tunnel_id"] == member["tunnel_id"]]
                self.assertTrue(rows)
                self.assertTrue(all(row["chain_id"] == "A" for row in rows))
                self.assertTrue(all(row["mole_structure_chain_id"] == "B" for row in rows))
            pair_rows = list(csv.DictReader(io.StringIO(documents["pairwise_similarity.csv"])))
            self.assertIn("cross_chain_mole_pair", pair_rows[0])
            self.assertTrue(all(row["biological_equivalence"] == "not_assessed" for row in pair_rows))


class BundleDestinationAndInventoryTests(unittest.TestCase):
    def test_existing_destinations_and_overlap_preserve_sentinels(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            manifest, _report, _root = _prepared_manifest(base)
            for name in ("occupied", "empty", "valid-looking"):
                destination = base / name
                (destination / "sources").mkdir(parents=True)
                sentinel = destination / "sources" / "irreplaceable.txt"
                sentinel.write_text("keep-me", encoding="utf-8")
                with self.subTest(destination=name), self.assertRaises(DatasetBundleError):
                    create_bundle(manifest, destination)
                self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep-me")
                self.assertFalse((destination / "bundle.json").exists())
            with self.assertRaisesRegex(DatasetBundleError, "overlap"):
                create_bundle(manifest, manifest.parent.parent)

    def test_unindexed_files_and_missing_bundle_context_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            fixture = ExtendedFixture(base)
            created = create_bundle(fixture.extended, base / "bundle")
            bundle = Path(created["bundle_dir"])
            self.assertEqual(len(import_ensemble(bundle / "manifest.json").physicochemistry_members), 2)
            (bundle / "sources" / "unindexed.txt").write_text("sentinel", encoding="utf-8")
            with self.assertRaisesRegex(DatasetBundleError, "inventory mismatch"):
                verify_bundle(bundle)
            (bundle / "bundle.json").unlink()
            (bundle / "sources" / "unindexed.txt").unlink()
            with self.assertRaises(EnsembleImportError) as caught:
                import_ensemble(bundle / "manifest.json")
            self.assertIn("payload is reused", str(caught.exception.report["rejected_inputs"]))


class LoopbackSecurityTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server(port=0, repo_root=ROOT)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def request(self, path: str, host: str):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.putrequest("GET", path, skip_host=True)
        connection.putheader("Host", host)
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        headers = dict(response.headers)
        connection.close()
        return response.status, body, headers

    def test_host_allowlist_and_security_headers(self):
        for host in (f"attacker.example:{self.port}", "127.0.0.1.evil.example", "localhost"):
            with self.subTest(host=host):
                status, body, _headers = self.request("/api/datasets/synthetic", host)
                self.assertEqual(status, 403)
                self.assertEqual(json.loads(body)["code"], "invalid_host")
        status, _body, headers = self.request("/", f"localhost:{self.port}")
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])


class ChangeAwareVerificationTests(unittest.TestCase):
    def test_warm_reuse_and_same_size_mtime_reset_mutation_detection(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            fixture = ExtendedFixture(base)
            created = create_bundle(fixture.extended, base / "bundle")
            bundle = Path(created["bundle_dir"])
            loader = DatasetLoader(ROOT)
            dataset_id = loader.open_bundle(bundle)["dataset_id"]
            import tunnelome_gui.data as data_module
            with patch("tunnelome_gui.data.verify_bundle", wraps=data_module.verify_bundle) as verified:
                loader.load(dataset_id)
                self.assertEqual(verified.call_count, 0)
                for prop in ("Hydropathy", "LogP", "Charge", "Polarity"):
                    loader.physicochemistry_layers(dataset_id, fixture.member_id, prop)
                self.assertEqual(verified.call_count, 0)
                diagnostics = loader.physicochemistry_diagnostics(dataset_id)
                self.assertLessEqual(diagnostics["bundle_verification_cache"]["entries"], 8)
                target = next((bundle / "sources").rglob("layers.json"))
                original = target.read_bytes()
                original_stat = target.stat()
                try:
                    target.write_bytes(original[:-1] + (b" " if original[-1:] == b"\n" else b"\n"))
                    os.utime(target, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
                    with self.assertRaises(DatasetError):
                        loader.physicochemistry_layers(dataset_id, fixture.member_id, "Hydropathy")
                    self.assertEqual(verified.call_count, 1)
                finally:
                    target.write_bytes(original)
                    os.utime(target, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
                self.assertEqual(loader.load(dataset_id)["analysis"]["tunnel_count"], 2)


if __name__ == "__main__":
    unittest.main()
