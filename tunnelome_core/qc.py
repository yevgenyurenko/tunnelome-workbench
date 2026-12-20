"""Machine-readable, non-fatal structural QC for the minimal prototype."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .analysis import BottleneckResult, EquivalenceResult
from .models import TunnelProfile


ZERO_LENGTH_TOLERANCE_ANGSTROM = 1e-12
DISTANCE_PATH_LENGTH_TOLERANCE_ANGSTROM = 0.01


def _warning(code: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "severity": "warning", **details}


def profile_warnings(profile: TunnelProfile) -> list[dict[str, Any]]:
    """Return structural warnings without repairing values or stopping analysis.

    Duplicate records use exact equality of all five point values. A zero-length
    segment is <= 1e-12 Å. Stored distance is compared directly with cumulative
    Euclidean length from zero; disagreement > 0.01 Å is reported. The separate
    nonzero-initial-distance warning therefore remains meaningful.
    """
    warnings: list[dict[str, Any]] = []
    points = profile.points
    nonpositive = [i for i, point in enumerate(points) if point.radius <= 0]
    if nonpositive:
        warnings.append(_warning("nonpositive_radius", point_indices=nonpositive))
    negative_distance = [i for i, point in enumerate(points) if point.distance < 0]
    if negative_distance:
        warnings.append(_warning("negative_distance", point_indices=negative_distance))
    nonmonotonic = [
        i for i in range(1, len(profile))
        if points[i].distance < points[i - 1].distance
    ]
    if nonmonotonic:
        warnings.append(_warning("nonmonotonic_distance", point_indices=nonmonotonic))
    if points[0].distance != 0:
        warnings.append(_warning("nonzero_initial_distance", value=points[0].distance))

    duplicates = [i for i in range(1, len(profile)) if points[i] == points[i - 1]]
    if duplicates:
        warnings.append(
            _warning("duplicate_consecutive_points", point_indices=duplicates)
        )

    cumulative_length = 0.0
    zero_length_segments: list[tuple[int, float]] = []
    max_deviation = abs(points[0].distance)
    max_deviation_index = 0
    for i in range(1, len(profile)):
        segment_length = points[i - 1].euclidean_distance_to(points[i])
        cumulative_length += segment_length
        if segment_length <= ZERO_LENGTH_TOLERANCE_ANGSTROM:
            zero_length_segments.append((i, segment_length))
        deviation = abs(points[i].distance - cumulative_length)
        if deviation > max_deviation:
            max_deviation = deviation
            max_deviation_index = i
    if zero_length_segments:
        warnings.append(
            _warning(
                "zero_length_segment",
                point_indices=[i for i, _ in zero_length_segments],
                segment_lengths=[length for _, length in zero_length_segments],
                tolerance=ZERO_LENGTH_TOLERANCE_ANGSTROM,
            )
        )
    if max_deviation > DISTANCE_PATH_LENGTH_TOLERANCE_ANGSTROM:
        warnings.append(
            _warning(
                "distance_path_length_mismatch",
                max_absolute_deviation=max_deviation,
                max_deviation_point_index=max_deviation_index,
                stored_final_distance=points[-1].distance,
                cumulative_geometric_length=cumulative_length,
                tolerance=DISTANCE_PATH_LENGTH_TOLERANCE_ANGSTROM,
            )
        )
    return warnings


def build_qc_report(
    profile: TunnelProfile,
    bottleneck: BottleneckResult,
    equivalence: EquivalenceResult | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable report; QC warnings do not change exit status."""
    warnings = profile_warnings(profile)
    report: dict[str, Any] = {
        "profile": {
            "profile_id": profile.profile_id,
            "source": profile.source,
            "layout": profile.layout,
            "frame": profile.frame.name,
            "frame_identity": profile.frame.to_dict(),
            "frame_provenance": profile.frame_provenance,
            "frame_transform_id": profile.frame_transform_id,
            "frame_direction": profile.frame_direction,
            "point_count": len(profile),
            "units": "angstrom",
            "distance_range": [min(p.distance for p in profile.points),
                               max(p.distance for p in profile.points)],
            "radius_range": [min(p.radius for p in profile.points),
                             max(p.radius for p in profile.points)],
            "coordinate_ranges": {
                axis: [min(getattr(p, axis) for p in profile.points),
                       max(getattr(p, axis) for p in profile.points)]
                for axis in ("x", "y", "z")
            },
        },
        "bottleneck": asdict(bottleneck),
        "qc": {
            "status": "warnings" if warnings else "pass",
            "warnings": warnings,
            "tolerances": {
                "zero_length_segment_angstrom": ZERO_LENGTH_TOLERANCE_ANGSTROM,
                "distance_path_length_angstrom": DISTANCE_PATH_LENGTH_TOLERANCE_ANGSTROM,
            },
        },
    }
    if equivalence is not None:
        report["equivalence"] = asdict(equivalence)
    return report
