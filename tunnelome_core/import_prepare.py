"""Standalone read-only import-preparation adapter (Task 09B-2A).

Reads existing MOLE / OverProt / MapSci / channel-sorter outputs without
modifying, resampling, converting or recomputing any scientific data, and
emits:

* a strict SHA256-pinned ensemble manifest (schema 1.1) consumable by
  :func:`tunnelome_core.ensemble.import_ensemble`;
* an explicit compatibility report enumerating every discovered tunnel/domain
  (compatible and incompatible, with blockers) - no silent drops.

Supported dataset kinds
-----------------------
``prepared-cyp``
    Prepared CYP3A4 MOLE/OverProt set layout (``P450``): ``pdb/``,
    ``pdb_overprot_aligned/``, ``overprot_out/{domain_info,cif_cealign,mapsci}``,
    ``mole_out/<pdb>/{pdb/profile,pdb/structure,pymol/complex.py}``.
``channel-sorter``
    channel_sorter run layout (e.g. GPCR P07700 run):
    ``tunnels/<domain>/{pdb/profile,pdb/structure}``,
    ``overprot/{mapsci,domain_info,cif_cealign}``,
    ``annotation/<pdb>.cif`` (+ rotation JSONs), ``cifs/<pdb><chain>_rot.cif``,
    class directories ``<class>/tunnel_<domain>_<n>.pdb``.

Explicit provenance rules: every input is SHA256-pinned; cross-chain MOLE
structure subsets require an explicit ``mole_structure_chain_id``; non-default
atom tolerances must be passed explicitly together with a documented
``--tolerance-basis``; ``independently_verified`` vs ``curated_attested``
status is decided only by the strict importer (genuine MOLEonline run exports
versus their absence), never inferred by this adapter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from .ensemble import (
    ASSOCIATION_POLICY_ALLOW_ATTESTED,
    ASSOCIATION_POLICY_REQUIRE_VERIFIED,
    REFERENCE_PREFIX,
    SCHEMA_VERSION,
    _serial_free_atom_identity,
    _structure_atoms,
    _verify_source,
)
from .mole import read_mole_profile
from .transform import read_overprot_rotation_json

ADAPTER_ID = "tunnelome_core.import_prepare"
DEFAULT_MANIFEST_NAME = "manifest.json"
DEFAULT_REPORT_NAME = "compatibility_report.json"
FRAME_NAME = "overprot_aligned"
DEFAULT_ATOM_RMS_TOLERANCE = 0.001
DEFAULT_ATOM_MAX_TOLERANCE = 0.0015
_TUNNEL_PROFILE_RE = re.compile(r"^tunnel_(\d+)\.pdb$")
_CLASS_MEMBER_RE = re.compile(r"^tunnel_(.+)_(\d+)\.pdb$")

_CHANNEL_SORTER_RESERVED_DIRS = {"tunnels", "overprot", "annotation", "cifs", "lists"}
_GPCR_CLASS_MEANINGS = {
    "s": "tunnel crosses the start polygon (channel_sorter README)",
    "e": "tunnel crosses the end polygon (channel_sorter README)",
    "b": "tunnel crosses both start and end polygons (channel_sorter README)",
    "NO": "tunnel crosses neither start nor end polygon (channel_sorter README)",
}


class ImportPreparationError(ValueError):
    """Raised when a dataset cannot be prepared unambiguously."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


_SOURCE_HASH_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}


