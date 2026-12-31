"""Pure bottleneck and vertex-based centerline similarity analyses."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from itertools import repeat
from math import dist, isfinite

from .models import TunnelProfile


class BoundaryPolicy(str, Enum):
    INCLUSIVE = "inclusive"
    EXCLUSIVE = "exclusive"


@dataclass(frozen=True, slots=True)
class BottleneckResult:
    radius: float
    point_index: int
    considered_points: int
    omitted_points: int
    omit_start: float
    boundary: str


def calculate_bottleneck(
    profile: TunnelProfile,
    omit_start: float = 0.0,
    *,
    boundary: str | BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
) -> BottleneckResult:
    """Find minimum radius after omission of the starting profile region.

    ``omit_start`` is an along-profile distance in ångströms. Inclusive mode
    keeps points at the boundary; exclusive mode rejects them.
    """
    if not isfinite(omit_start) or omit_start < 0:
        raise ValueError("omit_start must be a finite, non-negative ångström value")
    policy = BoundaryPolicy(boundary)
    if policy is BoundaryPolicy.INCLUSIVE:
        eligible = [(i, p) for i, p in enumerate(profile.points) if p.distance >= omit_start]
    else:
        eligible = [(i, p) for i, p in enumerate(profile.points) if p.distance > omit_start]
    if not eligible:
        raise ValueError("No profile points remain after starting-segment omission")
    point_index, point = min(eligible, key=lambda item: item[1].radius)
    return BottleneckResult(
        radius=point.radius,
        point_index=point_index,
        considered_points=len(eligible),
        omitted_points=len(profile) - len(eligible),
        omit_start=float(omit_start),
        boundary=policy.value,
    )


def bottleneck_radius(
    profile: TunnelProfile,
    omit_start: float = 0.0,
    *,
    boundary: str | BoundaryPolicy = BoundaryPolicy.INCLUSIVE,
) -> float:
    """Return only the bottleneck radius, in ångströms."""
    return calculate_bottleneck(profile, omit_start, boundary=boundary).radius


@dataclass(frozen=True, slots=True)
class EquivalenceResult:
    """Vertex-based centerline similarity result, not biological equivalence."""

    criterion: str
    radius_considered: bool
    equivalent: bool
    absolute_tolerance: float
    relative_tolerance: float
    effective_tolerance: float
    max_nearest_a_to_b: float
    max_nearest_b_to_a: float
    uncovered_a: int
    uncovered_b: int


def _coverage(
    source: TunnelProfile, target: TunnelProfile, effective_tolerance: float
) -> tuple[float, int]:
    # Same ``math.dist`` on the same coordinate tuples as
    # ``ProfilePoint.euclidean_distance_to``, so results are bit-identical; the
    # tuples are built once and ``map`` keeps the pair loop out of Python.
    target_xyz = [(point.x, point.y, point.z) for point in target.points]
    max_nearest = 0.0
    uncovered = 0
    for point in source.points:
        nearest = min(map(dist, repeat((point.x, point.y, point.z)), target_xyz))
        max_nearest = max(max_nearest, nearest)
        if nearest > effective_tolerance:
            uncovered += 1
    return max_nearest, uncovered


def compare_profiles(
    profile_a: TunnelProfile,
    profile_b: TunnelProfile,
    *,
    absolute_tolerance: float = 2.0,
    relative_tolerance: float = 0.0,
) -> EquivalenceResult:
    """Compare vertex-set Hausdorff centerline coverage in a common frame.

    Effective tolerance is ``absolute + relative * scale``, where scale is the
    larger maximum along-profile distance, bounded below by one ångström.
    ``equivalent`` means only that every vertex in each profile has a nearest
    vertex in the other within that tolerance. It does not establish biological
    tunnel equivalence: radii, direction and path length/multiplicity are
    ignored; results depend on coordinate frame and vertex sampling and the
    Boolean relation is not transitive.
    """
    if not isfinite(absolute_tolerance) or absolute_tolerance < 0:
        raise ValueError("absolute_tolerance must be finite and non-negative")
    if not isfinite(relative_tolerance) or relative_tolerance < 0:
        raise ValueError("relative_tolerance must be finite and non-negative")
    if not profile_a.frame.is_compatible_with(profile_b.frame):
        raise ValueError(
            "Profiles belong to different coordinate frames or an unestablished "
            f"coordinate frame ({profile_a.frame.describe()} vs "
            f"{profile_b.frame.describe()}); establish a common structure/domain "
            "identity or shared alignment reference before comparison"
        )
    scale = max(profile_a.max_distance, profile_b.max_distance, 1.0)
    effective_tolerance = absolute_tolerance + relative_tolerance * scale
    max_a_to_b, uncovered_a = _coverage(profile_a, profile_b, effective_tolerance)
    max_b_to_a, uncovered_b = _coverage(profile_b, profile_a, effective_tolerance)
    return EquivalenceResult(
        criterion="vertex_hausdorff_centerline",
        radius_considered=False,
        equivalent=uncovered_a == 0 and uncovered_b == 0,
        absolute_tolerance=float(absolute_tolerance),
        relative_tolerance=float(relative_tolerance),
        effective_tolerance=effective_tolerance,
        max_nearest_a_to_b=max_a_to_b,
        max_nearest_b_to_a=max_b_to_a,
        uncovered_a=uncovered_a,
        uncovered_b=uncovered_b,
    )


def profiles_equivalent(
    profile_a: TunnelProfile,
    profile_b: TunnelProfile,
    *,
    absolute_tolerance: float = 2.0,
    relative_tolerance: float = 0.0,
) -> bool:
    """Return vertex-based centerline similarity, not biological equivalence."""
    return compare_profiles(
        profile_a,
        profile_b,
        absolute_tolerance=absolute_tolerance,
        relative_tolerance=relative_tolerance,
    ).equivalent
