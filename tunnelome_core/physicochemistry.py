"""Strict MOLE 2.5.24.6.8 original-value XML/JSON adapters."""
from __future__ import annotations
import csv
import gzip
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from typing import Any

from .physicochemistry_mapping import map_layers_to_points, source_quantum
from .physicochemistry_model import (
    EXTENSION_ID, EXTENSION_SCHEMA_VERSION, LAYER_GEOMETRY_NAMES, MOLE_VERSION,
    PARSER_NAME, PARSER_VERSION, PROFILE_GEOMETRY_NAMES, PROPERTY_NAMES,
    PROPERTY_SEMANTICS_VERSION, SEMANTICS_REFERENCE, UNIT_IDS, WEIGHTED_CONTINUOUS,
    PhysicochemistryError, RawNumber, availability, canonical_json_bytes, flow_index,
    load_json, missing_value, plain_json, property_map, require_keys, residue_token,
    resolve_payload, resolve_source, source_flag, source_ref, source_value,
    validate_availability, validate_flag, validate_property_map, validate_provenance,
    validate_residue, validate_source_value, weighted_map,
)
from .verified_io import open_binary, open_text, pins_reads, read_bytes

_EXTENSION_KEYS = {
    "extension_id", "extension_schema_version", "parser", "source_semantics",
    "primary_source", "crosscheck_sources", "provenance", "config",
    "config_missing_reason", "summary", "layer_weighted", "layer_collection",
    "profile", "scalar_fields", "availability", "unsupported_properties", "import_warnings",
}
_GEOMETRY_UNITS = {
    "MinRadius": "_source_units", "MinFreeRadius": "_source_units", "MinBRadius": "_source_units",
    "StartDistance": "_source_units", "EndDistance": "_source_units",
    "Radius": "_source_units", "FreeRadius": "_source_units", "BRadius": "_source_units",
    "Distance": "_source_units", "T": "dimensionless_spline_parameter",
    "X": "angstrom", "Y": "angstrom", "Z": "angstrom",
}


def _integer(value: Any, context: str) -> int:
    raw = value.raw if isinstance(value, RawNumber) else value
    if not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]*", raw):
        raise PhysicochemistryError(f"{context} must be a canonical positive integer")
    return int(raw)


def _xml_list(element: ET.Element | None) -> list[str]:
    if element is None or element.text is None or not element.text.strip():
        return []
    return element.text.strip().split(",")