def _source(path: Path) -> dict[str, Any]:
    """Build a manifest source object pinning ``path`` by SHA256.

    Hashes are memoised by (resolved path, mtime_ns, size) so shared dataset
    files (e.g. one aligned structure referenced by many tunnels) are not
    re-hashed for every member. The memo only spans one ``prepare_dataset`` run:
    stat metadata cannot prove that a file is unchanged.
    """
    resolved = path.resolve()
    stat = resolved.stat()
    key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    cached = _SOURCE_HASH_CACHE.get(key)
    if cached is None:
        cached = {
            "path": str(resolved),
            "origin_path": str(resolved),
            "sha256": _sha256(resolved),
        }
        _SOURCE_HASH_CACHE[key] = cached
    return dict(cached)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ImportPreparationError(f"{path}: cannot read JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ImportPreparationError(f"{path}: expected a JSON object")
    return payload


def _pdb_atom_chains(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("ATOM  "):
                chain = line[21].strip()
                counts[chain] = counts.get(chain, 0) + 1
    return counts


def _profile_summary(path: Path) -> dict[str, Any]:
    """Count HETATM records and record tunnel identifiers without conversion."""
    record_ids: set[int] = set()
    count = 0
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.startswith("HETATM"):
                continue
            count += 1
            try:
                record_ids.add(int(line[22:26]))
            except ValueError:
                record_ids.add(-1)
    return {"point_count": count, "record_tunnel_ids": sorted(record_ids)}


def _prepare_alignment_block(
    mapsci_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (manifest alignment block, report summary) for MapSci evidence."""
    files = {
        "member_list": mapsci_dir / "mapsci_input.txt",
        "alignment_log": mapsci_dir / "alignment.log",
        "alignment_pir": mapsci_dir / "alignment.pir",
        "alignment_matrix": mapsci_dir / "alignment.mat",
        "consensus": mapsci_dir / "consensus.cif",
    }
    missing = [str(path) for path in files.values() if not path.is_file()]
    if missing:
        raise ImportPreparationError(
            "missing MapSci alignment evidence files: " + ", ".join(missing)
        )
    sources = {key: _source(path) for key, path in files.items()}
    reference_id = REFERENCE_PREFIX + sources["alignment_matrix"]["sha256"]
    consensus_text = files["consensus"].read_text(encoding="utf-8-sig")
    consensus_block = next(
        (line.strip() for line in consensus_text.splitlines() if line.strip()), ""
    )
    if not consensus_block:
        raise ImportPreparationError(f"{files['consensus']}: empty consensus file")
    block = {"frame_name": FRAME_NAME, "reference_id": reference_id, "consensus_data_block": consensus_block, **sources}
    summary = {
        "reference_id": reference_id,
        "reference_derivation": "SHA256 of the actual OverProt MapSci alignment.mat",
        "frame_name": FRAME_NAME,
        "consensus_data_block": consensus_block,
        "sources": {
            key: {"path": value["path"], "sha256": value["sha256"]}
            for key, value in sources.items()
        },
    }
    return block, summary


def _structure_chain_counts(path: Path, cache: dict[Path, dict[str, int]]) -> dict[str, int]:
    key = path.resolve()
    if key in cache:
        return cache[key]
    if path.suffix.lower() in {".cif", ".mmcif"}:
        atoms = _structure_atoms(path, None, f"structure_chains:{path.name}")
        counts: dict[str, int] = {}
        for atom_key in atoms:
            chain = atom_key[2]
            counts[chain] = counts.get(chain, 0) + 1
    else:
        counts = _pdb_atom_chains(path)
    cache[key] = counts
    return counts


def measure_transform_residuals(
    structure_path: Path,
    aligned_path: Path,
    transform_path: Path,
    chain_id: str,
    domain_id: str,
    chain_count_cache: dict[Path, dict[str, int]] | None = None,
    *,
    serial_free: bool = False,
) -> dict[str, Any]:
    """Measure RMS/max deviation between R*p+t of original and aligned atoms.

    Read-only diagnostic used as tolerance evidence. It never accepts/rejects
    data and never modifies coordinates. ``serial_free=True`` matches atoms by
    serial-independent identity (used for declared cross-chain MOLE subsets,
    where the aligned PDB may renumber serials; e.g. genuine 7KVH chain B).
    """
    from .models import FrameIdentity

    transform = read_overprot_rotation_json(
        transform_path,
        source_frame=FrameIdentity.structure_frame("original", "measure", domain_id),
        target_frame=FrameIdentity.reference_frame(FRAME_NAME, "measure"),
    )
    original_all = _structure_atoms(structure_path, None, f"measure_original:{domain_id}")
    original_raw = {k: v for k, v in original_all.items() if k[2] == chain_id}
    aligned_raw = _structure_atoms(aligned_path, chain_id, f"measure_aligned:{domain_id}")

    ambiguous = 0

    def _index(atoms: dict[tuple[Any, ...], tuple[float, float, float]]):
        nonlocal ambiguous
        if not serial_free:
            return dict(atoms)
        indexed: dict[tuple[Any, ...], tuple[float, float, float]] = {}
        for key, coordinates in atoms.items():
            identity = _serial_free_atom_identity(key)
            if identity in indexed and indexed[identity] != coordinates:
                ambiguous += 1
                continue
            indexed[identity] = coordinates
        return indexed

    original = _index(original_raw)
    aligned = _index(aligned_raw)
    shared = sorted(set(original) & set(aligned))
    result: dict[str, Any] = {
        "domain_id": domain_id,
        "chain_id": chain_id,
        "original_atom_count": len(original_raw),
        "aligned_atom_count": len(aligned_raw),
        "shared_atom_keys": len(shared),
        "original_only_keys": len(set(original) - set(aligned)),
        "aligned_only_keys": len(set(aligned) - set(original)),
        "rms_residual_angstrom": None,
        "max_residual_angstrom": None,
        "residual_status": "ambiguous_identity" if ambiguous else "key_mismatch",
        "note": (
            "diagnostic only; authoritative transform verification is performed "
            "by tunnelome_core.ensemble.import_ensemble with manifest tolerances"
        ),
    }
    if serial_free:
        result["atom_identity_basis"] = (
            "serial-independent (model, chain, atom name, altloc, resname, "
            "resseq, insertion code) with exact coordinate comparison"
        )
        result["serial_preserving_matches"] = sum(
            1 for key in original_raw if key in aligned_raw
        )
    if (
        not ambiguous
        and shared
        and result["original_only_keys"] == 0
        and result["aligned_only_keys"] == 0
    ):
        total = 0.0
        maximum = 0.0
        for key in shared:
            expected = transform.apply_xyz(*original[key])
            actual = aligned[key]
            squared = sum((a - b) ** 2 for a, b in zip(expected, actual))
            total += squared
            if squared > maximum * maximum:
                maximum = squared ** 0.5
        result["rms_residual_angstrom"] = (total / len(shared)) ** 0.5
        result["max_residual_angstrom"] = maximum
        result["residual_status"] = "measured"
    return result


def _class_label_meaning(label: str) -> str | None:
    """Return a README-attested meaning only for unambiguous class labels.

    ``s`` is deliberately left without a meaning: channel_sorter uses it for
    the GPCR "start polygon" class and for the cytochrome "solvent" class, so a
    single label string cannot determine the family semantics.
    """
    if label in {"e", "b", "NO"}:
        return _GPCR_CLASS_MEANINGS[label]
    if re.fullmatch(r"[1-4][a-f]?", label):
        return f"channel_sorter cytochrome tunnel group {label}"
    return None


def _read_mapsci_texts(mapsci_dir: Path) -> dict[str, str]:
    names = {
        "member_list": "mapsci_input.txt",
        "alignment_log": "alignment.log",
        "alignment_pir": "alignment.pir",
        "alignment_matrix": "alignment.mat",
    }
    return {
        key: (mapsci_dir / name).read_text(encoding="utf-8-sig")
        for key, name in names.items()
    }


def _mapsci_membership_blockers(mapsci_texts: dict[str, str], domain_id: str) -> list[str]:
    """Mirror the importer's per-domain MapSci membership line checks."""
    expected = f"{domain_id}.pdb"
    missing: list[str] = []
    if not any(line.strip() == expected for line in mapsci_texts["member_list"].splitlines()):
        missing.append("member_list")
    if not any(
        expected in line and "length" in line
        for line in mapsci_texts["alignment_log"].splitlines()
    ):
        missing.append("alignment_log")
    if not any(
        line.strip() == f">P1;{expected}"
        for line in mapsci_texts["alignment_pir"].splitlines()
    ):
        missing.append("alignment_pir")
    matrix_found = False
    for line in mapsci_texts["alignment_matrix"].splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.split()[0] == expected:
            matrix_found = True
            break
    if not matrix_found:
        missing.append("alignment_matrix")
    if not missing:
        return []
    return [f"alignment_evidence_missing:{','.join(missing)}"]


def _scan_class_directories(
    run_dir: Path,
) -> tuple[dict[tuple[str, int], list[tuple[str, Path]]], list[str]]:
    """Index ``<class>/tunnel_<domain>_<n>.pdb`` classification evidence."""
    mapping: dict[tuple[str, int], list[tuple[str, Path]]] = {}
    class_dirs: list[str] = []
    for entry in sorted(run_dir.iterdir(), key=lambda path: path.name):
        if not entry.is_dir() or entry.name in _CHANNEL_SORTER_RESERVED_DIRS:
            continue
        found = False
        for path in sorted(entry.glob("tunnel_*_*.pdb"), key=lambda item: item.name):
            match = _CLASS_MEMBER_RE.match(path.name)
            if not match:
                continue
            domain = match.group(1)
            tunnel = int(match.group(2))
            mapping.setdefault((domain, tunnel), []).append((entry.name, path))
            found = True
        if found:
            class_dirs.append(entry.name)
    return mapping, class_dirs


def _preflight_tunnel(
    domain: dict[str, Any],
    tunnel: dict[str, Any],
    original_chains: dict[str, int],
    *,
    association_policy: str,
    tolerances: dict[str, float],
    cross_chain_cache: dict[tuple[str, ...], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Classify one tunnel candidate; returns manifest member + report record."""
    domain_id = domain["domain_id"]
    pdb_id = domain["pdb_id"]
    chain_id = domain["chain_id"]
    tunnel_id = tunnel["tunnel_id"]
    member_id = f"{domain_id}_tunnel_{tunnel_id}"
    blockers: list[str] = list(domain.get("domain_blockers", []))

    profile_path: Path = tunnel["profile_path"]
    structure_path: Path = tunnel["structure_path"]
    run_evidence_path: Path | None = tunnel.get("run_evidence_path")
    if not profile_path.is_file():
        blockers.append(f"missing_mole_profile:{profile_path}")
    if not structure_path.is_file():
        blockers.append(f"missing_mole_structure:{structure_path}")
    if run_evidence_path is not None and not run_evidence_path.is_file():
        blockers.append(f"missing_mole_run_evidence:{run_evidence_path}")

    profile_points: int | None = None
    if profile_path.is_file():
        summary = _profile_summary(profile_path)
        profile_points = summary["point_count"]
        expected_id = int(tunnel_id)
        if summary["record_tunnel_ids"] != [expected_id]:
            blockers.append(
                "profile_tunnel_id_mismatch:"
                f"expected={expected_id},observed={summary['record_tunnel_ids']}"
            )
        try:
            parsed = read_mole_profile(profile_path, layout="standard")
            if len(parsed) != summary["point_count"]:
                blockers.append("mole_profile_point_count_mismatch")
        except ValueError as exc:
            blockers.append(f"mole_profile_parse_error:{exc}")

    mole_chains: dict[str, int] | None = None
    mole_structure_chain_id: str | None = None
    if structure_path.is_file():
        mole_chains = _pdb_atom_chains(structure_path)
        if not mole_chains:
            blockers.append("mole_structure_empty")
        elif len(mole_chains) > 1:
            blockers.append(
                "mole_structure_multiple_chains_unsupported:"
                + ",".join(sorted(mole_chains))
            )
        else:
            observed_chain = next(iter(mole_chains))
            if observed_chain != chain_id:
                if observed_chain not in original_chains:
                    blockers.append(
                        f"mole_structure_chain_missing_in_structure:{observed_chain}"
                    )
                else:
                    mole_structure_chain_id = observed_chain

    cross_chain_coverage: dict[str, Any] | None = None
    if mole_structure_chain_id is not None:
        # Task 09B-3 (audit P2-1): the declared MOLE subset chain must be
        # covered by the verified rigid transform R*p+t against the aligned
        # structure; missing or inconsistent aligned-chain evidence blocks the
        # tunnel (fail-closed, no silent cross-chain trust).
        aligned_path = domain.get("aligned_path")
        transform_path = domain.get("transform_path")
        original_structure_path = domain.get("structure_path")
        if original_structure_path is None or not Path(original_structure_path).is_file():
            cross_chain_coverage = {
                "domain_id": domain_id,
                "chain_id": mole_structure_chain_id,
                "residual_status": "missing_original_structure",
                "shared_atom_keys": 0,
                "rms_residual_angstrom": None,
                "max_residual_angstrom": None,
            }
            blockers.append(
                "cross_chain_transform_coverage_missing_original_structure:"
                f"{mole_structure_chain_id}"
            )
        elif aligned_path is None or not Path(aligned_path).is_file():
            cross_chain_coverage = {
                "domain_id": domain_id,
                "chain_id": mole_structure_chain_id,
                "residual_status": "missing_aligned_structure",
                "shared_atom_keys": 0,
                "rms_residual_angstrom": None,
                "max_residual_angstrom": None,
            }
            blockers.append(
                "cross_chain_transform_coverage_missing_aligned_structure:"
                f"{mole_structure_chain_id}"
            )
        elif transform_path is None or not Path(transform_path).is_file():
            cross_chain_coverage = {
                "domain_id": domain_id,
                "chain_id": mole_structure_chain_id,
                "residual_status": "missing_transform",
                "shared_atom_keys": 0,
                "rms_residual_angstrom": None,
                "max_residual_angstrom": None,
            }
            blockers.append(
                "cross_chain_transform_coverage_missing_transform:"
                f"{mole_structure_chain_id}"
            )
        else:
            cache_key = (
                str(Path(original_structure_path).resolve()),
                str(Path(aligned_path).resolve()),
                str(Path(transform_path).resolve()),
                mole_structure_chain_id,
            )
            if cross_chain_cache is not None and cache_key in cross_chain_cache:
                cross_chain_coverage = dict(cross_chain_cache[cache_key])
            else:
                try:
                    cross_chain_coverage = measure_transform_residuals(
                        original_structure_path,
                        aligned_path,
                        transform_path,
                        mole_structure_chain_id,
                        f"{domain_id}:{mole_structure_chain_id}",
                        None,
                        serial_free=True,
                    )
                except (OSError, ValueError) as exc:
                    message = str(exc)
                    status = (
                        "missing_declared_chain_in_aligned_structure"
                        if "no ATOM records for chain" in message
                        else "error"
                    )
                    cross_chain_coverage = {
                        "domain_id": domain_id,
                        "chain_id": mole_structure_chain_id,
                        "residual_status": status,
                        "shared_atom_keys": 0,
                        "rms_residual_angstrom": None,
                        "max_residual_angstrom": None,
                        "error": message,
                    }
                if cross_chain_cache is not None:
                    cross_chain_cache[cache_key] = dict(cross_chain_coverage)
            coverage_status = cross_chain_coverage.get("residual_status")
            if coverage_status == "missing_declared_chain_in_aligned_structure":
                blockers.append(
                    "cross_chain_transform_coverage_missing_declared_chain:"
                    f"{mole_structure_chain_id}"
                )
            elif coverage_status != "measured":
                blockers.append(
                    "cross_chain_transform_coverage_unverifiable:"
                    f"{mole_structure_chain_id}:{coverage_status}"
                )
            else:
                coverage_rms = cross_chain_coverage["rms_residual_angstrom"]
                coverage_max = cross_chain_coverage["max_residual_angstrom"]
                if (
                    coverage_rms > tolerances["atom_rms_tolerance"]
                    or coverage_max > tolerances["atom_max_tolerance"]
                ):
                    blockers.append(
                        "cross_chain_transform_residual_exceeds_manifest_tolerance:"
                        f"chain={mole_structure_chain_id},"
                        f"rms={coverage_rms:.6f},max={coverage_max:.6f}"
                    )

    if run_evidence_path is None and association_policy == ASSOCIATION_POLICY_REQUIRE_VERIFIED:
        blockers.append("missing_mole_run_evidence_for_require_verified_policy")

    measurement = domain.get("transform_measurement")
    if measurement and measurement.get("residual_status") == "measured":
        rms = measurement["rms_residual_angstrom"]
        maximum = measurement["max_residual_angstrom"]
        if rms > tolerances["atom_rms_tolerance"] or maximum > tolerances["atom_max_tolerance"]:
            blockers.append(
                "transform_residual_exceeds_manifest_tolerance:"
                f"rms={rms:.6f},max={maximum:.6f}"
            )

    preflight_state = {
        "profile_points": profile_points,
        "mole_chains": mole_chains,
        "mole_structure_chain_id": mole_structure_chain_id,
        "cross_chain_coverage": cross_chain_coverage,
        "blockers": blockers,
    }
    return _build_member_and_record(
        domain, tunnel, preflight_state, member_id
    )


def _build_member_and_record(
    domain: dict[str, Any],
    tunnel: dict[str, Any],
    state: dict[str, Any],
    member_id: str,
) -> dict[str, Any]:
    profile_path: Path = tunnel["profile_path"]
    structure_path: Path = tunnel["structure_path"]
    run_evidence_path: Path | None = tunnel.get("run_evidence_path")
    blockers: list[str] = state["blockers"]
    sources: dict[str, dict[str, Any]] = {}
    for key, candidate in (
        ("structure", domain.get("structure_path")),
        ("aligned_structure", domain.get("aligned_path")),
        ("transform", domain.get("transform_path")),
        ("domain_metadata", domain.get("domain_metadata_path")),
    ):
        if candidate is not None and Path(candidate).is_file():
            sources[key] = _source(Path(candidate))
    if profile_path.is_file():
        sources["mole_profile"] = _source(profile_path)
    if structure_path.is_file():
        sources["mole_structure"] = _source(structure_path)
    if run_evidence_path is not None and run_evidence_path.is_file():
        sources["mole_run_evidence"] = _source(run_evidence_path)

    labels_manifest: list[dict[str, Any]] = []
    labels_report: list[dict[str, Any]] = []
    for label, label_path in tunnel.get("labels", []):
        if not label_path.is_file():
            blockers.append(f"missing_class_label_source:{label_path}")
            continue
        entry: dict[str, Any] = {
            "label": label,
            "scheme": "channel_sorter_class_directory",
            "source_kind": "channel_sorter_class_directory_member",
            "source": _source(label_path),
        }
        meaning = _class_label_meaning(label)
        if meaning is not None:
            entry["meaning"] = meaning
        labels_manifest.append(entry)
        labels_report.append({
            "label": label,
            "class_directory": label_path.parent.name,
            "source": str(label_path.resolve()),
            "sha256": entry["source"]["sha256"],
        })

    member: dict[str, Any] = {
        "member_id": member_id,
        "pdb_id": domain["pdb_id"],
        "chain_id": domain["chain_id"],
        "domain_id": domain["domain_id"],
        "tunnel_id": tunnel["tunnel_id"],
        **sources,
    }
    if state["mole_structure_chain_id"] is not None:
        member["mole_structure_chain_id"] = state["mole_structure_chain_id"]
    if labels_manifest:
        member["classification_labels"] = labels_manifest

    record: dict[str, Any] = {
        "member_id": member_id,
        "pdb_id": domain["pdb_id"],
        "chain_id": domain["chain_id"],
        "domain_id": domain["domain_id"],
        "tunnel_id": tunnel["tunnel_id"],
        "status": "compatible" if not blockers else "incompatible",
        "blockers": blockers,
        "profile_point_count": state["profile_points"],
        "mole_structure_chains": state["mole_chains"],
        "mole_structure_chain_id": state["mole_structure_chain_id"],
        "cross_chain_mole_structure": state["mole_structure_chain_id"] is not None,
        "run_evidence_present": bool(
            run_evidence_path is not None and run_evidence_path.is_file()
        ),
        "expected_association": (
            "independently_verified_possible"
            if run_evidence_path is not None and run_evidence_path.is_file()
            else "curated_attested_only"
        ),
        "labels": labels_report,
        "cross_chain_transform_coverage": state.get("cross_chain_coverage"),
        "pinned_source_count": len(sources),
    }
    return {"member": member, "record": record}


def _scan_profile_directory(profile_dir: Path) -> tuple[list[tuple[int, Path]], list[str]]:
    tunnels: list[tuple[int, Path]] = []
    excluded: list[str] = []
    for path in sorted(profile_dir.iterdir(), key=lambda item: item.name):
        if not path.is_file():
            continue
        match = _TUNNEL_PROFILE_RE.match(path.name)
        if match:
            tunnels.append((int(match.group(1)), path))
        else:
            excluded.append(path.name)
    tunnels.sort(key=lambda item: item[0])
    return tunnels, excluded


def _discover_prepared_cyp(root: Path) -> dict[str, Any]:
    pdb_dir = root / "pdb"
    aligned_dir = root / "pdb_overprot_aligned"
    overprot_root = root / "overprot_out"
    domain_info_dir = overprot_root / "domain_info"
    rotation_dir = overprot_root / "cif_cealign"
    mapsci_dir = overprot_root / "mapsci"
    mole_root = root / "mole_out"
    for required in (pdb_dir, aligned_dir, domain_info_dir, rotation_dir, mapsci_dir, mole_root):
        if not required.is_dir():
            raise ImportPreparationError(
                f"prepared-cyp dataset is missing required directory: {required}"
            )
    alignment_block, alignment_summary = _prepare_alignment_block(mapsci_dir)
    mapsci_texts = _read_mapsci_texts(mapsci_dir)
    metadata_entries = [
        (path, _read_json(path)) for path in sorted(domain_info_dir.glob("*.json"))
    ]
    domains: list[dict[str, Any]] = []
    chain_cache: dict[Path, dict[str, int]] = {}
    excluded_profile_files: dict[str, list[str]] = {}
    for pdb_path in sorted(pdb_dir.glob("*.pdb"), key=lambda path: path.name):
        pdb_id = pdb_path.stem.lower()
        mole_pdb_dir = mole_root / pdb_id
        profile_dir = mole_pdb_dir / "pdb" / "profile"
        structure_dir = mole_pdb_dir / "pdb" / "structure"
        run_evidence = mole_pdb_dir / "pymol" / "complex.py"
        run_evidence = run_evidence if run_evidence.is_file() else None
        tunnel_files: list[tuple[int, Path]] = []
        if profile_dir.is_dir():
            tunnel_files, excluded = _scan_profile_directory(profile_dir)
            if excluded:
                excluded_profile_files[pdb_id] = excluded
        matches = [
            (path, payload)
            for path, payload in metadata_entries
            if str(payload.get("pdb", "")).lower() == pdb_id
        ]
        candidates = matches if matches else [(None, {})]
        for metadata_path, metadata in candidates:
            domain_id = str(metadata.get("domain", "")).strip()
            chain_id = str(metadata.get("chain_id", "")).strip()
            blockers: list[str] = []
            if metadata_path is None:
                blockers.append("missing_overprot_domain_metadata")
                domain_id = f"{pdb_id}_missing_domain_metadata"
            else:
                if not domain_id or not chain_id:
                    blockers.append("invalid_domain_metadata")
                    domain_id = domain_id or f"{pdb_id}_invalid_domain_metadata"
                elif metadata_path.stem != domain_id:
                    blockers.append(f"domain_metadata_filename_mismatch:{metadata_path.name}")
                blockers.extend(_mapsci_membership_blockers(mapsci_texts, domain_id))
            if len(matches) > 1:
                blockers.append("multiple_overprot_domains_per_pdb_unsupported")
            aligned_path = aligned_dir / f"{pdb_path.stem}_overprot.pdb"
            transform_path = rotation_dir / f"{domain_id}-rotation.json"
            if not aligned_path.is_file():
                blockers.append(f"missing_aligned_structure:{aligned_path}")
            if not transform_path.is_file():
                blockers.append(f"missing_transform:{transform_path}")
            measurement: dict[str, Any] | None = None
            if (
                not blockers
                and aligned_path.is_file()
                and transform_path.is_file()
                and chain_id
            ):
                try:
                    measurement = measure_transform_residuals(
                        pdb_path, aligned_path, transform_path, chain_id, domain_id, chain_cache
                    )
                except (OSError, ValueError) as exc:
                    blockers.append(f"transform_measurement_error:{exc}")
                    measurement = {"residual_status": "error", "error": str(exc)}
            tunnels = [
                {
                    "tunnel_id": str(number),
                    "profile_path": profile_path,
                    "structure_path": structure_dir / f"tunnel_{number}.pdb",
                    "run_evidence_path": run_evidence,
                    "labels": [],
                }
                for number, profile_path in tunnel_files
            ]
            if not tunnel_files:
                blockers.append(f"no_tunnel_profiles:{profile_dir}")
            domains.append(
                {
                    "domain_id": domain_id,
                    "pdb_id": pdb_id,
                    "chain_id": chain_id or "?",
                    "domain_metadata_path": metadata_path,
                    "structure_path": pdb_path,
                    "aligned_path": aligned_path,
                    "transform_path": transform_path,
                    "domain_blockers": blockers,
                    "transform_measurement": measurement,
                    "tunnels": tunnels,
                }
            )
    return {
        "domains": domains,
        "alignment_block": alignment_block,
        "alignment_summary": alignment_summary,
        "excluded_profile_files": excluded_profile_files,
        "overprot_domains_without_tunnel_directory": [],
    }


def _discover_channel_sorter(run_dir: Path) -> dict[str, Any]:
    tunnels_root = run_dir / "tunnels"
    overprot_root = run_dir / "overprot"
    mapsci_dir = overprot_root / "mapsci"
    domain_info_dir = overprot_root / "domain_info"
    rotation_dir = overprot_root / "cif_cealign"
    annotation_dir = run_dir / "annotation"
    cifs_dir = run_dir / "cifs"
    for required in (tunnels_root, mapsci_dir, domain_info_dir, annotation_dir, cifs_dir):
        if not required.is_dir():
            raise ImportPreparationError(
                f"channel-sorter run is missing required directory: {required}"
            )
    alignment_block, alignment_summary = _prepare_alignment_block(mapsci_dir)
    mapsci_texts = _read_mapsci_texts(mapsci_dir)
    class_map, class_dirs = _scan_class_directories(run_dir)
    domain_info_index: dict[str, tuple[Path, dict[str, Any]]] = {}
    domain_info_files = sorted(domain_info_dir.glob("*.json"))
    for path in domain_info_files:
        payload = _read_json(path)
        domain_name = str(payload.get("domain", "")).strip()
        if not domain_name:
            continue
        if domain_name in domain_info_index:
            raise ImportPreparationError(
                f"duplicate overprot domain metadata for domain {domain_name!r}"
            )
        domain_info_index[domain_name] = (path, payload)
    domains: list[dict[str, Any]] = []
    chain_cache: dict[Path, dict[str, int]] = {}
    excluded_profile_files: dict[str, list[str]] = {}
    tunnel_dirs = sorted(
        (path for path in tunnels_root.iterdir() if path.is_dir()),
        key=lambda path: path.name,
    )
    for domain_path in tunnel_dirs:
        domain_id = domain_path.name
        blockers: list[str] = []
        indexed = domain_info_index.get(domain_id)
        if indexed is None:
            metadata_path: Path | None = None
            metadata: dict[str, Any] = {}
            blockers.append("missing_domain_metadata")
        else:
            metadata_path, metadata = indexed
        pdb_id = str(metadata.get("pdb", "")).lower()
        chain_id = str(metadata.get("chain_id", ""))
        if indexed is not None and (not pdb_id or not chain_id):
            blockers.append("invalid_domain_metadata")
        structure_path: Path | None = annotation_dir / f"{pdb_id}.cif" if pdb_id else None
        if structure_path is not None and not structure_path.is_file():
            blockers.append(f"missing_original_structure_cif:{structure_path}")
            structure_path = None
        aligned_path: Path | None = None
        if pdb_id and chain_id:
            aligned_candidates = [
                cifs_dir / f"{pdb_id}{chain_id}_rot.cif",
                cifs_dir / f"{pdb_id.upper()}{chain_id}_rot.cif",
            ]
            aligned_path = next(
                (path for path in aligned_candidates if path.is_file()),
                aligned_candidates[0],
            )
        if aligned_path is None:
            blockers.append("missing_aligned_structure_cif:no_chain_identity")
        elif not aligned_path.is_file():
            blockers.append(f"missing_aligned_structure_cif:{aligned_path}")
        transform_candidates = [
            rotation_dir / f"{domain_id}-rotation.json",
            annotation_dir / f"{domain_id}-rotation.json",
        ]
        transform_path = next(
            (path for path in transform_candidates if path.is_file()),
            transform_candidates[0],
        )
        if not transform_path.is_file():
            blockers.append(f"missing_rotation_json:{transform_path}")
        if indexed is not None:
            blockers.extend(_mapsci_membership_blockers(mapsci_texts, domain_id))
        profile_dir = domain_path / "pdb" / "profile"
        structure_dir = domain_path / "pdb" / "structure"
        run_evidence = domain_path / "pymol" / "complex.py"
        run_evidence = run_evidence if run_evidence.is_file() else None
        tunnels: list[dict[str, Any]] = []
        if profile_dir.is_dir():
            tunnel_files, excluded = _scan_profile_directory(profile_dir)
            if excluded:
                excluded_profile_files[domain_id] = excluded
            for number, profile_path in tunnel_files:
                tunnels.append(
                    {
                        "tunnel_id": str(number),
                        "profile_path": profile_path,
                        "structure_path": structure_dir / f"tunnel_{number}.pdb",
                        "run_evidence_path": run_evidence,
                        "labels": list(class_map.get((domain_id, number), [])),
                    }
                )
        else:
            blockers.append(f"missing_tunnel_profile_directory:{profile_dir}")
        measurement: dict[str, Any] | None = None
        if (
            indexed is not None
            and structure_path is not None
            and aligned_path is not None
            and aligned_path.is_file()
            and transform_path.is_file()
            and chain_id
        ):
            try:
                measurement = measure_transform_residuals(
                    structure_path, aligned_path, transform_path, chain_id, domain_id, chain_cache
                )
            except (OSError, ValueError) as exc:
                blockers.append(f"transform_measurement_error:{exc}")
                measurement = {"residual_status": "error", "error": str(exc)}
        domains.append(
            {
                "domain_id": domain_id,
                "pdb_id": pdb_id or "?",
                "chain_id": chain_id or "?",
                "domain_metadata_path": metadata_path,
                "structure_path": structure_path,
                "aligned_path": aligned_path,
                "transform_path": transform_path,
                "domain_blockers": blockers,
                "transform_measurement": measurement,
                "tunnels": tunnels,
            }
        )
    tunnel_domain_names = [path.name for path in tunnel_dirs]
    return {
        "domains": domains,
        "alignment_block": alignment_block,
        "alignment_summary": alignment_summary,
        "class_directories": class_dirs,
        "domain_info_file_count": len(domain_info_files),
        "overprot_domains_without_tunnel_directory": sorted(
            set(domain_info_index) - set(tunnel_domain_names)
        ),
        "excluded_profile_files": excluded_profile_files,
    }


DEFAULT_TOLERANCE_BASIS = (
    "alpha.3 CYP3A4 PDB convention: atom RMS 0.001 A / max 0.0015 A "
    "(Task 04F/05F); unchanged defaults - any deviation must be explicit"
)


def prepare_dataset(
    *,
    dataset_kind: str,
    root: str | Path,
    ensemble_id: str,
    protein: str,
    required_structure_text: str | None = None,
    association_policy: str = ASSOCIATION_POLICY_REQUIRE_VERIFIED,
    layout: str = "standard",
    omit_start: float = 1.0,
    start_boundary: str = "inclusive",
    atom_rms_tolerance: float = DEFAULT_ATOM_RMS_TOLERANCE,
    atom_max_tolerance: float = DEFAULT_ATOM_MAX_TOLERANCE,
    tolerance_basis: str = DEFAULT_TOLERANCE_BASIS,
    cross_member_max_rmsd: float = 2.0,
    cross_member_min_matched: int = 400,
    cross_member_note: str | None = None,
    include_pdbs: list[str] | None = None,
    include_domains: list[str] | None = None,
    include_tunnels: list[str] | None = None,
) -> dict[str, Any]:
    """Prepare a schema 1.1 manifest + compatibility report (read-only)."""
    _SOURCE_HASH_CACHE.clear()
    if association_policy not in {
        ASSOCIATION_POLICY_REQUIRE_VERIFIED,
        ASSOCIATION_POLICY_ALLOW_ATTESTED,
    }:
        raise ImportPreparationError(
            "association_policy must be 'require_verified' or 'allow_attested'"
        )
    if layout not in {"standard", "compact", "auto"}:
        raise ImportPreparationError("layout must be one of standard, compact, auto")
    if start_boundary not in {"inclusive", "exclusive"}:
        raise ImportPreparationError("start_boundary must be inclusive or exclusive")
    if omit_start < 0:
        raise ImportPreparationError("omit_start must be non-negative")
    if atom_rms_tolerance <= 0 or atom_max_tolerance <= 0:
        raise ImportPreparationError("atom tolerances must be positive")
    if cross_member_max_rmsd <= 0 or cross_member_min_matched <= 0:
        raise ImportPreparationError(
            "cross_member_max_rmsd and cross_member_min_matched must be positive"
        )
    if not tolerance_basis.strip():
        raise ImportPreparationError("tolerance_basis must be a non-empty string")
    non_default_tolerance_requested = (
        float(atom_rms_tolerance) != DEFAULT_ATOM_RMS_TOLERANCE
        or float(atom_max_tolerance) != DEFAULT_ATOM_MAX_TOLERANCE
    )
    if (
        non_default_tolerance_requested
        and tolerance_basis.strip() == DEFAULT_TOLERANCE_BASIS.strip()
    ):
        raise ImportPreparationError(
            "non-default atom tolerances require an explicit --tolerance-basis "
            "recording the measured selection-specific basis (audit P2-3)"
        )
    note = cross_member_note or (
        "Dataset-specific direct no-fit matched-C-alpha RMSD reference QC; "
        "values chosen explicitly for this preparation and recorded in the "
        "compatibility report (not a universal scientific threshold)."
    )
    root_path = Path(root)
    if dataset_kind == "prepared-cyp":
        discovery = _discover_prepared_cyp(root_path)
    elif dataset_kind == "channel-sorter":
        discovery = _discover_channel_sorter(root_path)
    else:
        raise ImportPreparationError(f"unknown dataset_kind {dataset_kind!r}")

    tolerances = {
        "atom_rms_tolerance": float(atom_rms_tolerance),
        "atom_max_tolerance": float(atom_max_tolerance),
    }
    original_chain_cache: dict[Path, dict[str, int]] = {}
    cross_chain_cache: dict[tuple[str, ...], dict[str, Any]] = {}
    member_specs: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    domain_reports: list[dict[str, Any]] = []
    for domain in discovery["domains"]:
        structure_path = domain.get("structure_path")
        original_chains: dict[str, int] = {}
        if structure_path is not None and Path(structure_path).is_file():
            try:
                original_chains = _structure_chain_counts(
                    Path(structure_path), original_chain_cache
                )
            except (OSError, ValueError) as exc:
                domain["domain_blockers"].append(f"structure_chain_scan_error:{exc}")
        for tunnel in domain["tunnels"]:
            outcome = _preflight_tunnel(
                domain,
                tunnel,
                original_chains,
                association_policy=association_policy,
                tolerances=tolerances,
                cross_chain_cache=cross_chain_cache,
            )
            member_specs.append(
                {
                    "domain_id": domain["domain_id"],
                    "pdb_id": domain["pdb_id"],
                    "member": outcome["member"],
                    "record": outcome["record"],
                }
            )
            records.append(outcome["record"])
        domain_reports.append(
            {
                "domain_id": domain["domain_id"],
                "pdb_id": domain["pdb_id"],
                "chain_id": domain["chain_id"],
                "tunnel_count": len(domain["tunnels"]),
                "domain_blockers": domain["domain_blockers"],
                "transform_measurement": domain.get("transform_measurement"),
            }
        )
    context = {
        "dataset_kind": dataset_kind,
        "root_path": root_path,
        "discovery": discovery,
        "ensemble_id": ensemble_id,
        "protein": protein,
        "required_structure_text": required_structure_text,
        "association_policy": association_policy,
        "layout": layout,
        "omit_start": float(omit_start),
        "start_boundary": start_boundary,
        "tolerances": tolerances,
        "tolerance_basis": tolerance_basis,
        "cross_member_max_rmsd": float(cross_member_max_rmsd),
        "cross_member_min_matched": int(cross_member_min_matched),
        "cross_member_note": note,
        "member_specs": member_specs,
        "records": records,
        "domain_reports": domain_reports,
        "include_pdbs": include_pdbs,
        "include_domains": include_domains,
        "include_tunnels": include_tunnels,
    }
    return _select_and_assemble(context)


def _select_and_assemble(context: dict[str, Any]) -> dict[str, Any]:
    records = context["records"]
    all_tokens: set[str] = set()
    all_domain_ids = {record["domain_id"] for record in records}
    all_pdb_ids = {record["pdb_id"] for record in records}
    for record in records:
        all_tokens.add(f"{record['domain_id']}:{record['tunnel_id']}")
        all_tokens.add(f"{record['pdb_id']}:{record['tunnel_id']}")
    include_pdbs_set = {value.lower() for value in (context["include_pdbs"] or [])}
    include_domains_set = set(context["include_domains"] or [])
    include_tunnels_set = set(context["include_tunnels"] or [])
    explicit_selection = bool(include_pdbs_set or include_domains_set or include_tunnels_set)
    for label, requested, available in (
        ("--include-pdbs", include_pdbs_set, all_pdb_ids),
        ("--include-domains", include_domains_set, all_domain_ids),
        ("--include-tunnels", include_tunnels_set, all_tokens),
    ):
        missing = sorted(requested - available)
        if missing:
            raise ImportPreparationError(f"{label} entries matched nothing: {missing}")
    selected_members: list[dict[str, Any]] = []
    selected_ids: list[str] = []
    for spec in context["member_specs"]:
        record = spec["record"]
        tokens = {
            f"{record['domain_id']}:{record['tunnel_id']}",
            f"{record['pdb_id']}:{record['tunnel_id']}",
        }
        if include_pdbs_set and record["pdb_id"] not in include_pdbs_set:
            continue
        if include_domains_set and record["domain_id"] not in include_domains_set:
            continue
        if include_tunnels_set and not (tokens & include_tunnels_set):
            continue
        if record["status"] != "compatible":
            if explicit_selection:
                raise ImportPreparationError(
                    "explicitly selected member is incompatible under the requested "
                    f"configuration: {record['member_id']}: {'; '.join(record['blockers'])}"
                )
            continue
        selected_members.append(spec["member"])
        selected_ids.append(record["member_id"])
    if not selected_members:
        raise ImportPreparationError("no compatible members selected for the manifest")
    selected_members.sort(
        key=lambda member: (
            member["pdb_id"],
            member["domain_id"],
            int(member["tunnel_id"]),
        )
    )
    selected_ids.sort()
    filters = {
        "include_pdbs": sorted(include_pdbs_set),
        "include_domains": sorted(include_domains_set),
        "include_tunnels": sorted(include_tunnels_set),
    }
    manifest, report = _build_manifest_and_report(
        context, selected_members, selected_ids, filters
    )
    return {"manifest": manifest, "report": report}


def _build_manifest_and_report(
    context: dict[str, Any],
    selected_members: list[dict[str, Any]],
    selected_ids: list[str],
    filters: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    discovery = context["discovery"]
    records = context["records"]
    domain_reports = context["domain_reports"]
    tolerances = context["tolerances"]
    analysis = {
        "layout": context["layout"],
        "omit_start": context["omit_start"],
        "start_boundary": context["start_boundary"],
        "atom_rms_tolerance": tolerances["atom_rms_tolerance"],
        "atom_max_tolerance": tolerances["atom_max_tolerance"],
        "cross_member_reference": {
            "method": "direct_no_fit_matched_ca_rmsd",
            "max_rmsd_angstrom": context["cross_member_max_rmsd"],
            "min_matched_residues": context["cross_member_min_matched"],
            "note": context["cross_member_note"],
        },
    }
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "ensemble_id": context["ensemble_id"],
        "protein": context["protein"],
        "association_policy": context["association_policy"],
        "alignment": discovery["alignment_block"],
        "analysis": analysis,
        "members": selected_members,
    }
    if context["required_structure_text"] is not None:
        manifest["required_structure_text"] = context["required_structure_text"]

    compatible = [record for record in records if record["status"] == "compatible"]
    incompatible = [record for record in records if record["status"] != "compatible"]
    blocker_counts: dict[str, int] = {}
    for record in incompatible:
        for blocker in record["blockers"]:
            code = blocker.split(":", 1)[0]
            blocker_counts[code] = blocker_counts.get(code, 0) + 1
    measurements = [
        domain_report["transform_measurement"]
        for domain_report in domain_reports
        if domain_report.get("transform_measurement")
    ]
    measured = [
        measurement
        for measurement in measurements
        if measurement.get("residual_status") == "measured"
    ]
    residual_rows = [
        {
            "domain_id": measurement.get("domain_id"),
            "chain_id": measurement.get("chain_id"),
            "residual_status": measurement.get("residual_status"),
            "shared_atom_keys": measurement.get("shared_atom_keys"),
            "rms_residual_angstrom": measurement.get("rms_residual_angstrom"),
            "max_residual_angstrom": measurement.get("max_residual_angstrom"),
        }
        for measurement in measurements
    ]
    max_rms = max((item["rms_residual_angstrom"] for item in measured), default=None)
    max_max = max((item["max_residual_angstrom"] for item in measured), default=None)
    labeled = [record for record in records if record["labels"]]
    non_default_tolerances = (
        tolerances["atom_rms_tolerance"] != DEFAULT_ATOM_RMS_TOLERANCE
        or tolerances["atom_max_tolerance"] != DEFAULT_ATOM_MAX_TOLERANCE
    )
    selected_id_set = set(selected_ids)
    selected_records = [
        record for record in records if record["member_id"] in selected_id_set
    ]
    selected_domains = {record["domain_id"] for record in selected_records}
    selection_measurements = [
        domain_report["transform_measurement"]
        for domain_report in domain_reports
        if domain_report["domain_id"] in selected_domains
        and domain_report.get("transform_measurement")
        and domain_report["transform_measurement"].get("residual_status") == "measured"
    ]
    selection_max_rms = max(
        (item["rms_residual_angstrom"] for item in selection_measurements), default=None
    )
    selection_max_max = max(
        (item["max_residual_angstrom"] for item in selection_measurements), default=None
    )
    selection_envelope_within = (
        None
        if selection_max_rms is None or selection_max_max is None
        else (
            selection_max_rms <= tolerances["atom_rms_tolerance"]
            and selection_max_max <= tolerances["atom_max_tolerance"]
        )
    )
    selection_digest = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "dataset_kind": context["dataset_kind"],
                "ensemble_id": context["ensemble_id"],
                "protein": context["protein"],
                "selected_member_ids": selected_ids,
                "atom_rms_tolerance": tolerances["atom_rms_tolerance"],
                "atom_max_tolerance": tolerances["atom_max_tolerance"],
                "cross_member_max_rmsd_angstrom": context["cross_member_max_rmsd"],
                "cross_member_min_matched_residues": context["cross_member_min_matched"],
                "layout": context["layout"],
                "omit_start": context["omit_start"],
                "start_boundary": context["start_boundary"],
            },
            sort_keys=True,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    cross_chain_rows = []
    for record in records:
        coverage = record.get("cross_chain_transform_coverage")
        if not coverage:
            continue
        cross_chain_rows.append(
            {
                "member_id": record["member_id"],
                "domain_id": record["domain_id"],
                "chain_id": coverage.get("chain_id"),
                "residual_status": coverage.get("residual_status"),
                "shared_atom_keys": coverage.get("shared_atom_keys"),
                "rms_residual_angstrom": coverage.get("rms_residual_angstrom"),
                "max_residual_angstrom": coverage.get("max_residual_angstrom"),
            }
        )
    selection_labeled = sum(1 for record in selected_records if record["labels"])
    selection_cross_chain = sum(
        1 for record in selected_records if record["cross_chain_mole_structure"]
    )
    notes = [
        "Adapter is read-only: no coordinates, source units, tunnel identifiers or labels are modified, resampled or unit-converted.",
        "Raw Cartesian coordinates, stored MOLE distances and radii remain in the unverified source units of the source payloads.",
        "MOLE tunnel numbers are run-local ordering identifiers, not biological tunnel identity.",
        "classification_labels are attested external labels pinned by SHA256; they are not independently verified or interpreted as biological tunnel equivalence by the Workbench.",
    ]
    if non_default_tolerances:
        notes.append(
            "Non-default atom tolerances were requested explicitly; basis: "
            + context["tolerance_basis"]
            + "; selection_digest="
            + selection_digest
            + " (re-measure and re-derive tolerances whenever the selected domain set changes)"
        )
    if context["association_policy"] == ASSOCIATION_POLICY_ALLOW_ATTESTED:
        notes.append(
            "association_policy=allow_attested: members without genuine MOLEonline "
            "run evidence import as curated_attested and carry warnings."
        )
    report: dict[str, Any] = {
        "task": "09B-2A",
        "adapter": ADAPTER_ID,
        "schema_version": SCHEMA_VERSION,
        "dataset_kind": context["dataset_kind"],
        "dataset_root": str(context["root_path"].resolve()),
        "ensemble_id": context["ensemble_id"],
        "protein": context["protein"],
        "alignment": discovery["alignment_summary"],
        "association_policy": context["association_policy"],
        "analysis_configuration": analysis,
        "tolerances": {
            "atom_rms_tolerance": tolerances["atom_rms_tolerance"],
            "atom_max_tolerance": tolerances["atom_max_tolerance"],
            "basis": context["tolerance_basis"],
            "non_default": non_default_tolerances,
            "basis_scope": "selection_specific",
            "selection_digest": selection_digest,
            "measured_selection_envelope": {
                "selected_member_count": len(selected_ids),
                "selected_domain_count": len(selected_domains),
                "measured_selected_domain_count": len(selection_measurements),
                "max_rms_residual_angstrom": selection_max_rms,
                "max_max_residual_angstrom": selection_max_max,
                "within_manifest_tolerances": selection_envelope_within,
                "note": (
                    "Measured R*p+t residuals for the selected domains only. "
                    "Atom tolerances and cross-member thresholds are dataset/selection-specific; "
                    "re-measure and re-derive them whenever the selected domain set changes."
                ),
            },
        },
        "inventory": {
            "scope": "dataset_wide_discovery",
            "scope_note": (
                "Counts cover every discovered tunnel in the dataset root, not only the "
                "selected manifest members; see selection_inventory for selection-level counts."
            ),
            "structure_count": len({record["pdb_id"] for record in records}),
            "domain_count": len({record["domain_id"] for record in records}),
            "tunnel_count": len(records),
            "compatible_member_count": len(compatible),
            "incompatible_member_count": len(incompatible),
            "blocker_counts": blocker_counts,
            "cross_chain_mole_structure_count": sum(
                1 for record in records if record["cross_chain_mole_structure"]
            ),
            "run_evidence_present_count": sum(
                1 for record in records if record["run_evidence_present"]
            ),
        },
        "classifications": {
            "class_directories": discovery.get("class_directories", []),
            "labeled_member_count": len(labeled),
            "unlabeled_member_count": len(records) - len(labeled),
        },
        "transform_residual_diagnostics": {
            "measured_domain_count": len(measured),
            "domain_count": len(domain_reports),
            "max_rms_residual_angstrom": max_rms,
            "max_max_residual_angstrom": max_max,
            "domains": residual_rows,
        },
        "cross_chain_transform_coverage": {
            "policy": (
                "The declared mole_structure_chain_id is covered by the verified domain "
                "rigid transform R*p+t against aligned-structure atoms of that declared "
                "chain; missing or inconsistent aligned-chain evidence is a blocker "
                "(audit P2-1, Task 09B-3)."
            ),
            "checked_tunnel_count": len(cross_chain_rows),
            "measured_count": sum(
                1 for row in cross_chain_rows if row["residual_status"] == "measured"
            ),
            "failed_count": sum(
                1 for row in cross_chain_rows if row["residual_status"] != "measured"
            ),
            "rows": cross_chain_rows,
        },
        "overprot_domains_without_tunnel_directory": discovery.get(
            "overprot_domains_without_tunnel_directory", []
        ),
        "excluded_profile_files": discovery.get("excluded_profile_files", {}),
        "selection": {
            "scope": "selected_manifest_members",
            "filters": filters,
            "selected_member_count": len(selected_ids),
            "selected_member_ids": selected_ids,
            "selected_structure_count": len(
                {record["pdb_id"] for record in selected_records}
            ),
            "selected_domain_count": len(selected_domains),
            "selected_labeled_member_count": selection_labeled,
            "selected_cross_chain_member_count": selection_cross_chain,
            "selected_expected_association": {
                "independently_verified_possible": sum(
                    1
                    for record in selected_records
                    if record["expected_association"] == "independently_verified_possible"
                ),
                "curated_attested_only": sum(
                    1
                    for record in selected_records
                    if record["expected_association"] == "curated_attested_only"
                ),
            },
            "selection_digest": selection_digest,
        },
        "selection_inventory": {
            "scope": "selected_manifest_members",
            "note": (
                "Selection-level counts for the emitted manifest. The inventory block above "
                "is dataset-wide discovery scope and may include unselected domains/tunnels."
            ),
            "structure_count": len({record["pdb_id"] for record in selected_records}),
            "domain_count": len(selected_domains),
            "tunnel_count": len(selected_ids),
            "labeled_member_count": selection_labeled,
            "cross_chain_mole_structure_count": selection_cross_chain,
        },
        "members": records,
        "incompatible": incompatible,
        "notes": notes,
    }
    return manifest, report


def write_preparation_result(
    result: dict[str, Any],
    output_dir: str | Path,
    *,
    manifest_name: str = DEFAULT_MANIFEST_NAME,
    report_name: str = DEFAULT_REPORT_NAME,
) -> dict[str, Any]:
    """Write manifest and compatibility report JSON; return written checksums."""
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = destination / manifest_name
    report_path = destination / report_name
    manifest_bytes = (
        json.dumps(result["manifest"], indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    report_bytes = (
        json.dumps(result["report"], indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    report_path.write_bytes(report_bytes)
    return {
        "manifest": {
            "path": str(manifest_path.resolve()),
            "sha256": _sha256(manifest_path),
            "bytes": len(manifest_bytes),
        },
        "report": {
            "path": str(report_path.resolve()),
            "sha256": _sha256(report_path),
            "bytes": len(report_bytes),
        },
        "selected_member_count": len(result["manifest"]["members"]),
    }


def _split_csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only import-preparation adapter: build a SHA256-pinned schema 1.1 "
            "ensemble manifest plus explicit compatibility report from existing "
            "MOLE / OverProt / MapSci / channel-sorter outputs."
        )
    )
    parser.add_argument(
        "--dataset-kind", choices=("prepared-cyp", "channel-sorter"), required=True
    )
    parser.add_argument(
        "--root",
        required=True,
        help="prepared-cyp dataset root or channel_sorter run directory",
    )
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--manifest-name", default=DEFAULT_MANIFEST_NAME)
    parser.add_argument("--report-name", default=DEFAULT_REPORT_NAME)
    parser.add_argument("--ensemble-id", required=True)
    parser.add_argument("--protein", required=True)
    parser.add_argument("--required-structure-text", default=None)
    parser.add_argument(
        "--association-policy",
        choices=(
            ASSOCIATION_POLICY_REQUIRE_VERIFIED,
            ASSOCIATION_POLICY_ALLOW_ATTESTED,
        ),
        default=ASSOCIATION_POLICY_REQUIRE_VERIFIED,
    )
    parser.add_argument("--layout", choices=("standard", "compact", "auto"), default="standard")
    parser.add_argument("--omit-start", type=float, default=1.0)
    parser.add_argument(
        "--start-boundary", choices=("inclusive", "exclusive"), default="inclusive"
    )
    parser.add_argument("--atom-rms-tolerance", type=float, default=DEFAULT_ATOM_RMS_TOLERANCE)
    parser.add_argument("--atom-max-tolerance", type=float, default=DEFAULT_ATOM_MAX_TOLERANCE)
    parser.add_argument("--tolerance-basis", default=DEFAULT_TOLERANCE_BASIS)
    parser.add_argument("--cross-member-max-rmsd", type=float, default=2.0)
    parser.add_argument("--cross-member-min-matched", type=int, default=400)
    parser.add_argument("--cross-member-note", default=None)
    parser.add_argument("--include-pdbs", default=None, help="comma-separated PDB IDs to keep")
    parser.add_argument(
        "--include-domains", default=None, help="comma-separated domain IDs to keep"
    )
    parser.add_argument(
        "--include-tunnels",
        default=None,
        help="comma-separated <domain_or_pdb>:<tunnel_id> entries to keep",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = prepare_dataset(
            dataset_kind=args.dataset_kind,
            root=args.root,
            ensemble_id=args.ensemble_id,
            protein=args.protein,
            required_structure_text=args.required_structure_text,
            association_policy=args.association_policy,
            layout=args.layout,
            omit_start=args.omit_start,
            start_boundary=args.start_boundary,
            atom_rms_tolerance=args.atom_rms_tolerance,
            atom_max_tolerance=args.atom_max_tolerance,
            tolerance_basis=args.tolerance_basis,
            cross_member_max_rmsd=args.cross_member_max_rmsd,
            cross_member_min_matched=args.cross_member_min_matched,
            cross_member_note=args.cross_member_note,
            include_pdbs=_split_csv(args.include_pdbs),
            include_domains=_split_csv(args.include_domains),
            include_tunnels=_split_csv(args.include_tunnels),
        )
        outputs = write_preparation_result(
            result,
            args.output_dir,
            manifest_name=args.manifest_name,
            report_name=args.report_name,
        )
    except (ImportPreparationError, OSError, ValueError) as exc:
        print(f"tunnelome-import-prepare: error: {exc}", file=sys.stderr)
        return 1
    summary = {
        "dataset_kind": args.dataset_kind,
        "ensemble_id": result["manifest"]["ensemble_id"],
        "selected_member_count": outputs["selected_member_count"],
        "compatible_member_count": result["report"]["inventory"]["compatible_member_count"],
        "incompatible_member_count": result["report"]["inventory"]["incompatible_member_count"],
        "outputs": outputs,
    }
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
