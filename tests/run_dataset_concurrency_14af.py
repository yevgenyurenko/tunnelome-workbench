"""Run the 14A-F dataset-concurrency tests against actual 14C/Demo A API payloads.

    python tests/run_dataset_concurrency_14af.py --demo-root <extracted 14C root> --node node --output out.json \
        [--static-dir <alternative tunnelome_gui/static, e.g. the pre-fix copy>]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from run_frontend_residual_beta_14ar import dataset_record  # noqa: E402
from tunnelome_gui.data import DatasetLoader  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-root", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--static-dir", type=Path, default=ROOT / "tunnelome_gui" / "static")
    args = parser.parse_args()
    loader = DatasetLoader(ROOT)
    c = args.demo_root / "demo_c_quality_control"
    bundles = {
        "a": (args.demo_root / "demo_a_geometry" / "bundle", False),
        "c1": (c / "bundle_c1_association", False),
        "c2": (c / "bundle_c2_missing_values", True),
        "c3": (c / "bundle_c3_partial_record", True),
    }
    fixture = {"datasets": {}, "bundle_paths": {}}
    fixture["datasets"]["synthetic"] = dataset_record(loader, "synthetic", False)
    for key, (bundle, properties) in bundles.items():
        dataset_id = loader.open_bundle(bundle)["dataset_id"]
        fixture["datasets"][key] = dataset_record(loader, dataset_id, properties)
        fixture["bundle_paths"][f"/bundles/{key}"] = key
        print(f"Prepared actual fixture {key}: {dataset_id}", flush=True)
    a_id = fixture["datasets"]["a"]["payload"]["dataset"]["id"]
    fixture["a_tolerance_3"] = loader.load(a_id, absolute_tolerance=3.0, relative_tolerance=0.0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tunnelome-14af-") as temporary:
        path = Path(temporary) / "fixture.json"
        path.write_text(json.dumps(fixture, allow_nan=False), encoding="utf-8")
        command = [str(args.node), "--import", str(ROOT / "tests" / "_14af_register.mjs"),
                   str(ROOT / "tests" / "frontend_dataset_concurrency_14af.mjs"),
                   str(path), str(args.output), str(args.static_dir.resolve())]
        print("+", " ".join(command[:4]), "<fixture>", str(args.output), flush=True)
        return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
