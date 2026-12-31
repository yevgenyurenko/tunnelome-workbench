"""OverProt rigid-body transformation adapter (Task 04F frame-safety corrected).

Confirmed OverProt convention (unchanged mathematics):
    q = R @ p + t            (column vectors; R row-major 3x3)
    p = R.T @ (q - t)        (inverse)
where p is in the original structure/domain frame and q in the shared
OverProt alignment reference frame. Only Cartesian coordinates are changed;
stored distances, radii and the original profile are preserved.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from math import isfinite, sqrt
from pathlib import Path
from typing import Any

from .models import FrameIdentity, ProfilePoint, TunnelProfile
from .verified_io import open_text

DEFAULT_SOURCE_FRAME_NAME = "original"
DEFAULT_TARGET_FRAME_NAME = "overprot_aligned"
DEFAULT_VALIDATION_TOLERANCE = 1e-6
PAIRWISE_DISTANCE_TOLERANCE = 1e-9
POINT_CORRESPONDENCE_TOLERANCE = 1e-9
DIRECTIONS = ("forward", "inverse")


class TransformError(ValueError):
    """Raised when a transformation is malformed, non-rigid or misapplied."""


def _as_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TransformError(f"{label} must be a real number, got {value!r}")
    number = float(value)
    if not isfinite(number):
        raise TransformError(f"{label} must be finite, got {value!r}")
    return number


def _determinant(rows: tuple[tuple[float, float, float], ...]) -> float:
    (a, b, c), (d, e, f), (g, h, i) = rows
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _orthogonality_deviation(rows: tuple[tuple[float, float, float], ...]) -> float:
    deviation = 0.0
    for i in range(3):
        for j in range(3):
            dot = sum(rows[k][i] * rows[k][j] for k in range(3))
            target = 1.0 if i == j else 0.0
            deviation = max(deviation, abs(dot - target))
    return deviation


@dataclass(frozen=True, slots=True)
class RigidTransform:
    """Immutable proper rigid transform ``q = R @ p + t`` (forward)."""

    rotation: tuple[tuple[float, float, float], ...]
    translation: tuple[float, float, float]
    source_frame: FrameIdentity
    target_frame: FrameIdentity
    provenance: str | None = None
    validation_tolerance: float = DEFAULT_VALIDATION_TOLERANCE
    direction: str = "forward"

    def __post_init__(self) -> None:
        rotation_rows = tuple(tuple(row) for row in self.rotation)
        if len(rotation_rows) != 3 or any(len(row) != 3 for row in rotation_rows):
            raise TransformError(
                "rotation must be a 3x3 matrix, got shape "
                f"{len(rotation_rows)}x{[len(r) for r in rotation_rows]}"
            )
        normalized_rotation = tuple(
            tuple(_as_float(v, f"rotation[{i}][{j}]") for j, v in enumerate(row))
            for i, row in enumerate(rotation_rows)
        )
        translation_values = tuple(self.translation)
        if len(translation_values) != 3:
            raise TransformError(
                f"translation must contain 3 components, got {len(translation_values)}"
            )
        normalized_translation = tuple(
            _as_float(v, f"translation[{i}]") for i, v in enumerate(translation_values)
        )
        tolerance = _as_float(self.validation_tolerance, "validation_tolerance")
        if tolerance <= 0:
            raise TransformError("validation_tolerance must be positive")
        determinant = _determinant(normalized_rotation)
        if determinant < 0:
            raise TransformError(
                f"rotation is a reflection (determinant={determinant!r}); "
                "proper rotations require determinant +1"
            )
        if abs(determinant - 1.0) > tolerance:
            raise TransformError(
                f"rotation determinant={determinant!r} is not +1 within tolerance "
                f"{tolerance!r} (scaling or non-rigid matrix)"
            )
        deviation = _orthogonality_deviation(normalized_rotation)
        if deviation > tolerance:
            raise TransformError(
                f"rotation is not orthogonal: max|R^T R - I|={deviation!r} "
                f"exceeds tolerance {tolerance!r}"
            )
        for label, frame in (
            ("source_frame", self.source_frame),
            ("target_frame", self.target_frame),
        ):
            if not isinstance(frame, FrameIdentity):
                raise TransformError(f"{label} must be a FrameIdentity, got {frame!r}")
            if not frame.is_established:
                raise TransformError(
                    f"{label} identity is not established: {frame.describe()}"
                )
        if self.direction not in DIRECTIONS:
            raise TransformError(
                f"direction must be one of {DIRECTIONS}, got {self.direction!r}"
            )
        object.__setattr__(self, "rotation", normalized_rotation)
        object.__setattr__(self, "translation", normalized_translation)
        object.__setattr__(self, "validation_tolerance", tolerance)

    @property
    def transform_id(self) -> str:
        """Canonical identity of this individual transform and direction."""
        payload = {
            "rotation": [list(row) for row in self.rotation],
            "translation": list(self.translation),
            "source_frame": self.source_frame.to_dict(),
            "target_frame": self.target_frame.to_dict(),
            "provenance": self.provenance,
            "direction": self.direction,
        }
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    def apply_xyz(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """Return ``R @ (x, y, z)^T + t`` (column-vector convention)."""
        rx, ry, rz = self.rotation[0], self.rotation[1], self.rotation[2]
        tx, ty, tz = self.translation
        return (
            rx[0] * x + rx[1] * y + rx[2] * z + tx,
            ry[0] * x + ry[1] * y + ry[2] * z + ty,
            rz[0] * x + rz[1] * y + rz[2] * z + tz,
        )

    def apply_point(self, point: ProfilePoint) -> ProfilePoint:
        """Transform Cartesian coordinates only; preserve distance and radius."""
        x, y, z = self.apply_xyz(point.x, point.y, point.z)
        return ProfilePoint(x=x, y=y, z=z, distance=point.distance, radius=point.radius)

    def apply_profile(
        self, profile: TunnelProfile, *, profile_id: str | None = None
    ) -> TunnelProfile:
        """Transform a profile only if its frame matches this transform's source."""
        if not profile.frame.is_compatible_with(self.source_frame):
            raise TransformError(
                f"profile frame {profile.frame.describe()} is not compatible with "
                f"transform source frame {self.source_frame.describe()}; refusing "
                "repeated forward or wrong-direction transformation"
            )
        return TunnelProfile(
            points=tuple(self.apply_point(p) for p in profile.points),
            profile_id=profile_id if profile_id is not None else profile.profile_id,
            source=profile.source,
            layout=profile.layout,
            frame=self.target_frame,
            frame_provenance=self.provenance,
            frame_transform_id=self.transform_id,
            frame_direction=self.direction,
        )

    def inverse(self) -> "RigidTransform":
        """Return the inverse transform ``p = R^T @ (q - t)`` with swapped frames."""
        r = self.rotation
        rotation_t = tuple(tuple(r[j][i] for j in range(3)) for i in range(3))
        tx, ty, tz = self.translation
        inv_t = tuple(
            -(rotation_t[i][0] * tx + rotation_t[i][1] * ty + rotation_t[i][2] * tz)
            for i in range(3)
        )
        return RigidTransform(
            rotation=rotation_t,
            translation=inv_t,
            source_frame=self.target_frame,
            target_frame=self.source_frame,
            provenance=self.provenance,
            validation_tolerance=self.validation_tolerance,
            direction="inverse" if self.direction == "forward" else "forward",
        )

    def properties(self) -> dict[str, Any]:
        """Numerical diagnostics of the stored rotation/translation."""
        determinant = _determinant(self.rotation)
        deviation = _orthogonality_deviation(self.rotation)
        norm = sqrt(sum(component * component for component in self.translation))
        return {
            "determinant": determinant,
            "orthogonality_max_deviation": deviation,
            "translation_norm": norm,
        }


