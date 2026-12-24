"""Independent source-level preparation and descriptive analysis."""
from __future__ import annotations
import copy
import hashlib
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from .physicochemistry import (
    assert_primary_consistency, compare_profile_to_pdb, crosscheck_layer_csv,
    crosscheck_summary_csv, mapping_for_member, materialize_collection,
    read_mole_json, read_mole_xml, validate_member_extension, verify_exception_xml,
    verify_gzip_pair,
)
from .physicochemistry_model import (
    PROPERTY_NAMES, SOURCE_DATASET_SCHEMA_VERSION, WEIGHTED_CONTINUOUS,
    PhysicochemistryError, canonical_json_bytes, load_json, payload_ref, require_keys,
    resolve_source, sha256_file, source_ref, validate_provenance, write_json,
)

_IDENTITY_KEYS = {"member_id", "pdb_id", "chain_id", "domain_id", "tunnel_id",
                  "structure_unit_id", "redundancy_group_id", "redundancy_provenance"}


def unassociated_provenance() -> dict[str, Any]:
    return {
        "representative_manifest": {
            "membership": "not_applicable", "manifest_id": None, "manifest_sha256": None,
            "profile_sha256_verified": None, "run_evidence_membership": "not_applicable",
        },
        "source_integrity": {
            "status": "verified", "primary_source_sha256_verified": True,
            "source_inventory_membership": "not_listed", "source_inventory_sha256": None,
        },
        "geometric_association": {
            "profile_pdb_check": {
                "status": "not_run", "point_count": None, "max_coordinate_delta_angstrom": None,
                "max_distance_delta_source_units": None, "max_radius_delta_source_units": None,
                "tolerance_basis": None, "missing_reason": "not_run",
            },
            "run_evidence_association": {"status": "not_assessed", "run_evidence_present": False},
        },
        "run_provenance": {"scope": "not_applicable", "run_id": None, "source_inventory_sha256": None},
    }


