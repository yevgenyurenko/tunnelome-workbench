"""Fail-closed local datasets for the Tunnelome scientific workbench."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from tunnelome_core.comparative import SCHEMA_VERSION, build_comparative_analysis

EXTERNAL_FIXTURES_ENV = "TUNNELOME_EXTERNAL_FIXTURES_DIR"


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

    def __init__(self, repo_root: str | Path, external_root: str | Path | None = None):
        self.repo_root = Path(repo_root).resolve()
        configured = external_root or os.environ.get(EXTERNAL_FIXTURES_ENV)
        self.external_root = Path(configured).expanduser().resolve() if configured else None
        self.synthetic_dir = self.repo_root / "examples" / "synthetic_ensemble"
        self._cache: dict[str, dict[str, Any]] = {}

    def _cyp3a4_dir(self) -> Path | None:
        if self.external_root is None:
            return None
        nested = self.external_root / "examples" / "cyp3a4_ensemble"
        if (nested / "manifest.json").is_file():
            return nested
        if (self.external_root / "manifest.json").is_file():
            return self.external_root
        return None

    def catalog(self) -> dict[str, Any]:
        cyp_dir = self._cyp3a4_dir()
        if self.external_root is None:
            reason = (
                "Not configured. Genuine CYP3A4 fixtures are not bundled with the application. "
                "Windows: Start_Tunnelome_Workbench.bat --cyp3a4-root C:\\path\\to\\extracted_Task06_package  ·  "
                "Linux: ./start_tunnelome_workbench.sh --cyp3a4-root /path/to/authorized_fixtures  ·  "
                f"or set {EXTERNAL_FIXTURES_ENV}."
            )
        elif cyp_dir is None:
            reason = (
                "No examples/cyp3a4_ensemble/manifest.json found under the configured "
                "directory. Select the extracted Task 06 package root (the folder containing "
                "examples/cyp3a4_ensemble/manifest.json) with --cyp3a4-root or TUNNELOME_EXTERNAL_FIXTURES_ENV."
            )
        else:
            reason = "Authorized local manifest found; strict validation runs on load."
        return {
            "schema_version": SCHEMA_VERSION,
            "datasets": [
                {
                    "id": "synthetic",
                    "label": "Synthetic benchmark · 9SY1 / 9SY2",
                    "short_label": "Synthetic",
                    "available": self.synthetic_dir.joinpath("manifest.json").is_file(),
                    "kind": "synthetic",
                    "description": "Original non-biological, self-contained two-structure example.",
                    "reason": "Bundled and SHA256-pinned; no external data required.",
                },
                {
                    "id": "cyp3a4",
                    "label": "CYP3A4 comparative ensemble · 5 structures",
                    "short_label": "CYP3A4",
                    "available": cyp_dir is not None,
                    "kind": "genuine",
                    "description": "Authorized local genuine data; never bundled with the application.",
                    "reason": reason,
                },
            ],
        }

    def load(self, dataset_id: str) -> dict[str, Any]:
        if dataset_id in self._cache:
            return self._cache[dataset_id]
        if dataset_id == "synthetic":
            directory = self.synthetic_dir
        elif dataset_id == "cyp3a4":
            directory = self._cyp3a4_dir()
            if directory is None:
                raise DatasetError(
                    self.catalog()["datasets"][1]["reason"],
                    status=409,
                    code="genuine_data_not_configured",
                )
        else:
            raise DatasetError("Unknown dataset. Choose Synthetic or CYP3A4.", status=404, code="dataset_not_found")
        manifest = directory / "manifest.json"
        try:
            analysis = build_comparative_analysis(manifest)
        except Exception as exc:
            detail = _validation_detail(exc, directory)
            raise DatasetError(
                f"Core validation rejected {dataset_id}: {detail}. Check the authorized fixture "
                "directory and its SHA256-pinned files; no partial dataset was loaded."
            ) from exc
        self._validate_analysis(analysis)
        structures = [self._load_structure(directory, member, analysis) for member in analysis["members"]]
        payload = {
            "dataset": {
                "id": dataset_id,
                "label": next(item["label"] for item in self.catalog()["datasets"] if item["id"] == dataset_id),
                "kind": "synthetic" if dataset_id == "synthetic" else "genuine",
                "manifest_name": "manifest.json",
            },
            "analysis": analysis,
            "structures": structures,
            "validation": {
                "schema_1_1_verified": True,
                "aligned_structure_sha256_verified": True,
                "shared_alignment_reference_verified": True,
                "unit_conversion_performed": False,
                "scientific_metrics_recalculated_by_gui": False,
            },
        }
        json.dumps(payload, allow_nan=False)
        self._cache[dataset_id] = payload
        return payload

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
        encoded = path.read_bytes()
        digest = hashlib.sha256(encoded).hexdigest()
        if digest != source["sha256"] or len(encoded) != source.get("size_bytes", len(encoded)):
            raise DatasetError(f"Aligned structure hash/size mismatch for {member['tunnel_id']}; reload the verified source package.")
        try:
            text = encoded.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DatasetError(f"Aligned structure for {member['tunnel_id']} is not a text PDB file.") from exc
        if "ATOM  " not in text and "HETATM" not in text:
            raise DatasetError(f"Aligned structure for {member['tunnel_id']} contains no molecular coordinates.")
        return {
            "tunnel_id": member["tunnel_id"],
            "pdb_id": member["pdb_id"],
            "filename": path.name,
            "relative_path": source["path"],
            "sha256": digest,
            "size_bytes": len(encoded),
            "frame_reference_id": analysis["alignment_reference"]["reference_id"],
            "data": text,
        }