def read_overprot_rotation_json(
    path: str | Path,
    *,
    source_frame: FrameIdentity,
    target_frame: FrameIdentity,
    provenance: str | None = None,
    validation_tolerance: float = DEFAULT_VALIDATION_TOLERANCE,
) -> RigidTransform:
    """Read an OverProt ``*-rotation.json`` with explicit frame identities."""
    json_path = Path(path)
    try:
        with open_text(json_path) as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise TransformError(
            f"{json_path}: cannot read OverProt rotation JSON: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise TransformError(f"{json_path}: expected a JSON object")
    for key in ("rotation", "translation"):
        if key not in payload:
            raise TransformError(f"{json_path}: missing required key {key!r}")
    rotation = payload["rotation"]
    if not isinstance(rotation, list) or len(rotation) != 3:
        raise TransformError(f"{json_path}: rotation must be a 3-row list")
    for row in rotation:
        if not isinstance(row, list) or len(row) != 3:
            raise TransformError(f"{json_path}: each rotation row must have 3 entries")
    translation = payload["translation"]
    if not isinstance(translation, list) or len(translation) != 3:
        raise TransformError(f"{json_path}: translation must have 3 components")
    translation_flat: list[Any] = []
    for item in translation:
        if isinstance(item, list):
            if len(item) != 1:
                raise TransformError(
                    f"{json_path}: translation column entries must be scalars"
                )
            translation_flat.append(item[0])
        else:
            translation_flat.append(item)
    return RigidTransform(
        rotation=tuple(tuple(row) for row in rotation),
        translation=tuple(translation_flat),
        source_frame=source_frame,
        target_frame=target_frame,
        provenance=provenance if provenance is not None else str(json_path),
        validation_tolerance=validation_tolerance,
    )


def _pairwise_distance_residual(
    original: TunnelProfile, transformed: TunnelProfile
) -> float:
    max_residual = 0.0
    for i in range(len(original)):
        for j in range(i + 1, len(original)):
            before = original.points[i].euclidean_distance_to(original.points[j])
            after = transformed.points[i].euclidean_distance_to(transformed.points[j])
            max_residual = max(max_residual, abs(before - after))
    return max_residual


def transformation_invariants(
    original: TunnelProfile,
    transformed: TunnelProfile,
    bottleneck_before: Any,
    bottleneck_after: Any,
    *,
    transform: RigidTransform | None = None,
    correspondence_tolerance: float = POINT_CORRESPONDENCE_TOLERANCE,
) -> dict[str, Any]:
    """Report preservation invariants safely, including verified correspondence.

    Count-dependent invariants are false when profile lengths differ. Order and
    correspondence are claimed only when an indexed expected coordinate can be
    computed from the supplied ``transform`` and matches the transformed point
    within ``correspondence_tolerance``. Without a transform the order claim is
    reported as unverified.
    """
    if not isfinite(correspondence_tolerance) or correspondence_tolerance < 0:
        raise ValueError("correspondence_tolerance must be finite and non-negative")
    count_preserved = len(original) == len(transformed)
    if count_preserved:
        radii_unchanged = all(
            a.radius == b.radius for a, b in zip(original.points, transformed.points)
        )
        distances_unchanged = all(
            a.distance == b.distance for a, b in zip(original.points, transformed.points)
        )
        residual = _pairwise_distance_residual(original, transformed)
        pairwise_preserved = residual <= PAIRWISE_DISTANCE_TOLERANCE
    else:
        radii_unchanged = False
        distances_unchanged = False
        residual = None
        pairwise_preserved = False
    max_correspondence_residual: float | None = None
    correspondence_verified = False
    if count_preserved and transform is not None:
        max_correspondence_residual = 0.0
        for index in range(len(original)):
            expected = transform.apply_point(original.points[index])
            actual = transformed.points[index]
            distance = expected.euclidean_distance_to(actual)
            max_correspondence_residual = max(max_correspondence_residual, distance)
        correspondence_verified = (
            max_correspondence_residual <= correspondence_tolerance
        )
    if not count_preserved:
        verification = "count_mismatch"
    elif transform is None:
        verification = "transform_not_supplied"
    elif correspondence_verified:
        verification = "verified"
    else:
        verification = "coordinate_mismatch"
    bottleneck_radius_unchanged = (
        bottleneck_before is not None
        and bottleneck_after is not None
        and bottleneck_before.radius == bottleneck_after.radius
    )
    bottleneck_index_unchanged = (
        bottleneck_before is not None
        and bottleneck_after is not None
        and bottleneck_before.point_index == bottleneck_after.point_index
    )
    return {
        "point_count_preserved": count_preserved,
        "point_order_preserved": correspondence_verified,
        "point_correspondence_verified": correspondence_verified,
        "point_order_verification": verification,
        "max_point_correspondence_residual": max_correspondence_residual,
        "point_correspondence_tolerance": correspondence_tolerance,
        "radii_unchanged": radii_unchanged,
        "stored_distances_unchanged": distances_unchanged,
        "bottleneck_radius_unchanged": bottleneck_radius_unchanged,
        "bottleneck_point_index_unchanged": bottleneck_index_unchanged,
        "max_pairwise_distance_residual": residual,
        "pairwise_distance_tolerance": PAIRWISE_DISTANCE_TOLERANCE,
        "pairwise_distances_preserved": pairwise_preserved,
    }
