"""Reader for MOLE PDB-like fixed-column tunnel profile files."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .models import (
    DEFAULT_RAW_FRAME_NAME,
    FrameIdentity,
    ProfilePoint,
    TunnelProfile,
    UNSPECIFIED_FRAME_ID,
)
from .verified_io import open_text


class MoleProfileError(ValueError):
    """Raised when a MOLE profile cannot be parsed unambiguously."""


_LAYOUTS = {
    "standard": (slice(54, 60), slice(60, 66)),
    # Experimental: no genuine compact reference file is currently available.
    "compact": (slice(54, 58), slice(58, 63)),
}
_MINIMUM_RECORD_COLUMNS = {"standard": 66, "compact": 63}


def _parse_with_layout(
    lines: list[str],
    layout: str,
    profile_id: str,
    source: str | None,
    frame: FrameIdentity | None,
) -> TunnelProfile:
    distance_slice, radius_slice = _LAYOUTS[layout]
    minimum_columns = _MINIMUM_RECORD_COLUMNS[layout]
    points: list[ProfilePoint] = []
    for line_number, line in enumerate(lines, start=1):
        if not line.startswith("HETATM"):
            continue
        location = source or profile_id
        record = line.rstrip("\r\n")
        if len(record) < minimum_columns:
            raise MoleProfileError(
                f"{location}:{line_number}: truncated {layout} MOLE HETATM record: "
                f"expected at least {minimum_columns} columns, got {len(record)}"
            )
        try:
            point = ProfilePoint(
                x=float(record[30:38]),
                y=float(record[38:46]),
                z=float(record[46:54]),
                distance=float(record[distance_slice]),
                radius=float(record[radius_slice]),
            )
        except (TypeError, ValueError) as exc:
            raise MoleProfileError(
                f"{location}:{line_number}: invalid {layout} MOLE HETATM record: {exc}"
            ) from exc
        points.append(point)
    if not points:
        raise MoleProfileError(f"{source or profile_id}: no HETATM profile points found")
    return TunnelProfile(
        points=tuple(points),
        profile_id=profile_id,
        source=source,
        layout=layout,
        frame=frame if frame is not None else FrameIdentity.structure_frame(DEFAULT_RAW_FRAME_NAME, UNSPECIFIED_FRAME_ID),
    )


def parse_mole_profile(
    lines: Iterable[str],
    *,
    profile_id: str = "profile",
    source: str | None = None,
    layout: str = "auto",
    frame: FrameIdentity | None = None,
) -> TunnelProfile:
    """Parse profile text without changing coordinates, distances, or radii.

    ``auto`` is deliberately conservative and accepts only the evidenced
    standard layout. The unvalidated, experimental compact layout must be
    requested explicitly; automatic fallback could misread truncated or
    ambiguous standard records.
    """
    if layout not in {*_LAYOUTS, "auto"}:
        raise ValueError(f"Unknown MOLE layout {layout!r}")
    materialized = list(lines)
    selected_layout = "standard" if layout == "auto" else layout
    return _parse_with_layout(
        materialized, selected_layout, profile_id, source, frame
    )


def read_mole_profile(
    path: str | Path,
    *,
    layout: str = "auto",
    structure_id: str | None = None,
    domain_id: str | None = None,
) -> TunnelProfile:
    """Read a profile and assign an explicit raw structure-frame identity.

    Unless supplied explicitly, the structure identity is the resolved file
    path. This preserves same-file comparisons and never equates unrelated
    files sharing a basename or generic label.
    """
    profile_path = Path(path)
    resolved_identity = (
        structure_id if structure_id is not None else str(profile_path.resolve())
    )
    frame = FrameIdentity.structure_frame(
        DEFAULT_RAW_FRAME_NAME, resolved_identity, domain_id
    )
    with open_text(profile_path) as handle:
        return parse_mole_profile(
            handle,
            profile_id=profile_path.stem,
            source=str(profile_path),
            layout=layout,
            frame=frame,
        )
