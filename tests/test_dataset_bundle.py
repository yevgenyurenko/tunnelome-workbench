"""Tests for secure relocatable dataset bundles and the GUI open workflow (Task 09B-3)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from tests.test_import_prepare import build_prepared_cyp, build_sorter_run
from tunnelome_core.comparative import write_comparative_outputs
from tunnelome_core.dataset_bundle import (
    BUNDLE_INDEX_NAME,
    BUNDLE_MANIFEST_NAME,
    DatasetBundleError,
    create_bundle,
    verify_bundle,
)
from tunnelome_core.import_prepare import prepare_dataset, write_preparation_result
from tunnelome_gui.data import DatasetError, DatasetLoader
from tunnelome_gui.server import create_server

REPO_ROOT = Path(__file__).resolve().parents[1]


def _prepared_manifest(
    directory: Path, *, rejected: bool = False
) -> tuple[Path, Path, Path]:
    root = directory / "prepared"
    build_prepared_cyp(root)
    result = prepare_dataset(
        dataset_kind="prepared-cyp",
        root=root,
        ensemble_id="bundle-synthetic",
        protein="SYNTHETIC",
        cross_member_max_rmsd=0.0001 if rejected else 1.0,
        cross_member_min_matched=6,
    )
    paths = write_preparation_result(result, directory / "prepared_manifest")
    return Path(paths["manifest"]["path"]), Path(paths["report"]["path"]), root


def _sorter_manifest(directory: Path) -> tuple[Path, Path]:
    run_dir = directory / "run"
    build_sorter_run(run_dir)
    result = prepare_dataset(
        dataset_kind="channel-sorter",
        root=run_dir,
        ensemble_id="bundle-sorter",
        protein="SYNTHETIC",
        association_policy="allow_attested",
        cross_member_max_rmsd=1.0,
        cross_member_min_matched=6,
    )
    paths = write_preparation_result(result, directory / "sorter_manifest")
    return Path(paths["manifest"]["path"]), Path(paths["report"]["path"])


def _rewrite_bundle_manifest(bundle: Path, transform) -> None:
    """Apply ``transform`` to the bundled manifest and refresh the bundle index hashes."""
    manifest_path = bundle / BUNDLE_MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    transform(manifest)
    data = (
        json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    manifest_path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    index_path = bundle / BUNDLE_INDEX_NAME
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["manifest"]["sha256"] = digest
    index["manifest"]["size_bytes"] = len(data)
    for entry in index["files"]:
        if entry["path"] == BUNDLE_MANIFEST_NAME:
            entry["sha256"] = digest
            entry["size_bytes"] = len(data)
    index_path.write_text(
        json.dumps(index, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


class DatasetBundleCreationTests(unittest.TestCase):
    def test_create_bundle_is_relocatable_and_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, report_path, _root = _prepared_manifest(base)
            source_manifest = manifest_path.read_bytes()
            source_payload = json.loads(source_manifest)
            self.assertTrue(
                Path(source_payload["members"][0]["structure"]["path"]).is_absolute()
            )
            bundle = base / "bundle"
            summary = create_bundle(
                manifest_path,
                bundle,
                label="Synthetic bundle",
                report_path=report_path,
            )
            self.assertEqual(summary["bundle_id"], "bundle-synthetic")
            self.assertEqual(summary["verification"]["import_status"], "pass")
            self.assertEqual(summary["verification"]["accepted_member_count"], 2)
            self.assertEqual(manifest_path.read_bytes(), source_manifest)
            bundled_text = (bundle / BUNDLE_MANIFEST_NAME).read_text(encoding="utf-8")
            self.assertNotIn(str(base), bundled_text)
            self.assertNotIn(str(REPO_ROOT), bundled_text)
            bundled = json.loads(bundled_text)
            for original_member, member in zip(source_payload["members"], bundled["members"]):
                for key in (
                    "structure",
                    "aligned_structure",
                    "transform",
                    "domain_metadata",
                    "mole_profile",
                    "mole_structure",
                ):
                    source = member[key]
                    self.assertFalse(Path(source["path"]).is_absolute())
                    self.assertTrue(source["path"].startswith("sources/"))
                    self.assertEqual(source["origin_path"], source["path"])
                    original_source = original_member[key]
                    original_origin = str(original_source.get("origin_path", original_source["path"]))
                    self.assertEqual(
                        source["pre_bundle_origin_sha256"],
                        hashlib.sha256(original_origin.encode("utf-8")).hexdigest(),
                    )
            self.assertFalse(
                Path(bundled["alignment"]["member_list"]["path"]).is_absolute()
            )
            verified = verify_bundle(bundle)
            self.assertEqual(verified["bundle_id"], "bundle-synthetic")
            self.assertEqual(verified["label"], "Synthetic bundle")
            self.assertEqual(verified["schema_version"], "1.1")
            self.assertEqual(verified["manifest_sha256"], summary["manifest_sha256"])
            self.assertEqual(
                verified["preparation"]["tolerances"]["atom_rms_tolerance"], 0.001
            )
            self.assertEqual(
                verified["preparation"]["tolerances"]["basis_scope"], "selection_specific"
            )
            self.assertEqual(
                verified["preparation"]["selection"]["selected_member_count"], 2
            )
            self.assertEqual(
                verified["preparation"]["dataset_inventory_summary"]["scope"],
                "dataset_wide_discovery",
            )

    def test_create_bundle_rejects_tampered_source(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, _report_path, root = _prepared_manifest(base)
            target = root / "pdb" / "9SY1.pdb"
            target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            with self.assertRaisesRegex(DatasetBundleError, "SHA256 mismatch"):
                create_bundle(manifest_path, base / "bundle")

    def test_create_bundle_rejects_leftover_absolute_path(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, _report_path, _root = _prepared_manifest(base)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["notes_extra"] = {"desktop_path": "/mnt/c/Users/example/secret.pdb"}
            tampered = base / "manifest_with_absolute.json"
            tampered.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(DatasetBundleError, "absolute path"):
                create_bundle(tampered, base / "bundle")

    def test_create_bundle_refuses_unsafe_output_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, _report_path, _root = _prepared_manifest(base)
            with self.assertRaisesRegex(DatasetBundleError, "overlap"):
                create_bundle(manifest_path, manifest_path.parent)
            occupied = base / "occupied"
            occupied.mkdir()
            (occupied / "notes.txt").write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(DatasetBundleError, "refusing to overwrite"):
                create_bundle(manifest_path, occupied)
            self.assertEqual((occupied / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_create_bundle_rejected_import_requires_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, report_path, _root = _prepared_manifest(base, rejected=True)
            with self.assertRaisesRegex(
                DatasetBundleError, "failed strict import validation"
            ):
                create_bundle(manifest_path, base / "bundle-rejected")
            summary = create_bundle(
                manifest_path,
                base / "bundle-explicitly-allowed",
                report_path=report_path,
                allow_rejected_import=True,
            )
            self.assertEqual(summary["verification"]["import_status"], "rejected")
            self.assertEqual(
                verify_bundle(base / "bundle-explicitly-allowed")["verification"]["import_status"],
                "rejected",
            )


class DatasetBundleVerificationTests(unittest.TestCase):
    def _bundle(self, base: Path) -> tuple[Path, Path, Path]:
        manifest_path, report_path, _root = _prepared_manifest(base)
        bundle = base / "bundle"
        create_bundle(manifest_path, bundle, report_path=report_path)
        return bundle, manifest_path, report_path

    def test_verify_bundle_accepts_intact_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, _manifest, _report = self._bundle(Path(directory))
            verified = verify_bundle(bundle)
            self.assertEqual(verified["bundle_id"], "bundle-synthetic")
            self.assertGreaterEqual(verified["file_count"], 10)

    def test_verify_bundle_rejects_tampered_file(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, _manifest, _report = self._bundle(Path(directory))
            target = next((bundle / "sources").rglob("*.pdb"))
            target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            with self.assertRaisesRegex(DatasetBundleError, "hash mismatch"):
                verify_bundle(bundle)

    def test_verify_bundle_rejects_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, _manifest, _report = self._bundle(Path(directory))
            target = next((bundle / "sources").rglob("*.pdb"))
            target.unlink()
            with self.assertRaisesRegex(DatasetBundleError, "missing"):
                verify_bundle(bundle)

    def test_verify_bundle_rejects_absolute_manifest_path(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, _manifest, _report = self._bundle(Path(directory))

            def make_absolute(manifest):
                manifest["members"][0]["mole_profile"]["path"] = "/mnt/c/evil/tunnel_1.pdb"

            _rewrite_bundle_manifest(bundle, make_absolute)
            with self.assertRaisesRegex(DatasetBundleError, "absolute path"):
                verify_bundle(bundle)

    def test_verify_bundle_rejects_parent_traversal_path(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle, _manifest, _report = self._bundle(Path(directory))

            def make_traversal(manifest):
                manifest["members"][0]["mole_profile"]["path"] = "../outside.pdb"

            _rewrite_bundle_manifest(bundle, make_traversal)
            with self.assertRaisesRegex(DatasetBundleError, "unsafe"):
                verify_bundle(bundle)

    def test_verify_bundle_rejects_non_bundle_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(DatasetBundleError, "not a dataset bundle"):
                verify_bundle(Path(directory))


class BundleGuiLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()

    def _bundle(self, base: Path) -> Path:
        manifest_path, report_path, _root = _prepared_manifest(base)
        bundle = base / "bundle"
        create_bundle(
            manifest_path, bundle, report_path=report_path, label="Synthetic bundle"
        )
        return bundle

    def test_open_relocated_bundle_and_load_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = self._bundle(base)
            moved = base / "relocated_copy"
            shutil.move(str(bundle), str(moved))
            loader = DatasetLoader(REPO_ROOT)
            opened = loader.open_bundle(moved)
            dataset_id = opened["dataset_id"]
            self.assertEqual(dataset_id, "bundle:bundle-synthetic")
            self.assertEqual(opened["bundle"]["bundle_id"], "bundle-synthetic")
            catalog = loader.catalog()
            self.assertEqual(
                [item["id"] for item in catalog["datasets"][:3]],
                ["synthetic", "cyp3a4", dataset_id],
            )
            entry = catalog["datasets"][2]
            self.assertEqual(entry["kind"], "prepared_bundle")
            self.assertTrue(entry["available"])
            payload = loader.load(dataset_id)
            self.assertEqual(payload["dataset"]["kind"], "prepared")
            self.assertEqual(payload["dataset"]["label"], "Synthetic bundle")
            self.assertEqual(payload["bundle"]["bundle_id"], "bundle-synthetic")
            self.assertTrue(payload["validation"]["dataset_bundle_verified"])
            self.assertEqual(payload["validation"]["structure_formats"], ["pdb"])
            self.assertEqual(payload["member_annotations"], {})
            encoded_payload = json.dumps(payload)
            self.assertNotIn(str(base), encoded_payload)
            self.assertNotIn(str(moved), encoded_payload)
            structure = payload["structures"][0]
            self.assertEqual(structure["format"], "pdb")
            self.assertTrue(structure["relative_path"].startswith("sources/"))
            fetched = loader.get_structure(dataset_id, structure["structure_id"])
            self.assertEqual(fetched["format"], "pdb")
            self.assertEqual(
                hashlib.sha256(fetched["data"].encode("utf-8")).hexdigest(),
                structure["sha256"],
            )
            with tempfile.TemporaryDirectory() as exports:
                hashes = write_comparative_outputs(payload["analysis"], exports)
                for name, digest in hashes.items():
                    body, _media = loader.export_document(dataset_id, name)
                    self.assertEqual(hashlib.sha256(body).hexdigest(), digest, name)

    def test_datasets_dir_discovery_lists_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = self._bundle(base)
            loader = DatasetLoader(REPO_ROOT, datasets_dir=bundle.parent)
            ids = [item["id"] for item in loader.catalog()["datasets"]]
            self.assertIn("bundle:bundle-synthetic", ids)
            payload = loader.load("bundle:bundle-synthetic")
            self.assertEqual(payload["analysis"]["tunnel_count"], 2)

    def test_tampered_bundle_rejected_after_open(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = self._bundle(base)
            loader = DatasetLoader(REPO_ROOT)
            loader.open_bundle(bundle)
            payload = loader.load("bundle:bundle-synthetic")
            self.assertEqual(payload["analysis"]["tunnel_count"], 2)
            target = next((bundle / "sources").rglob("*.pdb"))
            target.write_text(
                target.read_text(encoding="utf-8") + "\n", encoding="utf-8"
            )
            loader._cache.clear()
            with self.assertRaises(DatasetError) as caught:
                loader.load("bundle:bundle-synthetic")
            self.assertEqual(caught.exception.code, "invalid_dataset_bundle")
            with self.assertRaises(DatasetError) as caught_open:
                DatasetLoader(REPO_ROOT).open_bundle(bundle)
            self.assertEqual(caught_open.exception.code, "invalid_dataset_bundle")

    def test_open_bundle_rejects_bad_paths(self):
        loader = DatasetLoader(REPO_ROOT)
        with self.assertRaises(DatasetError) as empty:
            loader.open_bundle("")
        self.assertEqual(empty.exception.code, "invalid_bundle_path")
        with self.assertRaises(DatasetError) as relative:
            loader.open_bundle("relative/folder")
        self.assertEqual(relative.exception.code, "invalid_bundle_path")
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(DatasetError) as missing:
                loader.open_bundle(directory)
            self.assertEqual(missing.exception.code, "invalid_dataset_bundle")

    def test_mmcif_bundle_exposes_format_labels_and_preparation(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, report_path = _sorter_manifest(base)
            bundle = base / "mmcif_bundle"
            create_bundle(
                manifest_path,
                bundle,
                report_path=report_path,
                label="Synthetic mmCIF bundle",
            )
            loader = DatasetLoader(REPO_ROOT)
            opened = loader.open_bundle(bundle)
            dataset_id = opened["dataset_id"]
            self.assertEqual(dataset_id, "bundle:bundle-sorter")
            payload = loader.load(dataset_id)
            self.assertEqual(payload["validation"]["structure_formats"], ["mmcif"])
            self.assertTrue(payload["validation"]["dataset_bundle_verified"])
            for structure in payload["structures"]:
                self.assertEqual(structure["format"], "mmcif")
                self.assertTrue(structure["relative_path"].endswith(".cif"))
            annotations = payload["member_annotations"]["9sy1A00_tunnel_1"]
            labels = annotations["classification_labels"]
            self.assertEqual(labels[0]["label"], "s")
            self.assertNotIn("meaning", labels[0])
            self.assertIn(
                "attested external classification label", labels[0]["verification"]
            )
            self.assertTrue(labels[0]["source"]["path"].startswith("sources/"))
            self.assertEqual(
                payload["bundle"]["preparation"]["selection"]["selected_member_count"], 2
            )
            self.assertEqual(
                payload["bundle"]["preparation"]["selection"][
                    "selected_labeled_member_count"
                ],
                2,
            )
            structure = payload["structures"][0]
            fetched = loader.get_structure(dataset_id, structure["structure_id"])
            self.assertEqual(fetched["format"], "mmcif")
            self.assertIn("_atom_site.", fetched["data"])
            self.assertEqual(
                hashlib.sha256(fetched["data"].encode("utf-8")).hexdigest(),
                structure["sha256"],
            )


class BundleHttpTests(unittest.TestCase):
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

    def _post(self, path: str, payload, headers=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else b""
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def _get(self, path: str):
        try:
            with urllib.request.urlopen(self.base + path, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_open_endpoint_registers_and_loads_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, report_path, _root = _prepared_manifest(base)
            bundle = base / "bundle"
            create_bundle(manifest_path, bundle, report_path=report_path)
            status, body = self._post("/api/datasets/open", {"path": str(bundle)})
            self.assertEqual(status, 200, body)
            self.assertEqual(body["status"], "opened")
            self.assertEqual(body["dataset_id"], "bundle:bundle-synthetic")
            self.assertIn(
                "bundle:bundle-synthetic",
                [item["id"] for item in body["catalog"]["datasets"]],
            )
            status, payload = self._get("/api/datasets/bundle:bundle-synthetic")
            self.assertEqual(status, 200)
            self.assertEqual(payload["analysis"]["tunnel_count"], 2)
            self.assertTrue(payload["validation"]["dataset_bundle_verified"])
            structure = payload["structures"][0]
            status, structure_body = self._get(
                "/api/datasets/bundle:bundle-synthetic/structures/"
                + structure["structure_id"]
            )
            self.assertEqual(status, 200)
            self.assertEqual(structure_body["format"], "pdb")

    def test_open_endpoint_rejects_invalid_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            status, body = self._post(
                "/api/datasets/open",
                {"path": str(base)},
                headers={"Content-Type": "text/plain"},
            )
            self.assertEqual(status, 415)
            self.assertEqual(body["code"], "unsupported_media_type")
            status, body = self._post(
                "/api/datasets/open",
                {"path": str(base)},
                headers={"Origin": "http://evil.example"},
            )
            self.assertEqual(status, 403)
            self.assertEqual(body["code"], "forbidden_origin")
            status, body = self._post("/api/datasets/open", {"nope": 1})
            self.assertEqual(status, 400)
            self.assertEqual(body["code"], "invalid_request")
            status, body = self._post(
                "/api/datasets/open", {"path": str(base / "missing")}
            )
            self.assertEqual(status, 404)
            self.assertEqual(body["code"], "bundle_not_found")
            status, body = self._post("/api/datasets/open", {"path": str(base)})
            self.assertEqual(status, 422)
            self.assertEqual(body["code"], "invalid_dataset_bundle")




