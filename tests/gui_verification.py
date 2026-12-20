"""Independent numerical checks used only by Task 07A validation tests."""

from __future__ import annotations

import math
from statistics import mean, median, pstdev
from typing import Any


def _coordinates(point: dict[str, Any], prefix: str) -> tuple[float, float, float]:
    return tuple(float(point[f"{prefix}_{axis}"]) for axis in ("x", "y", "z"))


def _arc_lengths(points: list[dict[str, Any]], prefix: str) -> list[float]:
    result = [0.0]
    for first, second in zip(points, points[1:]):
        result.append(result[-1] + math.dist(_coordinates(first, prefix), _coordinates(second, prefix)))
    return result


def _hausdorff(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> float:
    a = [_coordinates(point, "aligned") for point in first]
    b = [_coordinates(point, "aligned") for point in second]
    a_to_b = max(min(math.dist(point, other) for other in b) for point in a)
    b_to_a = max(min(math.dist(point, other) for other in a) for point in b)
    return max(a_to_b, b_to_a)


def verify_comparative_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Recompute exported scientific values independently and return full audit metrics."""
    analysis = payload["analysis"]
    members = analysis["members"]
    member_results = []
    maximum_arc_error = 0.0
    maximum_length_error = 0.0
    maximum_statistics_error = 0.0
    for member in members:
        points = member["points"]
        aligned_arc = _arc_lengths(points, "aligned")
        raw_arc = _arc_lengths(points, "raw")
        arc_errors = [abs(point["geometric_arc_length"] - expected) for point, expected in zip(points, aligned_arc)]
        maximum_arc_error = max(maximum_arc_error, *arc_errors)
        length_error = abs(member["centerline_length_angstrom"] - aligned_arc[-1])
        maximum_length_error = max(maximum_length_error, length_error, abs(member["raw_centerline_length_angstrom"] - raw_arc[-1]))
        assert len(points) == member["point_count"]
        assert all(error <= 1e-12 for error in arc_errors)
        assert length_error <= 1e-12
        assert abs(member["raw_centerline_length_angstrom"] - raw_arc[-1]) <= 1e-12
        bottleneck = member["bottleneck"]
        boundary = bottleneck["start_boundary"]
        candidates = [
            index for index, point in enumerate(points)
            if (point["stored_distance"] >= bottleneck["omit_start_source_units"] if boundary == "inclusive" else point["stored_distance"] > bottleneck["omit_start_source_units"])
        ]
        expected_index = min(candidates, key=lambda index: (points[index]["radius"], index))
        assert bottleneck["point_index"] == expected_index
        assert bottleneck["radius_source_units"] == points[expected_index]["radius"]
        assert abs(bottleneck["geometric_arc_length_angstrom"] - aligned_arc[expected_index]) <= 1e-12
        radii = [point["radius"] for point in points]
        expected_statistics = {
            "count": len(radii), "min_source_units": min(radii), "max_source_units": max(radii),
            "mean_source_units": mean(radii), "median_source_units": median(radii),
            "population_std_dev_source_units": pstdev(radii),
        }
        for key, expected in expected_statistics.items():
            actual = member["radius_statistics"][key]
            error = abs(actual - expected)
            maximum_statistics_error = max(maximum_statistics_error, error)
            assert error <= 1e-12, (member["tunnel_id"], key, actual, expected)
        member_results.append({
            "tunnel_id": member["tunnel_id"], "point_count": len(points),
            "centerline_length_angstrom": aligned_arc[-1], "bottleneck_point_index": expected_index,
            "maximum_arc_error": max(arc_errors), "length_error": length_error,
        })
    pairwise = analysis["pairwise_similarity"]
    order = pairwise["tunnel_order"]
    maximum_pairwise_error = 0.0
    pair_results = []
    for i, first_id in enumerate(order):
        for j in range(i + 1, len(order)):
            second_id = order[j]
            expected = _hausdorff(members[i]["points"], members[j]["points"])
            matrix_error = max(abs(pairwise["symmetric_distance_matrix"][i][j] - expected), abs(pairwise["symmetric_distance_matrix"][j][i] - expected))
            pair = next(item for item in pairwise["pairs"] if item["tunnel_a"] == first_id and item["tunnel_b"] == second_id)
            pair_error = abs(pair["symmetric_hausdorff_distance_angstrom"] - expected)
            maximum_pairwise_error = max(maximum_pairwise_error, matrix_error, pair_error)
            assert matrix_error <= 1e-12 and pair_error <= 1e-12
            pair_results.append({"tunnel_a": first_id, "tunnel_b": second_id, "symmetric_hausdorff_distance_angstrom": expected, "maximum_error": max(matrix_error, pair_error)})
    assert analysis["point_count_total"] == sum(member["point_count"] for member in members)
    assert analysis["pairwise_summary"]["pair_count"] == len(pair_results)
    return {
        "status": "pass", "members": member_results, "pairs": pair_results,
        "maximum_arc_error": maximum_arc_error, "maximum_length_error": maximum_length_error,
        "maximum_statistics_error": maximum_statistics_error, "maximum_pairwise_error": maximum_pairwise_error,
        "tolerance": 1e-12,
    }
