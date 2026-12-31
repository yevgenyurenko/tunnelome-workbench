"""Relocatable, fail-closed source-level physicochemistry bundles."""
from __future__ import annotations
import copy
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .dataset_bundle import (
    _copy_verified, _iter_pinned_sources, _preserve_origin_evidence,
    _safe_component, _slug,
)
from .fs_guard import is_link, walk_entries
from .physicochemistry_model import (
    SOURCE_BUNDLE_SCHEMA_VERSION, PhysicochemistryError, canonical_json_bytes, load_json,
    require_keys, sha256_file, write_json,
)
from .physicochemistry_source import build_source_analysis
from .verified_io import file_size, pins_reads, read_bytes

_DATASET_NAME = "source_dataset.json"
_ANALYSIS_NAME = "physicochemistry_source.json"
_INDEX_NAME = "source_bundle.json"
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_INDEX_KEYS = {
    "source_bundle_schema_version", "bundle_id", "dataset_id", "dataset_scope",
    "input_source_dataset_sha256", "source_dataset", "analysis", "verification", "files",
}
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL", *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _portable_path_violations(node: Any, pointer: str = "source_dataset") -> list[tuple[str, str]]:
    """Reject local paths on either POSIX or Windows, except declared selectors."""
    absolute = re.compile(r"^(?:[A-Za-z]:|[\\/]|~[\\/])")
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
    elif isinstance(node, str) and absolute.match(node.strip()):
        found.append((pointer, node))
    return found


def _portable_relative_path(declared: Any, context: str) -> PurePosixPath:
    if not isinstance(declared, str) or not declared or declared != declared.strip() or "\0" in declared:
        raise PhysicochemistryError(f"invalid portable bundle path at {context}: {declared!r}")
    if "\\" in declared:
        raise PhysicochemistryError(f"backslash is not portable in bundle path at {context}: {declared}")
    relative = PurePosixPath(declared)
    windows = PureWindowsPath(declared)
    if relative.is_absolute() or windows.drive or windows.root or relative.as_posix() != declared \
            or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise PhysicochemistryError(f"non-canonical/escaping bundle path at {context}: {declared}")
    for part in relative.parts:
        if part.endswith((" ", ".")) or any(ord(character) < 32 for character in part) \
                or any(character in '<>:"|?*' for character in part) \
                or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
            raise PhysicochemistryError(f"non-portable bundle path component at {context}: {part!r}")
    return relative


def _relative_source(root: Path, declared: str, context: str) -> Path:
    relative = _portable_relative_path(declared, context)
    candidate = root.joinpath(*relative.parts)
    current = root
    for part in relative.parts:
        current = current / part
        if is_link(current):
            raise PhysicochemistryError(
                f"bundle symlinks are forbidden (junctions included) at {context}: {declared}"
            )
    resolved = candidate.resolve()
    if root not in resolved.parents or not resolved.is_file():
        raise PhysicochemistryError(f"missing/escaping bundle source at {context}: {declared}")
    return resolved


def _actual_files(root: Path) -> dict[str, Path]:
    actual: dict[str, Path] = {}
    folded: set[str] = set()
    try:
        listing = list(walk_entries(root))
    except OSError as exc:
        raise PhysicochemistryError("bundle directory cannot be listed") from exc
    for path, linked in listing:
        if linked:
            raise PhysicochemistryError(
                f"bundle symlinks are forbidden (junctions included): {path.relative_to(root).as_posix()}"
            )
        if not path.is_file():
            if not path.is_dir():
                raise PhysicochemistryError(f"special bundle entries are forbidden: {path.name}")
            continue
        relative = path.relative_to(root).as_posix()
        _portable_relative_path(relative, "bundle inventory")
        if relative == _INDEX_NAME:
            continue
        folded_path = relative.casefold()
        if folded_path in folded:
            raise PhysicochemistryError(f"case-folded bundle path collision: {relative}")
        folded.add(folded_path)
        actual[relative] = path
    return actual