def _json_list(value: Any, context: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PhysicochemistryError(f"{context} must be an array")
    return value


def _base_extension(source_format: str, source_path: Path, tunnel_index: int, selector: str,
                    provenance: dict[str, Any], crosscheck_sources: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "extension_id": EXTENSION_ID, "extension_schema_version": EXTENSION_SCHEMA_VERSION,
        "parser": {"name": PARSER_NAME, "version": PARSER_VERSION},
        "source_semantics": {
            "format": source_format, "mole_version": MOLE_VERSION,
            "semantics_reference": SEMANTICS_REFERENCE,
            "property_semantics_version": PROPERTY_SEMANTICS_VERSION,
            "chemicalize_predictor_version": None,
            "chemicalize_predictor_missing_reason": "predictor_version_unknown",
            "source_role": "primary_xml" if source_format == "mole_xml" else "primary_json",
            "tunnel_source_index": tunnel_index, "source_selector": selector,
            "geometry_decimal_places": 5 if source_format == "mole_xml" else 3,
        },
        "primary_source": source_ref(source_path, role="primary_xml" if source_format == "mole_xml" else "primary_json"),
        "crosscheck_sources": crosscheck_sources, "provenance": provenance,
        "config": None, "config_missing_reason": "not_embedded",
        "summary": None, "layer_weighted": None, "layer_collection": None, "profile": None,
        "scalar_fields": [], "availability": [],
        "unsupported_properties": [
            availability("summary", name, "unsupported", "unsupported_field")
            for name in ("HbondDonors", "HbondAcceptors", "ElectrostaticPotential", "LigandTransportFreeEnergy")
        ],
        "import_warnings": [],
    }

def _layers(records: list[Any], residue_flow_raw: list[Any], het_residues: list[Any], *,
            source_format: str, numbering: str) -> dict[str, Any]:
    residue_flow = [residue_token(raw, numbering, f"ResidueFlow[{i}]") for i, raw in enumerate(residue_flow_raw)]
    if not all(isinstance(item, str) for item in het_residues):
        raise PhysicochemistryError("HetResidues must contain raw strings")
    layers: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        if source_format == "mole_xml":
            geometry_raw = record.attrib
            properties_raw = record.find("Properties").attrib if record.find("Properties") is not None else None
            residues_raw = _xml_list(record.find("Residues"))
            flows_raw = _xml_list(record.find("FlowIndices"))
        else:
            geometry_raw = record.get("LayerGeometry")
            properties_raw = record.get("Properties")
            residues_raw = _json_list(record.get("Residues"), f"layers[{index}].Residues")
            flows_raw = _json_list(record.get("FlowIndices"), f"layers[{index}].FlowIndices")
        require_keys(geometry_raw, set(LAYER_GEOMETRY_NAMES) | {"LocalMinimum"}, f"layers[{index}].geometry", optional={"Bottleneck"})
        geometry = {name: source_value(geometry_raw[name], _GEOMETRY_UNITS[name], f"layers[{index}].{name}") for name in LAYER_GEOMETRY_NAMES}
        flags = {
            "LocalMinimum": source_flag(geometry_raw["LocalMinimum"], context=f"layers[{index}].LocalMinimum"),
            "Bottleneck": source_flag(geometry_raw.get("Bottleneck"), present="Bottleneck" in geometry_raw, context=f"layers[{index}].Bottleneck"),
        }
        properties = property_map(properties_raw, f"layers[{index}].properties")
        residues = [residue_token(raw, numbering, f"layers[{index}].Residues[{j}]") for j, raw in enumerate(residues_raw)]
        flows = [flow_index(raw, f"layers[{index}].FlowIndices[{j}]") for j, raw in enumerate(flows_raw)]
        if len(residues) != len(flows):
            raise PhysicochemistryError(f"layers[{index}] residue/FlowIndices lengths differ")
        for j, (residue, flow) in enumerate(zip(residues, flows)):
            if flow["value"] >= len(residue_flow):
                raise PhysicochemistryError(f"layers[{index}].FlowIndices[{j}] is out of range")
            if residue_flow[flow["value"]]["raw"] != residue["raw"]:
                raise PhysicochemistryError(f"layers[{index}].FlowIndices[{j}] residue identity differs")
        layers.append({"source_index": index, "geometry": geometry, "flags": flags,
                       "properties": properties, "residues": residues, "flow_indices": flows})
    return {"residue_flow": residue_flow, "het_residues": list(het_residues), "layers": layers}


def _profile(records: list[Any], source_format: str) -> dict[str, Any]:
    points: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        geometry_raw = record.attrib if source_format == "mole_xml" else record
        require_keys(geometry_raw, set(PROFILE_GEOMETRY_NAMES), f"profile[{index}]", optional={"Charge"})
        geometry = {name: source_value(geometry_raw[name], _GEOMETRY_UNITS[name], f"profile[{index}].{name}") for name in PROFILE_GEOMETRY_NAMES}
        scalars = {}
        if "Charge" in geometry_raw:
            scalars["Charge"] = source_value(geometry_raw["Charge"], "mole_profile_point_charge_raw", f"profile[{index}].Charge")
        points.append({"source_index": index, "geometry": geometry, "scalar_values": scalars})
    return {"points": points}

def _charge_field(profile: dict[str, Any], config: dict[str, Any] | None) -> dict[str, Any]:
    points = profile["points"]
    present = ["Charge" in point["scalar_values"] for point in points]
    if any(present) and not all(present):
        raise PhysicochemistryError("point Charge must be present at every point or absent at every point")
    has_charge = bool(present and present[0])
    charge_sources: list[Any] | None = None
    if config is not None:
        charges = config["values"].get("Charges")
        if not isinstance(charges, dict) or not isinstance(charges.get("Sources"), list):
            raise PhysicochemistryError("GPCR Config.Charges.Sources must be an array")
        charge_sources = charges["Sources"]
    if has_charge:
        if charge_sources is None:
            raise PhysicochemistryError("raw point Charge requires embedded charge-source evidence")
        if charge_sources:
            raise PhysicochemistryError("external named scalar fields require separate scientific review")
        for point in points:
            if point["scalar_values"]["Charge"]["value"] != 0:
                raise PhysicochemistryError("empty charge sources with nonzero raw Charge are inconsistent")
        raw_series = {"encoding": "profile_point_field", "point_count": len(points), "present": True, "missing_reason": None}
        analytical = {"encoding": "constant_null", "point_count": len(points), "value": None,
                      "missing_reason": "empty_charge_source_default_zero"}
        reason = "empty_charge_source_default_zero"
        provenance = {"source": "MOLE Tunnel.ToJson default", "default_placeholder": True}
    else:
        raw_series = {"encoding": "absent", "point_count": len(points), "present": False, "missing_reason": "not_present"}
        analytical = {"encoding": "constant_null", "point_count": len(points), "value": None, "missing_reason": "not_present"}
        reason = "not_present"
        provenance = {"source": "not_present_in_source_schema", "default_placeholder": False}
    return {
        "field_id": "mole:Charge", "source_name": "Charge", "semantic_class": "mole_profile_charge",
        "unit": None, "unit_reason": "not_established",
        "charge_source_count": len(charge_sources) if charge_sources is not None else None,
        "raw_series": raw_series, "analytical_series": analytical,
        "display_allowed": False, "provenance": provenance, "_availability_reason": reason,
    }


def _finish_extension(extension: dict[str, Any], summary_raw: dict[str, Any], weighted_raw: dict[str, Any],
                      layers: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    extension["summary"] = property_map(summary_raw, "summary")
    extension["layer_weighted"] = weighted_map(weighted_raw, "layer_weighted")
    extension["layer_collection"] = layers
    extension["profile"] = profile
    charge = _charge_field(profile, extension["config"])
    reason = charge.pop("_availability_reason")
    extension["scalar_fields"] = [charge]
    extension["availability"] = [availability("summary", name) for name in PROPERTY_NAMES]
    extension["availability"] += [availability("layer", name) for name in PROPERTY_NAMES]
    extension["availability"] += [availability("layer_weighted", name) for name in WEIGHTED_CONTINUOUS]
    extension["availability"] += [availability("layer_weighted", name, "unavailable", "not_exported")
                                  for name in PROPERTY_NAMES if name not in WEIGHTED_CONTINUOUS]
    extension["availability"].append(availability("scalar", "Charge", "unavailable", reason))
    return extension

def read_mole_xml(path: str | Path, tunnel_id: str, provenance: dict[str, Any], *,
                  crosscheck_sources: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    source = Path(path)
    try:
        with open_binary(source) as handle:
            root = ET.parse(handle).getroot()
    except (ET.ParseError, OSError) as exc:
        raise PhysicochemistryError(f"invalid MOLE XML {source.name}: {exc}") from exc
    if root.tag != "Tunnels":
        raise PhysicochemistryError("MOLE XML root must be Tunnels")
    if root.find("Exception") is not None:
        raise PhysicochemistryError("xml_export_exception: XML is an error document, not an empty tunnel inventory")
    if root.attrib.get("Version") != MOLE_VERSION:
        raise PhysicochemistryError(f"unsupported_mole_version: {root.attrib.get('Version')!r}")
    records = root.findall("Tunnel")
    if not records:
        raise PhysicochemistryError("MOLE XML contains no tunnels")
    _integer(tunnel_id, "XML tunnel_id")
    matches = [i for i, record in enumerate(records) if record.attrib.get("Id") == tunnel_id]
    if len(matches) != 1:
        raise PhysicochemistryError(f"MOLE XML tunnel selector is missing or duplicated: {tunnel_id}")
    index = matches[0]
    record = records[index]
    layers_node = record.find("Layers")
    if layers_node is None:
        raise PhysicochemistryError(f"XML tunnel {tunnel_id} has no Layers")
    extension = _base_extension("mole_xml", source, index, f"/Tunnels/Tunnel[@Id='{tunnel_id}']",
                                provenance, crosscheck_sources or [])
    layers = _layers(layers_node.findall("Layer"), _xml_list(layers_node.find("ResidueFlow")),
                     _xml_list(layers_node.find("HetResidues")), source_format="mole_xml", numbering="deposited_pdb")
    profile = _profile(record.findall("Profile/Node"), "mole_xml")
    weighted = layers_node.find("LayerWeightedProperties")
    properties = record.find("Properties")
    if weighted is None or properties is None:
        raise PhysicochemistryError(f"XML tunnel {tunnel_id} lacks summary or weighted properties")
    _finish_extension(extension, properties.attrib, weighted.attrib, layers, profile)
    return extension

def read_mole_json(path: str | Path, tunnel_id: str, provenance: dict[str, Any], *,
                   crosscheck_sources: list[dict[str, Any]] | None = None,
                   _root: dict[str, Any] | None = None) -> dict[str, Any]:
    source = Path(path)
    root = load_json(source, raw_numbers=True) if _root is None else _root
    require_keys(root, {"Version", "Channels", "Config"}, "MOLE JSON",
                 optional={"Cavities", "FoundOrigin", "Origins", "Timing"})
    if root["Version"] != MOLE_VERSION:
        raise PhysicochemistryError(f"unsupported_mole_version: {root['Version']!r}")
    channels = require_keys(root["Channels"], {"Tunnels"}, "MOLE JSON Channels",
                            optional={"MergedPores", "Pores", "Paths"})
    records = channels["Tunnels"]
    if not isinstance(records, list) or not records:
        raise PhysicochemistryError("MOLE JSON contains no tunnels")
    requested = _integer(tunnel_id, "JSON tunnel_id")
    matches = []
    for i, candidate in enumerate(records):
        if isinstance(candidate, dict) and "Id" in candidate and _integer(candidate["Id"], f"Tunnels[{i}].Id") == requested:
            matches.append(i)
    if len(matches) != 1:
        raise PhysicochemistryError(f"MOLE JSON tunnel selector is missing or duplicated: {tunnel_id}")
    index = matches[0]
    record = records[index]
    layers_node = require_keys(record.get("Layers"), {"LayerWeightedProperties", "LayersInfo", "ResidueFlow", "HetResidues"}, f"Tunnels[{index}].Layers")
    extension = _base_extension("mole_json", source, index, f"/Channels/Tunnels/{index}",
                                provenance, crosscheck_sources or [])
    extension["config"] = {"format": "mole_json", "source_pointer": "/Config", "values": plain_json(root["Config"])}
    extension["config_missing_reason"] = None
    layers = _layers(_json_list(layers_node["LayersInfo"], "LayersInfo"),
                     _json_list(layers_node["ResidueFlow"], "ResidueFlow"),
                     _json_list(layers_node["HetResidues"], "HetResidues"),
                     source_format="mole_json", numbering="author_mmcif")
    profile = _profile(_json_list(record.get("Profile"), "Profile"), "mole_json")
    _finish_extension(extension, record.get("Properties"), layers_node["LayerWeightedProperties"], layers, profile)
    return extension

@pins_reads
def materialize_collection(extension: dict[str, Any], kind: str, base: str | Path) -> dict[str, Any]:
    if kind not in {"layer_collection", "profile"}:
        raise ValueError(kind)
    value = extension[kind]
    if isinstance(value, dict) and "path" in value:
        _path, value = resolve_payload(value, base, f"{kind} payload")
        count_key = "layers" if kind == "layer_collection" else "points"
        if value.get(count_key) is None or len(value[count_key]) != extension[kind]["item_count"]:
            raise PhysicochemistryError(f"{kind} payload item_count differs from payload")
    return value


def _validate_layers(collection: Any, context: str) -> dict[str, Any]:
    require_keys(collection, {"residue_flow", "het_residues", "layers"}, context)
    residue_flow = collection["residue_flow"]
    if not isinstance(residue_flow, list):
        raise PhysicochemistryError(f"{context}.residue_flow must be an array")
    for i, residue in enumerate(residue_flow):
        validate_residue(residue, f"{context}.residue_flow[{i}]")
    if not isinstance(collection["het_residues"], list) or not all(isinstance(x, str) for x in collection["het_residues"]):
        raise PhysicochemistryError(f"{context}.het_residues must contain raw strings")
    layers = collection["layers"]
    if not isinstance(layers, list) or not layers:
        raise PhysicochemistryError(f"{context}.layers must be a nonempty array")
    for i, layer in enumerate(layers):
        require_keys(layer, {"source_index", "geometry", "flags", "properties", "residues", "flow_indices"}, f"{context}.layers[{i}]")
        if layer["source_index"] != i:
            raise PhysicochemistryError(f"{context}.layers[{i}] source_index is not canonical")
        require_keys(layer["geometry"], set(LAYER_GEOMETRY_NAMES), f"{context}.layers[{i}].geometry")
        for name in LAYER_GEOMETRY_NAMES:
            validate_source_value(layer["geometry"][name], f"{context}.layers[{i}].{name}",
                                  unit=_GEOMETRY_UNITS[name], require_present=True)
        require_keys(layer["flags"], {"LocalMinimum", "Bottleneck"}, f"{context}.layers[{i}].flags")
        validate_flag(layer["flags"]["LocalMinimum"], f"{context}.layers[{i}].LocalMinimum", optional=False)
        validate_flag(layer["flags"]["Bottleneck"], f"{context}.layers[{i}].Bottleneck", optional=True)
        validate_property_map(layer["properties"], f"{context}.layers[{i}].properties")
        residues = layer["residues"]
        flows = layer["flow_indices"]
        if not isinstance(residues, list) or not isinstance(flows, list) or len(residues) != len(flows):
            raise PhysicochemistryError(f"{context}.layers[{i}] residue/flow lengths differ")
        for j, residue in enumerate(residues):
            validate_residue(residue, f"{context}.layers[{i}].residues[{j}]")
            require_keys(flows[j], {"raw", "value"}, f"{context}.layers[{i}].flow_indices[{j}]")
            expected = flow_index(flows[j]["raw"], f"{context}.layers[{i}].flow_indices[{j}]")
            if flows[j] != expected or expected["value"] >= len(residue_flow):
                raise PhysicochemistryError(f"{context}.layers[{i}].flow_indices[{j}] is invalid")
            if residue_flow[expected["value"]]["raw"] != residue["raw"]:
                raise PhysicochemistryError(f"{context}.layers[{i}].flow_indices[{j}] identity differs")
    return collection

def _validate_profile(collection: Any, context: str) -> dict[str, Any]:
    require_keys(collection, {"points"}, context)
    points = collection["points"]
    if not isinstance(points, list) or not points:
        raise PhysicochemistryError(f"{context}.points must be a nonempty array")
    for i, point in enumerate(points):
        require_keys(point, {"source_index", "geometry", "scalar_values"}, f"{context}.points[{i}]")
        if point["source_index"] != i:
            raise PhysicochemistryError(f"{context}.points[{i}] source_index is not canonical")
        require_keys(point["geometry"], set(PROFILE_GEOMETRY_NAMES), f"{context}.points[{i}].geometry")
        for name in PROFILE_GEOMETRY_NAMES:
            validate_source_value(point["geometry"][name], f"{context}.points[{i}].{name}",
                                  unit=_GEOMETRY_UNITS[name], require_present=True)
        if not isinstance(point["scalar_values"], dict) or set(point["scalar_values"]) - {"Charge"}:
            raise PhysicochemistryError(f"{context}.points[{i}] has unreviewed scalar fields")
        if "Charge" in point["scalar_values"]:
            validate_source_value(point["scalar_values"]["Charge"], f"{context}.points[{i}].Charge",
                                  unit="mole_profile_point_charge_raw", require_present=True)
    return collection


def _validate_semantics(value: Any, source_format: str) -> None:
    keys = {"format", "mole_version", "semantics_reference", "property_semantics_version",
            "chemicalize_predictor_version", "chemicalize_predictor_missing_reason",
            "source_role", "tunnel_source_index", "source_selector", "geometry_decimal_places"}
    require_keys(value, keys, "source_semantics")
    expected = {
        "format": source_format, "mole_version": MOLE_VERSION, "semantics_reference": SEMANTICS_REFERENCE,
        "property_semantics_version": PROPERTY_SEMANTICS_VERSION,
        "chemicalize_predictor_version": None,
        "chemicalize_predictor_missing_reason": "predictor_version_unknown",
        "source_role": "primary_xml" if source_format == "mole_xml" else "primary_json",
        "geometry_decimal_places": 5 if source_format == "mole_xml" else 3,
    }
    for key, expected_value in expected.items():
        if value[key] != expected_value:
            raise PhysicochemistryError(f"source_semantics.{key} is inconsistent: {value[key]!r}")
    if isinstance(value["tunnel_source_index"], bool) or not isinstance(value["tunnel_source_index"], int) \
            or value["tunnel_source_index"] < 0 or not isinstance(value["source_selector"], str) \
            or not value["source_selector"]:
        raise PhysicochemistryError("source selector/index is invalid")


def _validate_scalar(extension: dict[str, Any], points: list[dict[str, Any]]) -> None:
    fields = extension["scalar_fields"]
    if not isinstance(fields, list) or len(fields) != 1:
        raise PhysicochemistryError("this stage requires exactly one reviewed Charge scalar descriptor")
    field = require_keys(fields[0], {
        "field_id", "source_name", "semantic_class", "unit", "unit_reason", "charge_source_count",
        "raw_series", "analytical_series", "display_allowed", "provenance"
    }, "scalar_fields[0]")
    if field["field_id"] != "mole:Charge" or field["source_name"] != "Charge" \
            or field["semantic_class"] != "mole_profile_charge" or field["unit"] is not None \
            or field["unit_reason"] != "not_established" or field["display_allowed"] is not False:
        raise PhysicochemistryError("Charge scalar metadata is inconsistent")
    raw = require_keys(field["raw_series"], {"encoding", "point_count", "present", "missing_reason"}, "raw_series")
    analytical = require_keys(field["analytical_series"], {"encoding", "point_count", "value", "missing_reason"}, "analytical_series")
    if raw["point_count"] != len(points) or analytical["point_count"] != len(points) \
            or analytical["encoding"] != "constant_null" or analytical["value"] is not None:
        raise PhysicochemistryError("scalar point counts/constant-null representation are inconsistent")
    present = ["Charge" in point["scalar_values"] for point in points]
    if any(present) and not all(present):
        raise PhysicochemistryError("point Charge presence is inconsistent")
    has_charge = bool(present and present[0])
    expected_reason = "empty_charge_source_default_zero" if has_charge else "not_present"
    if raw["encoding"] != ("profile_point_field" if has_charge else "absent") \
            or raw["present"] is not has_charge or raw["missing_reason"] != (None if has_charge else "not_present") \
            or analytical["missing_reason"] != expected_reason:
        raise PhysicochemistryError("raw/analytical Charge masking is inconsistent")
    if has_charge:
        if field["charge_source_count"] != 0 or any(point["scalar_values"]["Charge"]["value"] != 0 for point in points):
            raise PhysicochemistryError("default-zero Charge requires empty sources and all-zero raw values")
    elif field["charge_source_count"] is not None:
        raise PhysicochemistryError("absent Charge cannot declare charge sources")

def validate_member_extension(extension: Any, base: str | Path) -> dict[str, Any]:
    require_keys(extension, _EXTENSION_KEYS, "physicochemistry")
    if extension["extension_id"] != EXTENSION_ID or extension["extension_schema_version"] != EXTENSION_SCHEMA_VERSION:
        raise PhysicochemistryError(f"unsupported physicochemistry schema version: {extension.get('extension_schema_version')!r}")
    require_keys(extension["parser"], {"name", "version"}, "parser")
    if extension["parser"] != {"name": PARSER_NAME, "version": PARSER_VERSION}:
        raise PhysicochemistryError("unreviewed parser identity/version")
    source_format = extension["source_semantics"].get("format") if isinstance(extension["source_semantics"], dict) else None
    if source_format not in {"mole_xml", "mole_json"}:
        raise PhysicochemistryError(f"unsupported source format: {source_format!r}")
    _validate_semantics(extension["source_semantics"], source_format)
    resolve_source(extension["primary_source"], base, "primary_source")
    if not isinstance(extension["crosscheck_sources"], list):
        raise PhysicochemistryError("crosscheck_sources must be an array")
    for i, reference in enumerate(extension["crosscheck_sources"]):
        resolve_source(reference, base, f"crosscheck_sources[{i}]")
    validate_provenance(extension["provenance"])
    if source_format == "mole_xml":
        if extension["config"] is not None or extension["config_missing_reason"] != "not_embedded":
            raise PhysicochemistryError("CYP XML config must be null with not_embedded")
    else:
        require_keys(extension["config"], {"format", "source_pointer", "values"}, "config")
        if extension["config"]["format"] != "mole_json" or extension["config"]["source_pointer"] != "/Config" \
                or not isinstance(extension["config"]["values"], dict) or extension["config_missing_reason"] is not None:
            raise PhysicochemistryError("GPCR JSON config is inconsistent")
    validate_property_map(extension["summary"], "summary")
    validate_property_map(extension["layer_weighted"], "layer_weighted", weighted=True)
    layers = _validate_layers(materialize_collection(extension, "layer_collection", base), "layer_collection")
    profile = _validate_profile(materialize_collection(extension, "profile", base), "profile")
    _validate_scalar(extension, profile["points"])
    map_layers_to_points(layers["layers"], profile["points"], quantum=source_quantum(source_format))

    avail = extension["availability"]
    if not isinstance(avail, list) or len(avail) != 34:
        raise PhysicochemistryError("availability must contain all 34 property/level records")
    seen = set()
    for i, item in enumerate(avail):
        validate_availability(item, f"availability[{i}]")
        key = (item["level"], item["property"])
        if key in seen:
            raise PhysicochemistryError(f"duplicate availability record: {key}")
        seen.add(key)
        if item["level"] in {"summary", "layer"} and item["status"] != "available":
            raise PhysicochemistryError(f"required {key} availability cannot be unavailable")
        if item["level"] == "layer_weighted":
            expected = "available" if item["property"] in WEIGHTED_CONTINUOUS else "unavailable"
            reason = None if expected == "available" else "not_exported"
            if item["status"] != expected or item["reason"] != reason:
                raise PhysicochemistryError(f"weighted availability is inconsistent for {item['property']}")
    expected_keys = {("summary", name) for name in PROPERTY_NAMES} | {("layer", name) for name in PROPERTY_NAMES} \
        | {("layer_weighted", name) for name in PROPERTY_NAMES} | {("scalar", "Charge")}
    if seen != expected_keys:
        raise PhysicochemistryError("availability keys do not match the scientific registry")
    unsupported = extension["unsupported_properties"]
    if not isinstance(unsupported, list) or len(unsupported) != 4:
        raise PhysicochemistryError("unsupported property registry is incomplete")
    for i, item in enumerate(unsupported):
        validate_availability(item, f"unsupported_properties[{i}]")
        if item["status"] != "unsupported" or item["reason"] != "unsupported_field":
            raise PhysicochemistryError("unsupported property reason is inconsistent")
    warnings = extension["import_warnings"]
    if not isinstance(warnings, list):
        raise PhysicochemistryError("import_warnings must be an array")
    for i, warning in enumerate(warnings):
        require_keys(warning, {"code", "message"}, f"import_warnings[{i}]")
        if warning["code"] not in {"xml_export_exception", "unsupported_field"} \
                or not isinstance(warning["message"], str) \
                or re.search(r"(?:[A-Za-z]:[\\/]|/(?:home|mnt|Users|tmp)/)", warning["message"]):
            raise PhysicochemistryError("warning code is unreviewed or message leaks a local path")
    return extension

def mapping_for_member(extension: dict[str, Any], base: str | Path) -> dict[str, Any]:
    layers = materialize_collection(extension, "layer_collection", base)
    profile = materialize_collection(extension, "profile", base)
    return map_layers_to_points(layers["layers"], profile["points"],
                                quantum=source_quantum(extension["source_semantics"]["format"]))


def assert_primary_consistency(extension: dict[str, Any], tunnel_id: str, base: str | Path,
                               _root: dict[str, Any] | None = None) -> None:
    primary = resolve_source(extension["primary_source"], base, "primary_source")
    source_format = extension["source_semantics"]["format"]
    if source_format == "mole_xml":
        expected = read_mole_xml(primary, tunnel_id, extension["provenance"],
                                 crosscheck_sources=extension["crosscheck_sources"])
    else:
        expected = read_mole_json(primary, tunnel_id, extension["provenance"],
                                  crosscheck_sources=extension["crosscheck_sources"], _root=_root)
    for key in ("summary", "layer_weighted", "scalar_fields", "availability", "config", "config_missing_reason"):
        if canonical_json_bytes(extension[key]) != canonical_json_bytes(expected[key]):
            raise PhysicochemistryError(f"normalized {key} differs from pinned primary source")
    for key in ("layer_collection", "profile"):
        actual = materialize_collection(extension, key, base)
        if canonical_json_bytes(actual) != canonical_json_bytes(expected[key]):
            raise PhysicochemistryError(f"normalized {key} differs from pinned primary source")
    for key in ("tunnel_source_index", "source_selector"):
        if extension["source_semantics"][key] != expected["source_semantics"][key]:
            raise PhysicochemistryError(f"normalized source selector differs for {key}")


def import_member_extension(member: dict[str, Any], base: str | Path) -> dict[str, Any] | None:
    extension = member.get("physicochemistry")
    if extension is None:
        return None
    validate_member_extension(extension, base)
    assert_primary_consistency(extension, member["tunnel_id"], base)
    # Import here avoids a module cycle: source preparation uses this module's
    # readers, while asserted provenance must undergo the same evidence checks.
    from .physicochemistry_source import _identity, _validate_crosschecks
    _validate_crosschecks(extension, member["tunnel_id"], Path(base), identity=_identity(member))
    return extension

def compare_profile_to_pdb(profile: dict[str, Any], pdb_path: str | Path) -> dict[str, Any]:
    from .mole import read_mole_profile
    parsed = read_mole_profile(pdb_path, layout="standard")
    points = profile["points"]
    if len(points) != len(parsed.points):
        raise PhysicochemistryError(f"profile/PDB point count differs: {len(points)} versus {len(parsed.points)}")
    max_coordinate = Decimal(0)
    max_distance = Decimal(0)
    max_radius = Decimal(0)
    for index, (point, pdb) in enumerate(zip(points, parsed.points)):
        geometry = point["geometry"]
        for name, actual in (("X", pdb.x), ("Y", pdb.y), ("Z", pdb.z)):
            delta = abs(Decimal(geometry[name]["raw"]) - Decimal(str(actual)))
            max_coordinate = max(max_coordinate, delta)
        max_distance = max(max_distance, abs(Decimal(geometry["Distance"]["raw"]) - Decimal(str(pdb.distance))))
        max_radius = max(max_radius, abs(Decimal(geometry["Radius"]["raw"]) - Decimal(str(pdb.radius))))
    tolerance = Decimal("0.0050001")
    if max_coordinate != 0 or max_distance > tolerance or max_radius > tolerance:
        raise PhysicochemistryError(
            f"profile/PDB association failed at export precision: coordinate={max_coordinate}, "
            f"distance={max_distance}, radius={max_radius}"
        )
    return {
        "status": "passed", "point_count": len(points),
        "max_coordinate_delta_angstrom": float(max_coordinate),
        "max_distance_delta_source_units": float(max_distance),
        "max_radius_delta_source_units": float(max_radius),
        "tolerance_basis": "exact coordinates; distance/radius absolute export-rounding envelope <=0.0050001 source units",
        "missing_reason": None,
    }


def verify_gzip_pair(json_path: str | Path, gzip_path: str | Path) -> None:
    with open_binary(gzip_path) as raw, gzip.GzipFile(fileobj=raw) as handle:
        decompressed = handle.read()
    if decompressed != read_bytes(json_path):
        raise PhysicochemistryError("gzip payload is not byte-identical to pinned primary JSON")


def verify_exception_xml(path: str | Path) -> None:
    try:
        with open_binary(path) as handle:
            root = ET.parse(handle).getroot()
    except (ET.ParseError, OSError) as exc:
        raise PhysicochemistryError(f"invalid exception XML: {exc}") from exc
    if root.tag != "Tunnels" or root.attrib.get("Version") != MOLE_VERSION \
            or root.find("Exception") is None or root.find("Tunnel") is not None:
        raise PhysicochemistryError("expected a versioned exception-only Tunnels document")


def crosscheck_summary_csv(extension: dict[str, Any], csv_path: str | Path, tunnel_id: str) -> dict[str, Any]:
    with open_text(csv_path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    matches = [item for item in rows if item.get("Id", "").startswith(f"T{tunnel_id}C")]
    if len(matches) != 1:
        raise PhysicochemistryError(f"summary CSV tunnel {tunnel_id} row is missing or ambiguous")
    row = matches[0]
    for name in WEIGHTED_CONTINUOUS:
        expected = Decimal(extension["layer_weighted"][name]["raw"])
        actual = Decimal(row[name])
        if actual != expected:
            raise PhysicochemistryError(f"summary CSV {name} is not layer-weighted source value: {actual} != {expected}")
    for name in ("Charge", "Ionizable"):
        if Decimal(row[name]) != Decimal(extension["summary"][name]["raw"]):
            raise PhysicochemistryError(f"summary CSV {name} differs from unweighted source copy")
    return {"status": "passed", "continuous_namespace": "layer_weighted", "copied_count_namespace": "summary"}


def crosscheck_layer_csv(extension: dict[str, Any], csv_path: str | Path) -> dict[str, Any]:
    layers = extension["layer_collection"]["layers"]
    with open_text(csv_path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames and {"NumPositives", "NumNegatives"}.intersection(reader.fieldnames):
            raise PhysicochemistryError("reviewed layer CSV unexpectedly contains omitted count columns")
        rows = list(reader)
    if len(rows) != len(layers):
        raise PhysicochemistryError("layer CSV row count differs from source layers")
    maximum = Decimal(0)
    geometry_map = {"Radius": "MinRadius", "FreeRadius": "MinFreeRadius", "BRadius": "MinBRadius",
                    "StartDistance": "StartDistance", "EndDistance": "EndDistance"}
    for index, (row, layer) in enumerate(zip(rows, layers)):
        if row.get("LayerId") != str(index + 1):
            raise PhysicochemistryError(f"layer CSV identity differs at row {index + 1}")
        for csv_name, source_name in geometry_map.items():
            delta = abs(Decimal(row[csv_name]) - Decimal(layer["geometry"][source_name]["raw"]))
            maximum = max(maximum, delta)
        if source_flag(row["LocalMinimum"])["value"] != layer["flags"]["LocalMinimum"]["value"]:
            raise PhysicochemistryError(f"layer CSV LocalMinimum differs at row {index + 1}")
        for name in ("Charge", "Ionizable", "Hydropathy", "Hydrophobicity", "Polarity", "Mutability", "LogP", "LogD", "LogS"):
            if Decimal(row[name]) != Decimal(layer["properties"][name]["raw"]):
                raise PhysicochemistryError(f"layer CSV {name} differs at row {index + 1}")
    if maximum > Decimal("0.0050001"):
        raise PhysicochemistryError(f"layer CSV geometry exceeds two-decimal export rounding: {maximum}")
    return {"status": "passed", "row_count": len(rows), "max_geometry_delta_source_units": float(maximum),
            "intentional_omissions": ["NumPositives", "NumNegatives"]}
