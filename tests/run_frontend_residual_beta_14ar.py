"""Run the real frontend module against actual 14C C1/C2/C3 API payloads."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tunnelome_gui.data import DatasetLoader  # noqa: E402


def dataset_record(loader: DatasetLoader, dataset_id: str, with_properties: bool) -> dict:
    payload = loader.load(dataset_id)
    responses = {}
    if with_properties:
        for member in payload["analysis"]["members"]:
            member_id = member["tunnel_id"]
            if member_id not in payload["physicochemistry"]["members"]:
                continue
            responses[member_id] = {
                "summary": loader.physicochemistry_summary(dataset_id, member_id),
                "layers": {
                    name: loader.physicochemistry_layers(dataset_id, member_id, name, limit=2000)
                    for name in ("Hydropathy", "Charge")
                },
                "scalar": loader.physicochemistry_scalar_field(
                    dataset_id, member_id, "mole:Charge", "analytical", limit=10000,
                ),
            }
    return {"payload": payload, "responses": responses}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-c-dir", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    loader = DatasetLoader(ROOT)
    bundles = {
        "c1": (args.demo_c_dir / "bundle_c1_association", False),
        "c2": (args.demo_c_dir / "bundle_c2_missing_values", True),
        "c3": (args.demo_c_dir / "bundle_c3_partial_record", True),
    }
    fixture = {"datasets": {}}
    for key, (bundle, properties) in bundles.items():
        print(f"Loading actual 14C fixture {key}: {bundle.name}", flush=True)
        dataset_id = loader.open_bundle(bundle)["dataset_id"]
        fixture["datasets"][key] = dataset_record(loader, dataset_id, properties)
        print(f"Prepared actual 14C fixture {key}", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tunnelome-14ar-frontend-") as temporary:
        fixture_path = Path(temporary) / "fixture.json"
        fixture_path.write_text(json.dumps(fixture, allow_nan=False), encoding="utf-8")
        command = [
            str(args.node), str(ROOT / "tests" / "frontend_residual_beta_14ar.mjs"),
            str(fixture_path), str(args.output),
        ]
        print("+", " ".join(command[:2]), "<actual-14C-fixture>", str(args.output), flush=True)
        return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