def _source_dataset(path: Path) -> dict[str, Any]:
    dataset = load_json(path)
    require_keys(dataset, {"source_dataset_schema_version", "dataset_id", "dataset_scope", "records"},
                 "source_dataset")
    if dataset["source_dataset_schema_version"] != "1.0" \
            or not isinstance(dataset["dataset_id"], str) or not dataset["dataset_id"] \
            or not isinstance(dataset["dataset_scope"], str) or not dataset["dataset_scope"] \
            or not isinstance(dataset["records"], list) or not dataset["records"]:
        raise PhysicochemistryError("unsupported, unidentified, or empty source dataset")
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
        _preserve_origin_evidence(reference, relative_by_key[key])
    violations = _portable_path_violations(bundled)
    if violations:
        pointer, value = violations[0]
        raise PhysicochemistryError(f"absolute local path remains at {pointer}: {value}")
    bundled_path = destination / _DATASET_NAME
    dataset_hash = write_json(bundled_path, bundled)
    analysis = build_source_analysis(bundled_path, allow_content_addressed_reuse=True)
    analysis_hash = write_json(destination / _ANALYSIS_NAME, analysis)
    files: list[dict[str, Any]] = []
    for relative, path in _actual_files(destination).items():
        files.append({"path": relative, "sha256": sha256_file(path), "size_bytes": path.stat().st_size})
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


