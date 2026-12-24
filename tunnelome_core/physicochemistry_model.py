"""Validated original-value physicochemistry primitives (standard library only)."""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

EXTENSION_ID = "tunnelome.mole_physicochemistry"
EXTENSION_SCHEMA_VERSION = "1.0"
SOURCE_DATASET_SCHEMA_VERSION = "1.0"
SOURCE_BUNDLE_SCHEMA_VERSION = "1.0"
MOLE_VERSION = "2.5.24.6.8"
SEMANTICS_REFERENCE = "sb-ncbr/MOLE@e0df21c35a1116d712e5a09094aae62e130f698c"
PROPERTY_SEMANTICS_VERSION = "mole-2.5.24.6.8/10-pc-b-1.0"
PARSER_NAME = "tunnelome_original_value_importer"
PARSER_VERSION = "1.0"
PAYLOAD_ENCODING = "tunnelome_physicochemistry_json_1_0"
PROPERTY_NAMES = (
    "Charge", "Ionizable", "NumPositives", "NumNegatives", "Hydrophobicity",
    "Hydropathy", "LogP", "LogD", "LogS", "Polarity", "Mutability",
)
WEIGHTED_CONTINUOUS = (
    "Hydrophobicity", "Hydropathy", "LogP", "LogD", "LogS", "Polarity", "Mutability",
)
WEIGHTED_OMITTED = tuple(name for name in PROPERTY_NAMES if name not in WEIGHTED_CONTINUOUS)
UNIT_IDS = {
    "Hydropathy": "kyte_doolittle_hydropathy_index",
    "Hydrophobicity": "cid_normalized_hydrophobicity_index",
    "Polarity": "zimmerman_residue_polarity_index",
    "Mutability": "jones_relative_mutability_index",
    "LogP": "chemicalize_fragment_logp",
    "LogD": "chemicalize_fragment_logd_ph7_4",
    "LogS": "chemicalize_fragment_logs_log10_mol_l_ph7_4_unit_stripped",
    "Charge": "mole_formal_charge_table_sum",
    "Ionizable": "mole_source_table_count",
    "NumPositives": "mole_source_table_count",
    "NumNegatives": "mole_source_table_count",
}
LAYER_GEOMETRY_NAMES = ("MinRadius", "MinFreeRadius", "MinBRadius", "StartDistance", "EndDistance")
PROFILE_GEOMETRY_NAMES = ("Radius", "FreeRadius", "BRadius", "T", "Distance", "X", "Y", "Z")
MISSING_REASONS = frozenset({
    "not_present", "not_exported", "not_embedded", "not_applicable", "not_assessed",
    "not_run", "not_established", "not_encoded_in_source", "empty_charge_source_default_zero",
    "unmapped_tail", "unmapped_head", "unmapped_interval_gap", "zero_length_no_interval",
    "unsupported_field", "unsupported_mole_version", "xml_export_exception",
    "predictor_version_unknown", "per_residue_contributions_not_exported",
    "ambiguous_parent_structure_numbering", "unmatched_spatial_segment",
    "scale_incompatible", "property_not_available",
})
_DECIMAL_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z")
_CANONICAL_INT_RE = re.compile(r"0|[1-9][0-9]*\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


class PhysicochemistryError(ValueError):
    """A declared physicochemical payload is malformed or inconsistent."""


def require_keys(value: Any, required: set[str] | frozenset[str], context: str, *, optional: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PhysicochemistryError(f"{context} must be an object")
    missing = sorted(set(required) - value.keys())
    unknown = sorted(value.keys() - set(required) - set(optional))
    if missing:
        raise PhysicochemistryError(f"{context} missing required field(s): {', '.join(missing)}")
    if unknown:
        raise PhysicochemistryError(f"{context} has unreviewed field(s): {', '.join(unknown)}")
    return value


def parse_decimal(raw: Any, context: str = "number") -> Decimal:
    if not isinstance(raw, str) or not _DECIMAL_RE.fullmatch(raw):
        raise PhysicochemistryError(f"{context} has malformed raw decimal lexeme: {raw!r}")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise PhysicochemistryError(f"{context} has invalid decimal: {raw!r}") from exc
    if not value.is_finite():
        raise PhysicochemistryError(f"{context} must be finite")
    return value


def decimal_places(raw: str) -> int:
    return max(0, -parse_decimal(raw).as_tuple().exponent)

def numeric_value(raw: str, context: str = "number") -> int | float:
    value = parse_decimal(raw, context)
    try:
        result: int | float = int(raw) if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", raw) else float(value)
    except (ValueError, OverflowError) as exc:
        raise PhysicochemistryError(f"{context} cannot be converted without ambiguity") from exc
    if isinstance(result, float) and not math.isfinite(result):
        raise PhysicochemistryError(f"{context} overflows the convenience JSON number")
    # The raw decimal is authoritative.  Non-integer values use exactly the
    # correctly rounded IEEE-754 conversion, not an independently chosen value.
    return result


@dataclass(frozen=True, slots=True)
class RawNumber:
    raw: str
    def __post_init__(self) -> None:
        parse_decimal(self.raw, "JSON number")
    @property
    def value(self) -> int | float:
        return numeric_value(self.raw, "JSON number")
    @property
    def decimal(self) -> Decimal:
        return parse_decimal(self.raw, "JSON number")


def raw_text(value: Any, context: str) -> str:
    if isinstance(value, RawNumber):
        return value.raw
    if isinstance(value, str):
        parse_decimal(value, context)
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PhysicochemistryError(f"{context} must be numeric, not {type(value).__name__}")
    if not math.isfinite(value):
        raise PhysicochemistryError(f"{context} must be finite")
    return str(value)


def source_value(raw: Any, unit: str, context: str = "value") -> dict[str, Any]:
    lexeme = raw_text(raw, context)
    return {
        "raw": lexeme, "value": numeric_value(lexeme, context), "unit": unit,
        "source_precision": {"basis": "source_lexeme", "decimal_places": decimal_places(lexeme)},
        "missing_reason": None,
    }


def missing_value(unit: str, reason: str) -> dict[str, Any]:
    if reason not in MISSING_REASONS:
        raise PhysicochemistryError(f"unreviewed missing reason: {reason!r}")
    return {"raw": None, "value": None, "unit": unit, "source_precision": None, "missing_reason": reason}


def validate_source_value(value: Any, context: str, *, unit: str | None = None, require_present: bool = False) -> dict[str, Any]:
    keys = {"raw", "value", "unit", "source_precision", "missing_reason"}
    require_keys(value, keys, context)
    if not isinstance(value["unit"], str) or not value["unit"]:
        raise PhysicochemistryError(f"{context}.unit must be a stable non-empty ID")
    if unit is not None and value["unit"] != unit:
        raise PhysicochemistryError(f"{context}.unit must be {unit!r}, got {value['unit']!r}")
    raw = value["raw"]
    reason = value["missing_reason"]
    if raw is None:
        if value["value"] is not None or value["source_precision"] is not None or reason not in MISSING_REASONS:
            raise PhysicochemistryError(f"{context} missing value requires null value/precision and a reviewed reason")
        if require_present:
            raise PhysicochemistryError(f"{context} is required in this MOLE profile type")
        return value
    number = parse_decimal(raw, context)
    if require_present is False and reason is not None:
        raise PhysicochemistryError(f"{context} present raw value requires null missing_reason")
    if reason is not None:
        raise PhysicochemistryError(f"{context} present raw value requires null missing_reason")
    convenience = value["value"]
    if isinstance(convenience, bool) or not isinstance(convenience, (int, float)) or not math.isfinite(convenience):
        raise PhysicochemistryError(f"{context}.value must be a finite JSON number")
    expected = numeric_value(raw, context)
    if type(convenience) is not type(expected) or convenience != expected:
        raise PhysicochemistryError(f"{context} raw/value mismatch: {raw!r} versus {convenience!r}")
    if isinstance(expected, float) and expected == 0.0 \
            and math.copysign(1.0, convenience) != math.copysign(1.0, expected):
        raise PhysicochemistryError(f"{context} raw/value zero-sign mismatch")
    precision = require_keys(value["source_precision"], {"basis", "decimal_places"}, f"{context}.source_precision")
    if precision["basis"] != "source_lexeme" or precision["decimal_places"] != decimal_places(raw):
        raise PhysicochemistryError(f"{context} precision does not match raw lexeme {raw!r}")
    return value


def property_map(raw: dict[str, Any], context: str) -> dict[str, Any]:
    require_keys(raw, set(PROPERTY_NAMES), context)
    return {name: source_value(raw[name], UNIT_IDS[name], f"{context}.{name}") for name in PROPERTY_NAMES}


def weighted_map(raw: dict[str, Any], context: str) -> dict[str, Any]:
    require_keys(raw, set(WEIGHTED_CONTINUOUS), context)
    result = {name: source_value(raw[name], UNIT_IDS[name], f"{context}.{name}") for name in WEIGHTED_CONTINUOUS}
    result.update({name: missing_value(UNIT_IDS[name], "not_exported") for name in WEIGHTED_OMITTED})
    return {name: result[name] for name in PROPERTY_NAMES}


def validate_property_map(value: Any, context: str, *, weighted: bool = False) -> dict[str, Any]:
    require_keys(value, set(PROPERTY_NAMES), context)
    for name in PROPERTY_NAMES:
        require_present = not weighted or name in WEIGHTED_CONTINUOUS
        item = validate_source_value(value[name], f"{context}.{name}", unit=UNIT_IDS[name], require_present=require_present)
        if weighted and name in WEIGHTED_OMITTED and item["missing_reason"] != "not_exported":
            raise PhysicochemistryError(f"{context}.{name} must be null with not_exported")
    return value

def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PhysicochemistryError(f"duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise PhysicochemistryError(f"non-finite JSON number is forbidden: {value}")


def load_json(path: str | Path, *, raw_numbers: bool = False) -> Any:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise PhysicochemistryError(f"cannot read JSON {source.name}: {exc}") from exc
    kwargs: dict[str, Any] = {"object_pairs_hook": _unique_object, "parse_constant": _reject_constant}
    if raw_numbers:
        kwargs.update(parse_int=RawNumber, parse_float=RawNumber)
    try:
        return json.loads(text, **kwargs)
    except (json.JSONDecodeError, PhysicochemistryError) as exc:
        raise PhysicochemistryError(f"invalid JSON {source.name}: {exc}") from exc


def plain_json(value: Any) -> Any:
    """Convert RawNumber config values while leaving original source bytes authoritative."""
    if isinstance(value, RawNumber):
        # Config has no paired ``value`` field; its pinned source lexeme is the
        # authority, so a normal JSON float is sufficient for the portable view.
        if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value.raw):
            return int(value.raw)
        result = float(value.decimal)
        if not math.isfinite(result):
            raise PhysicochemistryError("Config numeric value overflows JSON float")
        return result
    if isinstance(value, list):
        return [plain_json(item) for item in value]
    if isinstance(value, dict):
        return {key: plain_json(item) for key, item in value.items()}
    return value


def canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path: str | Path, payload: bytes) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(destination)


def write_json(path: str | Path, value: Any) -> str:
    encoded = canonical_json_bytes(value)
    atomic_write(path, encoded)
    return hashlib.sha256(encoded).hexdigest()


def source_ref(path: str | Path, *, declared_path: str | None = None, role: str | None = None) -> dict[str, Any]:
    resolved = Path(path)
    result: dict[str, Any] = {
        "path": declared_path if declared_path is not None else str(resolved),
        "origin_path": declared_path if declared_path is not None else str(resolved),
        "sha256": sha256_file(resolved), "size_bytes": resolved.stat().st_size,
    }
    if role is not None:
        result["role"] = role
    return result


def resolve_source(reference: Any, base: str | Path, context: str) -> Path:
    keys = {"path", "sha256"}
    require_keys(reference, keys, context,
                 optional={"origin_path", "pre_bundle_origin_sha256", "size_bytes",
                           "role", "encoding", "item_count"})
    declared = reference["path"]
    expected = reference["sha256"]
    if not isinstance(declared, str) or not declared:
        raise PhysicochemistryError(f"{context}.path must be non-empty")
    if not isinstance(expected, str) or not _SHA256_RE.fullmatch(expected):
        raise PhysicochemistryError(f"{context}.sha256 must be 64 lowercase hexadecimal digits")
    origin_digest = reference.get("pre_bundle_origin_sha256")
    if origin_digest is not None and (
        not isinstance(origin_digest, str) or not _SHA256_RE.fullmatch(origin_digest)
    ):
        raise PhysicochemistryError(f"{context}.pre_bundle_origin_sha256 is malformed")
    if "relative_path" in reference:
        raise PhysicochemistryError(f"{context} must use path, not relative_path")
    candidate = Path(declared).expanduser()
    resolved = candidate if candidate.is_absolute() else Path(base) / candidate
    if not resolved.is_file():
        raise PhysicochemistryError(f"{context}: missing source {declared}")
    actual = sha256_file(resolved)
    if actual != expected:
        raise PhysicochemistryError(f"{context}: SHA256 mismatch for {declared}: expected {expected}, got {actual}")
    size = resolved.stat().st_size
    if "size_bytes" in reference and reference["size_bytes"] != size:
        raise PhysicochemistryError(f"{context}: size mismatch for {declared}")
    return resolved


def payload_ref(path: str | Path, *, declared_path: str, item_count: int, role: str) -> dict[str, Any]:
    reference = source_ref(path, declared_path=declared_path, role=role)
    reference.update(encoding=PAYLOAD_ENCODING, item_count=item_count)
    return reference


def resolve_payload(reference: Any, base: str | Path, context: str) -> tuple[Path, Any]:
    require_keys(reference, {"path", "sha256", "encoding", "item_count"}, context,
                 optional={"origin_path", "pre_bundle_origin_sha256", "size_bytes", "role"})
    if reference["encoding"] != PAYLOAD_ENCODING:
        raise PhysicochemistryError(f"{context}.encoding has unsupported schema {reference['encoding']!r}")
    if isinstance(reference["item_count"], bool) or not isinstance(reference["item_count"], int) or reference["item_count"] < 0:
        raise PhysicochemistryError(f"{context}.item_count must be a nonnegative integer")
    path = resolve_source(reference, base, context)
    return path, load_json(path)

def source_flag(raw: Any, *, present: bool = True, context: str = "flag") -> dict[str, Any]:
    if not present:
        return {"raw": None, "present": False, "value": None, "effective_value": False,
                "missing_reason": "not_present"}
    if isinstance(raw, bool):
        value = raw
        token: str | bool = raw
    elif isinstance(raw, str) and raw in {"0", "1"}:
        value = raw == "1"
        token = raw
    else:
        raise PhysicochemistryError(f"{context} must be a JSON boolean or XML 0/1 token")
    return {"raw": token, "present": True, "value": value, "effective_value": value,
            "missing_reason": None}


def validate_flag(value: Any, context: str, *, optional: bool) -> dict[str, Any]:
    require_keys(value, {"raw", "present", "value", "effective_value", "missing_reason"}, context)
    present = value["present"]
    if not isinstance(present, bool) or not isinstance(value["effective_value"], bool):
        raise PhysicochemistryError(f"{context} has invalid flag types")
    if not present:
        if not optional or value["raw"] is not None or value["value"] is not None \
                or value["effective_value"] is not False or value["missing_reason"] != "not_present":
            raise PhysicochemistryError(f"{context} has invalid absent-flag semantics")
        return value
    expected = source_flag(value["raw"], context=context)
    if value != expected:
        raise PhysicochemistryError(f"{context} raw/value flag semantics differ")
    return value


def flow_index(raw: Any, context: str = "FlowIndex") -> dict[str, Any]:
    token = raw.raw if isinstance(raw, RawNumber) else raw
    if not isinstance(token, str) or not _CANONICAL_INT_RE.fullmatch(token):
        raise PhysicochemistryError(f"{context} must be a canonical nonnegative decimal string")
    return {"raw": token, "value": int(token)}


def residue_token(raw: Any, numbering: str, context: str = "residue") -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip() or raw != raw.strip():
        raise PhysicochemistryError(f"{context} has invalid raw residue token")
    parts = raw.split()
    backbone = len(parts) == 4 and parts[-1] == "Backbone"
    if len(parts) not in {3, 4} or (len(parts) == 4 and not backbone):
        raise PhysicochemistryError(f"{context} must be 'RESSEQ CHAIN' residue syntax with optional Backbone")
    resname, sequence, chain = parts[:3]
    if not resname or not chain or not re.fullmatch(r"-?(?:0|[1-9][0-9]*)", sequence):
        raise PhysicochemistryError(f"{context} has invalid residue name, signed number, or chain")
    number = source_value(sequence, "residue_sequence_number", context)
    if not isinstance(number["value"], int):
        raise PhysicochemistryError(f"{context} sequence number must be an integer")
    return {
        "raw": raw, "resname": resname, "chain_id": chain, "sequence_number": number,
        "insertion_code": None, "insertion_code_reason": "not_encoded_in_source",
        "backbone_only": backbone, "numbering_provenance": numbering,
        "numbering_validation": "as_exported_unverified",
    }


def validate_residue(value: Any, context: str) -> dict[str, Any]:
    keys = {"raw", "resname", "chain_id", "sequence_number", "insertion_code",
            "insertion_code_reason", "backbone_only", "numbering_provenance", "numbering_validation"}
    require_keys(value, keys, context)
    if value["numbering_provenance"] not in {"deposited_pdb", "author_mmcif", "as_exported_unverified"}:
        raise PhysicochemistryError(f"{context} has unreviewed numbering provenance")
    rebuilt = residue_token(value["raw"], value["numbering_provenance"], context)
    if value["sequence_number"].get("raw") != rebuilt["sequence_number"]["raw"]:
        raise PhysicochemistryError(f"{context}.sequence_number differs from raw token")
    for key in ("resname", "chain_id", "backbone_only"):
        if value[key] != rebuilt[key]:
            raise PhysicochemistryError(f"{context}.{key} differs from raw token")
    validate_source_value(value["sequence_number"], f"{context}.sequence_number",
                          unit="residue_sequence_number", require_present=True)
    if not isinstance(value["sequence_number"]["value"], int):
        raise PhysicochemistryError(f"{context} sequence number must be integer")
    if value["insertion_code"] is not None:
        if not isinstance(value["insertion_code"], str) or value["insertion_code_reason"] is not None:
            raise PhysicochemistryError(f"{context} insertion code provenance is inconsistent")
    elif value["insertion_code_reason"] not in MISSING_REASONS:
        raise PhysicochemistryError(f"{context} missing insertion code requires a reason")
    if value["numbering_validation"] not in {"validated_parent_structure", "as_exported_unverified", "ambiguous_rejected"}:
        raise PhysicochemistryError(f"{context} has unreviewed numbering validation")
    return value


def availability(level: str, prop: str, status: str = "available", reason: str | None = None) -> dict[str, Any]:
    return {"level": level, "property": prop, "status": status, "reason": reason}


def validate_availability(value: Any, context: str) -> dict[str, Any]:
    require_keys(value, {"level", "property", "status", "reason"}, context)
    if value["level"] not in {"summary", "layer_weighted", "layer", "scalar"}:
        raise PhysicochemistryError(f"{context}.level is unsupported")
    if not isinstance(value["property"], str) or not value["property"]:
        raise PhysicochemistryError(f"{context}.property must be non-empty")
    if value["status"] not in {"available", "unavailable", "unsupported"}:
        raise PhysicochemistryError(f"{context}.status is unsupported")
    if (value["status"] == "available") != (value["reason"] is None):
        raise PhysicochemistryError(f"{context} availability and reason are inconsistent")
    if value["reason"] is not None and value["reason"] not in MISSING_REASONS:
        raise PhysicochemistryError(f"{context} has unreviewed reason")
    return value

def _optional_hash(value: Any, context: str) -> None:
    if value is not None and (not isinstance(value, str) or not _SHA256_RE.fullmatch(value)):
        raise PhysicochemistryError(f"{context} must be lowercase SHA256 or null")


def _optional_finite(value: Any, context: str) -> None:
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0):
        raise PhysicochemistryError(f"{context} must be a nonnegative finite number or null")


