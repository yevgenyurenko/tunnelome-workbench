"""Deterministic Decimal mapping between source profile points and MOLE layers."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .physicochemistry_model import PhysicochemistryError, parse_decimal


def source_quantum(source_format: str) -> Decimal:
    values = {"mole_xml": Decimal("0.00001"), "mole_json": Decimal("0.001"), "mole_csv": Decimal("0.01")}
    try:
        return values[source_format]
    except KeyError as exc:
        raise PhysicochemistryError(f"unreviewed source format for quantum: {source_format!r}") from exc


def map_layers_to_points(
    layers: list[dict[str, Any]],
    points: list[dict[str, Any]],
    *,
    quantum: Decimal,
) -> dict[str, Any]:
    """Map [start,end) intervals, with terminal inclusion and explicit gaps/tails.

    No boundary is snapped and no tail is extrapolated. Zero-length layers remain
    addressable markers but never own a point interval.
    """
    if not isinstance(quantum, Decimal) or not quantum.is_finite() or quantum <= 0:
        raise PhysicochemistryError("source quantum must be a positive finite Decimal")
    if not layers or not points:
        raise PhysicochemistryError("reviewed MOLE tunnels require at least one layer and profile point")

    intervals: list[dict[str, Any]] = []
    previous_end: Decimal | None = None
    previous_distance: Decimal | None = None
    distances: list[Decimal] = []
    for index, point in enumerate(points):
        if point.get("source_index") != index:
            raise PhysicochemistryError(f"profile source_index must be canonical at position {index}")
        distance = parse_decimal(point["geometry"]["Distance"]["raw"], f"points[{index}].Distance")
        if previous_distance is not None and distance < previous_distance:
            raise PhysicochemistryError("profile Distance must be nondecreasing")
        previous_distance = distance
        distances.append(distance)

    for index, layer in enumerate(layers):
        if layer.get("source_index") != index:
            raise PhysicochemistryError(f"layer source_index must be canonical at position {index}")
        geometry = layer["geometry"]
        start = parse_decimal(geometry["StartDistance"]["raw"], f"layers[{index}].StartDistance")
        end = parse_decimal(geometry["EndDistance"]["raw"], f"layers[{index}].EndDistance")
        if end < start:
            raise PhysicochemistryError(f"layers[{index}] has negative length")
        if previous_end is not None:
            if start < previous_end:
                raise PhysicochemistryError(f"layers[{index}] overlaps a prior positive interval")
            if start - previous_end > quantum:
                raise PhysicochemistryError(
                    f"layers[{index}] boundary gap {start - previous_end} exceeds source quantum {quantum}"
                )
        intervals.append({"index": index, "start": start, "end": end, "zero": start == end})
        previous_end = end

    positive = [item for item in intervals if not item["zero"]]
    first_start = intervals[0]["start"]
    # A trailing zero marker is not an interval endpoint, even when its start is
    # separated from the last positive layer by an allowed source-quantum gap.
    final_end = positive[-1]["end"] if positive else intervals[-1]["end"]
    mappings: list[dict[str, Any]] = []
    zero_counts: dict[str, int] = {}
    for point_index, distance in enumerate(distances):
        layer_index: int | None = None
        reason: str | None = None
        if distance < first_start:
            reason = "unmapped_head"
        elif distance > final_end:
            reason = "unmapped_tail"
        elif not positive:
            reason = "zero_length_no_interval"
        else:
            for item in positive:
                owns = item["start"] <= distance < item["end"]
                terminal = distance == final_end and item["end"] == final_end
                if owns or terminal:
                    # Terminal inclusion selects the last positive source layer.
                    layer_index = item["index"]
            if layer_index is None:
                reason = "unmapped_interval_gap"
        zero_markers = [item["index"] for item in intervals if item["zero"] and item["start"] == distance]
        mappings.append({
            "point_index": point_index, "layer_index": layer_index,
            "missing_reason": reason, "zero_length_layer_indices": zero_markers,
        })
        key = reason or "mapped"
        zero_counts[key] = zero_counts.get(key, 0) + 1
    return {
        "quantum": str(quantum),
        "interval_rule": "[start,end); final end included in last positive-length layer; no snapping",
        "zero_length_layer_indices": [item["index"] for item in intervals if item["zero"]],
        "mapping_counts": zero_counts,
        "point_mappings": mappings,
    }