@pins_reads
def verify_source_bundle(bundle_dir: str | Path) -> dict[str, Any]:
    bundle_path = Path(bundle_dir)
    if is_link(bundle_path):
        raise PhysicochemistryError("source bundle root must not be a symlink or junction")
    root = bundle_path.resolve()
    index_path = root / _INDEX_NAME
    if is_link(index_path) or not index_path.is_file():
        raise PhysicochemistryError("not a regular source bundle index: missing source_bundle.json")
    index = load_json(index_path)
    require_keys(index, _INDEX_KEYS, "source_bundle")
    if index["source_bundle_schema_version"] != SOURCE_BUNDLE_SCHEMA_VERSION:
        raise PhysicochemistryError("unsupported source bundle schema")
    if not isinstance(index["bundle_id"], str) or _slug(index["bundle_id"]) != index["bundle_id"]:
        raise PhysicochemistryError("source bundle ID must be a canonical slug")
    if not isinstance(index["input_source_dataset_sha256"], str) \
            or not _SHA256_RE.fullmatch(index["input_source_dataset_sha256"]):
        raise PhysicochemistryError("source bundle input dataset SHA256 is malformed")
    verification = require_keys(index["verification"], {"status", "counts"}, "source_bundle.verification")
    if verification["status"] != "pass" or not isinstance(verification["counts"], dict):
        raise PhysicochemistryError("source bundle verification declaration is invalid")

    actual = _actual_files(root)
    files = index["files"]
    if not isinstance(files, list) or not files:
        raise PhysicochemistryError("source bundle index lists no files")
    entries: dict[str, dict[str, Any]] = {}
    folded: set[str] = set()
    for entry in files:
        require_keys(entry, {"path", "sha256", "size_bytes"}, "source_bundle.files[*]")
        relative = entry["path"]
        _portable_relative_path(relative, "bundle index")
        if relative == _INDEX_NAME:
            raise PhysicochemistryError("source bundle index must not index itself")
        if relative in entries:
            raise PhysicochemistryError(f"duplicate bundle path: {relative}")
        folded_path = relative.casefold()
        if folded_path in folded:
            raise PhysicochemistryError(f"case-folded bundle index collision: {relative}")
        folded.add(folded_path)
        if not isinstance(entry["sha256"], str) or not _SHA256_RE.fullmatch(entry["sha256"]):
            raise PhysicochemistryError(f"malformed bundle SHA256: {relative}")
        size = entry["size_bytes"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise PhysicochemistryError(f"malformed bundle file size: {relative}")
        entries[relative] = entry
    if list(entries) != sorted(entries):
        raise PhysicochemistryError("source bundle file index must be sorted by portable path")
    if set(entries) != set(actual):
        missing = sorted(set(actual) - set(entries))
        unindexed = sorted(set(entries) - set(actual))
        raise PhysicochemistryError(
            f"source bundle inventory mismatch: unindexed files={missing}, missing indexed files={unindexed}"
        )
    for relative, entry in entries.items():
        resolved = _relative_source(root, relative, "bundle index")
        if sha256_file(resolved) != entry["sha256"]:
            raise PhysicochemistryError(f"bundle file hash mismatch: {relative}")
        if file_size(resolved) != entry["size_bytes"]:
            raise PhysicochemistryError(f"bundle file size mismatch: {relative}")
    if _DATASET_NAME not in entries or _ANALYSIS_NAME not in entries:
        raise PhysicochemistryError("source bundle must index dataset and analysis")
    dataset_path = root / _DATASET_NAME
    dataset = _source_dataset(dataset_path)
    if index["dataset_id"] != dataset["dataset_id"] or index["dataset_scope"] != dataset["dataset_scope"]:
        raise PhysicochemistryError("source bundle dataset identity differs from source_dataset.json")
    for key, required_path in (("source_dataset", _DATASET_NAME), ("analysis", _ANALYSIS_NAME)):
        reference = require_keys(index[key], {"path", "sha256", "size_bytes"}, f"source_bundle.{key}")
        if reference["path"] != required_path or entries.get(required_path) != reference:
            raise PhysicochemistryError(f"source bundle {key} reference differs from its mandatory index entry")

    violations = _portable_path_violations(dataset)
    if violations:
        pointer, value = violations[0]
        raise PhysicochemistryError(f"absolute path remains at {pointer}: {value}")
    for pointer, reference in _iter_pinned_sources(dataset):
        relative = reference["path"]
        entry = entries.get(relative)
        if entry is None:
            raise PhysicochemistryError(f"pinned source is not indexed at {pointer}: {relative}")
        if entry["sha256"] != reference["sha256"] \
                or ("size_bytes" in reference and entry["size_bytes"] != reference["size_bytes"]):
            raise PhysicochemistryError(f"pinned source and index pins differ at {pointer}")
        if "origin_path" in reference and reference["origin_path"] != relative:
            raise PhysicochemistryError(f"pinned origin path differs from portable path at {pointer}")
        origin_digest = reference.get("pre_bundle_origin_sha256")
        if origin_digest is not None and (
            not isinstance(origin_digest, str) or not _SHA256_RE.fullmatch(origin_digest)
        ):
            raise PhysicochemistryError(f"malformed pre-bundle origin digest at {pointer}")
        resolved = _relative_source(root, relative, pointer)
        if sha256_file(resolved) != reference["sha256"]:
            raise PhysicochemistryError(f"pinned source hash mismatch at {pointer}")
    analysis = build_source_analysis(dataset_path, allow_content_addressed_reuse=True)
    analysis_path = root / _ANALYSIS_NAME
    if canonical_json_bytes(analysis) != read_bytes(analysis_path):
        raise PhysicochemistryError("bundled analysis is stale or inconsistent with validated sources")
    if verification != {"status": "pass", "counts": analysis["counts"]}:
        raise PhysicochemistryError("source bundle verification counts differ from validated analysis")
    return {
        "bundle_dir": str(root), "bundle_id": index["bundle_id"],
        "dataset_id": index["dataset_id"], "dataset_scope": index["dataset_scope"],
        "source_dataset_sha256": sha256_file(dataset_path),
        "analysis_sha256": sha256_file(analysis_path),
        "file_count": len(entries), "status": "pass", "counts": analysis["counts"],
    }