def _inventory_hash(entries: list[dict[str, Any]]) -> str:
    """Hash stable source identities and payload pins, never host paths."""
    unique = sorted({(entry["source_id"], entry["sha256"]) for entry in entries})
    payload = {
        "source_inventory_identity_version": "1.0",
        "sources": [{"source_id": source_id, "sha256": digest} for source_id, digest in unique],
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _identity(member: dict[str, Any]) -> dict[str, Any]:
    return {
        "member_id": member["member_id"], "pdb_id": member["pdb_id"].lower(),
        "chain_id": member["chain_id"],
        "mole_structure_chain_id": member.get("mole_structure_chain_id", member["chain_id"]),
        "domain_id": member["domain_id"],
        "tunnel_id": member["tunnel_id"], "structure_unit_id": f"pdb:{member['pdb_id'].lower()}",
        "redundancy_group_id": None, "redundancy_provenance": None,
    }


def _profile_path(member: dict[str, Any], base: Path) -> Path:
    return resolve_source(member["mole_profile"], base, f"{member['member_id']}.mole_profile")


def _primary_for_profile(profile: Path, source_format: str) -> Path:
    root = profile.parents[2]
    return root / ("xml/tunnels.xml" if source_format == "mole_xml" else "json/data.json")


def _crosschecks_for_profile(profile: Path, source_format: str) -> list[dict[str, Any]]:
    root = profile.parents[2]
    candidates = (
        [("summary_csv", root / "csv/tunnels.csv"),
         ("layer_physchem_csv", root / f"csv/{profile.stem}_physchem.csv")]
        if source_format == "mole_xml" else
        [("exception_xml", root / "xml/tunnels.xml"),
         ("compressed_json", root / "json/data.json.gz"),
         ("customized_config_xml", root / "customized.xml")]
    )
    return [source_ref(path, role=role) for role, path in candidates if path.is_file()]

def _provenance_for_member(member: dict[str, Any] | None, manifest: dict[str, Any] | None,
                           manifest_path: Path | None, inventory_hash: str, scope: str) -> dict[str, Any]:
    result = unassociated_provenance()
    representative = result["representative_manifest"]
    if manifest is not None and manifest_path is not None:
        representative.update(
            manifest_id=manifest["ensemble_id"], manifest_sha256=sha256_file(manifest_path),
            run_evidence_membership="present" if member and member.get("mole_run_evidence") else "absent",
        )
        if member is not None:
            resolve_source(member["mole_profile"], manifest_path.parent, "representative mole_profile")
            representative.update(membership="member", profile_sha256_verified=True)
        else:
            representative.update(membership="non_member", profile_sha256_verified=None)
    result["source_integrity"].update(source_inventory_membership="pinned", source_inventory_sha256=inventory_hash)
    result["run_provenance"].update(scope=scope, source_inventory_sha256=inventory_hash)
    if member is not None and manifest_path is not None:
        result["run_provenance"]["run_id"] = manifest["ensemble_id"]
    return result


def _write_normalized(extension: dict[str, Any], output_dir: Path, member_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", member_id):
        raise PhysicochemistryError(f"unsafe normalized member ID: {member_id!r}")
    result = dict(extension)
    for key, filename, count_key, role in (
        ("layer_collection", "layers.json", "layers", "normalized_member_layers"),
        ("profile", "profile.json", "points", "normalized_member_profile"),
    ):
        collection = extension[key]
        relative = Path("normalized") / member_id / filename
        destination = output_dir / relative
        write_json(destination, collection)
        result[key] = payload_ref(destination, declared_path=relative.as_posix(),
                                  item_count=len(collection[count_key]), role=role)
    return result


def _validate_crosschecks(extension: dict[str, Any], tunnel_id: str, base: Path,
                          seen: set[tuple[str, str]] | None = None,
                          identity: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    primary = resolve_source(extension["primary_source"], base, "primary_source")
    references = extension["crosscheck_sources"]

    def pinned_role(role: str) -> dict[str, Any] | None:
        matches = [reference for reference in references if reference.get("role") == role]
        if len(matches) > 1:
            raise PhysicochemistryError(f"ambiguous multiple pinned references for role {role}")
        return matches[0] if matches else None

    profile_reference = pinned_role("mole_profile")
    manifest_reference = pinned_role("representative_manifest")
    run_reference = pinned_role("mole_run_evidence")
    provenance = extension["provenance"]
    representative = provenance["representative_manifest"]
    geometric = provenance["geometric_association"]
    if geometric["profile_pdb_check"]["status"] == "passed" and profile_reference is None:
        raise PhysicochemistryError("passed profile/PDB check requires pinned mole_profile evidence")
    if representative["membership"] in {"member", "non_member"} and manifest_reference is None:
        raise PhysicochemistryError("representative membership requires pinned representative_manifest evidence")
    if representative["run_evidence_membership"] == "present" and run_reference is None:
        raise PhysicochemistryError("declared representative run evidence requires pinned mole_run_evidence")
    association = geometric["run_evidence_association"]
    if association["status"] == "independently_verified" and run_reference is None:
        raise PhysicochemistryError("independent run verification requires pinned mole_run_evidence")
    if association["run_evidence_present"] != (run_reference is not None):
        raise PhysicochemistryError("run-evidence presence declaration differs from pinned references")

    for reference in references:
        role = reference.get("role")
        path = resolve_source(reference, base, f"crosscheck {role}")
        marker = (role or "", str(path))
        if seen is not None and marker in seen and role in {"exception_xml", "compressed_json", "customized_config_xml"}:
            continue
        if seen is not None:
            seen.add(marker)
        if role == "mole_profile":
            measured = compare_profile_to_pdb(materialize_collection(extension, "profile", base), path)
            recorded = extension["provenance"]["geometric_association"]["profile_pdb_check"]
            if measured != recorded:
                raise PhysicochemistryError("recorded profile/PDB provenance differs from bundled evidence")
            results.append({"status": "passed", "role": role, "point_count": measured["point_count"]})
        elif role == "representative_manifest":
            if identity is None:
                raise PhysicochemistryError("representative manifest validation requires member identity")
            provenance = extension["provenance"]["representative_manifest"]
            if provenance["manifest_sha256"] != sha256_file(path):
                raise PhysicochemistryError("representative manifest hash differs from provenance")
            manifest = load_json(path)
            if manifest.get("schema_version") != "1.1" or not isinstance(manifest.get("members"), list):
                raise PhysicochemistryError("representative manifest has unsupported schema or members")
            if provenance["manifest_id"] != manifest.get("ensemble_id"):
                raise PhysicochemistryError("representative manifest ID differs from provenance")
            member_items = manifest["members"]
            member_ids = [item.get("member_id") for item in member_items if isinstance(item, dict)]
            if len(member_ids) != len(member_items) \
                    or any(not isinstance(item, str) or not item for item in member_ids) \
                    or len(set(member_ids)) != len(member_ids):
                raise PhysicochemistryError("representative manifest member IDs are missing or duplicated")
            members = {item["member_id"]: item for item in member_items}
            member = members.get(identity["member_id"])
            if provenance["membership"] == "member":
                if member is None or profile_reference is None \
                        or member["mole_profile"]["sha256"] != profile_reference["sha256"]:
                    raise PhysicochemistryError("representative member/profile pin is inconsistent")
                for key in ("pdb_id", "chain_id", "domain_id", "tunnel_id"):
                    actual = member.get(key)
                    expected_identity = identity[key]
                    if key == "pdb_id" and isinstance(actual, str):
                        actual = actual.lower()
                    if actual != expected_identity:
                        raise PhysicochemistryError(f"representative member identity differs for {key}")
                declared_run = member.get("mole_run_evidence")
                expected = "present" if declared_run else "absent"
                if provenance["run_evidence_membership"] != expected:
                    raise PhysicochemistryError("representative run-evidence membership is inconsistent")
                # Membership alone is insufficient: bind the exact representative
                # manifest pin to the actual crosschecked run-evidence payload.
                if expected == "present":
                    if not isinstance(declared_run, dict) or run_reference is None \
                            or declared_run.get("sha256") != run_reference.get("sha256"):
                        raise PhysicochemistryError(
                            "representative manifest run-evidence SHA256 differs from pinned run evidence"
                        )
                elif run_reference is not None:
                    raise PhysicochemistryError(
                        "run evidence is pinned although the representative manifest declares it absent"
                    )
            elif provenance["membership"] == "non_member" and member is not None:
                raise PhysicochemistryError("full-run-only record is present in representative manifest")
            results.append({"status": "passed", "role": role, "membership": provenance["membership"]})
        elif role == "mole_run_evidence":
            if identity is None or profile_reference is None:
                raise PhysicochemistryError("run-evidence validation requires identity and profile")
            member = {
                "member_id": identity["member_id"], "pdb_id": identity["pdb_id"],
                "tunnel_id": identity["tunnel_id"], "mole_run_evidence": reference,
                "mole_profile": profile_reference,
            }
            profile_path = resolve_source(profile_reference, base, "mole_profile")
            association = _verify_cyp_run(member, base / "source_dataset.json", profile_path)
            if extension["provenance"]["geometric_association"]["run_evidence_association"]["status"] != association["status"]:
                raise PhysicochemistryError("recorded run-evidence association differs from bundled evidence")
            results.append({"status": "passed", "role": role})
        elif role == "summary_csv":
            results.append(crosscheck_summary_csv(extension, path, tunnel_id))
        elif role == "layer_physchem_csv":
            inline = dict(extension)
            inline["layer_collection"] = materialize_collection(extension, "layer_collection", base)
            results.append(crosscheck_layer_csv(inline, path))
        elif role == "exception_xml":
            verify_exception_xml(path)
            results.append({"status": "passed", "role": role})
        elif role == "compressed_json":
            verify_gzip_pair(primary, path)
            results.append({"status": "passed", "role": role, "byte_identical": True})
        elif role == "customized_config_xml":
            results.append({"status": "passed", "role": role, "integrity_only": True})
        else:
            raise PhysicochemistryError(f"unreviewed crosscheck role: {role!r}")
    return results

def _prepare_output(output_dir: Path) -> None:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise PhysicochemistryError(f"output directory must be empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)


def _verify_cyp_run(member: dict[str, Any], manifest_path: Path, profile: Path) -> dict[str, Any]:
    from .ensemble import _verify_mole_run_association, _verify_source
    from .mole import read_mole_profile
    if not member.get("mole_run_evidence"):
        raise PhysicochemistryError(f"CYP member {member['member_id']} lacks genuine run evidence")
    verified = _verify_source(member["mole_run_evidence"], manifest_path.parent,
                              f"{member['member_id']}.mole_run_evidence")
    raw = read_mole_profile(profile, layout="standard")
    association = _verify_mole_run_association(
        verified, member["pdb_id"], member["tunnel_id"], raw, member["member_id"]
    )
    return {"status": "independently_verified", "run_evidence_present": True}


def prepare_cyp3a4_source_dataset(manifest_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    manifest_file = Path(manifest_path).resolve()
    manifest = load_json(manifest_file)
    if manifest.get("schema_version") != "1.1" or not isinstance(manifest.get("members"), list) or not manifest["members"]:
        raise PhysicochemistryError("CYP source preparation requires a schema 1.1 nonempty manifest")
    output = Path(output_dir).resolve()
    _prepare_output(output)
    base = manifest_file.parent
    members = sorted(manifest["members"], key=lambda item: item["member_id"])
    primaries = {member["member_id"]: _primary_for_profile(_profile_path(member, base), "mole_xml") for member in members}
    inventory = _inventory_hash([
        {"source_id": f"{member_id}:mole_xml_primary", "sha256": sha256_file(path)}
        for member_id, path in sorted(primaries.items())
    ])
    records: list[dict[str, Any]] = []
    for member in members:
        identity = _identity(member)
        profile = primaries[member["member_id"]]
        pdb_profile = _profile_path(member, base)
        provenance = _provenance_for_member(member, manifest, manifest_file, inventory, "full_run_and_manifest")
        crosschecks = _crosschecks_for_profile(pdb_profile, "mole_xml")
        crosschecks.extend([
            source_ref(pdb_profile, role="mole_profile"),
            source_ref(manifest_file, role="representative_manifest"),
        ])
        if member.get("mole_run_evidence"):
            run_path = resolve_source(member["mole_run_evidence"], base, "mole_run_evidence")
            crosschecks.append(source_ref(run_path, role="mole_run_evidence"))
        extension = read_mole_xml(profile, member["tunnel_id"], provenance, crosscheck_sources=crosschecks)
        provenance["geometric_association"]["profile_pdb_check"] = compare_profile_to_pdb(extension["profile"], pdb_profile)
        provenance["geometric_association"]["run_evidence_association"] = _verify_cyp_run(member, manifest_file, pdb_profile)
        validate_provenance(provenance)
        _validate_crosschecks(extension, member["tunnel_id"], output, identity=identity)
        normalized = _write_normalized(extension, output, member["member_id"])
        validate_member_extension(normalized, output)
        assert_primary_consistency(normalized, member["tunnel_id"], output)
        records.append({"identity": identity, "physicochemistry": normalized})
    dataset = {
        "source_dataset_schema_version": SOURCE_DATASET_SCHEMA_VERSION,
        "dataset_id": manifest["ensemble_id"], "dataset_scope": "cyp3a4_prepared_full",
        "records": records,
    }
    write_json(output / "source_dataset.json", dataset)
    return dataset


def prepare_ensemble_extension(manifest_path: str | Path, output_dir: str | Path) -> Path:
    """Attach optional extensions without changing outer schema or geometry fields."""
    dataset = prepare_cyp3a4_source_dataset(manifest_path, output_dir)
    source = Path(manifest_path).resolve()
    manifest = load_json(source)
    by_id = {record["identity"]["member_id"]: record["physicochemistry"] for record in dataset["records"]}
    for member in manifest["members"]:
        member["physicochemistry"] = by_id[member["member_id"]]
    destination = Path(output_dir).resolve() / "extended_manifest.json"
    write_json(destination, manifest)
    return destination

def prepare_gpcr_ensemble_extension(run_dir: str | Path, representative_manifest_path: str | Path,
                                    output_dir: str | Path, *, source_dataset_path: str | Path | None = None) -> Path:
    """Attach optional extensions to the 47-member GPCR schema 1.1 manifest."""
    output = Path(output_dir).resolve()
    if source_dataset_path is None:
        dataset = prepare_gpcr_source_dataset(run_dir, representative_manifest_path, output)
    else:
        _prepare_output(output)
        dataset = load_json(source_dataset_path)
        if dataset.get("dataset_scope") != "gpcr_p07700_full_run":
            raise PhysicochemistryError("GPCR ensemble extension requires the full-run source dataset")
    manifest_file = Path(representative_manifest_path).resolve()
    manifest = load_json(manifest_file)
    if manifest.get("schema_version") != "1.1":
        raise PhysicochemistryError("GPCR ensemble extension requires outer schema 1.1")
    by_id = {record["identity"]["member_id"]: record["physicochemistry"] for record in dataset["records"]}
    source_base = Path(source_dataset_path).resolve().parent if source_dataset_path is not None else output
    for member in manifest["members"]:
        if member["member_id"] not in by_id:
            raise PhysicochemistryError(f"missing source record for {member['member_id']}")
        extension = copy.deepcopy(by_id[member["member_id"]])
        for kind in ("layer_collection", "profile"):
            reference = extension[kind]
            if isinstance(reference, dict) and "path" in reference and not Path(reference["path"]).is_absolute():
                rebased = (source_base / reference["path"]).resolve().as_posix()
                reference["path"] = rebased
                if "origin_path" in reference:
                    reference["origin_path"] = rebased
        member["physicochemistry"] = extension
    destination = output / "extended_manifest.json"
    write_json(destination, manifest)
    return destination


def _json_tunnel_id(record: dict[str, Any]) -> str:
    value = record.get("Id")
    raw = getattr(value, "raw", value)
    if not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]*", raw):
        raise PhysicochemistryError(f"invalid JSON tunnel ID: {raw!r}")
    return raw


def prepare_gpcr_source_dataset(run_dir: str | Path, representative_manifest_path: str | Path,
                                output_dir: str | Path) -> dict[str, Any]:
    run = Path(run_dir).resolve()
    manifest_file = Path(representative_manifest_path).resolve()
    representative = load_json(manifest_file)
    if representative.get("schema_version") != "1.1":
        raise PhysicochemistryError("representative GPCR manifest must retain schema 1.1")
    representative_members = {member["member_id"]: member for member in representative["members"]}
    output = Path(output_dir).resolve()
    _prepare_output(output)
    primary_files = sorted((run / "tunnels").glob("*/json/data.json"), key=lambda path: path.parts)
    if not primary_files:
        raise PhysicochemistryError("GPCR run contains no primary JSON sources")
    inventory = _inventory_hash([
        {"source_id": path.relative_to(run).as_posix(), "sha256": sha256_file(path)}
        for path in primary_files
    ])
    records: list[dict[str, Any]] = []
    shared_crosschecks: set[tuple[str, str]] = set()
    for primary in primary_files:
        domain = primary.parents[1].name
        metadata = load_json(run / "overprot" / "domain_info" / f"{domain}.json")
        if metadata.get("domain") != domain or not isinstance(metadata.get("pdb"), str) \
                or not isinstance(metadata.get("chain_id"), str):
            raise PhysicochemistryError(f"GPCR domain metadata identity mismatch for {domain}")
        root = load_json(primary, raw_numbers=True)
        tunnels = root.get("Channels", {}).get("Tunnels")
        if not isinstance(tunnels, list) or not tunnels:
            raise PhysicochemistryError(f"{domain} has no primary Tunnels array")
        ordered = sorted(tunnels, key=lambda record: int(_json_tunnel_id(record)))
        for raw_record in ordered:
            tunnel_id = _json_tunnel_id(raw_record)
            member_id = f"{domain}_tunnel_{tunnel_id}"
            member = representative_members.get(member_id)
            if member is not None and (member["pdb_id"].lower() != metadata["pdb"].lower()
                                       or member["chain_id"] != metadata["chain_id"]
                                       or member["domain_id"] != domain):
                raise PhysicochemistryError(f"representative identity mismatch for {member_id}")
            scope = "representative_manifest" if member is not None else "full_run_only"
            provenance = _provenance_for_member(member, representative, manifest_file, inventory, scope)
            provenance["run_provenance"]["run_id"] = run.name
            pdb_profile = primary.parents[1] / "pdb" / "profile" / f"tunnel_{tunnel_id}.pdb"
            if member is not None:
                declared_profile = resolve_source(member["mole_profile"], manifest_file.parent, "representative profile")
                if declared_profile.resolve() != pdb_profile.resolve():
                    raise PhysicochemistryError(f"representative profile path/selector mismatch for {member_id}")
            if not pdb_profile.is_file():
                raise PhysicochemistryError(f"missing GPCR profile for {member_id}")
            crosschecks = _crosschecks_for_profile(pdb_profile, "mole_json")
            crosschecks.extend([
                source_ref(pdb_profile, role="mole_profile"),
                source_ref(manifest_file, role="representative_manifest"),
            ])
            if member is not None and member.get("mole_run_evidence"):
                run_path = resolve_source(member["mole_run_evidence"], manifest_file.parent, "mole_run_evidence")
                crosschecks.append(source_ref(run_path, role="mole_run_evidence"))
                association = _verify_cyp_run(member, manifest_file, pdb_profile)
            else:
                association = {"status": "curated_attested", "run_evidence_present": False}
            provenance["geometric_association"]["run_evidence_association"] = association
            extension = read_mole_json(primary, tunnel_id, provenance, crosscheck_sources=crosschecks, _root=root)
            extension["provenance"]["geometric_association"]["profile_pdb_check"] = compare_profile_to_pdb(extension["profile"], pdb_profile)
            if any(ref.get("role") == "exception_xml" for ref in crosschecks):
                extension["import_warnings"].append({
                    "code": "xml_export_exception",
                    "message": "Exception-only XML rejected; validated primary JSON used as the scientific payload.",
                })
            validate_provenance(provenance)
            identity = {
                "member_id": member_id, "pdb_id": metadata["pdb"].lower(),
                "chain_id": metadata["chain_id"], "domain_id": domain, "tunnel_id": tunnel_id,
                "structure_unit_id": f"pdb:{metadata['pdb'].lower()}",
                "redundancy_group_id": None, "redundancy_provenance": None,
            }
            _validate_crosschecks(extension, tunnel_id, output, shared_crosschecks, identity=identity)
            normalized = _write_normalized(extension, output, member_id)
            validate_member_extension(normalized, output)
            assert_primary_consistency(normalized, tunnel_id, output, _root=root)
            records.append({"identity": identity, "physicochemistry": normalized})
    dataset = {
        "source_dataset_schema_version": SOURCE_DATASET_SCHEMA_VERSION,
        "dataset_id": run.name, "dataset_scope": "gpcr_p07700_full_run", "records": records,
    }
    write_json(output / "source_dataset.json", dataset)
    return dataset

def _validate_identity(identity: Any, context: str) -> dict[str, Any]:
    require_keys(identity, _IDENTITY_KEYS, context, optional={"mole_structure_chain_id"})
    for key in ("member_id", "pdb_id", "domain_id", "tunnel_id", "structure_unit_id"):
        if not isinstance(identity[key], str) or not identity[key]:
            raise PhysicochemistryError(f"{context}.{key} must be a non-empty string")
    if not isinstance(identity["chain_id"], str) or not re.fullmatch(r"[1-9][0-9]*", identity["tunnel_id"]):
        raise PhysicochemistryError(f"{context} chain/tunnel identity is invalid")
    mole_chain = identity.setdefault("mole_structure_chain_id", identity["chain_id"])
    if not isinstance(mole_chain, str) or not mole_chain:
        raise PhysicochemistryError(f"{context}.mole_structure_chain_id must be a non-empty string")
    if identity["structure_unit_id"] != f"pdb:{identity['pdb_id'].lower()}":
        raise PhysicochemistryError(f"{context} structure_unit_id must retain PDB nesting")
    if identity["redundancy_group_id"] is not None and not identity["redundancy_provenance"]:
        raise PhysicochemistryError(f"{context} redundancy group requires provenance")
    return identity


def _empty_coverage() -> dict[str, Any]:
    return {
        level: {name: {"available_count": 0, "missing_count": 0, "reason_counts": {}} for name in PROPERTY_NAMES}
        for level in ("summary", "layer", "layer_weighted")
    }


def _cover(coverage: dict[str, Any], level: str, properties: dict[str, Any]) -> None:
    for name in PROPERTY_NAMES:
        item = properties[name]
        target = coverage[level][name]
        if item["raw"] is None:
            target["missing_count"] += 1
            reason = item["missing_reason"]
            target["reason_counts"][reason] = target["reason_counts"].get(reason, 0) + 1
        else:
            target["available_count"] += 1


def build_source_analysis(source_dataset_path: str | Path, *,
                          allow_content_addressed_reuse: bool = False) -> dict[str, Any]:
    source_path = Path(source_dataset_path).resolve()
    dataset = load_json(source_path)
    require_keys(dataset, {"source_dataset_schema_version", "dataset_id", "dataset_scope", "records"}, "source_dataset")
    if dataset["source_dataset_schema_version"] != SOURCE_DATASET_SCHEMA_VERSION:
        raise PhysicochemistryError(f"unsupported source dataset schema: {dataset['source_dataset_schema_version']!r}")
    return build_source_analysis_from_records(
        dataset["records"], source_path.parent, dataset["dataset_id"], dataset["dataset_scope"],
        allow_content_addressed_reuse=allow_content_addressed_reuse,
    )


def build_source_analysis_from_records(
    records: list[dict[str, Any]], base: str | Path, dataset_id: str, dataset_scope: str, *,
    allow_content_addressed_reuse: bool = False,
) -> dict[str, Any]:
    """Validate already identified records using the unchanged source-analysis path.

    This explicit export boundary avoids rewriting a temporary source dataset. It
    performs the same full scientific validation as ``build_source_analysis``.
    """
    base = Path(base).resolve()
    if dataset_scope not in {"cyp3a4_prepared_full", "gpcr_p07700_full_run", "other_reviewed_source_scope"}:
        raise PhysicochemistryError("unreviewed source dataset scope")
    if not isinstance(dataset_id, str) or not dataset_id:
        raise PhysicochemistryError("source dataset_id must be a nonempty string")
    if not isinstance(records, list) or not records:
        raise PhysicochemistryError("source dataset records must be a nonempty array")
    seen_ids: set[str] = set()
    seen_identities: set[tuple[str, str, str, str]] = set()
    normalized_owners: dict[tuple[str, str], str] = {}
    normalized_content: dict[tuple[str, str], list[str]] = {}
    coverage = _empty_coverage()
    mapping_counts: dict[str, int] = {}
    provenance_counts = {key: 0 for key in (
        "representative_member_count", "full_run_only_count", "full_run_and_manifest_count",
        "independently_verified_count", "curated_attested_count", "profile_pdb_passed_count",
    )}
    totals = {"layer_count": 0, "point_count": 0, "zero_length_layer_count": 0,
              "raw_point_charge_count": 0, "masked_analytical_charge_count": 0,
              "crosscheck_passed_count": 0}
    member_summaries: list[dict[str, Any]] = []
    shared_crosschecks: set[tuple[str, str]] = set()
    cached_primary: Path | None = None
    cached_root: dict[str, Any] | None = None
    inventory_hashes: set[str | None] = set()
    chain_identities: set[tuple[str, str]] = set()
    representative_cache: dict[Path, dict[str, Any]] = {}

    for position, record in enumerate(records):
        require_keys(record, {"identity", "physicochemistry"}, f"records[{position}]")
        identity = _validate_identity(record["identity"], f"records[{position}].identity")
        member_id = identity["member_id"]
        identity_tuple = (identity["pdb_id"], identity["chain_id"], identity["domain_id"], identity["tunnel_id"])
        if member_id in seen_ids or identity_tuple in seen_identities:
            raise PhysicochemistryError(f"duplicate source member identity: {member_id}")
        seen_ids.add(member_id)
        seen_identities.add(identity_tuple)
        extension = record["physicochemistry"]
        chain_identities.add((identity["pdb_id"], identity["chain_id"]))
        for reference in extension["crosscheck_sources"]:
            if reference.get("role") != "representative_manifest":
                continue
            manifest_path = resolve_source(reference, base, "representative_manifest")
            if manifest_path not in representative_cache:
                representative_cache[manifest_path] = load_json(manifest_path)
            representative_member = next(
                (item for item in representative_cache[manifest_path]["members"]
                 if item["member_id"] == member_id), None,
            )
            if representative_member and representative_member.get("mole_structure_chain_id"):
                chain_identities.add((identity["pdb_id"], representative_member["mole_structure_chain_id"]))
        for kind in ("layer_collection", "profile"):
            reference = extension.get(kind)
            if isinstance(reference, dict) and "path" in reference:
                digest = reference.get("sha256", "")
                normalized_content.setdefault((kind, digest), []).append(member_id)
                if allow_content_addressed_reuse:
                    continue
                owner_key = (kind, reference["path"])
                previous = normalized_owners.get(owner_key)
                if previous is not None and previous != member_id:
                    raise PhysicochemistryError(
                        f"member-specific normalized {kind} reference reused by {previous} and {member_id}"
                    )
                normalized_owners[owner_key] = member_id
        validate_member_extension(extension, base)
        primary = resolve_source(extension["primary_source"], base, "primary_source")
        raw_root = None
        if extension["source_semantics"]["format"] == "mole_json":
            if cached_primary != primary:
                cached_primary = primary
                cached_root = load_json(primary, raw_numbers=True)
            raw_root = cached_root
        assert_primary_consistency(extension, identity["tunnel_id"], base, _root=raw_root)
        crosschecks = _validate_crosschecks(extension, identity["tunnel_id"], base, shared_crosschecks,
                                            identity=identity)
        totals["crosscheck_passed_count"] += len(crosschecks)
        mapping = mapping_for_member(extension, base)
        for key, count in mapping["mapping_counts"].items():
            mapping_counts[key] = mapping_counts.get(key, 0) + count
        layers = materialize_collection(extension, "layer_collection", base)["layers"]
        points = materialize_collection(extension, "profile", base)["points"]
        totals["layer_count"] += len(layers)
        totals["point_count"] += len(points)
        totals["zero_length_layer_count"] += len(mapping["zero_length_layer_indices"])
        _cover(coverage, "summary", extension["summary"])
        _cover(coverage, "layer_weighted", extension["layer_weighted"])
        for layer in layers:
            _cover(coverage, "layer", layer["properties"])
        charge = extension["scalar_fields"][0]
        if charge["raw_series"]["present"]:
            totals["raw_point_charge_count"] += len(points)
        totals["masked_analytical_charge_count"] += len(points)
        provenance = extension["provenance"]
        inventory_hashes.add(provenance["run_provenance"]["source_inventory_sha256"])
        membership = provenance["representative_manifest"]["membership"]
        scope = provenance["run_provenance"]["scope"]
        if membership == "member":
            provenance_counts["representative_member_count"] += 1
        if scope == "full_run_only":
            provenance_counts["full_run_only_count"] += 1
        elif scope == "full_run_and_manifest":
            provenance_counts["full_run_and_manifest_count"] += 1
        association = provenance["geometric_association"]["run_evidence_association"]["status"]
        if association == "independently_verified":
            provenance_counts["independently_verified_count"] += 1
        elif association == "curated_attested":
            provenance_counts["curated_attested_count"] += 1
        if provenance["geometric_association"]["profile_pdb_check"]["status"] == "passed":
            provenance_counts["profile_pdb_passed_count"] += 1
        member_summaries.append({
            "identity": identity, "layer_count": len(layers), "point_count": len(points),
            "zero_length_layer_count": len(mapping["zero_length_layer_indices"]),
            "mapping_counts": mapping["mapping_counts"],
            "primary_source_sha256": extension["primary_source"]["sha256"],
            "normalized_payload_sha256": {
                key: extension[key].get("sha256") if isinstance(extension[key], dict) else None
                for key in ("layer_collection", "profile")
            },
            "provenance": provenance, "crosscheck_count": len(crosschecks),
        })

    if len(inventory_hashes) != 1:
        raise PhysicochemistryError("source inventory hash is inconsistent across records")
    duplicate_groups = {
        kind: sum(1 for (entry_kind, _digest), owners in normalized_content.items()
                  if entry_kind == kind and len(owners) > 1)
        for kind in ("layer_collection", "profile")
    }
    expected = {"summary": len(records), "layer": totals["layer_count"], "layer_weighted": len(records)}
    for level, properties in coverage.items():
        for item in properties.values():
            item["expected_count"] = expected[level]
            item["coverage_fraction"] = item["available_count"] / expected[level] if expected[level] else 0.0
    return {
        "analysis_schema_version": "1.0", "dataset_id": dataset_id,
        "dataset_scope": dataset_scope, "status": "pass",
        "operation": "original_value_source_analysis",
        "counts": {
            "record_count": len(records), "domain_count": len({r["identity"]["domain_id"] for r in records}),
            "pdb_count": len({r["identity"]["pdb_id"] for r in records}),
            "pdb_chain_identity_count": len(chain_identities),
            "duplicate_normalized_layer_content_group_count": duplicate_groups["layer_collection"],
            "duplicate_normalized_profile_content_group_count": duplicate_groups["profile"],
            **totals,
        },
        "property_coverage": coverage, "mapping_counts": mapping_counts,
        "provenance_counts": provenance_counts,
        "scientific_scope": {
            "aligned_analysis_performed": False, "spatial_comparison_eligible": False,
            "statistical_inference_performed": False, "unit_conversion_performed": False,
            "mole_recomputation_performed": False, "composite_similarity_score_computed": False,
            "structure_unit_note": "PDB entries are nesting units, not experimental replicates.",
            "duplicate_content_note": "Identical normalized content is accepted only after independent per-selector primary-source consistency; shared references are rejected outside content-addressed bundles.",
        },
        "members": member_summaries,
    }


def write_source_analysis(source_dataset_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    analysis = build_source_analysis(source_dataset_path)
    write_json(output_path, analysis)
    return analysis
