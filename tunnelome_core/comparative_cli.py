"""Command-line interface for comparative ensemble analysis and export."""

from __future__ import annotations

import argparse
import json
import sys

from .comparative import (
    DEFAULT_ABSOLUTE_TOLERANCE,
    DEFAULT_RELATIVE_TOLERANCE,
    build_comparative_analysis,
    write_comparative_outputs,
)
from .ensemble import EnsembleImportError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run read-only comparative geometry analysis on a validated "
            "SHA256-pinned ensemble and export deterministic JSON/CSV for a GUI."
        )
    )
    parser.add_argument("manifest", help="validated ensemble manifest JSON")
    parser.add_argument(
        "--output-dir", required=True,
        help="directory for comparative JSON and CSV outputs",
    )
    parser.add_argument(
        "--absolute-tolerance", type=float, default=DEFAULT_ABSOLUTE_TOLERANCE,
        help=(
            "absolute vertex-centerline similarity tolerance in Cartesian "
            f"angstroms (default: {DEFAULT_ABSOLUTE_TOLERANCE})"
        ),
    )
    parser.add_argument(
        "--relative-tolerance", type=float, default=DEFAULT_RELATIVE_TOLERANCE,
        help=(
            "dimensionless relative tolerance (default: "
            f"{DEFAULT_RELATIVE_TOLERANCE}; nonzero values scale by stored "
            "MOLE profile distance in unverified source units and are caveated "
            "until upstream MOLE distance units are confirmed)"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        analysis = build_comparative_analysis(
            args.manifest,
            absolute_tolerance=args.absolute_tolerance,
            relative_tolerance=args.relative_tolerance,
        )
        hashes = write_comparative_outputs(analysis, args.output_dir)
    except EnsembleImportError as exc:
        print(f"tunnelome-comparative: error: {exc}", file=sys.stderr)
        if exc.report is not None:
            for rejected in exc.report.get("rejected_inputs", []):
                print(f"rejected: {rejected['reason']}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"tunnelome-comparative: error: {exc}", file=sys.stderr)
        return 1
    summary = {
        "schema_version": analysis["schema_version"],
        "status": analysis["qc"]["status"],
        "ensemble_id": analysis["ensemble_id"],
        "tunnel_count": analysis["tunnel_count"],
        "point_count_total": analysis["point_count_total"],
        "pair_count": analysis["pairwise_summary"]["pair_count"],
        "geometrically_equivalent_pair_count": analysis["pairwise_summary"][
            "geometrically_equivalent_pair_count"
        ],
        "absolute_tolerance_angstrom": analysis["analysis_configuration"][
            "absolute_tolerance_angstrom"
        ],
        "relative_tolerance": analysis["analysis_configuration"][
            "relative_tolerance"
        ],
        "biological_equivalence_claimed": False,
        "output_files": {name: hashes[name] for name in sorted(hashes)},
    }
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
