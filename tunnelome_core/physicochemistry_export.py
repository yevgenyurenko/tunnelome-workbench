"""Separate deterministic exports for original-value physicochemistry."""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path
from typing import Any

from .physicochemistry import mapping_for_member, materialize_collection
from .physicochemistry_model import (
    LAYER_GEOMETRY_NAMES, PROPERTY_NAMES, atomic_write, canonical_json_bytes,
    load_json, write_json,
)
from .physicochemistry_source import build_source_analysis, build_source_analysis_from_records

IDENTITY_COLUMNS = (
    "member_id", "pdb_id", "chain_id", "mole_structure_chain_id",
    "domain_id", "tunnel_id",
)


def _render_csv(header: list[str] | tuple[str, ...], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _identity(identity: dict[str, Any]) -> list[str]:
    return [
        str(identity.get(key, identity["chain_id"]) if key == "mole_structure_chain_id" else identity[key])
        for key in IDENTITY_COLUMNS
    ]


def _summary_rows(records: list[dict[str, Any]]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for record in sorted(records, key=lambda item: item["identity"]["member_id"]):
        identity = record["identity"]
        extension = record["physicochemistry"]
        for namespace in ("summary", "layer_weighted"):
            for name in PROPERTY_NAMES:
                item = extension[namespace][name]
                precision = item["source_precision"]
                rows.append([
                    *_identity(identity), namespace, name, item["raw"] if item["raw"] is not None else "",
                    item["value"] if item["value"] is not None else "", item["unit"],
                    precision["decimal_places"] if precision else "", item["missing_reason"] or "",
                ])
    return rows


def _layer_rows(records: list[dict[str, Any]], base: Path) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for record in sorted(records, key=lambda item: item["identity"]["member_id"]):
        identity = record["identity"]
        extension = record["physicochemistry"]
        collection = materialize_collection(extension, "layer_collection", base)
        for layer in collection["layers"]:
            geometry = [layer["geometry"][name]["raw"] for name in LAYER_GEOMETRY_NAMES]
            flags = [
                str(layer["flags"]["LocalMinimum"]["raw"]),
                "" if layer["flags"]["Bottleneck"]["raw"] is None else str(layer["flags"]["Bottleneck"]["raw"]),
                layer["flags"]["Bottleneck"]["missing_reason"] or "",
            ]
            properties: list[Any] = []
            for name in PROPERTY_NAMES:
                item = layer["properties"][name]
                properties.extend([item["raw"] if item["raw"] is not None else "", item["missing_reason"] or ""])
            residues = "|".join(item["raw"] for item in layer["residues"])
            flows = "|".join(item["raw"] for item in layer["flow_indices"])
            rows.append([
                *_identity(identity), layer["source_index"], *geometry, *flags,
                *properties, residues, flows, collection["residue_flow"] and len(collection["residue_flow"]) or 0,
                "|".join(collection["het_residues"]),
            ])
    return rows


def _scalar_rows(records: list[dict[str, Any]], base: Path) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for record in sorted(records, key=lambda item: item["identity"]["member_id"]):
        identity = record["identity"]
        extension = record["physicochemistry"]
        profile = materialize_collection(extension, "profile", base)
        mapping = mapping_for_member(extension, base)
        field = extension["scalar_fields"][0]
        for point, mapped in zip(profile["points"], mapping["point_mappings"]):
            raw_charge = point["scalar_values"].get("Charge")
            rows.append([
                *_identity(identity), point["source_index"], point["geometry"]["Distance"]["raw"],
                field["field_id"], raw_charge["raw"] if raw_charge else "", "",
                field["analytical_series"]["missing_reason"], str(field["display_allowed"]).lower(),
                "" if mapped["layer_index"] is None else mapped["layer_index"],
                mapped["missing_reason"] or "", "|".join(str(i) for i in mapped["zero_length_layer_indices"]),
            ])
    return rows

PHYSICOCHEMISTRY_EXPORT_DOCUMENTS = (
    "physicochemistry_source.json",
    "physicochemistry_summary.csv",
    "physicochemistry_layers.csv",
    "physicochemistry_scalars.csv",
)


def physicochemistry_documents_from_records(
    records: list[dict[str, Any]], base: str | Path, dataset_id: str, dataset_scope: str, *,
    allow_content_addressed_reuse: bool = False,
) -> dict[str, bytes]:
    """Return the four deterministic PC documents without temporary files."""
    root = Path(base).resolve()
    analysis = build_source_analysis_from_records(
        records, root, dataset_id, dataset_scope,
        allow_content_addressed_reuse=allow_content_addressed_reuse,
    )
    property_header: list[Any] = []
    for name in PROPERTY_NAMES:
        property_header.extend([f"{name}_raw", f"{name}_missing_reason"])
    return {
        "physicochemistry_source.json": canonical_json_bytes(analysis),
        "physicochemistry_summary.csv": _render_csv(
            [*IDENTITY_COLUMNS, "namespace", "property", "raw", "value", "unit", "decimal_places", "missing_reason"],
            _summary_rows(records),
        ),
        "physicochemistry_layers.csv": _render_csv(
            [*IDENTITY_COLUMNS, "source_index", *[f"{name}_raw" for name in LAYER_GEOMETRY_NAMES],
             "LocalMinimum_raw", "Bottleneck_raw", "Bottleneck_missing_reason", *property_header,
             "residues_raw", "flow_indices_raw", "residue_flow_count", "het_residues_raw"],
            _layer_rows(records, root),
        ),
        "physicochemistry_scalars.csv": _render_csv(
            [*IDENTITY_COLUMNS, "point_index", "source_distance_raw", "field_id", "raw", "analytical_value",
             "analytical_missing_reason", "display_allowed", "layer_index", "mapping_missing_reason",
             "zero_length_layer_indices"],
            _scalar_rows(records, root),
        ),
    }


def write_physicochemistry_outputs(source_dataset_path: str | Path, output_dir: str | Path) -> dict[str, str]:
    """Write one analysis JSON and three raw-lexeme CSVs, never legacy outputs."""
    source = Path(source_dataset_path).resolve()
    destination = Path(output_dir).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    analysis = build_source_analysis(
        source, allow_content_addressed_reuse=(source.parent / "source_bundle.json").is_file()
    )
    write_json(destination / "physicochemistry_source.json", analysis)
    dataset = load_json(source)
    records = dataset["records"]
    property_header: list[Any] = []
    for name in PROPERTY_NAMES:
        property_header.extend([f"{name}_raw", f"{name}_missing_reason"])
    documents = {
        "physicochemistry_summary.csv": _render_csv(
            [*IDENTITY_COLUMNS, "namespace", "property", "raw", "value", "unit", "decimal_places", "missing_reason"],
            _summary_rows(records),
        ),
        "physicochemistry_layers.csv": _render_csv(
            [*IDENTITY_COLUMNS, "source_index", *[f"{name}_raw" for name in LAYER_GEOMETRY_NAMES],
             "LocalMinimum_raw", "Bottleneck_raw", "Bottleneck_missing_reason", *property_header,
             "residues_raw", "flow_indices_raw", "residue_flow_count", "het_residues_raw"],
            _layer_rows(records, source.parent),
        ),
        "physicochemistry_scalars.csv": _render_csv(
            [*IDENTITY_COLUMNS, "point_index", "source_distance_raw", "field_id", "raw", "analytical_value",
             "analytical_missing_reason", "display_allowed", "layer_index", "mapping_missing_reason",
             "zero_length_layer_indices"],
            _scalar_rows(records, source.parent),
        ),
    }
    hashes = {"physicochemistry_source.json": hashlib.sha256(
        (destination / "physicochemistry_source.json").read_bytes()).hexdigest()}
    for name in sorted(documents):
        encoded = documents[name]
        atomic_write(destination / name, encoded)
        hashes[name] = hashlib.sha256(encoded).hexdigest()
    return hashes
