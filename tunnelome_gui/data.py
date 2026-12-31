"""Fail-closed local datasets for the Tunnelome scientific workbench."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from tunnelome_core.comparative import (
    DEFAULT_ABSOLUTE_TOLERANCE,
    DEFAULT_RELATIVE_TOLERANCE,
    SCHEMA_VERSION,
    build_comparative_analysis_from_import,
    comparative_csv_documents,
)
from tunnelome_core.dataset_bundle import (
    DatasetBundleError, bundle_generation, verify_bundle,
)
from tunnelome_core.ensemble import import_ensemble
from tunnelome_core.fs_guard import is_link
from tunnelome_core.physicochemistry_model import resolve_source, sha256_file
from tunnelome_core.mmcif import MMcifStructureError, read_mmcif_atoms_text
from tunnelome_core.verified_io import pins_reads, read_bytes, read_text
from .physicochemistry import (
    PC_CACHE_TOTAL_BYTES, BoundedLRU, PhysicochemistryStore,
    PhysicochemistryStoreError,
)

EXTERNAL_FIXTURES_ENV = "TUNNELOME_EXTERNAL_FIXTURES_DIR"
_MMCIF_SUFFIXES = {".cif", ".mmcif"}
_ATTESTED_LABEL_VERIFICATION = (
    "attested external classification label from a SHA256-pinned source; "
    "not independently computed or biologically verified by the Workbench"
)
# Bundled demonstrations live inside the application's own resource folder (``demos/`` next to
# the application root). Every ``demos/<demo>/<bundle>/bundle.json`` folder found there is
# registered through the existing SHA256-verified prepared-bundle pipeline; nothing outside the
# installed application resources is discovered automatically and no path is hardcoded.
BUILTIN_DEMOS_DIRNAME = "demos"


def _strip_quotes(raw: str) -> str:
    """Accept a path pasted from Windows Explorer (surrounding double quotes) unchanged otherwise."""
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1].strip()
    return value

# Deterministic documents produced by the unchanged scientific core exporter.
EXPORT_DOCUMENTS = (
    "comparative_analysis.json",
    "tunnel_metrics.csv",
    "radius_profiles.csv",
    "pairwise_similarity.csv",
    "pairwise_distance_matrix.csv",
    "pairwise_equivalence_matrix.csv",
)
_EXPORT_MEDIA_TYPES = {
    "comparative_analysis.json": "application/json; charset=utf-8",
    "tunnel_metrics.csv": "text/csv; charset=utf-8",
    "radius_profiles.csv": "text/csv; charset=utf-8",
    "pairwise_similarity.csv": "text/csv; charset=utf-8",
    "pairwise_distance_matrix.csv": "text/csv; charset=utf-8",
    "pairwise_equivalence_matrix.csv": "text/csv; charset=utf-8",
}


def _coerce_tolerance(value: Any, default: float, label: str) -> float:
    """Validate a GUI-supplied comparison tolerance without reinterpreting units."""
    if value is None:
        return float(default)
    if isinstance(value, bool):
        raise DatasetError(
            f"{label} must be a finite, non-negative real number.",
            status=400,
            code="invalid_tolerance",
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DatasetError(
            f"{label} must be a finite, non-negative real number.",
            status=400,
            code="invalid_tolerance",
        ) from exc
    if not math.isfinite(number) or number < 0:
        raise DatasetError(
            f"{label} must be a finite, non-negative real number.",
            status=400,
            code="invalid_tolerance",
        )
    return number


class DatasetError(RuntimeError):
    """An actionable dataset error safe to show in the local interface."""

    def __init__(self, message: str, *, status: int = 422, code: str = "dataset_invalid"):
        super().__init__(message)
        self.status = status
        self.code = code


_LOCAL_PATH_PATTERN = re.compile(r"(?:[A-Za-z]:[\\/][^\s'\";,)]+|/(?:home|mnt|Users|tmp)/[^\s'\";,)]+)")


def _sanitize_validation_text(text: object, directory: Path) -> str:
    """Return a single-line, path-sanitized validation detail safe for the UI."""
    value = str(text or "")
    root = str(directory)
    value = value.replace(root + os.sep, "").replace(root, "<authorized_fixtures>")
    value = _LOCAL_PATH_PATTERN.sub("<local-path>", value)
    value = " ".join(value.split())
    if len(value) > 400:
        value = value[:397] + "..."
    return value


def _validation_detail(exc: Exception, directory: Path) -> str:
    """Extract specific sanitized reasons (file + SHA256 mismatch etc.) from core validation errors."""
    report = getattr(exc, "report", None)
    reasons: list[str] = []
    if isinstance(report, dict):
        for item in report.get("rejected_inputs", []) or []:
            if isinstance(item, dict) and item.get("reason"):
                reasons.append(str(item["reason"]))
    if not reasons:
        reasons.append(str(exc))
    details: list[str] = []
    for reason in reasons:
        sanitized = _sanitize_validation_text(reason, directory)
        if sanitized and sanitized not in details:
            details.append(sanitized)
    return "; ".join(details[:3]) or "validation failed"


class DatasetLoader:
    """Load only the bundled synthetic or an explicitly configured genuine ensemble."""

    def __init__(
        self,
        repo_root: str | Path,
        external_root: str | Path | None = None,
        datasets_dir: str | Path | None = None,
    ):
        self.repo_root = Path(repo_root).resolve()
        configured = external_root or os.environ.get(EXTERNAL_FIXTURES_ENV)
        self.external_root = Path(configured).expanduser().resolve() if configured else None
        self.datasets_dir = (
            Path(datasets_dir).expanduser().resolve() if datasets_dir else None
        )
        self.synthetic_dir = self.repo_root / "examples" / "synthetic_ensemble"
        self._cache = BoundedLRU("geometry", 8, PC_CACHE_TOTAL_BYTES, PC_CACHE_TOTAL_BYTES)
        self._imports = BoundedLRU("validated_imports", 4, PC_CACHE_TOTAL_BYTES, PC_CACHE_TOTAL_BYTES)
        self._bundle_verifications = BoundedLRU(
            "bundle_verifications", 8, 16 * 1024 * 1024, 2 * 1024 * 1024,
        )
        self._structure_data: dict[str, dict[str, dict[str, Any]]] = {}
        self._structure_metadata: dict[str, dict[str, dict[str, Any]]] = {}
        self._analysis_by_dataset: dict[str, tuple[str, dict[str, Any]]] = {}
        self._context_lock = threading.RLock()
        self._verification_timings = {
            "generation_calls": 0, "generation_ms_total": 0.0,
            "full_verifications": 0, "full_verification_ms_total": 0.0,
            "failed_verifications": 0,
        }
        self._bundles: dict[str, dict[str, Any]] = {}
        self.physicochemistry = PhysicochemistryStore(self._physicochemistry_context)
        self._discover_builtin_demos()
        self._discover_bundles()

    @staticmethod
    def _bundle_dataset_id(bundle_id: str) -> str:
        slug = re.sub(r"[^a-z0-9._-]+", "-", str(bundle_id).lower()).strip("-")
        return f"bundle:{slug or 'dataset'}"

    @staticmethod
    def _demo_kind(bundle_id: str, label: str) -> str:
        """Classify a bundled synthetic demonstration: QC demonstration (C1/C2/C3) or geometry/physics demo."""
        marker = f"{bundle_id} {label}".lower()
        if "demo c" in marker or "-demo-c" in marker or "-qc" in marker or "quality control" in marker:
            return "qc_demo"
        return "demo"

    def _discover_builtin_demos(self) -> None:
        """Register bundled demonstrations shipped under the installed application's demos folder."""
        demos_root = self.repo_root / BUILTIN_DEMOS_DIRNAME
        if not demos_root.is_dir():
            return
        for demo_dir in sorted(demos_root.iterdir(), key=lambda path: path.name.lower()):
            if is_link(demo_dir) or not demo_dir.is_dir():
                continue
            for bundle_dir in sorted(demo_dir.iterdir(), key=lambda path: path.name.lower()):
                if is_link(bundle_dir) or not bundle_dir.is_dir():
                    continue
                bundle_meta = bundle_dir / "bundle.json"
                if not bundle_meta.is_file():
                    continue
                try:
                    meta = json.loads(bundle_meta.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if not isinstance(meta, dict):
                    continue
                bundle_id = meta.get("bundle_id")
                if not isinstance(bundle_id, str) or not bundle_id.strip():
                    continue
                dataset_id = self._bundle_dataset_id(bundle_id)
                if dataset_id in self._bundles:
                    continue
                label = str(meta.get("label") or bundle_id)
                self._bundles[dataset_id] = {
                    "directory": bundle_dir.resolve(),
                    "label": label,
                    "description": str(meta.get("description") or ""),
                    "origin": "builtin_demo",
                    "demo_kind": self._demo_kind(bundle_id, label),
                }

    def _discover_bundles(self) -> None:
        """Register prepared dataset bundles already placed in the datasets folder."""
        if self.datasets_dir is None or not self.datasets_dir.is_dir():
            return
        for entry in sorted(self.datasets_dir.iterdir(), key=lambda path: path.name):
            # A linked folder is not a bundle; resolving it below would hide that.
            if is_link(entry) or not entry.is_dir() or not (entry / "bundle.json").is_file():
                continue
            try:
                meta = json.loads((entry / "bundle.json").read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(meta, dict):
                continue
            bundle_id = meta.get("bundle_id")
            if not isinstance(bundle_id, str) or not bundle_id.strip():
                continue
            dataset_id = self._bundle_dataset_id(bundle_id)
            if dataset_id in self._bundles:
                continue
            self._bundles[dataset_id] = {
                "directory": entry.resolve(),
                "label": str(meta.get("label") or bundle_id),
                "description": str(meta.get("description") or ""),
            }

    def _bundle_catalog_entry(self, dataset_id: str, info: dict[str, Any]) -> dict[str, Any]:
        label = str(info.get("label") or dataset_id)
        if info.get("origin") == "builtin_demo":
            qc_demo = info.get("demo_kind") == "qc_demo"
            return {
                "id": dataset_id,
                "label": label,
                "short_label": label[:32],
                "available": True,
                "kind": "qc_demo" if qc_demo else "demo",
                "data_class": "synthetic",
                "bundled": True,
                "description": str(
                    info.get("description")
                    or "Bundled synthetic demonstration data without biological meaning."
                ),
                "reason": (
                    "Bundled synthetic demonstration"
                    + (" with intentional quality-control content. " if qc_demo else ". ")
                    + "Read directly from the installed application resources; every bundled file "
                    "SHA256 is re-verified before the dataset is loaded."
                ),
            }
        return {
            "id": dataset_id,
            "label": label,
            "short_label": label[:32],
            "available": True,
            "kind": "prepared_bundle",
            "data_class": "prepared",
            "bundled": False,
            "description": str(
                info.get("description")
                or "Relocatable prepared dataset bundle with relative SHA256-pinned paths."
            ),
            "reason": (
                "Locally opened dataset bundle; every bundled file SHA256 is "
                "re-verified before the dataset is loaded."
            ),
        }

    def _generation(self, candidate: Path) -> str:
        started = time.perf_counter()
        try:
            return bundle_generation(candidate)
        finally:
            with self._context_lock:
                self._verification_timings["generation_calls"] += 1
                self._verification_timings["generation_ms_total"] += (
                    time.perf_counter() - started
                ) * 1000

    def _full_verification(self, candidate: Path) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            return verify_bundle(candidate)
        except Exception:
            with self._context_lock:
                self._verification_timings["failed_verifications"] += 1
            raise
        finally:
            with self._context_lock:
                self._verification_timings["full_verifications"] += 1
                self._verification_timings["full_verification_ms_total"] += (
                    time.perf_counter() - started
                ) * 1000

    def _verified_bundle(self, bundle_dir: str | Path) -> dict[str, Any]:
        """Reuse verification only while the complete metadata generation is stable."""
        candidate = Path(bundle_dir).expanduser()
        root = candidate.resolve()
        key = str(root)
        generation = self._generation(candidate)
        found, cached = self._bundle_verifications.get(key)
        if found and cached[0] == generation:
            return cached[1]
        metadata = self._full_verification(candidate)
        verified_generation = self._generation(candidate)
        if verified_generation != generation:
            raise DatasetBundleError(
                "dataset bundle changed during SHA256 verification; retry after writes stop"
            )
        self._bundle_verifications.put(
            key, (verified_generation, metadata), dataset_id=key,
        )
        return metadata

    def open_bundle(self, path: str | Path) -> dict[str, Any]:
        """Verify and register a prepared dataset bundle folder for GUI loading."""
        raw = _strip_quotes(str(path or ""))
        if not raw:
            raise DatasetError(
                "Choose the prepared dataset bundle folder with Browse, or enter its absolute folder path.",
                status=400,
                code="invalid_bundle_path",
            )
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            raise DatasetError(
                "Enter an absolute folder path for the prepared dataset bundle (Browse selects it automatically).",
                status=400,
                code="invalid_bundle_path",
            )
        if not candidate.is_dir():
            raise DatasetError(
                "The selected prepared dataset folder does not exist or is not a directory. "
                "Nothing was changed; the current dataset remains active.",
                status=404,
                code="bundle_not_found",
            )
        try:
            meta = self._verified_bundle(candidate)
        except DatasetBundleError as exc:
            raise DatasetError(
                f"Prepared dataset bundle rejected: {exc} Choose the folder that directly contains "
                "bundle.json and manifest.json (for example an extracted demonstration bundle). "
                "Nothing was changed; the current dataset remains active.",
                status=422,
                code="invalid_dataset_bundle",
            ) from exc
        dataset_id = self._bundle_dataset_id(str(meta.get("bundle_id") or candidate.name))
        self._bundles[dataset_id] = {
            "directory": Path(str(meta["bundle_dir"])),
            "label": str(meta.get("label") or dataset_id),
            "description": str(meta.get("description") or ""),
        }
        self._cache.invalidate_dataset(dataset_id)
        self._imports.invalidate_dataset(dataset_id)
        self.physicochemistry.cache.invalidate_dataset(dataset_id)
        self._analysis_by_dataset.pop(dataset_id, None)
        self._structure_data.pop(dataset_id, None)
        self._structure_metadata.pop(dataset_id, None)
        return {
            "dataset_id": dataset_id,
            "catalog_entry": self._bundle_catalog_entry(dataset_id, self._bundles[dataset_id]),
            "bundle": self._bundle_summary(meta),
        }

    @staticmethod
    def _bundle_summary(meta: dict[str, Any]) -> dict[str, Any]:
        """Client-safe bundle metadata (no local filesystem paths)."""
        return {
            "bundle_id": meta.get("bundle_id"),
            "label": meta.get("label"),
            "description": meta.get("description"),
            "manifest_sha256": meta.get("manifest_sha256"),
            "source_manifest_sha256": meta.get("source_manifest_sha256"),
            "file_count": meta.get("file_count"),
            "total_bytes": meta.get("total_bytes"),
            "preparation": meta.get("preparation"),
            "verification": meta.get("verification"),
        }

    @staticmethod
    def _member_annotations(manifest_path: Path) -> dict[str, dict[str, Any]]:
        """Read optional display metadata (labels, MOLE subset chain) from a manifest."""
        try:
            manifest = json.loads(read_text(manifest_path))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetError(
                f"Validated manifest could not be re-read for display metadata: {exc}"
            ) from exc
        annotations: dict[str, dict[str, Any]] = {}
        if not isinstance(manifest, dict):
            return annotations
        for member in manifest.get("members", []):
            if not isinstance(member, dict):
                continue
            tunnel_id = member.get("member_id")
            if not isinstance(tunnel_id, str) or not tunnel_id:
                continue
            entry: dict[str, Any] = {}
            labels = member.get("classification_labels")
            if isinstance(labels, list):
                normalised: list[dict[str, Any]] = []
                for label in labels:
                    if not isinstance(label, dict):
                        continue
                    label_text = label.get("label")
                    if not isinstance(label_text, str) or not label_text:
                        continue
                    item: dict[str, Any] = {
                        "label": label_text,
                        "scheme": str(label.get("scheme") or ""),
                        "verification": _ATTESTED_LABEL_VERIFICATION,
                    }
                    if isinstance(label.get("meaning"), str):
                        item["meaning"] = label["meaning"]
                    if isinstance(label.get("source_kind"), str):
                        item["source_kind"] = label["source_kind"]
                    source = label.get("source")
                    if (
                        isinstance(source, dict)
                        and isinstance(source.get("path"), str)
                        and isinstance(source.get("sha256"), str)
                    ):
                        item["source"] = {
                            "path": source["path"],
                            "sha256": source["sha256"],
                        }
                    normalised.append(item)
                if normalised:
                    entry["classification_labels"] = normalised
            mole_chain = member.get("mole_structure_chain_id")
            if isinstance(mole_chain, str) and mole_chain.strip():
                entry["mole_structure_chain_id"] = mole_chain
                if isinstance(member.get("chain_id"), str):
                    entry["domain_chain_id"] = member["chain_id"]
            if entry:
                annotations[tunnel_id] = entry
        return annotations

    def _cyp3a4_dir(self) -> Path | None:
        if self.external_root is None:
            return None
        nested = self.external_root / "examples" / "cyp3a4_ensemble"
        if (nested / "manifest.json").is_file():
            return nested
        if (self.external_root / "manifest.json").is_file():
            return self.external_root
        return None

    def configure_genuine_root(self, path: str | Path) -> dict[str, Any]:
        """Configure the authorized local CYP3A4 dataset root from the GUI (no command line needed).

        Only the directory layout of the existing validated genuine workflow is accepted; an
        incompatible directory is rejected with an actionable message and nothing is changed.
        The strict schema/shared-frame/SHA256 validation still runs when the dataset is loaded.
        """
        raw = _strip_quotes(str(path or ""))
        if not raw:
            raise DatasetError(
                "Choose the extracted authorized Task 06 package folder.",
                status=400,
                code="invalid_genuine_root",
            )
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            raise DatasetError(
                "Choose an absolute folder path for the genuine CYP3A4 dataset root "
                "(Browse selects it automatically).",
                status=400,
                code="invalid_genuine_root",
            )
        if not candidate.is_dir():
            raise DatasetError(
                "The selected genuine dataset folder does not exist or is not a directory. "
                "Nothing was changed; the current dataset remains active.",
                status=404,
                code="genuine_root_not_found",
            )
        resolved = candidate.resolve()
        nested = resolved / "examples" / "cyp3a4_ensemble"
        if not ((nested / "manifest.json").is_file() or (resolved / "manifest.json").is_file()):
            raise DatasetError(
                "The selected folder is not a supported genuine CYP3A4 dataset root: expected the "
                "extracted authorized Task 06 package folder containing "
                "examples/cyp3a4_ensemble/manifest.json (or a manifest.json directly). An "
                "incompatible folder is not treated as a prepared bundle. Nothing was changed; "
                "the current dataset remains active.",
                status=422,
                code="genuine_root_invalid",
            )
        self.external_root = resolved
        for cache in (self._cache, self._imports, self.physicochemistry.cache):
            cache.invalidate_dataset("cyp3a4")
        self._analysis_by_dataset.pop("cyp3a4", None)
        self._structure_data.pop("cyp3a4", None)
        self._structure_metadata.pop("cyp3a4", None)
        return {"external_root_configured": True, "genuine_available": self._cyp3a4_dir() is not None}

    def catalog(self) -> dict[str, Any]:
        cyp_dir = self._cyp3a4_dir()
        if self.external_root is None:
            reason = (
                "Not configured. Genuine CYP3A4 data is not bundled with the installer. "
                "Use “Configure genuine dataset…” to select the extracted authorized Task 06 "
                "package folder (the folder containing examples/cyp3a4_ensemble/manifest.json); "
                "the dataset stays on this computer and is validated on load."
            )
        elif cyp_dir is None:
            reason = (
                "The configured genuine dataset root does not contain "
                "examples/cyp3a4_ensemble/manifest.json (or manifest.json). Use “Configure "
                "genuine dataset…” to select the extracted Task 06 package root."
            )
        else:
            reason = "Authorized local manifest found; strict SHA256 validation runs on load."
        datasets = [
            {
                "id": "synthetic",
                "label": "Synthetic benchmark · 9SY1 / 9SY2",
                "short_label": "Synthetic",
                "available": self.synthetic_dir.joinpath("manifest.json").is_file(),
                "kind": "synthetic",
                "data_class": "synthetic",
                "bundled": True,
                "description": "Original non-biological, self-contained two-structure example.",
                "reason": "Bundled synthetic benchmark; SHA256-pinned, no external data required.",
            },
        ]
        for bundle_dataset_id in sorted(self._bundles):
            info = self._bundles[bundle_dataset_id]
            if info.get("origin") == "builtin_demo":
                datasets.append(self._bundle_catalog_entry(bundle_dataset_id, info))
        datasets.append(
            {
                "id": "cyp3a4",
                "label": "CYP3A4 comparative ensemble · 5 structures",
                "short_label": "CYP3A4",
                "available": cyp_dir is not None,
                "kind": "genuine",
                "data_class": "genuine",
                "bundled": False,
                "description": (
                    "Authorized local genuine scientific data; never bundled with the application."
                ),
                "reason": reason,
            }
        )
        for bundle_dataset_id in sorted(self._bundles):
            info = self._bundles[bundle_dataset_id]
            if info.get("origin") != "builtin_demo":
                datasets.append(self._bundle_catalog_entry(bundle_dataset_id, info))
        return {"schema_version": SCHEMA_VERSION, "datasets": datasets}

    def _dataset_location(self, dataset_id: str) -> tuple[Path, dict[str, Any] | None]:
        if dataset_id == "synthetic":
            return self.synthetic_dir, None
        if dataset_id == "cyp3a4":
            directory = self._cyp3a4_dir()
            if directory is None:
                cyp_entry = next(
                    item for item in self.catalog()["datasets"] if item["id"] == "cyp3a4"
                )
                raise DatasetError(
                    cyp_entry["reason"], status=409,
                    code="genuine_data_not_configured",
                )
            return directory, None
        if dataset_id in self._bundles:
            bundle_directory = self._bundles[dataset_id]["directory"]
            try:
                metadata = self._verified_bundle(bundle_directory)
            except DatasetBundleError as exc:
                raise DatasetError(
                    f"Prepared dataset bundle verification failed: {exc}",
                    status=422, code="invalid_dataset_bundle",
                ) from exc
            manifest_path = Path(str(metadata["manifest_path"]))
            # Pins the manifest bytes this operation will parse to the verified digest.
            try:
                current = sha256_file(manifest_path)
            except OSError:
                current = None
            if current != metadata["manifest_sha256"]:
                raise DatasetError(
                    "Prepared dataset bundle verification failed: manifest.json changed "
                    "after verification; retry after writes stop.",
                    status=422, code="invalid_dataset_bundle",
                )
            return manifest_path.parent, metadata
        raise DatasetError(
            "Unknown dataset. Choose a bundled demonstration, open a prepared dataset bundle, "
            "or configure the genuine CYP3A4 dataset.",
            status=404, code="dataset_not_found",
        )

    @staticmethod
    def _manifest(directory: Path) -> dict[str, Any]:
        try:
            manifest = json.loads(read_text(directory / "manifest.json"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetError(f"Validated manifest could not be read: {exc}") from exc
        if not isinstance(manifest, dict):
            raise DatasetError("Dataset manifest must be a JSON object.")
        return manifest

    @staticmethod
    def _import_size(imported: Any) -> int:
        point_count = sum(len(profile.points) for profile in imported.raw_profiles.values())
        point_count += sum(len(profile.points) for profile in imported.transformed_profiles.values())
        serialized = json.dumps(
            [imported.ensemble, imported.qc_report, imported.physicochemistry_members],
            sort_keys=True, allow_nan=False,
        ).encode("utf-8")
        return len(serialized) + point_count * 512

    def _get_import(self, dataset_id: str, directory: Path, manifest: dict[str, Any],
                    manifest_sha256: str, *, reuse: bool,
                    allow_content_addressed_reuse: bool = False) -> tuple[Any, bool]:
        with self._context_lock:
            if reuse:
                found, cached = self._imports.get(dataset_id)
                if found and cached[0] == directory and cached[1] == manifest_sha256:
                    return cached[2], True
            imported = import_ensemble(
                directory / "manifest.json",
                allow_content_addressed_reuse=allow_content_addressed_reuse,
            )
            self._imports.put(
                dataset_id, (directory, manifest_sha256, imported), dataset_id=dataset_id,
                size=self._import_size(imported),
            )
            return imported, False

    @staticmethod
    def _verify_pc_sources(manifest: dict[str, Any], directory: Path) -> None:
        for member in manifest.get("members", []):
            extension = member.get("physicochemistry") if isinstance(member, dict) else None
            if not isinstance(extension, dict):
                continue
            for kind in ("primary_source", "layer_collection", "profile"):
                reference = extension.get(kind)
                if isinstance(reference, dict) and "path" in reference:
                    resolve_source(reference, directory, f"{member.get('member_id')}.{kind}")
            for reference in extension.get("crosscheck_sources", []):
                resolve_source(reference, directory, f"{member.get('member_id')}.crosscheck")

    @pins_reads
    def _physicochemistry_context(self, dataset_id: str) -> dict[str, Any]:
        directory, bundle_meta = self._dataset_location(dataset_id)
        manifest = self._manifest(directory)
        manifest_sha256 = (bundle_meta or {}).get("manifest_sha256") or sha256_file(directory / "manifest.json")
        content_key = self.physicochemistry.content_key(directory, manifest_sha256, manifest)
        imported, reused = self._get_import(
            dataset_id, directory, manifest, manifest_sha256,
            reuse=bundle_meta is not None,
            allow_content_addressed_reuse=bundle_meta is not None,
        )
        if reused and bundle_meta is None:
            self._verify_pc_sources(manifest, directory)
        cached_analysis = self._analysis_by_dataset.get(dataset_id)
        if cached_analysis and cached_analysis[0] == content_key:
            analysis = cached_analysis[1]
        else:
            analysis = build_comparative_analysis_from_import(imported)
            self._analysis_by_dataset[dataset_id] = (content_key, analysis)
        return {
            "dataset_id": dataset_id, "directory": directory, "manifest": manifest,
            "manifest_sha256": manifest_sha256, "content_key": content_key,
            "imported": imported, "analysis": analysis, "bundle_verified": bundle_meta is not None,
        }

    @pins_reads
    def load(
        self,
        dataset_id: str,
        *,
        absolute_tolerance: Any = None,
        relative_tolerance: Any = None,
    ) -> dict[str, Any]:
        absolute = _coerce_tolerance(
            absolute_tolerance, DEFAULT_ABSOLUTE_TOLERANCE, "absolute_tolerance"
        )
        relative = _coerce_tolerance(
            relative_tolerance, DEFAULT_RELATIVE_TOLERANCE, "relative_tolerance"
        )
        directory, bundle_meta = self._dataset_location(dataset_id)
        manifest_path = directory / "manifest.json"
        manifest = self._manifest(directory)
        manifest_sha256 = (bundle_meta or {}).get("manifest_sha256") or sha256_file(manifest_path)
        content_key = self.physicochemistry.content_key(directory, manifest_sha256, manifest)
        key = (dataset_id, content_key, absolute, relative)
        try:
            imported, _reused = self._get_import(
                dataset_id, directory, manifest, manifest_sha256,
                reuse=bundle_meta is not None,
                allow_content_addressed_reuse=bundle_meta is not None,
            )
            found, cached = self._cache.get(key)
            if found:
                return cached
            analysis = build_comparative_analysis_from_import(
                imported, absolute_tolerance=absolute, relative_tolerance=relative,
            )
        except Exception as exc:
            detail = _validation_detail(exc, directory)
            raise DatasetError(
                f"Core validation rejected {dataset_id}: {detail}. Check the authorized fixture "
                "directory and its SHA256-pinned files; no partial dataset was loaded."
            ) from exc
        self._validate_analysis(analysis)
        self._analysis_by_dataset[dataset_id] = (content_key, analysis)
        structures, structure_data, associations = self._deduplicate_structures(directory, analysis)
        self._structure_data[dataset_id] = structure_data
        self._structure_metadata[dataset_id] = {
            item["structure_id"]: item for item in structures
        }
        member_annotations = self._member_annotations(manifest_path)
        catalog_entry = next(
            (item for item in self.catalog()["datasets"] if item["id"] == dataset_id),
            None,
        )
        if dataset_id == "synthetic":
            dataset_kind = "synthetic"
        elif dataset_id == "cyp3a4":
            dataset_kind = "genuine"
        elif (self._bundles.get(dataset_id) or {}).get("origin") == "builtin_demo":
            dataset_kind = (self._bundles[dataset_id].get("demo_kind") or "demo")
        else:
            dataset_kind = "prepared"
        dataset_block: dict[str, Any] = {
            "id": dataset_id,
            "label": (
                (bundle_meta or {}).get("label")
                or (catalog_entry or {}).get("label")
                or dataset_id
            ),
            "kind": dataset_kind,
            "manifest_name": "manifest.json",
        }
        if catalog_entry and catalog_entry.get("description"):
            dataset_block["description"] = catalog_entry["description"]
        payload = {
            "dataset": dataset_block,
            "bundle": self._bundle_summary(bundle_meta) if bundle_meta is not None else None,
            "member_annotations": member_annotations,
            "analysis": analysis,
            "structures": structures,
            "structure_associations": associations,
            "physicochemistry": self.physicochemistry.descriptor({
                "dataset_id": dataset_id, "directory": directory, "manifest": manifest,
                "manifest_sha256": manifest_sha256, "content_key": content_key,
                "imported": imported, "analysis": analysis,
                "bundle_verified": bundle_meta is not None,
            }),
            "exports": {
                "documents": list(EXPORT_DOCUMENTS),
                "endpoint": f"/api/datasets/{dataset_id}/exports/{{filename}}",
                "note": (
                    "Bytes are generated for the currently selected tolerance using the "
                    "unchanged deterministic schema 1.1 core exporter."
                ),
            },
            "validation": {
                "schema_1_1_verified": True,
                "aligned_structure_sha256_verified": True,
                "shared_alignment_reference_verified": True,
                "unit_conversion_performed": False,
                "scientific_metrics_recalculated_by_gui": False,
                "unique_structure_representation_count": len(structures),
                "tunnel_member_count": len(analysis["members"]),
                "duplicate_aligned_representations_deduplicated": len(structures) < len(analysis["members"]),
                "structures_embedded_in_dataset_payload": False,
                "lazy_structure_endpoint": f"/api/datasets/{dataset_id}/structures/{{structure_id}}",
                "structure_formats": sorted({item["format"] for item in structures}),
                "dataset_bundle_verified": bundle_meta is not None,
            },
        }
        json.dumps(payload, allow_nan=False)
        self._cache.put(key, payload, dataset_id=dataset_id)
        return payload

    def _deduplicate_structures(
        self, directory: Path, analysis: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
        """Verify aligned structures once per identical representation and preserve tunnel links."""
        unique: dict[str, dict[str, Any]] = {}
        data_by_structure: dict[str, dict[str, Any]] = {}
        associations: dict[str, str] = {}
        used_ids: set[str] = set()
        for member in analysis["members"]:
            record = self._load_structure(directory, member, analysis)
            digest = record["sha256"]
            structure = unique.get(digest)
            if structure is None:
                base = (record["pdb_id"] or "structure").upper()
                candidate = base
                suffix = 2
                while candidate in used_ids:
                    candidate = f"{base}_{suffix}"
                    suffix += 1
                used_ids.add(candidate)
                structure = {
                    "structure_id": candidate,
                    "pdb_id": record["pdb_id"],
                    "pdb_ids": [record["pdb_id"]],
                    "chain_ids": [member["chain_id"]],
                    "domain_ids": [member["domain_id"]],
                    "tunnel_ids": [member["tunnel_id"]],
                    "filename": record["filename"],
                    "relative_path": record["relative_path"],
                    "sha256": digest,
                    "size_bytes": record["size_bytes"],
                    "format": record["format"],
                    "frame_reference_id": record["frame_reference_id"],
                }
                unique[digest] = structure
                data_by_structure[candidate] = record
            else:
                for field, value in (
                    ("pdb_ids", record["pdb_id"]),
                    ("chain_ids", member["chain_id"]),
                    ("domain_ids", member["domain_id"]),
                    ("tunnel_ids", member["tunnel_id"]),
                ):
                    if value not in structure[field]:
                        structure[field].append(value)
            associations[member["tunnel_id"]] = structure["structure_id"]
        structures = list(unique.values())
        for structure in structures:
            structure["pdb_ids"] = sorted(structure["pdb_ids"])
            structure["chain_ids"] = sorted(structure["chain_ids"])
            structure["domain_ids"] = sorted(structure["domain_ids"])
            structure["tunnel_count"] = len(structure["tunnel_ids"])
        return structures, data_by_structure, associations

    def get_structure(self, dataset_id: str, structure_id: str) -> dict[str, Any]:
        """Return one verified aligned PDB payload on demand (not embedded in dataset JSON)."""
        if dataset_id in self._bundles:
            self._dataset_location(dataset_id)  # verify before every bundled structure cache hit
        if dataset_id not in self._structure_metadata:
            self.load(dataset_id)
        metadata = self._structure_metadata.get(dataset_id, {}).get(structure_id)
        record = self._structure_data.get(dataset_id, {}).get(structure_id)
        if metadata is None or record is None:
            raise DatasetError(
                f"Unknown aligned structure {structure_id!r} for dataset {dataset_id}.",
                status=404,
                code="structure_not_found",
            )
        if record["sha256"] != metadata["sha256"]:
            raise DatasetError(
                f"Aligned structure hash changed for {structure_id}; reload the dataset.",
                status=409,
                code="structure_hash_changed",
            )
        return {**metadata, "data": record["data"], "format": record["format"]}

    def _pc_call(self, dataset_id: str, operation: Any) -> Any:
        try:
            return operation()
        except PhysicochemistryStoreError as exc:
            raise DatasetError(str(exc), status=exc.status, code=exc.code) from exc
        except DatasetError:
            raise
        except Exception as exc:
            detail = _validation_detail(exc, self.repo_root)
            raise DatasetError(
                f"Physicochemistry validation rejected {dataset_id}: {detail}. "
                "No stale or partial scientific values were served.",
                status=422, code="physicochemistry_invalid",
            ) from exc

    def physicochemistry_summary(self, dataset_id: str, member_id: str) -> dict[str, Any]:
        return self._pc_call(dataset_id, lambda: self.physicochemistry.summary(dataset_id, member_id))

    def physicochemistry_layers(self, dataset_id: str, member_id: str, property_name: str,
                                start: Any = 0, limit: Any = 500) -> dict[str, Any]:
        return self._pc_call(dataset_id, lambda: self.physicochemistry.layers(
            dataset_id, member_id, property_name, start, limit,
        ))

    def physicochemistry_scalar_field(self, dataset_id: str, member_id: str, field_id: str,
                                      view: str, start: Any = 0, limit: Any = 5000) -> dict[str, Any]:
        return self._pc_call(dataset_id, lambda: self.physicochemistry.scalar_field(
            dataset_id, member_id, field_id, view, start, limit,
        ))

    def export_physicochemistry_document(self, dataset_id: str, filename: str) -> tuple[bytes, str]:
        return self._pc_call(dataset_id, lambda: self.physicochemistry.export_document(dataset_id, filename))

    def physicochemistry_diagnostics(self, dataset_id: str) -> dict[str, Any]:
        self._pc_call(dataset_id, lambda: self._physicochemistry_context(dataset_id))
        return {
            "dataset_id": dataset_id, "physicochemistry": self.physicochemistry.diagnostics(),
            "geometry_cache": self._cache.diagnostics(), "import_cache": self._imports.diagnostics(),
            "bundle_verification_cache": self._bundle_verifications.diagnostics(),
            "verification_timings": dict(self._verification_timings),
        }

    def export_document(
        self,
        dataset_id: str,
        filename: str,
        *,
        absolute_tolerance: Any = None,
        relative_tolerance: Any = None,
    ) -> tuple[bytes, str]:
        """Render one deterministic core export document byte-identically for download."""
        if filename not in EXPORT_DOCUMENTS:
            raise DatasetError(
                "Unknown deterministic export document.",
                status=404,
                code="export_not_found",
            )
        payload = self.load(
            dataset_id,
            absolute_tolerance=absolute_tolerance,
            relative_tolerance=relative_tolerance,
        )
        analysis = payload["analysis"]
        if filename == "comparative_analysis.json":
            document = json.dumps(analysis, indent=2, sort_keys=True, allow_nan=False) + "\n"
        else:
            documents = comparative_csv_documents(analysis)
            if filename not in documents:
                raise DatasetError(
                    "Deterministic export document is unavailable.",
                    status=404,
                    code="export_not_found",
                )
            document = documents[filename]
        return document.encode("utf-8"), _EXPORT_MEDIA_TYPES[filename]

    @staticmethod
    def _validate_analysis(analysis: dict[str, Any]) -> None:
        if analysis.get("schema_version") != SCHEMA_VERSION:
            raise DatasetError(f"Expected comparative schema {SCHEMA_VERSION}; found {analysis.get('schema_version')!r}.")
        members = analysis.get("members")
        if not isinstance(members, list) or not members:
            raise DatasetError("The comparative export contains no tunnel members.")
        ids = [member.get("tunnel_id") for member in members]
        if any(not isinstance(value, str) or not value for value in ids) or len(ids) != len(set(ids)):
            raise DatasetError("Tunnel member identities must be non-empty and unique.")
        if ids != analysis.get("tunnel_order"):
            raise DatasetError("Member order does not match the comparative tunnel_order contract.")
        reference = analysis["alignment_reference"]
        for member in members:
            frame = member["provenance"]["aligned_profile_frame"]
            if frame.get("kind") != "reference" or frame.get("reference_id") != reference["reference_id"]:
                raise DatasetError(f"{member['tunnel_id']} is not in the declared shared alignment reference frame.")
            if frame.get("name") != reference["frame_name"]:
                raise DatasetError(f"{member['tunnel_id']} has an inconsistent aligned frame name.")
            if len(member.get("points", [])) != member.get("point_count"):
                raise DatasetError(f"{member['tunnel_id']} point_count does not match its exported points.")
        pairwise = analysis["pairwise_similarity"]
        size = len(members)
        matrix = pairwise.get("symmetric_distance_matrix", [])
        if pairwise.get("tunnel_order") != ids or len(matrix) != size or any(len(row) != size for row in matrix):
            raise DatasetError("Pairwise matrix dimensions or identities do not match tunnel_order.")
        for row in matrix:
            if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in row):
                raise DatasetError("Pairwise matrix contains a non-finite or non-numeric distance.")

    @staticmethod
    def _load_structure(directory: Path, member: dict[str, Any], analysis: dict[str, Any]) -> dict[str, Any]:
        source = member["provenance"]["sources"].get("aligned_structure")
        if not source:
            raise DatasetError(f"{member['tunnel_id']} has no final aligned-structure provenance.")
        relative = Path(source["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise DatasetError(f"Unsafe aligned-structure path for {member['tunnel_id']}: {source['path']}")
        root = directory.resolve()
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            raise DatasetError(f"Aligned structure for {member['tunnel_id']} is missing or outside the ensemble directory.")
        encoded = read_bytes(path)
        digest = hashlib.sha256(encoded).hexdigest()
        if digest != source["sha256"] or len(encoded) != source.get("size_bytes", len(encoded)):
            raise DatasetError(f"Aligned structure hash/size mismatch for {member['tunnel_id']}; reload the verified source package.")
        suffix = path.suffix.lower()
        if suffix in _MMCIF_SUFFIXES:
            structure_format = "mmcif"
        elif suffix == ".pdb":
            structure_format = "pdb"
        else:
            raise DatasetError(
                f"Aligned structure for {member['tunnel_id']} has an unsupported format "
                f"({path.suffix or 'no suffix'}); expected .pdb, .cif or .mmcif."
            )
        try:
            text = encoded.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DatasetError(
                f"Aligned structure for {member['tunnel_id']} is not UTF-8 text ({structure_format.upper()})."
            ) from exc
        if structure_format == "pdb":
            if "ATOM  " not in text and "HETATM" not in text:
                raise DatasetError(
                    f"Aligned structure for {member['tunnel_id']} contains no molecular coordinates."
                )
        else:
            try:
                atoms = read_mmcif_atoms_text(
                    text, context=f"aligned_structure:{member['tunnel_id']}"
                )
            except MMcifStructureError as exc:
                raise DatasetError(
                    f"Aligned structure for {member['tunnel_id']} is not a valid mmCIF "
                    f"_atom_site structure: {exc}"
                ) from exc
            if not atoms:
                raise DatasetError(
                    f"Aligned structure for {member['tunnel_id']} contains no molecular coordinates."
                )
        return {
            "tunnel_id": member["tunnel_id"],
            "pdb_id": member["pdb_id"],
            "filename": path.name,
            "relative_path": source["path"],
            "sha256": digest,
            "size_bytes": len(encoded),
            "format": structure_format,
            "frame_reference_id": analysis["alignment_reference"]["reference_id"],
            "data": text,
        }
