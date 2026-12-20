"""Minimal command-line demonstration of profile import, analysis, and QC."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import BoundaryPolicy, calculate_bottleneck, compare_profiles
from .models import FrameIdentity
from .mole import read_mole_profile
from .qc import build_qc_report
from .transform import (
    DEFAULT_SOURCE_FRAME_NAME,
    DEFAULT_TARGET_FRAME_NAME,
    read_overprot_rotation_json,
    transformation_invariants,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read MOLE PDB-like profiles, calculate a bottleneck with explicit "
            "start omission, and optionally transform or compare profiles."
        )
    )
    parser.add_argument("profile", help="MOLE profile PDB file")
    parser.add_argument("--compare-to", help="optional second MOLE profile PDB file")
    parser.add_argument("--layout", choices=("auto", "standard", "compact"), default="auto")
    parser.add_argument("--compare-layout", choices=("auto", "standard", "compact"), default="auto", help="layout for --compare-to (default: auto)")
    parser.add_argument("--structure-id", help="explicit input structure identity (default: resolved input path)")
    parser.add_argument("--domain-id", help="optional input domain identity")
    parser.add_argument("--compare-structure-id", help="explicit structure identity for --compare-to")
    parser.add_argument("--compare-domain-id", help="optional domain identity for --compare-to")
    parser.add_argument("--omit-start", type=float, default=0.0, help="starting along-profile region to omit, in ångströms (default: 0)")
    parser.add_argument("--start-boundary", choices=(BoundaryPolicy.INCLUSIVE.value, BoundaryPolicy.EXCLUSIVE.value), default=BoundaryPolicy.INCLUSIVE.value)
    parser.add_argument("--absolute-tolerance", type=float, default=2.0, help="absolute vertex-centerline similarity tolerance in ångströms (default: 2)")
    parser.add_argument("--relative-tolerance", type=float, default=0.0, help="relative tolerance multiplied by profile distance scale (default: 0)")
    parser.add_argument("--overprot-transform", metavar="ROTATION_JSON", help="apply an OverProt *-rotation.json (forward: structure -> shared alignment reference)")
    parser.add_argument("--transform-inverse", action="store_true", help="apply the inverse; requires the input profile to already be in the transform target reference frame")
    parser.add_argument("--transform-reference-id", help="required shared alignment reference/run identity for --overprot-transform")
    parser.add_argument("--transform-source-frame-name", help=f"source frame label (default: {DEFAULT_SOURCE_FRAME_NAME})")
    parser.add_argument("--transform-source-structure-id", help="source structure identity (default: input structure identity)")
    parser.add_argument("--transform-source-domain-id", help="source domain identity (default: input domain identity)")
    parser.add_argument("--transform-target-frame-name", help=f"target reference frame label (default: {DEFAULT_TARGET_FRAME_NAME})")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        transform_only_used = any(
            (
                args.transform_inverse,
                args.transform_reference_id is not None,
                args.transform_source_frame_name is not None,
                args.transform_source_structure_id is not None,
                args.transform_source_domain_id is not None,
                args.transform_target_frame_name is not None,
            )
        )
        if not args.overprot_transform and transform_only_used:
            raise ValueError("transform-only options require --overprot-transform")
        input_structure_id = args.structure_id
        if input_structure_id is None:
            input_structure_id = str(Path(args.profile).resolve())
        profile = read_mole_profile(
            args.profile,
            layout=args.layout,
            structure_id=input_structure_id,
            domain_id=args.domain_id,
        )
        transformation = None
        if args.overprot_transform:
            if args.compare_to:
                raise ValueError(
                    "--overprot-transform cannot be combined with --compare-to: "
                    "a transformed profile cannot be silently compared against an "
                    "untransformed profile"
                )
            if not args.transform_reference_id:
                raise ValueError(
                    "--transform-reference-id is required with --overprot-transform: "
                    "declare the shared alignment reference/run identity explicitly"
                )
            source_frame = FrameIdentity.structure_frame(
                args.transform_source_frame_name or DEFAULT_SOURCE_FRAME_NAME,
                args.transform_source_structure_id
                if args.transform_source_structure_id is not None
                else input_structure_id,
                args.transform_source_domain_id
                if args.transform_source_domain_id is not None
                else args.domain_id,
            )
            target_frame = FrameIdentity.reference_frame(
                args.transform_target_frame_name or DEFAULT_TARGET_FRAME_NAME,
                args.transform_reference_id,
            )
            transformation = read_overprot_rotation_json(
                args.overprot_transform,
                source_frame=source_frame,
                target_frame=target_frame,
            )
            if args.transform_inverse:
                transformation = transformation.inverse()
        bottleneck = calculate_bottleneck(
            profile, args.omit_start, boundary=args.start_boundary
        )
        invariants = None
        if transformation is not None:
            original_profile = profile
            original_bottleneck = bottleneck
            profile = transformation.apply_profile(original_profile)
            bottleneck = calculate_bottleneck(
                profile, args.omit_start, boundary=args.start_boundary
            )
            invariants = transformation_invariants(
                original_profile,
                profile,
                original_bottleneck,
                bottleneck,
                transform=transformation,
            )
        equivalence = None
        other = None
        if args.compare_to:
            other_structure_id = args.compare_structure_id
            if other_structure_id is None:
                other_structure_id = str(Path(args.compare_to).resolve())
            other = read_mole_profile(
                args.compare_to,
                layout=args.compare_layout,
                structure_id=other_structure_id,
                domain_id=args.compare_domain_id,
            )
            equivalence = compare_profiles(
                profile,
                other,
                absolute_tolerance=args.absolute_tolerance,
                relative_tolerance=args.relative_tolerance,
            )
        report = build_qc_report(profile, bottleneck, equivalence)
        if args.compare_to and other is not None:
            report["equivalence"]["profile_b"] = {
                "profile_id": other.profile_id,
                "source": other.source,
                "layout": other.layout,
                "frame": other.frame.name,
                "frame_identity": other.frame.to_dict(),
                "point_count": len(other),
            }
        if transformation is not None:
            report["transformation"] = {
                "applied": True,
                "direction": transformation.direction,
                "source_frame": transformation.source_frame.to_dict(),
                "target_frame": transformation.target_frame.to_dict(),
                "provenance": transformation.provenance,
                "transform_id": transformation.transform_id,
                "properties": transformation.properties(),
                "invariants": invariants,
            }
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError) as exc:
        print(f"tunnelome-core: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