def validate_provenance(value: Any, context: str = "provenance") -> dict[str, Any]:
    require_keys(value, {"representative_manifest", "source_integrity", "geometric_association", "run_provenance"}, context)
    manifest = require_keys(value["representative_manifest"], {
        "membership", "manifest_id", "manifest_sha256", "profile_sha256_verified", "run_evidence_membership"
    }, f"{context}.representative_manifest")
    membership = manifest["membership"]
    if membership not in {"member", "non_member", "not_applicable", "unknown"}:
        raise PhysicochemistryError(f"{context} representative membership is unsupported")
    if manifest["run_evidence_membership"] not in {"present", "absent", "not_applicable", "unknown"}:
        raise PhysicochemistryError(f"{context} run-evidence membership is unsupported")
    if manifest["manifest_id"] is not None and not isinstance(manifest["manifest_id"], str):
        raise PhysicochemistryError(f"{context}.manifest_id must be string or null")
    _optional_hash(manifest["manifest_sha256"], f"{context}.manifest_sha256")
    if not isinstance(manifest["profile_sha256_verified"], (bool, type(None))):
        raise PhysicochemistryError(f"{context}.profile_sha256_verified must be boolean or null")
    if membership == "member" and manifest["profile_sha256_verified"] is not True:
        raise PhysicochemistryError(f"{context} representative member requires a verified pinned profile")

    integrity = require_keys(value["source_integrity"], {
        "status", "primary_source_sha256_verified", "source_inventory_membership", "source_inventory_sha256"
    }, f"{context}.source_integrity")
    if integrity["status"] != "verified" or integrity["primary_source_sha256_verified"] is not True:
        raise PhysicochemistryError(f"{context} source integrity is not verified")
    if integrity["source_inventory_membership"] not in {"pinned", "not_listed"}:
        raise PhysicochemistryError(f"{context} source inventory membership is unsupported")
    _optional_hash(integrity["source_inventory_sha256"], f"{context}.source_inventory_sha256")

    geometric = require_keys(value["geometric_association"], {"profile_pdb_check", "run_evidence_association"}, f"{context}.geometric_association")
    check = require_keys(geometric["profile_pdb_check"], {
        "status", "point_count", "max_coordinate_delta_angstrom", "max_distance_delta_source_units",
        "max_radius_delta_source_units", "tolerance_basis", "missing_reason"
    }, f"{context}.profile_pdb_check")
    if check["status"] not in {"passed", "failed", "not_run"}:
        raise PhysicochemistryError(f"{context} profile/PDB status is unsupported")
    for key in ("max_coordinate_delta_angstrom", "max_distance_delta_source_units", "max_radius_delta_source_units"):
        _optional_finite(check[key], f"{context}.{key}")
    if check["point_count"] is not None and (isinstance(check["point_count"], bool) \
            or not isinstance(check["point_count"], int) or check["point_count"] < 0):
        raise PhysicochemistryError(f"{context}.point_count must be nonnegative integer or null")
    if check["status"] == "passed":
        if check["point_count"] is None or check["missing_reason"] is not None:
            raise PhysicochemistryError(f"{context} passed profile/PDB check lacks count or has missing reason")
        if any(check[key] is None for key in ("max_coordinate_delta_angstrom", "max_distance_delta_source_units", "max_radius_delta_source_units")):
            raise PhysicochemistryError(f"{context} passed profile/PDB check lacks measurements")
    elif check["missing_reason"] not in MISSING_REASONS:
        raise PhysicochemistryError(f"{context} non-passed profile/PDB check requires a reason")
    association = require_keys(geometric["run_evidence_association"], {"status", "run_evidence_present"}, f"{context}.run_evidence_association")
    if association["status"] not in {"independently_verified", "curated_attested", "not_assessed"}:
        raise PhysicochemistryError(f"{context} run association is unsupported")
    if not isinstance(association["run_evidence_present"], bool):
        raise PhysicochemistryError(f"{context}.run_evidence_present must be boolean")
    if association["status"] == "independently_verified" and not association["run_evidence_present"]:
        raise PhysicochemistryError(f"{context} cannot independently verify absent run evidence")

    run = require_keys(value["run_provenance"], {"scope", "run_id", "source_inventory_sha256"}, f"{context}.run_provenance")
    scope = run["scope"]
    if scope not in {"representative_manifest", "full_run_only", "full_run_and_manifest", "not_applicable"}:
        raise PhysicochemistryError(f"{context} full-run scope is unsupported")
    _optional_hash(run["source_inventory_sha256"], f"{context}.run_provenance.source_inventory_sha256")
    expected = {"representative_manifest": "member", "full_run_only": "non_member", "full_run_and_manifest": "member"}
    if scope in expected and membership != expected[scope]:
        raise PhysicochemistryError(f"{context} run scope {scope} conflicts with representative membership {membership}")
    return value
