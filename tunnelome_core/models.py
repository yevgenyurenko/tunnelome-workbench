"""Core immutable data structures for tunnel profiles."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import dist, isfinite
from typing import Any

FRAME_KIND_STRUCTURE = "structure"
FRAME_KIND_REFERENCE = "reference"
FRAME_KINDS = (FRAME_KIND_STRUCTURE, FRAME_KIND_REFERENCE)
UNSPECIFIED_FRAME_ID = "unspecified"
DEFAULT_RAW_FRAME_NAME = "raw"


@dataclass(frozen=True, slots=True)
class FrameIdentity:
    """Explicit coordinate-frame identity, distinct from transform provenance.

    A ``structure`` frame identifies deposited structure/domain coordinates by
    ``structure_id`` (and optional ``domain_id``). A ``reference`` frame
    identifies a shared alignment reference/run by ``reference_id``. ``name``
    is a descriptive label only and never establishes compatibility between
    different identities.
    """

    name: str
    kind: str
    structure_id: str | None = None
    domain_id: str | None = None
    reference_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("frame name must be a non-empty string")
        if self.kind not in FRAME_KINDS:
            raise ValueError(
                f"frame kind must be one of {FRAME_KINDS}, got {self.kind!r}"
            )
        if self.domain_id is not None and (
            not isinstance(self.domain_id, str) or not self.domain_id.strip()
        ):
            raise ValueError("domain_id must be a non-empty string or None")
        if self.kind == FRAME_KIND_STRUCTURE:
            if not isinstance(self.structure_id, str) or not self.structure_id.strip():
                raise ValueError("structure frames require a non-empty structure_id")
            if self.reference_id is not None:
                raise ValueError("structure frames must not define reference_id")
        else:
            if not isinstance(self.reference_id, str) or not self.reference_id.strip():
                raise ValueError("reference frames require a non-empty reference_id")
            if self.structure_id is not None:
                raise ValueError("reference frames must not define structure_id")

    @classmethod
    def structure_frame(
        cls, name: str, structure_id: str, domain_id: str | None = None
    ) -> "FrameIdentity":
        return cls(
            name=name,
            kind=FRAME_KIND_STRUCTURE,
            structure_id=structure_id,
            domain_id=domain_id,
        )

    @classmethod
    def reference_frame(
        cls, name: str, reference_id: str, domain_id: str | None = None
    ) -> "FrameIdentity":
        return cls(
            name=name,
            kind=FRAME_KIND_REFERENCE,
            reference_id=reference_id,
            domain_id=domain_id,
        )

    @property
    def is_established(self) -> bool:
        if self.kind == FRAME_KIND_STRUCTURE:
            return self.structure_id != UNSPECIFIED_FRAME_ID
        return self.reference_id != UNSPECIFIED_FRAME_ID

    def is_compatible_with(self, other: "FrameIdentity") -> bool:
        """Return whether both identities denote the same established frame."""
        if not isinstance(other, FrameIdentity):
            return False
        if not self.is_established or not other.is_established:
            return False
        if self.kind != other.kind:
            return False
        if self.kind == FRAME_KIND_STRUCTURE:
            return (
                self.structure_id == other.structure_id
                and self.domain_id == other.domain_id
            )
        # A reference identity is the explicit shared alignment reference/run;
        # different domains independently mapped to it share the same frame.
        return self.reference_id == other.reference_id

    def describe(self) -> str:
        if self.kind == FRAME_KIND_STRUCTURE:
            domain = f" domain={self.domain_id}" if self.domain_id else ""
            return f"structure[{self.name}:{self.structure_id}{domain}]"
        domain = f" domain={self.domain_id}" if self.domain_id else ""
        return f"reference[{self.name}:{self.reference_id}{domain}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "structure_id": self.structure_id,
            "domain_id": self.domain_id,
            "reference_id": self.reference_id,
        }


@dataclass(frozen=True, slots=True)
class ProfilePoint:
    """One sampled profile point; all numeric fields are in ångströms."""

    x: float
    y: float
    z: float
    distance: float
    radius: float

    def __post_init__(self) -> None:
        for name in ("x", "y", "z", "distance", "radius"):
            value = getattr(self, name)
            if not isfinite(value):
                raise ValueError(f"{name} must be finite, got {value!r}")

    def euclidean_distance_to(self, other: "ProfilePoint") -> float:
        """Return Cartesian distance to another point, in ångströms."""
        return dist((self.x, self.y, self.z), (other.x, other.y, other.z))


@dataclass(frozen=True, slots=True)
class TunnelProfile:
    """An ordered, non-empty tunnel profile with no implicit resampling."""

    points: tuple[ProfilePoint, ...]
    profile_id: str
    source: str | None = None
    layout: str = "standard"
    frame: FrameIdentity = field(
        default_factory=lambda: FrameIdentity.structure_frame(
            DEFAULT_RAW_FRAME_NAME, UNSPECIFIED_FRAME_ID
        )
    )
    # Provenance of the transformation that produced this frame. This is
    # deliberately separate from the frame identity above.
    frame_provenance: str | None = None
    frame_transform_id: str | None = None
    frame_direction: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "points", tuple(self.points))
        if not self.points:
            raise ValueError("A tunnel profile must contain at least one point")
        if not self.profile_id.strip():
            raise ValueError("profile_id must not be empty")
        if any(not isinstance(point, ProfilePoint) for point in self.points):
            raise TypeError("points must contain only ProfilePoint instances")
        if not isinstance(self.frame, FrameIdentity):
            raise TypeError("frame must be a FrameIdentity instance")
        if self.frame_direction not in {None, "forward", "inverse"}:
            raise ValueError("frame_direction must be 'forward', 'inverse' or None")

    def __len__(self) -> int:
        return len(self.points)

    @property
    def max_distance(self) -> float:
        """Largest stored along-profile distance, in ångströms."""
        return max(point.distance for point in self.points)
