"""Command-line core-only original-value physicochemistry workflows."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .physicochemistry_bundle import create_source_bundle, verify_source_bundle
from .physicochemistry_export import write_physicochemistry_outputs
from .physicochemistry_source import (
    prepare_cyp3a4_source_dataset, prepare_ensemble_extension, prepare_gpcr_source_dataset,
    prepare_gpcr_ensemble_extension,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tunnelome-physicochemistry")
    sub = parser.add_subparsers(dest="command", required=True)
    cyp = sub.add_parser("prepare-cyp", help="prepare independent CYP source dataset")
    cyp.add_argument("--manifest", required=True)
    cyp.add_argument("--output-dir", required=True)
    gpcr = sub.add_parser("prepare-gpcr", help="prepare full-run GPCR source dataset")
    gpcr.add_argument("--run-dir", required=True)
    gpcr.add_argument("--representative-manifest", required=True)
    gpcr.add_argument("--output-dir", required=True)
    extend = sub.add_parser("extend-ensemble", help="attach optional CYP extensions to schema 1.1")
    extend.add_argument("--manifest", required=True)
    extend.add_argument("--output-dir", required=True)
    gpcr_extend = sub.add_parser("extend-gpcr-ensemble", help="attach optional GPCR extensions to schema 1.1")
    gpcr_extend.add_argument("--run-dir", required=True)
    gpcr_extend.add_argument("--representative-manifest", required=True)
    gpcr_extend.add_argument("--output-dir", required=True)
    gpcr_extend.add_argument("--source-dataset", help="reuse an already validated full-run source dataset")
    export = sub.add_parser("export", help="validate and write separate deterministic exports")
    export.add_argument("--source-dataset", required=True)
    export.add_argument("--output-dir", required=True)
    bundle = sub.add_parser("bundle", help="create relocatable source bundle")
    bundle.add_argument("--source-dataset", required=True)
    bundle.add_argument("--output-dir", required=True)
    bundle.add_argument("--bundle-id")
    verify = sub.add_parser("verify-bundle", help="fully verify relocated source bundle")
    verify.add_argument("--bundle-dir", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "prepare-cyp":
        result = prepare_cyp3a4_source_dataset(args.manifest, args.output_dir)
        summary = {"dataset_id": result["dataset_id"], "record_count": len(result["records"]),
                   "source_dataset": str(Path(args.output_dir).resolve() / "source_dataset.json")}
    elif args.command == "prepare-gpcr":
        result = prepare_gpcr_source_dataset(args.run_dir, args.representative_manifest, args.output_dir)
        summary = {"dataset_id": result["dataset_id"], "record_count": len(result["records"]),
                   "source_dataset": str(Path(args.output_dir).resolve() / "source_dataset.json")}
    elif args.command == "extend-ensemble":
        result = prepare_ensemble_extension(args.manifest, args.output_dir)
        summary = {"extended_manifest": str(result), "outer_schema_version": "1.1"}
    elif args.command == "extend-gpcr-ensemble":
        result = prepare_gpcr_ensemble_extension(
            args.run_dir, args.representative_manifest, args.output_dir,
            source_dataset_path=args.source_dataset,
        )
        summary = {"extended_manifest": str(result), "outer_schema_version": "1.1"}
    elif args.command == "export":
        summary = {"hashes": write_physicochemistry_outputs(args.source_dataset, args.output_dir)}
    elif args.command == "bundle":
        summary = create_source_bundle(args.source_dataset, args.output_dir, bundle_id=args.bundle_id)
    else:
        summary = verify_source_bundle(args.bundle_dir)
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
