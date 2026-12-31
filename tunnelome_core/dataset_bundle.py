"""Secure relocatable dataset bundling for the local Tunnelome workbench (Task 09B-3).

A prepared schema 1.1 import manifest normally pins the absolute paths of the
authorized local dataset it was prepared from. Such a manifest cannot be opened
on another machine (or through the GUI, which only accepts relative paths inside
the dataset directory). :func:`create_bundle` produces a self-contained,
relocatable bundle directory:

* every SHA256-pinned source referenced anywhere in the manifest is copied
  byte-for-byte into a content-addressed ``sources/<aa>/<sha16>_<name>`` layout;
* every pinned source ``path`` (and ``origin_path``) is rewritten to a relative
  POSIX path inside the bundle - no developer-specific absolute path remains;
* the bundled manifest is re-verified (hashes, sizes, no absolute path, no
  parent traversal) and optionally strict-imported for validation;
* ``bundle.json`` pins the bundle id, source manifest hash, every bundled file
  (path, SHA256, size) and the recorded preparation metadata.

No scientific data is altered: bytes are copied verbatim, coordinates, source
units, tunnel identifiers and classification labels remain unchanged.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterator
from .fs_guard import is_link, walk_entries
from .verified_io import file_size, pins_reads, read_bytes, read_text, sha256_path

BUNDLE_SCHEMA_VERSION = "1.0"
BUNDLE_INDEX_NAME = "bundle.json"
BUNDLE_MANIFEST_NAME = "manifest.json"
BUNDLE_SOURCES_DIR = "sources"
_HASH_WORKERS = min(8, os.cpu_count() or 1)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ABSOLUTE_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")


class DatasetBundleError(ValueError):
    """Raised when a dataset bundle cannot be created or verified safely."""


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    return sha256_path(path)


def _sha256_stream(path: Path) -> str:
    """Hash ``path`` from disk now, ignoring any pinned bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_component(value: str) -> str:
    cleaned = _UNSAFE_NAME_RE.sub("_", value.strip()).strip("._") or "source"
    return cleaned[:64]


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned[:64] or "dataset"


_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _portable_relative_path(declared: str) -> PurePosixPath:
    """Return a canonical cross-platform relative path or fail closed."""
    if not declared or declared != declared.strip() or "\0" in declared or "\\" in declared:
        raise DatasetBundleError(f"non-portable bundle path: {declared!r}")
    relative = PurePosixPath(declared)
    windows = PureWindowsPath(declared)
    if (
        relative.is_absolute() or windows.drive or windows.root
        or relative.as_posix() != declared or not relative.parts
        or any(part in {"", ".", ".."} for part in relative.parts)
    ):
        raise DatasetBundleError(f"unsafe non-canonical or escaping bundle path: {declared}")
    for part in relative.parts:
        if (
            part.endswith((" ", "."))
            or any(ord(character) < 32 for character in part)
            or any(character in '<>:"|?*' for character in part)
            or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED
        ):
            raise DatasetBundleError(f"non-portable bundle path component: {part!r}")
    return relative


def _walk(root: Path) -> Iterator[tuple[Path, bool]]:
    try:
        yield from walk_entries(root)
    except OSError as exc:
        raise DatasetBundleError("dataset bundle directory cannot be listed") from exc


def _actual_files(root: Path) -> dict[str, Path]:
    """Inventory regular payload files, excluding only bundle.json itself."""
    actual: dict[str, Path] = {}
    folded: set[str] = set()
    for path, linked in _walk(root):
        if linked:
            raise DatasetBundleError(
                f"bundle symlinks are forbidden (junctions included): {path.relative_to(root).as_posix()}"
            )
        if not path.is_file():
            if not path.is_dir():
                raise DatasetBundleError(f"special bundle entry is forbidden: {path.name}")
            continue
        relative = path.relative_to(root).as_posix()
        _portable_relative_path(relative)
        if relative == BUNDLE_INDEX_NAME:
            continue
        folded_path = relative.casefold()
        if folded_path in folded:
            raise DatasetBundleError(f"case-folded bundle path collision: {relative}")
        folded.add(folded_path)
        actual[relative] = path
    return actual


