"""Command-line interface for strict manifest-driven ensemble import."""

from __future__ import annotations

import argparse
import json
import sys

from .ensemble import (
    EnsembleImportError,
    import_ensemble,
    write_ensemble_outputs,
    write_rejection_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Verify and import a SHA256-pinned OverProt/MOLE ensemble manifest. "
            "Any rejected input rejects the complete ensemble."
        )
    )
    parser.add_argument("manifest", help="ensemble manifest JSON")
    parser.add_argument("--output-dir", required=True, help="directory for ensemble.json and qc_report.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = import_ensemble(args.manifest)
        write_ensemble_outputs(result, args.output_dir)
    except EnsembleImportError as exc:
        if exc.report is not None:
            try:
                write_rejection_report(exc.report, args.output_dir)
            except OSError as write_error:
                print(f"tunnelome-ensemble: cannot write rejection QC: {write_error}", file=sys.stderr)
                return 1
        print(f"tunnelome-ensemble: error: {exc}", file=sys.stderr)
        if exc.report is not None:
            for rejected in exc.report.get("rejected_inputs", []):
                print(f"rejected: {rejected['reason']}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"tunnelome-ensemble: error: {exc}", file=sys.stderr)
        return 1
    summary = {
        "status": result.qc_report["status"],
        "ensemble_id": result.ensemble["ensemble_id"],
        "independent_pdb_count": result.ensemble["replication"]["independent_pdb_count"],
        "tunnel_count": result.ensemble["replication"]["tunnel_count"],
        "raw_point_count_total": result.ensemble["raw_point_count_total"],
        "rejected_input_count": 0,
    }
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
