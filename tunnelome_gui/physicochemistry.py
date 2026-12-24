"""Lazy, bounded and provenance-safe physicochemistry for the local GUI."""
from __future__ import annotations

import hashlib
import re
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from tunnelome_core.physicochemistry import materialize_collection
from tunnelome_core.physicochemistry_mapping import map_layers_to_points, source_quantum
from tunnelome_core.physicochemistry_export import (
    PHYSICOCHEMISTRY_EXPORT_DOCUMENTS,
    physicochemistry_documents_from_records,
)
from tunnelome_core.physicochemistry_model import (
    EXTENSION_SCHEMA_VERSION, PROPERTY_NAMES, UNIT_IDS,
    canonical_json_bytes, missing_value,
)

PC_CACHE_DATASETS = 4
PC_CACHE_TOTAL_BYTES = 256 * 1024 * 1024
PC_CACHE_DATASET_BYTES = 128 * 1024 * 1024
PC_CACHE_SERIES_BYTES = 16 * 1024 * 1024
MAX_LAYERS = 2000
MAX_POINTS = 10000
LOCAL_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\|~[/\\])")

PROPERTY_DETAILS = {
    "Hydropathy": ("Kyte–Doolittle hydropathy index", "diverging"),
    "Hydrophobicity": ("Normalized Cid hydrophobicity index", "diverging"),
    "Polarity": ("Zimmerman residue polarity index", "sequential"),
    "Mutability": ("Jones relative mutability index", "sequential"),
    "LogP": ("Chemicalize fragment LogP", "diverging"),
    "LogD": ("Chemicalize fragment LogD at pH 7.4", "diverging"),
    "LogS": ("Chemicalize LogS, log10(mol/L) at pH 7.4; source unit stripped", "diverging"),
    "Charge": ("MOLE formal-charge table sum; not electrostatic potential", "diverging"),
    "Ionizable": ("MOLE source-table ionizable-residue count", "sequential"),
    "NumPositives": ("MOLE source-table positive-residue count", "sequential"),
    "NumNegatives": ("MOLE source-table negative-residue count", "sequential"),
}


def property_registry() -> list[dict[str, Any]]:
    return [{
        "name": name, "label": PROPERTY_DETAILS[name][0], "unit": UNIT_IDS[name],
        "legend_scale": PROPERTY_DETAILS[name][1],
        "semantics_note": "Original MOLE source scale; no conversion or pooling with other properties.",
    } for name in PROPERTY_NAMES]


