"""Relocatable, fail-closed source-level physicochemistry bundles."""
from __future__ import annotations
import copy
import re
from pathlib import Path
from typing import Any

from .dataset_bundle import _copy_verified, _iter_pinned_sources, _safe_component, _slug
from .physicochemistry_model import (
    SOURCE_BUNDLE_SCHEMA_VERSION, PhysicochemistryError, load_json, sha256_file, write_json,
)
from .physicochemistry_source import build_source_analysis

_DATASET_NAME = "source_dataset.json"
_ANALYSIS_NAME = "physicochemistry_source.json"
_INDEX_NAME = "source_bundle.json"


def _portable_path_violations(node: Any, pointer: str = "source_dataset") -> list[tuple[str, str]]:
    """Frozen absolute-path policy with only declared JSON/XPath selector exemptions."""
    absolute = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key in sorted(node):
            if pointer == "source_dataset.records[*].physicochemistry.source_semantics" and key == "source_selector":
                continue
            if pointer == "source_dataset.records[*].physicochemistry.config" and key == "source_pointer":
                continue
            found.extend(_portable_path_violations(node[key], f"{pointer}.{key}"))
    elif isinstance(node, list):
        for item in node:
            found.extend(_portable_path_violations(item, pointer + "[*]"))
    elif isinstance(node, str) and absolute.match(node.strip()) and not node.startswith("//"):
        found.append((pointer, node))
    return found


def _relative_source(root: Path, declared: str, context: str) -> Path:
    relative = Path(declared)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise PhysicochemistryError(f"unsafe bundle source path at {context}: {declared}")
    resolved = (root / relative).resolve()
    if root not in resolved.parents or not resolved.is_file():
        raise PhysicochemistryError(f"missing/escaping bundle source at {context}: {declared}")
    return resolved


def _source_dataset(path: Path) -> dict[str, Any]:
    dataset = load_json(path)
    if dataset.get("source_dataset_schema_version") != "1.0" or not dataset.get("records"):
        raise PhysicochemistryError("unsupported or empty source dataset")
    return dataset


def create_source_bundle(source_dataset_path: str | Path, output_dir: str | Path,
                         *, bundle_id: str | None = None) -> dict[str, Any]:
    source_path = Path(source_dataset_path).resolve()
    if not source_path.is_file():
        raise PhysicochemistryError(f"source dataset not found: {source_path}")
    source = _source_dataset(source_path)
    destination = Path(output_dir).resolve()
    if destination == source_path.parent:
        raise PhysicochemistryError("bundle output must differ from source dataset directory")
    if destination.exists() and any(destination.iterdir()):
        raise PhysicochemistryError("bundle output directory must be empty")
    destination.mkdir(parents=True, exist_ok=True)
    references = list(_iter_pinned_sources(source))
    if not references:
        raise PhysicochemistryError("source dataset contains no pinned sources")
    unique: dict[tuple[str, str], Path] = {}
    for pointer, reference in references:
        declared = reference["sha256"]
        candidate = Path(reference["path"]).expanduser()
        resolved = candidate if candidate.is_absolute() else source_path.parent / candidate
        if not resolved.is_file() or sha256_file(resolved) != declared:
            raise PhysicochemistryError(f"{pointer}: source hash/missing-file failure")
        unique.setdefault((declared, _safe_component(resolved.name)), resolved)
    relative_by_key: dict[tuple[str, str], str] = {}
    for key in sorted(unique):
        digest, name = key
        relative = f"sources/{digest[:2]}/{digest[:16]}/{name}"
        _copy_verified(unique[key], destination / relative, digest)
        relative_by_key[key] = relative

    bundled = copy.deepcopy(source)
    for _pointer, reference in _iter_pinned_sources(bundled):
        key = (reference["sha256"], _safe_component(Path(reference["path"]).name))
        reference["path"] = relative_by_key[key]
        if "origin_path" in reference:
            reference["origin_path"] = reference["path"]
    violations = _portable_path_violations(bundled)
    if violations:
        pointer, value = violations[0]
        raise PhysicochemistryError(f"absolute local path remains at {pointer}: {value}")
    bundled_path = destination / _DATASET_NAME
    dataset_hash = write_json(bundled_path, bundled)
    analysis = build_source_analysis(bundled_path, allow_content_addressed_reuse=True)
    analysis_hash = write_json(destination / _ANALYSIS_NAME, analysis)
    files: list[dict[str, Any]] = []
    for path in sorted(destination.rglob("*")):
        if not path.is_file() or path.name == _INDEX_NAME:
            continue
        files.append({"path": path.relative_to(destination).as_posix(),
                      "sha256": sha256_file(path), "size_bytes": path.stat().st_size})
    files.sort(key=lambda item: item["path"])
    index = {
        "source_bundle_schema_version": SOURCE_BUNDLE_SCHEMA_VERSION,
        "bundle_id": _slug(bundle_id or source["dataset_id"]),
        "dataset_id": source["dataset_id"], "dataset_scope": source["dataset_scope"],
        "input_source_dataset_sha256": sha256_file(source_path),
        "source_dataset": {"path": _DATASET_NAME, "sha256": dataset_hash,
                           "size_bytes": bundled_path.stat().st_size},
        "analysis": {"path": _ANALYSIS_NAME, "sha256": analysis_hash,
                     "size_bytes": (destination / _ANALYSIS_NAME).stat().st_size},
        "verification": {"status": "pass", "counts": analysis["counts"]}, "files": files,
    }
    index_hash = write_json(destination / _INDEX_NAME, index)
    return {"bundle_dir": str(destination), "bundle_id": index["bundle_id"],
            "source_bundle_index_sha256": index_hash, "file_count": len(files) + 1,
            "source_dataset_sha256": dataset_hash, "analysis_sha256": analysis_hash,
            "counts": analysis["counts"]}


