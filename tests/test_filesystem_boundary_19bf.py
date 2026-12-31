"""Task 19B-F (19B-D01): symlinks and NTFS junctions at bundle boundaries.

All data here is synthetic. Native junction tests need Windows and are skipped
elsewhere; native symlink tests are skipped where links cannot be created.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from tests.test_physicochemistry import make_dataset
from tests.test_physicochemistry_gui import ExtendedFixture
from tunnelome_core import fs_guard
from tunnelome_core.dataset_bundle import (
    DatasetBundleError,
    bundle_generation,
    create_bundle,
    verify_bundle,
)
from tunnelome_core.ensemble import EnsembleImportError, import_ensemble
from tunnelome_core.physicochemistry_bundle import create_source_bundle, verify_source_bundle
from tunnelome_core.physicochemistry_model import PhysicochemistryError
from tunnelome_gui.data import DatasetError, DatasetLoader

REPO_ROOT = Path(__file__).resolve().parents[1]
_MOUNT_POINT = 0xA0000003
_CLOUD_PLACEHOLDER = 0x9000001A

_ACCESS_LOG: list[str] | None = None


def _record_access(event: str, args: tuple) -> None:
    if _ACCESS_LOG is not None and event in {"open", "os.scandir", "os.listdir"} and args:
        if isinstance(args[0], (str, bytes, os.PathLike)):
            _ACCESS_LOG.append(os.fsdecode(args[0]))


sys.addaudithook(_record_access)


@contextmanager
def recorded_access():
    """Collect every file opened and directory listed, from any thread."""
    global _ACCESS_LOG
    _ACCESS_LOG = log = []
    try:
        yield log
    finally:
        _ACCESS_LOG = None


def _junction(target: Path, link: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def _reference_generation(root: Path) -> str:
    """The token exactly as the audited commit a7e3b10 defines it."""
    files = {
        path.relative_to(root).as_posix(): path
        for path in root.rglob("*") if path.is_file()
    }
    ordered = [("bundle.json", files.pop("bundle.json")), *sorted(files.items())]
    records = [
        [name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()]
        for name, path in ordered
    ]
    encoded = json.dumps(records, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class _Bundles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = tempfile.TemporaryDirectory()
        base = Path(cls.shared.name).resolve()
        fixture = ExtendedFixture(base / "fixture")
        cls.pristine = Path(create_bundle(fixture.extended, base / "geometry")["bundle_dir"])
        source = base / "source"
        source.mkdir()
        cls.pristine_source = Path(
            create_source_bundle(make_dataset(source), base / "physicochemistry")["bundle_dir"]
        )

    @classmethod
    def tearDownClass(cls):
        cls.shared.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.external = self.root / "external"
        self.external.mkdir()
        (self.external / "outside.txt").write_bytes(b"synthetic bytes outside the bundle")

    def copy_geometry(self, name="geometry") -> Path:
        return Path(shutil.copytree(self.pristine, self.root / name))

    def copy_source(self, name="physicochemistry") -> Path:
        return Path(shutil.copytree(self.pristine_source, self.root / name))

    def assert_geometry_rejected(self, bundle: Path, message: str) -> None:
        for operation in (verify_bundle, bundle_generation):
            with self.subTest(operation=operation.__name__):
                with self.assertRaisesRegex(DatasetBundleError, message):
                    operation(bundle)


class ValidBundleTests(_Bundles):
    def test_valid_geometry_bundle_keeps_its_generation_token(self):
        bundle = self.copy_geometry()
        verify_bundle(bundle)
        self.assertEqual(bundle_generation(bundle), _reference_generation(bundle))
        self.assertEqual(bundle_generation(bundle), bundle_generation(self.pristine))

    def test_valid_physicochemistry_bundle_still_verifies(self):
        self.assertEqual(verify_source_bundle(self.copy_source())["status"], "pass")

    def test_ordinary_entries_are_not_links(self):
        bundle = self.copy_geometry()
        for path in (bundle, bundle / "sources", bundle / "bundle.json", bundle / "absent"):
            self.assertFalse(fs_guard.is_link(path), path.name)
        self.assertFalse(any(linked for _path, linked in fs_guard.walk_entries(bundle)))


class Python311FallbackTests(unittest.TestCase):
    """``os.path.isjunction`` is new in 3.12; the lstat fallback is forced here."""

    def _fallback(self, tag: int) -> bool:
        info = types.SimpleNamespace(st_reparse_tag=tag, st_mode=stat.S_IFDIR)
        with mock.patch.object(os.path, "isjunction", None, create=True), \
                mock.patch.object(fs_guard.os, "lstat", return_value=info):
            return fs_guard.is_junction("synthetic")

    def test_mount_point_tag_is_a_junction(self):
        self.assertTrue(self._fallback(_MOUNT_POINT))

    def test_other_reparse_tags_and_plain_entries_are_not(self):
        self.assertFalse(self._fallback(_CLOUD_PLACEHOLDER))
        self.assertFalse(self._fallback(0))

    def test_unreadable_path_is_not_a_junction(self):
        with mock.patch.object(os.path, "isjunction", None, create=True):
            self.assertFalse(fs_guard.is_junction(os.path.join(tempfile.gettempdir(), "no\0such")))


class SymlinkTests(_Bundles):
    def symlink(self, link: Path, target: Path) -> None:
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {type(exc).__name__}")

    def test_symlink_bundle_roots_are_rejected(self):
        geometry_link = self.root / "geometry-link"
        self.symlink(geometry_link, self.copy_geometry())
        self.assert_geometry_rejected(geometry_link, "root must not be a symlink")
        source_link = self.root / "source-link"
        self.symlink(source_link, self.copy_source())
        with self.assertRaisesRegex(PhysicochemistryError, "root must not be a symlink"):
            verify_source_bundle(source_link)

    def test_nested_symlinks_are_rejected_without_following(self):
        geometry, source = self.copy_geometry(), self.copy_source()
        self.symlink(geometry / "sources" / "linked", self.external)
        self.symlink(source / "sources" / "linked", self.external)
        with recorded_access() as accessed:
            self.assert_geometry_rejected(geometry, "symlinks are forbidden")
            with self.assertRaisesRegex(PhysicochemistryError, "symlinks are forbidden"):
                verify_source_bundle(source)
        self.assertFalse([path for path in accessed if "linked" in path or "external" in path])


@unittest.skipUnless(os.name == "nt", "NTFS junctions exist only on Windows")
class JunctionTests(_Bundles):
    def assert_nothing_read_through(self, accessed: list[str]) -> None:
        leaked = [
            path for path in accessed
            if "external" in path or "outside.txt" in path or f"{os.sep}linked" in path
        ]
        self.assertEqual(leaked, [])

    def test_junction_is_what_is_symlink_misses(self):
        link = self.root / "link"
        _junction(self.external, link)
        self.assertFalse(link.is_symlink())
        self.assertTrue(fs_guard.is_link(link))
        with mock.patch.object(os.path, "isjunction", None, create=True):
            self.assertTrue(fs_guard.is_junction(link))

    def test_junction_bundle_roots_are_rejected_before_resolution(self):
        geometry_link, source_link = self.root / "geometry-link", self.root / "source-link"
        _junction(self.copy_geometry(), geometry_link)
        _junction(self.copy_source(), source_link)
        with recorded_access() as accessed:
            self.assert_geometry_rejected(geometry_link, "root must not be a symlink or junction")
            with self.assertRaisesRegex(PhysicochemistryError, "root must not be a symlink or junction"):
                verify_source_bundle(source_link)
        self.assertEqual([path for path in accessed if "bundle.json" in path], [])

    def test_junction_root_is_rejected_by_the_python311_fallback(self):
        link = self.root / "geometry-link"
        _junction(self.copy_geometry(), link)
        with mock.patch.object(os.path, "isjunction", None, create=True):
            self.assert_geometry_rejected(link, "root must not be a symlink or junction")

    def test_empty_nested_junction_is_rejected(self):
        empty = self.root / "empty-target"
        empty.mkdir()
        geometry, source = self.copy_geometry(), self.copy_source()
        _junction(empty, geometry / "sources" / "linked")
        _junction(empty, source / "sources" / "linked")
        self.assert_geometry_rejected(geometry, "junctions included")
        with self.assertRaisesRegex(PhysicochemistryError, "junctions included"):
            verify_source_bundle(source)

    def test_non_empty_junction_is_never_traversed_or_hashed(self):
        geometry, source = self.copy_geometry(), self.copy_source()
        _junction(self.external, geometry / "sources" / "linked")
        _junction(self.external, source / "sources" / "linked")
        with recorded_access() as accessed:
            self.assert_geometry_rejected(geometry, "junctions included")
            with self.assertRaisesRegex(PhysicochemistryError, "junctions included"):
                verify_source_bundle(source)
        self.assert_nothing_read_through(accessed)

    def test_matching_payloads_behind_a_junction_are_still_rejected(self):
        """The inventory and every hash match, so only the link check can object."""
        for copy, verify, error in (
            (self.copy_geometry, verify_bundle, DatasetBundleError),
            (self.copy_source, verify_source_bundle, PhysicochemistryError),
        ):
            bundle = copy()
            moved = self.external / f"moved-{bundle.name}"
            (bundle / "sources").rename(moved)
            _junction(moved, bundle / "sources")
            with recorded_access() as accessed, self.assertRaisesRegex(error, "junctions included"):
                verify(bundle)
            self.assertEqual([path for path in accessed if "external" in path], [])

    def test_junction_replacing_a_file_index_is_rejected(self):
        bundle = self.copy_geometry()
        (bundle / "bundle.json").unlink()
        _junction(self.external, bundle / "bundle.json")
        self.assert_geometry_rejected(bundle, "missing bundle.json")

    def test_gui_rejects_opening_and_swapping_in_a_junction(self):
        datasets = self.root / "datasets"
        datasets.mkdir()
        real = self.copy_geometry("real-bundle")
        _junction(real, datasets / "linked-bundle")
        loader = DatasetLoader(REPO_ROOT, datasets_dir=datasets)
        self.assertFalse(
            [entry for entry in loader.catalog()["datasets"] if entry["id"].startswith("bundle:")]
        )
        with self.assertRaisesRegex(DatasetError, "symlink or junction"):
            loader.open_bundle(datasets / "linked-bundle")
        dataset_id = loader.open_bundle(real)["dataset_id"]
        loader.load(dataset_id)
        real.rename(self.external / "moved-bundle")
        _junction(self.external / "moved-bundle", real)
        with self.assertRaisesRegex(DatasetError, "symlink or junction"):
            loader.load(dataset_id)

    def test_import_reuse_is_refused_through_a_junction_root(self):
        from tunnelome_core import ensemble

        bundle = self.copy_geometry()
        link = self.root / "geometry-link"
        _junction(bundle, link)
        original = ensemble.import_member_extension
        first: dict = {}

        def shared_payload(member, base):
            return first.setdefault("extension", original(member, base))

        with mock.patch.object(ensemble, "import_member_extension", shared_payload):
            direct = import_ensemble(bundle / "manifest.json")
            self.assertEqual(direct.qc_report["rejected_inputs"], [])
            try:
                rejected = import_ensemble(link / "manifest.json").qc_report["rejected_inputs"]
            except EnsembleImportError as exc:
                rejected = exc.report["rejected_inputs"]
        self.assertTrue(any("is reused by" in item["reason"] for item in rejected))


if __name__ == "__main__":
    unittest.main()
