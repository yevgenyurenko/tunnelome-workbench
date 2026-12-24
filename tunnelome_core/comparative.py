"""Read-only comparative analysis and deterministic GUI data export.

This layer consumes the validated Task 05F ensemble import unchanged. It adds:

* per-tunnel geometric centerline length and cumulative geometric arc length
  in Cartesian angstroms,
* the original stored MOLE distance and radius profile preserved separately in
  unverified source units without conversion,
* the configured bottleneck position on both the geometric (angstrom) and
  stored-distance (unverified source units) parameterisations,
* descriptive radius statistics in unverified source units,
* a symmetric pairwise vertex-based centerline similarity matrix in the shared
  reference frame using the existing ``compare_profiles`` implementation,
* deterministic JSON and CSV exports with provenance, association status and QC.

No units are converted, no profiles are resampled or modified, no clustering,
consensus tunnels, statistical inference or biological interpretation is done.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from dataclasses import asdict
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any

from .analysis import calculate_bottleneck, compare_profiles
from .ensemble import EnsembleImportResult, import_ensemble
from .models import TunnelProfile

SCHEMA_VERSION = "1.1"
DEFAULT_ABSOLUTE_TOLERANCE = 2.0
DEFAULT_RELATIVE_TOLERANCE = 0.0

BIOLOGICAL_EQUIVALENCE_STATEMENT = (
    "Vertex-based centerline similarity is a purely geometric comparison in the "
    "shared coordinate frame. It is not biological equivalence, functional "
    "equivalence, homology, proof of a shared transport mechanism, or evidence "
    "that tunnels in different structures play the same biological role. Radius, "
    "direction, path length, path multiplicity and vertex sampling are not "
    "interpreted biologically."
)

RADIUS_PROFILE_COLUMNS = (
    "tunnel_id", "pdb_id", "chain_id", "mole_structure_chain_id",
    "domain_id", "tunnel_number",
    "point_index", "raw_x_angstrom", "raw_y_angstrom", "raw_z_angstrom",
    "aligned_x_angstrom", "aligned_y_angstrom", "aligned_z_angstrom",
    "geometric_arc_length_angstrom", "stored_distance_source_units",
    "radius_source_units", "is_bottleneck",
)

TUNNEL_METRICS_COLUMNS = (
    "tunnel_id", "pdb_id", "chain_id", "mole_structure_chain_id",
    "domain_id", "tunnel_number",
    "point_count", "centerline_length_angstrom", "raw_centerline_length_angstrom",
    "raw_aligned_centerline_length_difference_angstrom",
    "bottleneck_radius_source_units", "bottleneck_point_index",
    "bottleneck_arc_length_angstrom", "bottleneck_stored_distance_source_units",
    "bottleneck_aligned_x_angstrom", "bottleneck_aligned_y_angstrom",
    "bottleneck_aligned_z_angstrom", "bottleneck_raw_x_angstrom",
    "bottleneck_raw_y_angstrom", "bottleneck_raw_z_angstrom",
    "radius_min_source_units", "radius_max_source_units",
    "radius_mean_source_units", "radius_median_source_units",
    "radius_population_std_dev_source_units",
    "association_status", "independently_verified", "qc_status",
    "qc_warning_count", "omit_start_source_units", "start_boundary",
)

PAIRWISE_COLUMNS = (
    "tunnel_a", "tunnel_b",
    "tunnel_a_mole_structure_chain_id", "tunnel_b_mole_structure_chain_id",
    "cross_chain_mole_pair", "criterion", "absolute_tolerance_angstrom",
    "relative_tolerance", "effective_tolerance_angstrom",
    "symmetric_hausdorff_distance_angstrom", "max_nearest_a_to_b_angstrom",
    "max_nearest_b_to_a_angstrom", "uncovered_a", "uncovered_b",
    "geometrically_equivalent", "radius_considered", "biological_equivalence",
)


class ComparativeAnalysisError(ValueError):
    """Raised when validated ensemble data cannot be compared consistently."""


def geometric_arc_lengths(profile: TunnelProfile) -> list[float]:
    """Return cumulative geometric centerline length at each ordered point.

    Arc length starts at 0.0 and sums Euclidean distances between consecutive
    points in Cartesian angstroms. The supplied profile is not modified or
    resampled.
    """
    lengths = [0.0]
    total = 0.0
    for previous, current in zip(profile.points, profile.points[1:]):
        total += previous.euclidean_distance_to(current)
        lengths.append(total)
    return lengths


def centerline_length(profile: TunnelProfile) -> float:
    """Return total geometric centerline length in Cartesian angstroms."""
    return geometric_arc_lengths(profile)[-1]


def radius_statistics(profile: TunnelProfile) -> dict[str, Any]:
    """Return descriptive statistics of parsed radius values in source units.

    Statistics use the stored MOLE radius values unmodified without unit
    conversion because upstream MOLE radius conventions remain unverified.
    ``population_std_dev_source_units`` is the population standard deviation
    (``ddof=0``) of the profile radii.
    """
    radii = [point.radius for point in profile.points]
    return {
        "count": len(radii),
        "min_source_units": min(radii),
        "max_source_units": max(radii),
        "mean_source_units": mean(radii),
        "median_source_units": median(radii),
        "population_std_dev_source_units": pstdev(radii),
    }


def _validate_tolerance(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite, non-negative real number")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be a finite, non-negative real number")
    return number


def _member_profile_point_rows(
    raw: TunnelProfile,
    aligned: TunnelProfile,
    arc_lengths: list[float],
    bottleneck_index: int,
) -> list[dict[str, Any]]:
    if len(raw) != len(aligned):
        raise ComparativeAnalysisError(
            "raw and aligned profiles differ in point count; cannot align rows"
        )
    rows: list[dict[str, Any]] = []
    for index, (raw_point, aligned_point, arc_length) in enumerate(
        zip(raw.points, aligned.points, arc_lengths)
    ):
        rows.append(
            {
                "index": index,
                "raw_x": raw_point.x,
                "raw_y": raw_point.y,
                "raw_z": raw_point.z,
                "aligned_x": aligned_point.x,
                "aligned_y": aligned_point.y,
                "aligned_z": aligned_point.z,
                "geometric_arc_length": arc_length,
                "stored_distance": raw_point.distance,
                "radius": raw_point.radius,
                "is_bottleneck": index == bottleneck_index,
            }
        )
    return rows


def _member_analysis(
    member: dict[str, Any],
    raw: TunnelProfile,
    aligned: TunnelProfile,
    ensemble_id: str,
    omit_start: float,
    start_boundary: str,
) -> dict[str, Any]:
    arc_lengths = geometric_arc_lengths(aligned)
    raw_arc_lengths = geometric_arc_lengths(raw)
    if len(arc_lengths) != len(aligned) or len(raw_arc_lengths) != len(raw):
        raise ComparativeAnalysisError("arc-length array length mismatch")
    bottleneck = calculate_bottleneck(aligned, omit_start, boundary=start_boundary)
    if asdict(bottleneck) != member["bottleneck_after"]:
        raise ComparativeAnalysisError(
            f"configured bottleneck for {member['member_id']} does not match the "
            "validated ensemble import"
        )
    index = bottleneck.point_index
    raw_bottleneck = raw.points[index]
    aligned_bottleneck = aligned.points[index]
    points = _member_profile_point_rows(raw, aligned, arc_lengths, index)
    statistics = radius_statistics(aligned)
    raw_length = raw_arc_lengths[-1]
    aligned_length = arc_lengths[-1]
    association = member["mole_association"]
    warnings = (
        list(member.get("raw_qc_warnings", []))
        + list(member.get("transformed_qc_warnings", []))
        + list(member.get("association_warnings", []))
    )
    transform = member["transformation"]
    member_provenance = {
        "ensemble_id": ensemble_id,
        "identity": {
            "member_id": member["member_id"],
            "pdb_id": member["pdb_id"],
            "chain_id": member["chain_id"],
            "mole_structure_chain_id": member["mole_structure_chain_id"],
            "domain_id": member["domain_id"],
            "tunnel_id": member["tunnel_id"],
            "independent_unit_id": member["independent_unit_id"],
        },
        "sources": member["sources"],
        "alignment_reference_id": member["alignment_reference_evidence"][
            "reference_id"
        ],
        "raw_profile_frame": raw.frame.to_dict(),
        "aligned_profile_frame": aligned.frame.to_dict(),
        "transform": {
            "transform_id": transform["transform_id"],
            "direction": transform["direction"],
            "provenance": transform["provenance"],
        },
        "association": {
            "status": association["status"],
            "independently_verified": association["independently_verified"],
            "evidence": association["evidence"],
        },
    }
    return {
        "tunnel_id": member["member_id"],
        "member_id": member["member_id"],
        "pdb_id": member["pdb_id"],
        "chain_id": member["chain_id"],
        "mole_structure_chain_id": member["mole_structure_chain_id"],
        "cross_chain_mole_subset": (
            member["mole_structure_chain_id"] != member["chain_id"]
        ),
        "domain_id": member["domain_id"],
        "tunnel_number": member["tunnel_id"],
        "independent_unit_id": member["independent_unit_id"],
        "point_count": len(aligned),
        "centerline_length_angstrom": aligned_length,
        "raw_centerline_length_angstrom": raw_length,
        "raw_aligned_centerline_length_difference_angstrom": abs(
            aligned_length - raw_length
        ),
        "bottleneck": {
            "point_index": index,
            "radius_source_units": bottleneck.radius,
            "geometric_arc_length_angstrom": arc_lengths[index],
            "stored_distance_source_units": aligned_bottleneck.distance,
            "aligned_x_angstrom": aligned_bottleneck.x,
            "aligned_y_angstrom": aligned_bottleneck.y,
            "aligned_z_angstrom": aligned_bottleneck.z,
            "raw_x_angstrom": raw_bottleneck.x,
            "raw_y_angstrom": raw_bottleneck.y,
            "raw_z_angstrom": raw_bottleneck.z,
            "omit_start_source_units": bottleneck.omit_start,
            "start_boundary": bottleneck.boundary,
            "considered_points": bottleneck.considered_points,
            "omitted_points": bottleneck.omitted_points,
        },
        "radius_statistics": statistics,
        "association_status": association["status"],
        "independently_verified": association["independently_verified"],
        "provenance": member_provenance,
        "qc": {
            "status": "warnings" if warnings else "pass",
            "warning_count": len(warnings),
            "warnings": warnings,
            "raw_qc_warnings": member.get("raw_qc_warnings", []),
            "transformed_qc_warnings": member.get("transformed_qc_warnings", []),
            "association_warnings": member.get("association_warnings", []),
        },
        "points": points,
    }


def _pair_analysis(
    ordered_members: list[dict[str, Any]],
    transformed_profiles: dict[str, TunnelProfile],
    absolute_tolerance: float,
    relative_tolerance: float,
) -> dict[str, Any]:
    tunnel_ids = [member["tunnel_id"] for member in ordered_members]
    count = len(tunnel_ids)
    distance_matrix = [[0.0] * count for _ in range(count)]
    equivalent_matrix = [[True] * count for _ in range(count)]
    pairs: list[dict[str, Any]] = []
    for i in range(count):
        for j in range(i + 1, count):
            first = transformed_profiles[tunnel_ids[i]]
            second = transformed_profiles[tunnel_ids[j]]
            result = compare_profiles(
                first,
                second,
                absolute_tolerance=absolute_tolerance,
                relative_tolerance=relative_tolerance,
            )
            symmetric_distance = max(
                result.max_nearest_a_to_b, result.max_nearest_b_to_a
            )
            distance_matrix[i][j] = symmetric_distance
            distance_matrix[j][i] = symmetric_distance
            equivalent_matrix[i][j] = result.equivalent
            equivalent_matrix[j][i] = result.equivalent
            pairs.append(
                {
                    "tunnel_a": tunnel_ids[i],
                    "tunnel_b": tunnel_ids[j],
                    "tunnel_a_mole_structure_chain_id": ordered_members[i]["mole_structure_chain_id"],
                    "tunnel_b_mole_structure_chain_id": ordered_members[j]["mole_structure_chain_id"],
                    "cross_chain_mole_pair": (
                        ordered_members[i]["mole_structure_chain_id"]
                        != ordered_members[j]["mole_structure_chain_id"]
                    ),
                    "criterion": result.criterion,
                    "radius_considered": result.radius_considered,
                    "absolute_tolerance_angstrom": result.absolute_tolerance,
                    "relative_tolerance": result.relative_tolerance,
                    "effective_tolerance_angstrom": result.effective_tolerance,
                    "max_nearest_a_to_b_angstrom": result.max_nearest_a_to_b,
                    "max_nearest_b_to_a_angstrom": result.max_nearest_b_to_a,
                    "symmetric_hausdorff_distance_angstrom": symmetric_distance,
                    "uncovered_a": result.uncovered_a,
                    "uncovered_b": result.uncovered_b,
                    "geometrically_equivalent": result.equivalent,
                }
            )
    return {
        "tunnel_order": tunnel_ids,
        "criterion": "vertex_hausdorff_centerline",
        "absolute_tolerance_angstrom": absolute_tolerance,
        "relative_tolerance": relative_tolerance,
        "relative_tolerance_units": "dimensionless",
        "effective_tolerance_definition": (
            "absolute_tolerance_angstrom + relative_tolerance * "
            "max(max_stored_distance_a, max_stored_distance_b, 1.0); "
            "relative_tolerance is dimensionless and defaults to 0.0 for "
            "demonstration; nonzero relative_tolerance scales by stored MOLE "
            "profile distance whose upstream units remain unverified and "
            "should be treated with caution until confirmed"
        ),
        "symmetric_distance_definition": (
            "max(max_nearest_a_to_b, max_nearest_b_to_a) over aligned-profile "
            "vertices in the shared reference frame (Cartesian angstroms)"
        ),
        "diagonal": {
            "symmetric_hausdorff_distance_angstrom": 0.0,
            "geometrically_equivalent": True,
        },
        "symmetric_distance_matrix": distance_matrix,
        "equivalent_matrix": equivalent_matrix,
        "pairs": pairs,
    }


def build_comparative_analysis(
    manifest_path: str | Path,
    *,
    absolute_tolerance: float = DEFAULT_ABSOLUTE_TOLERANCE,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
) -> dict[str, Any]:
    """Strictly import an ensemble and build its unchanged geometry analysis."""
    imported = import_ensemble(manifest_path)
    return build_comparative_analysis_from_import(
        imported,
        absolute_tolerance=absolute_tolerance,
        relative_tolerance=relative_tolerance,
    )


def build_comparative_analysis_from_import(
    imported: EnsembleImportResult,
    *,
    absolute_tolerance: float = DEFAULT_ABSOLUTE_TOLERANCE,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
) -> dict[str, Any]:
    """Build deterministic geometry output from an already validated import.

    This cache-friendly internal boundary performs no I/O and does not alter the
    public manifest-driven builder, scientific definitions, or exported bytes.
    """
    absolute = _validate_tolerance(absolute_tolerance, "absolute_tolerance")
    relative = _validate_tolerance(relative_tolerance, "relative_tolerance")
    ensemble = imported.ensemble
    qc_report = imported.qc_report
    analysis_options = ensemble["analysis"]
    omit_start = float(analysis_options["omit_start"])
    start_boundary = analysis_options["start_boundary"]

    members_by_id = {member["member_id"]: member for member in ensemble["members"]}
    ordered_ids = sorted(members_by_id)
    ordered_members: list[dict[str, Any]] = []
    for member_id in ordered_ids:
        member = members_by_id[member_id]
        if (
            member_id not in imported.raw_profiles
            or member_id not in imported.transformed_profiles
        ):
            raise ComparativeAnalysisError(
                f"validated ensemble is missing in-memory profiles for {member_id}"
            )
        ordered_members.append(
            _member_analysis(
                member,
                imported.raw_profiles[member_id],
                imported.transformed_profiles[member_id],
                ensemble["ensemble_id"],
                omit_start,
                start_boundary,
            )
        )
    pairwise = _pair_analysis(
        ordered_members, imported.transformed_profiles, absolute, relative
    )

    member_warnings = any(
        member["qc"]["status"] != "pass" for member in ordered_members
    )
    ensemble_warnings = qc_report.get("status") != "pass"
    cross_reference = ensemble.get("cross_member_reference", {})
    cross_status = cross_reference.get("status")
    overall_status = (
        "warnings"
        if member_warnings or ensemble_warnings or cross_status not in {None, "pass"}
        else "pass"
    )
    equivalent_pairs = sum(
        1 for pair in pairwise["pairs"] if pair["geometrically_equivalent"]
    )
    total_pairs = len(pairwise["pairs"])
    reference_ids = sorted(
        {member["provenance"]["alignment_reference_id"] for member in ordered_members}
    )
    if len(reference_ids) != 1:
        raise ComparativeAnalysisError(
            "validated ensemble members do not share exactly one alignment reference"
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "ensemble_id": ensemble["ensemble_id"],
        "protein": ensemble.get("protein"),
        "manifest": ensemble["manifest"],
        "alignment_reference": {
            "reference_id": reference_ids[0],
            "frame_name": ensemble["alignment_reference"]["frame_name"],
            "consensus_data_block": ensemble["alignment_reference"][
                "consensus_data_block"
            ],
        },
        "analysis_configuration": {
            "layout": analysis_options["layout"],
            "omit_start_source_units": omit_start,
            "start_boundary": start_boundary,
            "absolute_tolerance_angstrom": absolute,
            "relative_tolerance": relative,
        },
        "conventions": {
            "units": {
                "geometric_coordinates_and_lengths": (
                    "angstrom (PDB/OverProt Cartesian coordinates raw_x/y/z "
                    "and aligned_x/y/z, cumulative geometric_arc_length, "
                    "centerline lengths, pairwise vertex-Hausdorff distances, "
                    "and absolute_tolerance_angstrom)"
                ),
                "stored_mole_values": (
                    "unverified_source_units (stored MOLE along-profile "
                    "distance, omit_start_source_units, parsed radius values, "
                    "and descriptive radius statistics; retained verbatim "
                    "without conversion because upstream MOLE Distnm/radius "
                    "conventions remain unresolved)"
                ),
                "relative_tolerance": (
                    "dimensionless (defaults to 0.0 for demonstration; nonzero "
                    "values scale effective_tolerance_angstrom by "
                    "max(max_stored_distance_a, max_stored_distance_b, 1.0) "
                    "in unverified stored-distance source units and are "
                    "caveated until upstream MOLE distance units are confirmed)"
                ),
                "unit_conversion_performed": False,
            },
            "geometric_arc_length": (
                "Cumulative Euclidean distance between consecutive aligned "
                "profile points in Cartesian angstroms, starting at 0.0 A at "
                "point index 0. Rigid-transform invariant; distinct from the "
                "stored MOLE distance."
            ),
            "stored_distance": (
                "Original MOLE profile distance value parsed from the input file "
                "and retained unchanged in unverified source units; never "
                "substituted for geometric arc length or converted."
            ),
            "radius": (
                "Original parsed MOLE radius value retained unchanged in "
                "unverified source units; no reinterpretation or conversion."
            ),
            "bottleneck": (
                "Existing calculate_bottleneck on the aligned profile using the "
                "configured omit_start_source_units (applied to the stored "
                "along-profile distance in unverified source units) and "
                "start_boundary from the validated manifest."
            ),
            "radius_statistics": (
                "Descriptive statistics of stored radius values in unverified "
                "source units: count, min, max, arithmetic mean, median, "
                "population standard deviation (ddof=0)."
            ),
            "similarity_metric": (
                "Existing compare_profiles vertex_hausdorff_centerline on aligned "
                "profiles in the shared reference frame (Cartesian angstroms); "
                "radius_considered=false. Default relative_tolerance=0.0; "
                "nonzero relative_tolerance scales by stored profile distance "
                "in unverified source units and is caveated until confirmed."
            ),
            "similarity_symmetry": (
                "The reported symmetric Hausdorff vertex distance is "
                "max(max_nearest_a_to_b, max_nearest_b_to_a); matrices are "
                "explicitly mirrored and have zero/true diagonal."
            ),
            "ordering": (
                "Members are ordered by member_id ascending; unordered pairs are "
                "listed lexicographically (tunnel_a < tunnel_b)."
            ),
            "determinism": (
                "JSON keys sorted, CSV columns fixed and rows ordered by tunnel "
                "and point index; line endings are LF."
            ),
            "biological_equivalence": BIOLOGICAL_EQUIVALENCE_STATEMENT,
        },
        "limitations": [
            "Geometric centerline similarity is not biological equivalence.",
            "Stored MOLE distance, omit_start and radius semantics/units remain unresolved upstream; exported in unverified source units with no conversion applied.",
            "relative_tolerance is dimensionless and defaults to 0.0; nonzero scaling multiplies stored profile distance in unverified source units and is caveated until upstream MOLE distance units are confirmed.",
            "Vertex-based coverage ignores radius, direction, path length and path multiplicity and depends on vertex sampling.",
            "The Boolean equivalence relation is not transitive and depends on the explicit tolerance.",
            "Cross-member C-alpha reference QC is a dataset-specific convention for a curated ensemble, not a universal or biological threshold.",
            "Distinct PDB entries are independent structure units, not biological replicates.",
            "No clustering, consensus tunnel inference, statistical inference or SSE classification is performed.",
        ],
        "scientific_scope": {
            "operation": (
                "read-only comparative analysis and deterministic export of a "
                "validated ensemble"
            ),
            "unit_conversion_performed": False,
            "profile_resampling_performed": False,
            "original_profiles_modified": False,
            "clustering_performed": False,
            "consensus_tunnel_inference_performed": False,
            "statistical_inference_performed": False,
            "sse_classification_performed": False,
            "biological_equivalence_claimed": False,
        },
        "tunnel_order": ordered_ids,
        "tunnel_count": len(ordered_members),
        "point_count_total": sum(member["point_count"] for member in ordered_members),
        "association_summary": ensemble["association_summary"],
        "member_association_status": {
            member["tunnel_id"]: member["association_status"]
            for member in ordered_members
        },
        "pairwise_similarity": pairwise,
        "pairwise_summary": {
            "pair_count": total_pairs,
            "geometrically_equivalent_pair_count": equivalent_pairs,
            "all_pairs_geometrically_equivalent": equivalent_pairs == total_pairs,
        },
        "qc": {
            "status": overall_status,
            "ensemble_qc_status": qc_report.get("status"),
            "cross_member_reference_status": cross_status,
            "member_qc_status": {
                member["tunnel_id"]: member["qc"]["status"]
                for member in ordered_members
            },
            "association_summary": ensemble["association_summary"],
        },
        "members": ordered_members,
    }


def _csv_float(value: float) -> str:
    return repr(float(value))


def _csv_bool(value: bool) -> str:
    return "true" if value else "false"


def _render_csv(header: tuple[str, ...], rows: list[list[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def comparative_csv_documents(analysis: dict[str, Any]) -> dict[str, str]:
    """Render deterministic CSV documents from a comparative analysis."""
    radius_rows: list[list[str]] = []
    metrics_rows: list[list[str]] = []
    for member in analysis["members"]:
        bottleneck = member["bottleneck"]
        statistics = member["radius_statistics"]
        identity = [
            member["tunnel_id"], member["pdb_id"], member["chain_id"],
            member["mole_structure_chain_id"], member["domain_id"],
            member["tunnel_number"],
        ]
        for point in member["points"]:
            radius_rows.append(
                [
                    *identity,
                    str(point["index"]),
                    _csv_float(point["raw_x"]), _csv_float(point["raw_y"]),
                    _csv_float(point["raw_z"]),
                    _csv_float(point["aligned_x"]),
                    _csv_float(point["aligned_y"]),
                    _csv_float(point["aligned_z"]),
                    _csv_float(point["geometric_arc_length"]),
                    _csv_float(point["stored_distance"]),
                    _csv_float(point["radius"]),
                    _csv_bool(point["is_bottleneck"]),
                ]
            )
        metrics_rows.append(
            [
                *identity,
                str(member["point_count"]),
                _csv_float(member["centerline_length_angstrom"]),
                _csv_float(member["raw_centerline_length_angstrom"]),
                _csv_float(
                    member["raw_aligned_centerline_length_difference_angstrom"]
                ),
                _csv_float(bottleneck["radius_source_units"]),
                str(bottleneck["point_index"]),
                _csv_float(bottleneck["geometric_arc_length_angstrom"]),
                _csv_float(bottleneck["stored_distance_source_units"]),
                _csv_float(bottleneck["aligned_x_angstrom"]),
                _csv_float(bottleneck["aligned_y_angstrom"]),
                _csv_float(bottleneck["aligned_z_angstrom"]),
                _csv_float(bottleneck["raw_x_angstrom"]),
                _csv_float(bottleneck["raw_y_angstrom"]),
                _csv_float(bottleneck["raw_z_angstrom"]),
                _csv_float(statistics["min_source_units"]),
                _csv_float(statistics["max_source_units"]),
                _csv_float(statistics["mean_source_units"]),
                _csv_float(statistics["median_source_units"]),
                _csv_float(statistics["population_std_dev_source_units"]),
                member["association_status"],
                _csv_bool(member["independently_verified"]),
                member["qc"]["status"],
                str(member["qc"]["warning_count"]),
                _csv_float(bottleneck["omit_start_source_units"]),
                bottleneck["start_boundary"],
            ]
        )
    return _remaining_csv_documents(analysis, radius_rows, metrics_rows)


def _remaining_csv_documents(
    analysis: dict[str, Any],
    radius_rows: list[list[str]],
    metrics_rows: list[list[str]],
) -> dict[str, str]:
    pairwise = analysis["pairwise_similarity"]
    pair_rows: list[list[str]] = []
    for pair in pairwise["pairs"]:
        pair_rows.append(
            [
                pair["tunnel_a"], pair["tunnel_b"],
                pair["tunnel_a_mole_structure_chain_id"],
                pair["tunnel_b_mole_structure_chain_id"],
                _csv_bool(pair["cross_chain_mole_pair"]),
                pair["criterion"],
                _csv_float(pair["absolute_tolerance_angstrom"]),
                _csv_float(pair["relative_tolerance"]),
                _csv_float(pair["effective_tolerance_angstrom"]),
                _csv_float(pair["symmetric_hausdorff_distance_angstrom"]),
                _csv_float(pair["max_nearest_a_to_b_angstrom"]),
                _csv_float(pair["max_nearest_b_to_a_angstrom"]),
                str(pair["uncovered_a"]), str(pair["uncovered_b"]),
                _csv_bool(pair["geometrically_equivalent"]),
                _csv_bool(pair["radius_considered"]),
                "not_assessed",
            ]
        )
    order = pairwise["tunnel_order"]
    matrix_header = ("tunnel_id", *order)
    distance_rows = [
        [tunnel_id] + [
            _csv_float(value) for value in pairwise["symmetric_distance_matrix"][i]
        ]
        for i, tunnel_id in enumerate(order)
    ]
    equivalent_rows = [
        [tunnel_id] + [_csv_bool(value) for value in pairwise["equivalent_matrix"][i]]
        for i, tunnel_id in enumerate(order)
    ]
    return {
        "radius_profiles.csv": _render_csv(RADIUS_PROFILE_COLUMNS, radius_rows),
        "tunnel_metrics.csv": _render_csv(TUNNEL_METRICS_COLUMNS, metrics_rows),
        "pairwise_similarity.csv": _render_csv(PAIRWISE_COLUMNS, pair_rows),
        "pairwise_distance_matrix.csv": _render_csv(matrix_header, distance_rows),
        "pairwise_equivalence_matrix.csv": _render_csv(
            matrix_header, equivalent_rows
        ),
    }


def _atomic_write_bytes(path: Path, encoded: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def write_comparative_outputs(
    analysis: dict[str, Any], output_dir: str | Path
) -> dict[str, str]:
    """Atomically write deterministic comparative JSON and CSV documents.

    Returns each output file name mapped to its SHA256 digest.
    """
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    documents: dict[str, str] = {
        "comparative_analysis.json": (
            json.dumps(analysis, indent=2, sort_keys=True, allow_nan=False) + "\n"
        )
    }
    documents.update(comparative_csv_documents(analysis))
    hashes: dict[str, str] = {}
    for name in sorted(documents):
        encoded = documents[name].encode("utf-8")
        _atomic_write_bytes(destination / name, encoded)
        hashes[name] = hashlib.sha256(encoded).hexdigest()
    return hashes
