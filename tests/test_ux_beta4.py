"""Task 14A-P-UX focused regression tests (beta.4).

Covers the three usability deliverables without touching the scientific core:
- every bundled demonstration is exposed by the dataset catalog and loads through the existing
  SHA256-verified prepared-bundle pipeline;
- the native folder chooser endpoint accepts only an explicit user action and never a path;
- the genuine CYP3A4 dataset root can be configured from the GUI (no command-line restart).
"""

from __future__ import annotations

import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tunnelome_gui import __release_version__, __version__  # noqa: E402
from tunnelome_gui.data import DatasetError, DatasetLoader  # noqa: E402
from tunnelome_gui.folder_picker import FolderPickerBusy, FolderPickerUnavailable  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402

DEMO_IDS = (
    "bundle:synthetic-demo-a-geometry",
    "bundle:synthetic-demo-b-physicochemistry",
    "bundle:synthetic-demo-c1-association",
    "bundle:synthetic-demo-c2-missing-values",
    "bundle:synthetic-demo-c3-partial-record",
)


def extract_shipped_demos(app_root: Path) -> None:
    """Mirror packaging.payload.add_demos_and_userdocs for the shipped demonstration archives."""
    for archive in sorted((ROOT / "packaging" / "demos").glob("*.zip")):
        with zipfile.ZipFile(archive) as handle:
            for info in handle.infolist():
                parts = info.filename.split("/")
                if info.is_dir() or ".." in parts or len(parts) < 2:
                    continue
                if not (parts[1] == "README.md" or parts[1].startswith("bundle")):
                    continue
                target = app_root / "demos" / Path(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(handle.read(info))


def make_installed_layout(app_root: Path) -> Path:
    raw = ROOT / "examples" / "synthetic_ensemble"
    target = app_root / "examples" / "synthetic_ensemble"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(raw, target)
    extract_shipped_demos(app_root)
    return app_root


class BundledDemoCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="ux_beta4_demos_")
        cls.app_root = make_installed_layout(Path(cls._tmp.name))
        cls.loader = DatasetLoader(cls.app_root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_catalog_exposes_every_bundled_demo_with_distinct_categories(self) -> None:
        entries = self.loader.catalog()["datasets"]
        ids = [item["id"] for item in entries]
        self.assertEqual(ids[0], "synthetic")
        self.assertEqual(ids[1:6], list(DEMO_IDS))
        self.assertIn("cyp3a4", ids)
        kinds = {item["id"]: item["kind"] for item in entries}
        self.assertEqual(kinds["synthetic"], "synthetic")
        self.assertEqual(kinds[DEMO_IDS[0]], "demo")
        self.assertEqual(kinds[DEMO_IDS[1]], "demo")
        for qc_id in DEMO_IDS[2:]:
            self.assertEqual(kinds[qc_id], "qc_demo")
        self.assertEqual(kinds["cyp3a4"], "genuine")
        for item in entries:
            if item["id"] in DEMO_IDS:
                self.assertTrue(item["available"])
                self.assertEqual(item["data_class"], "synthetic")
                self.assertTrue(item["bundled"])
                self.assertIn("synthetic", item["description"].lower())
            if item["id"] == "cyp3a4":
                self.assertFalse(item["available"])
                self.assertFalse(item["bundled"])
                self.assertIn("Configure genuine dataset", item["reason"])
                self.assertNotIn("--cyp3a4-root", item["reason"])

    def test_demo_a_loads_geometry_content_through_the_verified_bundle_pipeline(self) -> None:
        payload = self.loader.load(DEMO_IDS[0])
        self.assertEqual(payload["dataset"]["kind"], "demo")
        self.assertEqual(len(payload["analysis"]["members"]), 9)
        self.assertEqual(payload["analysis"]["qc"]["status"], "pass")
        self.assertTrue(payload["validation"]["dataset_bundle_verified"])
        self.assertTrue(payload["bundle"]["manifest_sha256"])
        self.assertEqual(
            {member["association_status"] for member in payload["analysis"]["members"]},
            {"independently_verified"},
        )

    def test_demo_b_loads_physicochemistry_content(self) -> None:
        payload = self.loader.load(DEMO_IDS[1])
        self.assertEqual(payload["dataset"]["kind"], "demo")
        self.assertEqual(len(payload["analysis"]["members"]), 6)
        physicochemistry = payload["physicochemistry"]
        self.assertTrue(physicochemistry["available"])
        self.assertEqual(len(physicochemistry["members"]), 6)
        first_member = next(iter(physicochemistry["members"]))
        summary = self.loader.physicochemistry_summary(DEMO_IDS[1], first_member)
        text = json.dumps(summary)
        # Charge is not exported in Demo B: it stays explicitly unavailable, never zero.
        self.assertIn('"missing_reason": "not_exported"', text)

    def test_qc_demo_c1_is_mixed_verified_and_attested_with_warnings(self) -> None:
        payload = self.loader.load(DEMO_IDS[2])
        self.assertEqual(payload["dataset"]["kind"], "qc_demo")
        self.assertEqual(len(payload["analysis"]["members"]), 6)
        qc = payload["analysis"]["qc"]
        self.assertEqual(qc["status"], "warnings")
        self.assertEqual(qc["association_summary"]["independently_verified_count"], 2)
        self.assertEqual(qc["association_summary"]["curated_attested_count"], 4)

    def test_qc_demo_c2_surfaces_missing_values_and_expected_warnings(self) -> None:
        payload = self.loader.load(DEMO_IDS[3])
        self.assertEqual(payload["dataset"]["kind"], "qc_demo")
        members = payload["analysis"]["members"]
        self.assertEqual(len(members), 3)
        qc = payload["analysis"]["qc"]
        self.assertEqual(qc["status"], "warnings")
        self.assertEqual(set(qc["member_qc_status"].values()), {"warnings"})
        self.assertEqual(qc["association_summary"]["independently_verified_count"], 0)
        self.assertTrue(payload["physicochemistry"]["available"])
        summaries = [
            self.loader.physicochemistry_summary(DEMO_IDS[3], member["tunnel_id"])
            for member in members
        ]
        text = json.dumps(summaries)
        # Missing values are explicit, never zero; raw default-zero charge stays provenance-only.
        self.assertIn('"missing_reason": "not_exported"', text)
        self.assertIn("empty_charge_source_default_zero", text)

    def test_qc_demo_c3_partial_property_record_loads_as_qc_demo(self) -> None:
        payload = self.loader.load(DEMO_IDS[4])
        self.assertEqual(payload["dataset"]["kind"], "qc_demo")
        self.assertEqual(len(payload["analysis"]["members"]), 3)
        self.assertEqual(payload["analysis"]["qc"]["status"], "warnings")
        self.assertTrue(payload["physicochemistry"]["available"])

    def test_unknown_demo_folder_is_rejected_without_changing_the_active_dataset(self) -> None:
        empty = Path(self._tmp.name) / "not_a_bundle"
        empty.mkdir(exist_ok=True)
        with self.assertRaises(DatasetError) as caught:
            self.loader.open_bundle(str(empty))
        self.assertEqual(caught.exception.code, "invalid_dataset_bundle")
        self.assertEqual(caught.exception.status, 422)
        self.assertIn("Nothing was changed", str(caught.exception))
        # The previously available demonstrations and benchmark remain fully loadable.
        self.assertEqual(self.loader.load("synthetic")["dataset"]["id"], "synthetic")
        self.assertEqual(len(self.loader.load(DEMO_IDS[0])["analysis"]["members"]), 9)

    def test_open_bundle_accepts_quoted_absolute_path(self) -> None:
        demo_dir = self.app_root / "demos" / "demo_a_geometry" / "bundle"
        result = self.loader.open_bundle(f'"{demo_dir}"')
        self.assertEqual(result["dataset_id"], DEMO_IDS[0])


class _PickerStub:
    """Test double standing in for the operating-system folder chooser."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.outcome: object = None

    def __call__(self, purpose: str) -> str | None:
        self.calls.append(purpose)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome  # type: ignore[return-value]


class FolderChooserAndGenuineRootApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="ux_beta4_server_")
        cls.app_root = make_installed_layout(Path(cls._tmp.name))
        cls.picker = _PickerStub()
        cls.server = create_server(port=0, repo_root=cls.app_root, folder_picker=cls.picker)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls._tmp.cleanup()

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = json.loads(response.read() or b"{}")
        status = response.status
        connection.close()
        return status, payload

    def post_json(self, path: str, payload: dict, headers: dict | None = None):
        merged = {"Content-Type": "application/json"}
        merged.update(headers or {})
        return self.request("POST", path, json.dumps(payload).encode("utf-8"), merged)

    def test_health_exposes_beta4_versions(self) -> None:
        status, payload = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["app_version"], "0.1.0b6")
        self.assertEqual(payload["release_version"], "0.1.0-beta.6")
        self.assertEqual(payload["app_version"], __version__)
        self.assertEqual(payload["release_version"], __release_version__)

    def test_select_folder_returns_user_choice_and_cancel(self) -> None:
        selected = str(self.app_root / "demos" / "demo_b_physicochemistry" / "bundle")
        self.picker.outcome = selected
        status, payload = self.post_json("/api/select-folder", {"purpose": "bundle"})
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"status": "selected", "path": selected})
        self.assertEqual(self.picker.calls[-1], "bundle")
        self.picker.outcome = None
        status, payload = self.post_json("/api/select-folder", {"purpose": "genuine"})
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"status": "cancelled"})
        self.assertEqual(self.picker.calls[-1], "genuine")

    def test_select_folder_never_accepts_a_path_from_the_caller(self) -> None:
        self.picker.outcome = None
        status, payload = self.post_json("/api/select-folder", {"purpose": "bundle", "path": "/etc"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_request")
        status, payload = self.post_json("/api/select-folder", {"path": "/etc"})
        self.assertEqual(status, 400)
        status, payload = self.post_json("/api/select-folder", {"purpose": "arbitrary"})
        self.assertEqual(status, 400)

    def test_select_folder_csrf_and_method_guards(self) -> None:
        status, payload = self.post_json("/api/select-folder", {"purpose": "bundle"},
                                         {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "forbidden_origin")
        status, payload = self.request("POST", "/api/select-folder", b"{}",
                                       {"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        status, payload = self.request("GET", "/api/select-folder")
        self.assertEqual(status, 404)

    def test_select_folder_reports_busy_and_unavailable_picker_states(self) -> None:
        self.picker.outcome = FolderPickerBusy("A folder chooser is already open.")
        status, payload = self.post_json("/api/select-folder", {"purpose": "bundle"})
        self.assertEqual(status, 409)
        self.assertEqual(payload["code"], "folder_picker_busy")
        self.picker.outcome = FolderPickerUnavailable("No display.")
        status, payload = self.post_json("/api/select-folder", {"purpose": "bundle"})
        self.assertEqual(status, 503)
        self.assertEqual(payload["code"], "folder_picker_unavailable")

    def test_genuine_configure_rejects_incompatible_folder_and_keeps_catalog(self) -> None:
        not_bundle = self.app_root / "demos" / "demo_a_geometry"
        status, payload = self.post_json("/api/genuine/configure", {"path": str(not_bundle)})
        self.assertEqual(status, 422)
        self.assertEqual(payload["code"], "genuine_root_invalid")
        self.assertIn("Nothing was changed", payload["error"])
        # An incompatible folder is never accepted as a genuine root: a fresh loader (no
        # configured root) still reports CYP3A4 unavailable and the demos remain loadable.
        fresh = DatasetLoader(self.app_root).catalog()
        cyp = next(item for item in fresh["datasets"] if item["id"] == "cyp3a4")
        self.assertFalse(cyp["available"])
        status, demo = self.request("GET", f"/api/datasets/{DEMO_IDS[0]}")
        self.assertEqual(status, 200)
        self.assertEqual(len(demo["analysis"]["members"]), 9)

    def test_genuine_configure_accepts_task06_layout_then_reports_available(self) -> None:
        task06 = self.app_root / "authorized_task06_package"
        manifest_dir = task06 / "examples" / "cyp3a4_ensemble"
        manifest_dir.mkdir(parents=True, exist_ok=True)
        (manifest_dir / "manifest.json").write_text("{}", encoding="utf-8")
        status, payload = self.post_json("/api/genuine/configure", {"path": str(task06)})
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "configured")
        self.assertTrue(payload["genuine_available"])
        cyp = next(item for item in payload["catalog"]["datasets"] if item["id"] == "cyp3a4")
        self.assertTrue(cyp["available"])
        # The dummy manifest is not a valid validated dataset: loading must still fail closed.
        status, failed = self.request("GET", "/api/datasets/cyp3a4")
        self.assertEqual(status, 422)
        self.assertNotIn("analysis", failed)

    def test_genuine_configure_requires_a_valid_path(self) -> None:
        status, payload = self.post_json("/api/genuine/configure", {})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_request")
        status, payload = self.post_json("/api/genuine/configure", {"path": "relative/folder"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_genuine_root")


if __name__ == "__main__":
    unittest.main()