def verify_source_bundle(bundle_dir: str | Path) -> dict[str, Any]:
    root = Path(bundle_dir).resolve()
    index_path = root / _INDEX_NAME
    if not index_path.is_file():
        raise PhysicochemistryError("not a source bundle: missing source_bundle.json")
    index = load_json(index_path)
    if index.get("source_bundle_schema_version") != SOURCE_BUNDLE_SCHEMA_VERSION:
        raise PhysicochemistryError("unsupported source bundle schema")
    files = index.get("files")
    if not isinstance(files, list) or not files:
        raise PhysicochemistryError("source bundle index lists no files")
    seen: set[str] = set()
    for entry in files:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) \
                or not isinstance(entry.get("sha256"), str):
            raise PhysicochemistryError("malformed source bundle file entry")
        relative = entry["path"]
        if relative in seen:
            raise PhysicochemistryError(f"duplicate bundle path: {relative}")
        seen.add(relative)
        resolved = _relative_source(root, relative, "bundle index")
        if sha256_file(resolved) != entry["sha256"]:
            raise PhysicochemistryError(f"bundle file hash mismatch: {relative}")
        if "size_bytes" in entry and resolved.stat().st_size != entry["size_bytes"]:
            raise PhysicochemistryError(f"bundle file size mismatch: {relative}")
    if _DATASET_NAME not in seen or _ANALYSIS_NAME not in seen:
        raise PhysicochemistryError("source bundle must index dataset and analysis")
    dataset_path = root / _DATASET_NAME
    dataset = _source_dataset(dataset_path)
    if index.get("source_dataset", {}).get("sha256") != sha256_file(dataset_path):
        raise PhysicochemistryError("source dataset index hash mismatch")
    if index.get("analysis", {}).get("sha256") != sha256_file(root / _ANALYSIS_NAME):
        raise PhysicochemistryError("source analysis index hash mismatch")
    violations = _portable_path_violations(dataset)
    if violations:
        pointer, value = violations[0]
        raise PhysicochemistryError(f"absolute path remains at {pointer}: {value}")
    for pointer, reference in _iter_pinned_sources(dataset):
        resolved = _relative_source(root, reference["path"], pointer)
        if sha256_file(resolved) != reference["sha256"]:
            raise PhysicochemistryError(f"pinned source hash mismatch at {pointer}")
    analysis = build_source_analysis(dataset_path, allow_content_addressed_reuse=True)
    from .physicochemistry_model import canonical_json_bytes
    if canonical_json_bytes(analysis) != (root / _ANALYSIS_NAME).read_bytes():
        raise PhysicochemistryError("bundled analysis is stale or inconsistent with validated sources")
    return {
        "bundle_dir": str(root), "bundle_id": index.get("bundle_id"),
        "dataset_id": index.get("dataset_id"), "dataset_scope": index.get("dataset_scope"),
        "source_dataset_sha256": sha256_file(dataset_path),
        "analysis_sha256": sha256_file(root / _ANALYSIS_NAME),
        "file_count": len(seen), "status": "pass", "counts": analysis["counts"],
    }