def bundle_generation(bundle_dir: str | Path) -> str:
    """Return the content generation of a bundle for verification reuse.

    The token is a SHA256 over every file's relative path, size and full SHA256,
    read from disk on each call. File times, inode identity and size alone are
    not trusted: on NTFS ``st_ctime_ns`` is the creation time on the supported
    Python versions, so a same-size rewrite with a restored mtime leaves all
    stat metadata unchanged. An equal token means the bytes now on disk are the
    bytes that were verified; it is not by itself an integrity verdict.
    """
    candidate = Path(bundle_dir).expanduser()
    # Checked before resolve(), which would replace a link with its target.
    if is_link(candidate):
        raise DatasetBundleError("dataset bundle root must not be a symlink or junction")
    root = candidate.resolve()
    index_path = root / BUNDLE_INDEX_NAME
    if is_link(index_path) or not index_path.is_file():
        raise DatasetBundleError(f"not a dataset bundle: missing {BUNDLE_INDEX_NAME}")
    actual = _actual_files(root)
    def describe(item: tuple[str, Path]) -> list[Any]:
        relative, path = item
        try:
            return [relative, path.stat().st_size, _sha256_stream(path)]
        except OSError as exc:
            raise DatasetBundleError(
                f"dataset bundle file cannot be read: {relative}"
            ) from exc

    # Opening many small files dominates on Windows; hashing them concurrently
    # changes neither the digests nor their order.
    with ThreadPoolExecutor(max_workers=_HASH_WORKERS) as pool:
        records = list(pool.map(describe, [(BUNDLE_INDEX_NAME, index_path), *sorted(actual.items())]))
    encoded = json.dumps(records, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return _sha256_bytes(encoded)


def _preserve_origin_evidence(source: dict[str, Any], portable_path: str) -> None:
    """Retain a hash of the exact pre-relocation origin without local paths."""
    original = str(source.get("origin_path", source["path"]))
    source.setdefault(
        "pre_bundle_origin_sha256",
        _sha256_bytes(original.encode("utf-8")),
    )
    source["path"] = portable_path
    if "origin_path" in source:
        source["origin_path"] = portable_path


def _is_pinned_source(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    path_value = node.get("path")
    sha_value = node.get("sha256")
    return (
        isinstance(path_value, str)
        and bool(path_value.strip())
        and isinstance(sha_value, str)
        and bool(_SHA256_RE.fullmatch(sha_value.strip().lower()))
    )


def _iter_pinned_sources(
    node: Any, pointer: str = "manifest"
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield every SHA256-pinned source object in a manifest tree."""
    if _is_pinned_source(node):
        yield pointer, node
        return
    if isinstance(node, dict):
        for key in sorted(node):
            yield from _iter_pinned_sources(node[key], f"{pointer}.{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _iter_pinned_sources(item, f"{pointer}[{index}]")


def _absolute_path_strings(
    node: Any, pointer: str = "manifest"
) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key in sorted(node):
            found.extend(_absolute_path_strings(node[key], f"{pointer}.{key}"))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found.extend(_absolute_path_strings(item, f"{pointer}[{index}]"))
    elif isinstance(node, str):
        value = node.strip()
        # This reviewed MOLE JSON Pointer is scientific syntax, not a local path.
        is_config_pointer = pointer.endswith(".physicochemistry.config.source_pointer") and value == "/Config"
        is_tunnel_pointer = pointer.endswith(".physicochemistry.source_semantics.source_selector") and (
            re.fullmatch(r"/Channels/Tunnels/[0-9]+", value) is not None
            or re.fullmatch(r"/Tunnels/Tunnel\[@Id='[1-9][0-9]*'\]", value) is not None
        )
        if not (is_config_pointer or is_tunnel_pointer) \
                and _ABSOLUTE_PATH_RE.match(value) and not value.startswith("//"):
            found.append((pointer, node))
    return found


def _read_manifest(manifest_path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = read_bytes(manifest_path)
    except OSError as exc:
        raise DatasetBundleError(f"cannot read manifest: {exc}") from exc
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetBundleError(f"manifest is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise DatasetBundleError("manifest must be a JSON object")
    if manifest.get("schema_version") != "1.1":
        raise DatasetBundleError(
            "unsupported manifest schema_version "
            f"{manifest.get('schema_version')!r}; expected '1.1'"
        )
    if not isinstance(manifest.get("members"), list) or not manifest["members"]:
        raise DatasetBundleError("manifest has no members to bundle")
    return manifest, raw


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def _copy_verified(source: Path, destination: Path, expected_sha256: str) -> int:
    """Copy bytes verbatim to ``destination`` and verify the copied SHA256."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    digest = hashlib.sha256()
    size = 0
    try:
        with source.open("rb") as reader, temporary.open("wb") as writer:
            for block in iter(lambda: reader.read(1024 * 1024), b""):
                digest.update(block)
                writer.write(block)
                size += len(block)
            writer.flush()
            os.fsync(writer.fileno())
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise DatasetBundleError(
                f"SHA256 mismatch while copying {source.name}: expected "
                f"{expected_sha256}, got {actual}"
            )
        temporary.replace(destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return size


def _extract_preparation(report: dict[str, Any]) -> dict[str, Any]:
    """Copy portable preparation metadata (no local paths) from a report."""
    preparation: dict[str, Any] = {}
    for key in ("dataset_kind", "protein", "association_policy"):
        value = report.get(key)
        if isinstance(value, str):
            preparation[key] = value
    tolerances = report.get("tolerances")
    if isinstance(tolerances, dict):
        preparation["tolerances"] = {
            key: tolerances.get(key)
            for key in (
                "atom_rms_tolerance",
                "atom_max_tolerance",
                "basis",
                "non_default",
                "basis_scope",
                "selection_digest",
                "measured_selection_envelope",
            )
            if key in tolerances
        }
    selection = report.get("selection")
    if isinstance(selection, dict):
        preparation["selection"] = {
            key: selection.get(key)
            for key in (
                "scope",
                "selected_member_count",
                "selected_structure_count",
                "selected_domain_count",
                "selected_labeled_member_count",
                "selected_cross_chain_member_count",
                "selection_digest",
            )
            if key in selection
        }
    coverage = report.get("cross_chain_transform_coverage")
    if isinstance(coverage, dict):
        preparation["cross_chain_transform_coverage"] = {
            key: coverage.get(key)
            for key in (
                "checked_tunnel_count",
                "measured_count",
                "failed_count",
            )
            if key in coverage
        }
    inventory = report.get("inventory")
    if isinstance(inventory, dict):
        preparation["dataset_inventory_summary"] = {
            key: inventory.get(key)
            for key in (
                "scope",
                "structure_count",
                "domain_count",
                "tunnel_count",
                "compatible_member_count",
                "incompatible_member_count",
            )
            if key in inventory
        }
    return preparation


def create_bundle(
    manifest_path: str | Path,
    output_dir: str | Path,
    *,
    bundle_id: str | None = None,
    label: str | None = None,
    description: str | None = None,
    report_path: str | Path | None = None,
    verify_import: bool = True,
    allow_rejected_import: bool = False,
) -> dict[str, Any]:
    """Create a self-contained, relocatable bundle from a schema 1.1 manifest.

    The source manifest is never modified. Every pinned source is copied
    byte-for-byte and re-verified; the bundled manifest contains only relative
    paths inside the bundle directory. Raises :class:`DatasetBundleError` on
    any missing/tampered source, leftover absolute path, or (unless allowed)
    a bundle that fails strict import validation.
    """
    source_manifest_path = Path(manifest_path).expanduser().resolve()
    if not source_manifest_path.is_file():
        raise DatasetBundleError(f"manifest not found: {source_manifest_path}")
    manifest_dir = source_manifest_path.parent
    manifest, source_raw = _read_manifest(source_manifest_path)
    destination = Path(output_dir).expanduser().resolve()
    if (
        destination == manifest_dir
        or destination in manifest_dir.parents
    ):
        raise DatasetBundleError(
            "output directory must not overlap or contain the source dataset"
        )
    if destination.exists():
        raise DatasetBundleError(
            "output directory must not already exist; refusing to overwrite or clean it"
        )
    destination.mkdir(parents=True)

    report: dict[str, Any] | None = None
    report_sha256: str | None = None
    if report_path is not None:
        report_file = Path(report_path).expanduser().resolve()
        if not report_file.is_file():
            raise DatasetBundleError(f"compatibility report not found: {report_file}")
        report_raw = report_file.read_bytes()
        report_sha256 = _sha256_bytes(report_raw)
        try:
            report = json.loads(report_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetBundleError(
                f"compatibility report is not valid JSON: {exc}"
            ) from exc
        if not isinstance(report, dict):
            raise DatasetBundleError("compatibility report must be a JSON object")
        if report.get("ensemble_id") != manifest.get("ensemble_id"):
            raise DatasetBundleError(
                "compatibility report ensemble_id does not match the manifest"
            )

    sources = list(_iter_pinned_sources(manifest))
    if not sources:
        raise DatasetBundleError("manifest contains no SHA256-pinned sources")
    digest_sources: dict[tuple[str, str], Path] = {}
    for pointer, source in sources:
        declared = source["sha256"].strip().lower()
        raw_path = Path(source["path"]).expanduser()
        resolved = raw_path if raw_path.is_absolute() else manifest_dir / raw_path
        if not resolved.is_file():
            raise DatasetBundleError(
                f"{pointer}: source file is missing or not a regular file: {source['path']}"
            )
        actual = _sha256_file(resolved)
        if actual != declared:
            raise DatasetBundleError(
                f"{pointer}: SHA256 mismatch for {source['path']}: "
                f"expected {declared}, got {actual}"
            )
        digest_sources.setdefault((actual, _safe_component(raw_path.name)), resolved)

    relative_by_source: dict[tuple[str, str], str] = {}
    total_source_bytes = 0
    for key in sorted(digest_sources):
        digest, name = key
        relative = f"{BUNDLE_SOURCES_DIR}/{digest[:2]}/{digest[:16]}/{name}"
        relative_by_source[key] = relative
        target = destination / Path(relative)
        if target.is_file() and _sha256_file(target) == digest:
            total_source_bytes += target.stat().st_size
            continue
        total_source_bytes += _copy_verified(digest_sources[key], target, digest)
    bundled = copy.deepcopy(manifest)
    for _pointer, source in _iter_pinned_sources(bundled):
        digest = source["sha256"].strip().lower()
        name = _safe_component(Path(source["path"]).name)
        relative = relative_by_source[(digest, name)]
        _preserve_origin_evidence(source, relative)
    remaining = _absolute_path_strings(bundled)
    if remaining:
        pointer, value = remaining[0]
        raise DatasetBundleError(
            f"bundled manifest still contains an absolute path at {pointer}: {value}"
        )
    manifest_bytes = (
        json.dumps(bundled, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    _atomic_write(destination / BUNDLE_MANIFEST_NAME, manifest_bytes)
    manifest_sha256 = _sha256_bytes(manifest_bytes)

    verification: dict[str, Any] = {"import_checked": False}
    if verify_import:
        from .ensemble import EnsembleImportError, import_ensemble

        try:
            imported = import_ensemble(
                destination / BUNDLE_MANIFEST_NAME,
                allow_content_addressed_reuse=True,
            )
            qc = imported.qc_report
            verification = {
                "import_checked": True,
                "import_status": qc.get("status"),
                "accepted_member_count": qc.get("accepted_member_count"),
                "rejected_input_count": qc.get("rejected_input_count"),
                "association_summary": qc.get("association_summary"),
                "cross_member_reference_status": (
                    qc.get("cross_member_reference") or {}
                ).get("status"),
            }
        except EnsembleImportError as exc:
            verification = {
                "import_checked": True,
                "import_status": "rejected",
                "error": str(exc),
                "rejected_input_count": len(
                    (exc.report or {}).get("rejected_inputs", [])
                ),
            }
            if not allow_rejected_import:
                raise DatasetBundleError(
                    "bundled manifest failed strict import validation: " + str(exc)
                ) from exc

    files: list[dict[str, Any]] = []
    for path in sorted(destination.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(destination).as_posix()
        if relative in {BUNDLE_INDEX_NAME, BUNDLE_MANIFEST_NAME}:
            continue
        if relative.endswith(".tmp"):
            continue
        files.append(
            {
                "path": relative,
                "sha256": _sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
        )
    files.append(
        {
            "path": BUNDLE_MANIFEST_NAME,
            "sha256": manifest_sha256,
            "size_bytes": len(manifest_bytes),
        }
    )
    files.sort(key=lambda item: item["path"])

    resolved_bundle_id = _slug(
        bundle_id or str(manifest.get("ensemble_id") or "dataset")
    )
    bundle_meta: dict[str, Any] = {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "bundle_id": resolved_bundle_id,
        "label": label or f"Prepared dataset · {manifest.get('ensemble_id')}",
        "description": description
        or (
            "Relocatable prepared dataset bundle with relative SHA256-pinned "
            "source paths; coordinates, source units and labels unchanged."
        ),
        "dataset_kind": (report or {}).get("dataset_kind"),
        "protein": manifest.get("protein"),
        "ensemble_id": manifest.get("ensemble_id"),
        "schema_version": manifest.get("schema_version"),
        "source_manifest_sha256": _sha256_bytes(source_raw),
        "source_report_sha256": report_sha256,
        "manifest": {
            "path": BUNDLE_MANIFEST_NAME,
            "sha256": manifest_sha256,
            "size_bytes": len(manifest_bytes),
        },
        "preparation": _extract_preparation(report) if report is not None else None,
        "verification": verification,
        "files": files,
        "notes": [
            "All pinned sources are stored byte-for-byte under sources/<aa>/<sha16>_<name>.",
            "The bundled manifest contains relative paths only; the bundle can be moved or copied.",
            "No coordinates, source units, tunnel identifiers or classification labels were modified.",
        ],
    }
    index_bytes = (
        json.dumps(bundle_meta, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    _atomic_write(destination / BUNDLE_INDEX_NAME, index_bytes)
    return {
        "bundle_dir": str(destination),
        "bundle_id": resolved_bundle_id,
        "manifest_sha256": manifest_sha256,
        "source_manifest_sha256": _sha256_bytes(source_raw),
        "bundle_index_sha256": _sha256_bytes(index_bytes),
        "file_count": len(files) + 1,
        "source_file_count": len(digest_sources),
        "total_source_bytes": total_source_bytes,
        "verification": verification,
    }


@pins_reads
def verify_bundle(bundle_dir: str | Path) -> dict[str, Any]:
    """Verify a dataset bundle index, every file hash and the bundled manifest.

    Fails closed on missing/tampered files, unsafe paths, leftover absolute
    paths, or manifest sources that escape the bundle directory. Returns a
    metadata summary safe to expose to the local GUI.
    """
    candidate = Path(bundle_dir).expanduser()
    # Checked before resolve(), which would replace a link with its target.
    if is_link(candidate):
        raise DatasetBundleError("dataset bundle root must not be a symlink or junction")
    root = candidate.resolve()
    index_path = root / BUNDLE_INDEX_NAME
    if is_link(index_path) or not index_path.is_file():
        raise DatasetBundleError(
            f"not a dataset bundle: missing {BUNDLE_INDEX_NAME} in {root}"
        )
    try:
        meta = json.loads(read_text(index_path))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetBundleError(f"cannot read {BUNDLE_INDEX_NAME}: {exc}") from exc
    if (
        not isinstance(meta, dict)
        or meta.get("bundle_schema_version") != BUNDLE_SCHEMA_VERSION
    ):
        raise DatasetBundleError("unsupported or malformed dataset bundle index")
    files = meta.get("files")
    if not isinstance(files, list) or not files:
        raise DatasetBundleError("dataset bundle index lists no files")
    actual_files = _actual_files(root)
    seen: set[str] = set()
    folded_seen: set[str] = set()
    # Index entries and manifest pins reference the same files. Verify every
    # distinct file once per call, while still checking every declared digest.
    verified_hashes: dict[Path, str] = {}

    def actual_hash(path: Path) -> str:
        if path not in verified_hashes:
            verified_hashes[path] = _sha256_file(path)
        return verified_hashes[path]

    total_bytes = 0
    for entry in files:
        if not isinstance(entry, dict):
            raise DatasetBundleError("malformed file entry in dataset bundle index")
        relative_raw = entry.get("path")
        digest = entry.get("sha256")
        if (
            not isinstance(relative_raw, str)
            or not isinstance(digest, str)
            or not _SHA256_RE.fullmatch(digest)
        ):
            raise DatasetBundleError("malformed file entry in dataset bundle index")
        relative = _portable_relative_path(relative_raw)
        normalized = relative.as_posix()
        if normalized == BUNDLE_INDEX_NAME:
            raise DatasetBundleError("dataset bundle index must not index itself")
        if normalized in seen:
            raise DatasetBundleError(
                f"duplicate path in dataset bundle index: {relative_raw}"
            )
        folded = normalized.casefold()
        if folded in folded_seen:
            raise DatasetBundleError(
                f"case-folded dataset bundle index collision: {relative_raw}"
            )
        seen.add(normalized)
        folded_seen.add(folded)
        resolved = (root / relative).resolve()
        if root not in resolved.parents:
            raise DatasetBundleError(
                f"dataset bundle file escapes the bundle directory: {relative_raw}"
            )
        if not resolved.is_file():
            raise DatasetBundleError(f"dataset bundle file is missing: {relative_raw}")
        actual = actual_hash(resolved)
        if actual != digest:
            raise DatasetBundleError(
                f"dataset bundle file hash mismatch for {relative_raw}: "
                f"expected {digest}, got {actual}"
            )
        declared_size = entry.get("size_bytes")
        actual_size = file_size(resolved)
        if declared_size is not None and declared_size != actual_size:
            raise DatasetBundleError(
                f"dataset bundle file size mismatch for {relative_raw}"
            )
        total_bytes += actual_size
    if seen != set(actual_files):
        unindexed = sorted(set(actual_files) - seen)
        missing = sorted(seen - set(actual_files))
        raise DatasetBundleError(
            "dataset bundle inventory mismatch: "
            f"unindexed files={unindexed}, missing indexed files={missing}"
        )
    manifest_entry = meta.get("manifest")
    if (
        not isinstance(manifest_entry, dict)
        or manifest_entry.get("path") != BUNDLE_MANIFEST_NAME
    ):
        raise DatasetBundleError("dataset bundle index does not pin manifest.json")
    if BUNDLE_MANIFEST_NAME not in seen:
        raise DatasetBundleError(
            "dataset bundle manifest is not listed in the file index"
        )
    manifest_path = root / BUNDLE_MANIFEST_NAME
    manifest_sha = actual_hash(manifest_path)
    if manifest_entry.get("sha256") != manifest_sha:
        raise DatasetBundleError(
            "dataset bundle manifest hash does not match the bundle index"
        )
    manifest, _raw = _read_manifest(manifest_path)
    remaining = _absolute_path_strings(manifest)
    if remaining:
        pointer, value = remaining[0]
        raise DatasetBundleError(
            f"dataset bundle manifest contains an absolute path at {pointer}: {value}"
        )
    for pointer, source in _iter_pinned_sources(manifest):
        declared_path = source["path"]
        relative = _portable_relative_path(declared_path)
        if declared_path not in seen:
            raise DatasetBundleError(
                f"dataset bundle manifest source is not indexed at {pointer}: {declared_path}"
            )
        if "origin_path" in source and source["origin_path"] != declared_path:
            raise DatasetBundleError(
                f"portable origin path differs from source path at {pointer}"
            )
        origin_digest = source.get("pre_bundle_origin_sha256")
        if origin_digest is not None and (
            not isinstance(origin_digest, str) or not _SHA256_RE.fullmatch(origin_digest)
        ):
            raise DatasetBundleError(f"malformed pre-bundle origin digest at {pointer}")
        resolved = (root / relative).resolve()
        if root not in resolved.parents or not resolved.is_file():
            raise DatasetBundleError(
                f"dataset bundle manifest source is missing at {pointer}: {declared_path}"
            )
        actual = actual_hash(resolved)
        if actual != source["sha256"].strip().lower():
            raise DatasetBundleError(
                f"dataset bundle manifest source hash mismatch at {pointer}: {declared_path}"
            )
    return {
        "bundle_dir": str(root),
        "bundle_id": meta.get("bundle_id"),
        "label": meta.get("label"),
        "description": meta.get("description"),
        "bundle_schema_version": meta.get("bundle_schema_version"),
        "manifest_path": str(manifest_path),
        "manifest_sha256": manifest_sha,
        "file_count": len(seen),
        "total_bytes": total_bytes,
        "preparation": meta.get("preparation"),
        "verification": meta.get("verification"),
        "source_manifest_sha256": meta.get("source_manifest_sha256"),
        "ensemble_id": manifest.get("ensemble_id"),
        "protein": manifest.get("protein"),
        "schema_version": manifest.get("schema_version"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Create or verify secure, relocatable Tunnelome dataset bundles "
            "(relative SHA256-pinned paths for the local GUI)."
        )
    )
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="bundle a prepared schema 1.1 manifest")
    create.add_argument("--manifest", required=True)
    create.add_argument("--output-dir", required=True)
    create.add_argument("--bundle-id", default=None)
    create.add_argument("--label", default=None)
    create.add_argument("--description", default=None)
    create.add_argument(
        "--report", default=None, help="optional compatibility_report.json"
    )
    create.add_argument("--skip-import-check", action="store_true")
    create.add_argument("--allow-rejected-import", action="store_true")
    verify = commands.add_parser("verify", help="verify an existing bundle directory")
    verify.add_argument("bundle_dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "create":
            result = create_bundle(
                args.manifest,
                args.output_dir,
                bundle_id=args.bundle_id,
                label=args.label,
                description=args.description,
                report_path=args.report,
                verify_import=not args.skip_import_check,
                allow_rejected_import=args.allow_rejected_import,
            )
        else:
            result = verify_bundle(args.bundle_dir)
    except (DatasetBundleError, OSError, ValueError) as exc:
        print(f"tunnelome-dataset-bundle: error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