def _encoded_size(value: Any) -> int:
    if isinstance(value, bytes):
        return len(value)
    if isinstance(value, dict):
        return sum(_encoded_size(key) + _encoded_size(item) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return sum(_encoded_size(item) for item in value)
    try:
        return len(canonical_json_bytes(value))
    except (TypeError, ValueError):
        return sys.getsizeof(value)


@dataclass
class _CacheEntry:
    value: Any
    size: int
    dataset_id: str


class BoundedLRU:
    """Thread-safe byte-accounted LRU with per-dataset and series limits."""
    def __init__(self, name: str, max_entries: int, max_bytes: int,
                 max_item_bytes: int, dataset_bytes: int | None = None):
        self.name = name
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.max_item_bytes = max_item_bytes
        self.dataset_bytes = dataset_bytes
        self._entries: OrderedDict[Any, _CacheEntry] = OrderedDict()
        self._lock = threading.RLock()
        self._stats = {"hits": 0, "misses": 0, "puts": 0, "evictions": 0, "bypassed": 0}


    def get(self, key: Any) -> tuple[bool, Any]:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._stats["misses"] += 1
                return False, None
            self._entries.move_to_end(key)
            self._stats["hits"] += 1
            return True, entry.value

    def put(self, key: Any, value: Any, *, dataset_id: str, size: int | None = None) -> bool:
        amount = _encoded_size(value) if size is None else int(size)
        if amount < 0:
            raise ValueError("negative cache item size")
        with self._lock:
            if amount > self.max_item_bytes:
                self._stats["bypassed"] += 1
                self._entries.pop(key, None)
                return False
            self._entries.pop(key, None)
            self._entries[key] = _CacheEntry(value, amount, dataset_id)
            self._stats["puts"] += 1
            self._enforce(dataset_id)
            return key in self._entries

    def _enforce(self, preferred_dataset: str) -> None:
        while True:
            total = sum(item.size for item in self._entries.values())
            datasets = {item.dataset_id for item in self._entries.values()}
            per_dataset = sum(item.size for item in self._entries.values()
                              if item.dataset_id == preferred_dataset)
            over_dataset = self.dataset_bytes is not None and per_dataset > self.dataset_bytes
            if len(self._entries) <= self.max_entries and total <= self.max_bytes \
                    and len(datasets) <= PC_CACHE_DATASETS and not over_dataset:
                break
            other = next((key for key, item in self._entries.items()
                          if len(datasets) > PC_CACHE_DATASETS and item.dataset_id != preferred_dataset), None)
            victim = other if other is not None else next(iter(self._entries))
            self._entries.pop(victim)
            self._stats["evictions"] += 1

    def invalidate_dataset(self, dataset_id: str) -> None:
        with self._lock:
            for key in [key for key, item in self._entries.items() if item.dataset_id == dataset_id]:
                self._entries.pop(key)

    def clear(self) -> None:
        """Compatibility with the former dictionary-backed geometry cache."""
        with self._lock:
            self._entries.clear()

    def diagnostics(self) -> dict[str, Any]:
        with self._lock:
            datasets: dict[str, int] = {}
            for item in self._entries.values():
                datasets[item.dataset_id] = datasets.get(item.dataset_id, 0) + item.size
            return {
                **self._stats, "entries": len(self._entries), "bytes": sum(datasets.values()),
                "dataset_bytes": datasets, "dataset_count": len(datasets),
                "limits": {"entries": self.max_entries, "bytes": self.max_bytes,
                           "item_bytes": self.max_item_bytes, "dataset_bytes": self.dataset_bytes,
                           "datasets": PC_CACHE_DATASETS},
            }


class PhysicochemistryStoreError(ValueError):
    def __init__(self, message: str, *, status: int = 422, code: str = "physicochemistry_invalid"):
        super().__init__(message)
        self.status = status
        self.code = code


def _fail(message: str, *, status: int = 422, code: str = "physicochemistry_invalid") -> None:
    raise PhysicochemistryStoreError(message, status=status, code=code)


def _range(start: Any, limit: Any, maximum: int) -> tuple[int, int]:
    if isinstance(start, bool) or isinstance(limit, bool):
        _fail("Range start/limit must be integers.", status=400, code="invalid_range")
    try:
        first, count = int(start), int(limit)
    except (TypeError, ValueError):
        _fail("Range start/limit must be integers.", status=400, code="invalid_range")
    if str(start) != str(first) or str(limit) != str(count) or first < 0 or count < 1 or count > maximum:
        _fail(f"Range requires start >= 0 and 1 <= limit <= {maximum}.",
              status=400, code="invalid_range")
    return first, count


def _safe_source(reference: dict[str, Any]) -> dict[str, Any]:
    path = re.split(r"[/\\]", str(reference.get("path") or "unknown"))[-1]
    result = {"path": path, "sha256": reference.get("sha256")}
    result.update({key: reference[key] for key in ("role", "size_bytes", "encoding", "item_count")
                   if key in reference})
    return result


class PhysicochemistryStore:
    """Member/property/range reads over the loader's verified import context."""
    def __init__(self, context_provider: Callable[[str], dict[str, Any]]):
        self.context_provider = context_provider
        self.cache = BoundedLRU("physicochemistry", 256, PC_CACHE_TOTAL_BYTES,
                                PC_CACHE_SERIES_BYTES, PC_CACHE_DATASET_BYTES)
        self._lock = threading.RLock()
        self._counters = {"payload_reads": 0, "mapping_computations": 0, "exports_computed": 0,
                          "payload_read_time_ms_total": 0.0, "mapping_time_ms_total": 0.0}

    @staticmethod
    def content_key(directory: Path, manifest_sha256: str, manifest: dict[str, Any]) -> str:
        references = []
        for member in manifest.get("members", []):
            extension = member.get("physicochemistry") if isinstance(member, dict) else None
            if not isinstance(extension, dict):
                continue
            for key in ("primary_source", "layer_collection", "profile"):
                reference = extension.get(key)
                if isinstance(reference, dict):
                    references.append((member.get("member_id"), key, reference.get("sha256")))
            for reference in extension.get("crosscheck_sources", []):
                references.append((str(member.get("member_id")), str(reference.get("role")), reference.get("sha256")))
        root_generation = hashlib.sha256(str(directory.resolve()).encode("utf-8")).hexdigest()
        payload = {"root_generation": root_generation, "manifest_sha256": manifest_sha256,
                   "references": sorted(references)}
        return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()

    def diagnostics(self) -> dict[str, Any]:
        with self._lock:
            return {**self._counters, "cache": self.cache.diagnostics()}

    @staticmethod
    def _identity(member: dict[str, Any]) -> dict[str, Any]:
        return {
            "member_id": member["member_id"], "pdb_id": member["pdb_id"].lower(),
            "chain_id": member["chain_id"],
            "mole_structure_chain_id": member.get("mole_structure_chain_id", member["chain_id"]),
            "domain_id": member["domain_id"],
            "tunnel_id": member["tunnel_id"], "structure_unit_id": f"pdb:{member['pdb_id'].lower()}",
            "redundancy_group_id": None, "redundancy_provenance": None,
        }

    @staticmethod
    def _member(context: dict[str, Any], member_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        member = next((item for item in context["manifest"].get("members", [])
                       if item.get("member_id") == member_id), None)
        if member is None:
            _fail(f"Unknown physicochemistry member {member_id!r}.", status=404, code="member_not_found")
        extension = context["imported"].physicochemistry_members.get(member_id)
        if extension is None:
            _fail(f"Physicochemistry is not available for {member_id}.",
                  status=404, code="physicochemistry_not_available")
        return member, extension

    def descriptor(self, context: dict[str, Any]) -> dict[str, Any]:
        dataset_id = context["dataset_id"]
        imported = context["imported"]
        members = {}
        for member in context["manifest"].get("members", []):
            member_id = member.get("member_id")
            extension = imported.physicochemistry_members.get(member_id)
            if extension is None:
                continue
            members[member_id] = {
                "member_id": member_id,
                "layer_count": self._item_count(extension, "layer_collection", "layers"),
                "point_count": self._item_count(extension, "profile", "points"),
                "availability": extension["availability"],
                "scalar_fields": [{key: value for key, value in field.items() if key != "provenance"}
                                  for field in extension["scalar_fields"]],
                "source_format": extension["source_semantics"]["format"],
                "summary_endpoint": f"/api/datasets/{dataset_id}/physicochemistry/{member_id}/summary",
                "layers_endpoint": f"/api/datasets/{dataset_id}/physicochemistry/{member_id}/layers",
            }
        return {
            "extension_schema_version": EXTENSION_SCHEMA_VERSION,
            "available": bool(members), "content_key": context["content_key"], "members": members,
            "property_registry": property_registry() if members else [],
            "export_documents": list(PHYSICOCHEMISTRY_EXPORT_DOCUMENTS) if members else [],
            "scientific_scope": {
                "source_analysis_eligible": bool(members),
                "aligned_geometry_eligibility_independent": True,
                "aligned_property_statistics_performed": False,
                "unit_conversion_performed": False, "missing_values_interpolated": False,
                "source_distance_axis": "MOLE Distance (_source_units)",
                "geometric_axis": "Cartesian geometric arc length (angstrom); display only",
            },
            "cache": self.diagnostics(),
        }

    @staticmethod
    def _item_count(extension: dict[str, Any], kind: str, key: str) -> int:
        reference = extension[kind]
        return reference["item_count"] if "item_count" in reference else len(reference[key])

    def summary(self, dataset_id: str, member_id: str) -> dict[str, Any]:
        context = self.context_provider(dataset_id)
        member, extension = self._member(context, member_id)
        omissions: list[str] = []
        geometry_member = next(item for item in context["analysis"]["members"]
                               if item["tunnel_id"] == member_id)
        return {
            "dataset_id": dataset_id, "content_key": context["content_key"],
            "identity": self._identity(member),
            "namespaces": {
                "summary": {
                    "label": "Original MOLE summary — Tunnel.Properties",
                    "description": "Unweighted source summary; source counts and layer-occurrence averages, not GUI calculations.",
                    "properties": extension["summary"],
                },
                "layer_weighted": {
                    "label": "MOLE layer-weighted properties — LayerWeightedProperties",
                    "description": "Separate source-weighted namespace; Charge and count fields are not exported, never copied or averaged.",
                    "properties": extension["layer_weighted"],
                },
            },
            "property_registry": property_registry(),
            "parser": extension["parser"], "source_semantics": extension["source_semantics"],
            "primary_source": _safe_source(extension["primary_source"]),
            "crosscheck_sources": [_safe_source(item) for item in extension["crosscheck_sources"]],
            "provenance": extension["provenance"], "availability": extension["availability"],
            "unsupported_properties": extension["unsupported_properties"],
            "import_warnings": extension["import_warnings"],
            "config": _portable(extension["config"], omissions),
            "config_missing_reason": extension["config_missing_reason"],
            "config_projection_omissions": omissions,
            "scalar_fields": extension["scalar_fields"],
            "eligibility": {
                "source_analysis": {"eligible": True, "basis": "verified original MOLE source values"},
                "aligned_geometry": {
                    "accepted_in_this_dataset": geometry_member["qc"]["status"] != "rejected",
                    "status": geometry_member["qc"]["status"],
                    "warnings": geometry_member["qc"]["warning_count"],
                },
                "note": "Source-value validity is independent of aligned-geometry QC; no aligned property comparison is performed.",
            },
        }

    def _collection(self, context: dict[str, Any], member_id: str,
                    extension: dict[str, Any], kind: str) -> dict[str, Any]:
        key = (context["content_key"], member_id, kind)
        found, value = self.cache.get(key)
        if found:
            return value
        started = time.perf_counter()
        value = materialize_collection(extension, kind, context["directory"])
        reference = extension[kind]
        with self._lock:
            if isinstance(reference, dict) and "path" in reference:
                self._counters["payload_reads"] += 1
                self._counters["payload_read_time_ms_total"] += (time.perf_counter() - started) * 1000
        self.cache.put(key, value, dataset_id=context["dataset_id"])
        return value

    def _mapping(self, context: dict[str, Any], member_id: str,
                 extension: dict[str, Any]) -> dict[str, Any]:
        key = (context["content_key"], member_id, "mapping")
        found, value = self.cache.get(key)
        if found:
            return value
        layers = self._collection(context, member_id, extension, "layer_collection")["layers"]
        points = self._collection(context, member_id, extension, "profile")["points"]
        started = time.perf_counter()
        mapping = map_layers_to_points(
            layers, points, quantum=source_quantum(extension["source_semantics"]["format"]),
        )
        with self._lock:
            self._counters["mapping_time_ms_total"] += (time.perf_counter() - started) * 1000
        by_layer: dict[int, list[int]] = {}
        for point in mapping["point_mappings"]:
            if point["layer_index"] is not None:
                by_layer.setdefault(point["layer_index"], []).append(point["point_index"])
        value = {"mapping": mapping, "points_by_layer": by_layer}
        with self._lock:
            self._counters["mapping_computations"] += 1
        self.cache.put(key, value, dataset_id=context["dataset_id"])
        return value

    def layers(self, dataset_id: str, member_id: str, property_name: str,
               start: Any = 0, limit: Any = 500) -> dict[str, Any]:
        if property_name not in PROPERTY_NAMES:
            _fail(f"Unknown layer property {property_name!r}.", status=404, code="property_not_found")
        first, count = _range(start, limit, MAX_LAYERS)
        context = self.context_provider(dataset_id)
        member, extension = self._member(context, member_id)
        collection = self._collection(context, member_id, extension, "layer_collection")
        mapped = self._mapping(context, member_id, extension)
        layers = collection["layers"]
        selected = layers[first:first + count]
        rows = []
        for layer in selected:
            index = layer["source_index"]
            start_value = layer["geometry"]["StartDistance"]
            end_value = layer["geometry"]["EndDistance"]
            rows.append({
                "layer_id": f"{member_id}:layer:{index}", "source_index": index,
                "value": layer["properties"][property_name], "geometry": layer["geometry"],
                "zero_length": start_value["raw"] == end_value["raw"],
                "flags": layer["flags"], "residues": layer["residues"],
                "flow_indices": layer["flow_indices"],
                "point_indices": mapped["points_by_layer"].get(index, []),
                "marker_point_indices": [point["point_index"] for point in mapped["mapping"]["point_mappings"]
                                         if index in point["zero_length_layer_indices"]],
                "residue_numbering_note": "Source residue identity is preserved; parent-structure highlighting is not inferred from equal residue numbers.",
            })
        return {
            "dataset_id": dataset_id, "content_key": context["content_key"],
            "identity": self._identity(member), "namespace": "layer",
            "namespace_label": "Individual MOLE layers — layers[*].Properties",
            "property": next(item for item in property_registry() if item["name"] == property_name),
            "source_semantics": extension["source_semantics"],
            "source_axis": {"quantity": "MOLE StartDistance/EndDistance", "unit": "_source_units",
                            "interval_rule": mapped["mapping"]["interval_rule"]},
            "geometric_axis_note": "Cartesian arc length is attached by stable point identity only; it never controls layer ownership.",
            "total": len(layers), "start": first, "limit": count,
            "has_more": first + len(selected) < len(layers),
            "next_start": first + len(selected) if first + len(selected) < len(layers) else None,
            "mapping_counts": mapped["mapping"]["mapping_counts"],
            "zero_length_layer_indices": mapped["mapping"]["zero_length_layer_indices"],
            "layers": rows,
        }

    def scalar_field(self, dataset_id: str, member_id: str, field_id: str, view: str,
                     start: Any = 0, limit: Any = 5000) -> dict[str, Any]:
        first, count = _range(start, limit, MAX_POINTS)
        context = self.context_provider(dataset_id)
        member, extension = self._member(context, member_id)
        field = next((item for item in extension["scalar_fields"] if item["field_id"] == field_id), None)
        if field is None:
            _fail(f"Unknown scalar field {field_id!r}.", status=404, code="field_not_found")
        if view not in {"analytical", "raw"}:
            _fail("Scalar view must be analytical or raw.", status=400, code="invalid_scalar_view")
        profile = self._collection(context, member_id, extension, "profile")
        mapped = self._mapping(context, member_id, extension)
        geometry_member = next(item for item in context["analysis"]["members"]
                               if item["tunnel_id"] == member_id)
        if len(geometry_member["points"]) != len(profile["points"]):
            _fail("Geometry and source profile point identities differ.")
        selected = profile["points"][first:first + count]
        mappings = mapped["mapping"]["point_mappings"][first:first + count]
        points = []
        for point, mapping in zip(selected, mappings):
            index = point["source_index"]
            raw = point["scalar_values"].get("Charge")
            if view == "raw" and raw is None:
                raw = missing_value("mole_profile_point_charge_raw", "not_present")
            points.append({
                "point_id": f"{member_id}:point:{index}", "source_index": index,
                "source_distance": point["geometry"]["Distance"],
                "geometric_arc_length_angstrom": geometry_member["points"][index]["geometric_arc_length"],
                "layer_id": None if mapping["layer_index"] is None else f"{member_id}:layer:{mapping['layer_index']}",
                "mapping_missing_reason": mapping["missing_reason"],
                "zero_length_layer_ids": [f"{member_id}:layer:{item}" for item in mapping["zero_length_layer_indices"]],
                "workbench_bottleneck": geometry_member["points"][index]["is_bottleneck"],
                "value": None if view == "analytical" else raw,
                "missing_reason": field["analytical_series"]["missing_reason"] if view == "analytical" else (raw or {}).get("missing_reason"),
            })
        return {
            "dataset_id": dataset_id, "content_key": context["content_key"],
            "identity": self._identity(member), "field": field, "view": view,
            "display_allowed": False, "analytical_color_scale_allowed": False,
            "provenance_only": view == "raw",
            "warning": "Raw zero Charge is a MOLE default placeholder, not an analytical property or electrostatic potential."
                       if field["raw_series"]["present"] else "Raw point Charge is absent from this source profile.",
            "mapping_basis": "MOLE source Distance only; Cartesian arc length is a separate display field.",
            "total": len(profile["points"]), "start": first, "limit": count,
            "has_more": first + len(selected) < len(profile["points"]),
            "next_start": first + len(selected) if first + len(selected) < len(profile["points"]) else None,
            "points": points,
        }

    def _records(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        records = []
        for member in context["manifest"]["members"]:
            extension = context["imported"].physicochemistry_members.get(member.get("member_id"))
            if extension is not None:
                records.append({"identity": self._identity(member), "physicochemistry": extension})
        if not records:
            _fail("Physicochemistry is not available for this dataset.",
                  status=404, code="physicochemistry_not_available")
        return records

    def export_documents(self, dataset_id: str) -> dict[str, bytes]:
        context = self.context_provider(dataset_id)
        key = (context["content_key"], "exports")
        found, documents = self.cache.get(key)
        if found:
            return documents
        documents = physicochemistry_documents_from_records(
            self._records(context), context["directory"], context["analysis"]["ensemble_id"],
            "other_reviewed_source_scope",
            allow_content_addressed_reuse=context["bundle_verified"],
        )
        with self._lock:
            self._counters["exports_computed"] += 1
        self.cache.put(key, documents, dataset_id=dataset_id)
        return documents

    def export_document(self, dataset_id: str, filename: str) -> tuple[bytes, str]:
        if filename not in PHYSICOCHEMISTRY_EXPORT_DOCUMENTS:
            _fail("Unknown physicochemistry export document.", status=404, code="export_not_found")
        documents = self.export_documents(dataset_id)
        media_type = "application/json; charset=utf-8" if filename.endswith(".json") else "text/csv; charset=utf-8"
        return documents[filename], media_type


def _portable(value: Any, omissions: list[str], pointer: str = "config") -> Any:
    if isinstance(value, dict):
        return {key: _portable(item, omissions, f"{pointer}.{key}") for key, item in value.items()}
    if isinstance(value, list):
        return [_portable(item, omissions, f"{pointer}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, str) and LOCAL_PATH.match(value):
        if pointer == "config.source_pointer" and value == "/Config":
            return value
        omissions.append(pointer)
        return "<omitted-local-path>"
    return value
