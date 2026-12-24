"""Bounded genuine 7KVH chain/export acceptance; no MOLE or 112-tunnel run."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tunnelome_gui.data import DatasetLoader


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--min-available-mib", type=int, default=4096)
    args = parser.parse_args()
    available = available_mib()
    result = {"status": "blocked", "available_mib": available,
              "required_mib": args.min_available_mib, "scope": "24 genuine 7KVH tunnels"}
    if available < args.min_available_mib:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        return 2
    loader = DatasetLoader(ROOT)
    opened = loader.open_bundle(args.bundle)
    dataset_id = opened["dataset_id"]
    payload = loader.load(dataset_id)
    analysis = payload["analysis"]
    chain_b = [member for member in analysis["members"]
               if member["mole_structure_chain_id"] == "B"]
    documents = {}
    hashes = {}
    for name in ("comparative_analysis.json", "tunnel_metrics.csv",
                 "radius_profiles.csv", "pairwise_similarity.csv"):
        first, _media = loader.export_document(dataset_id, name)
        second, _media = loader.export_document(dataset_id, name)
        documents[name] = first
        hashes[name] = hashlib.sha256(first).hexdigest()
        if first != second:
            raise AssertionError(f"nondeterministic export: {name}")
    metrics = list(csv.DictReader(io.StringIO(documents["tunnel_metrics.csv"].decode())))
    radius = list(csv.DictReader(io.StringIO(documents["radius_profiles.csv"].decode())))
    pairs = list(csv.DictReader(io.StringIO(documents["pairwise_similarity.csv"].decode())))
    cross_json = sum(pair["cross_chain_mole_pair"]
                     for pair in analysis["pairwise_similarity"]["pairs"])
    checks = {
        "all_24_genuine_tunnels": analysis["tunnel_count"] == 24,
        "exactly_14_chain_B_in_json": len(chain_b) == 14,
        "exactly_14_chain_B_in_metrics_csv": sum(row["mole_structure_chain_id"] == "B" for row in metrics) == 14,
        "exactly_14_chain_B_identities_in_radius_csv": len({row["tunnel_id"] for row in radius if row["mole_structure_chain_id"] == "B"}) == 14,
        "140_cross_chain_A_B_pairs_in_json": cross_json == 140,
        "140_cross_chain_A_B_pairs_in_csv": sum(row["cross_chain_mole_pair"] == "true" for row in pairs) == 140,
        "biological_equivalence_not_assessed": all(row["biological_equivalence"] == "not_assessed" for row in pairs),
        "source_units_not_reinterpreted": "unverified_source_units" in analysis["conventions"]["units"]["stored_mole_values"],
        "deterministic_exports": True,
    }
    result.update(status="pass" if all(checks.values()) else "fail",
                  dataset_id=dataset_id, checks=checks, export_sha256=hashes,
                  tunnel_count=analysis["tunnel_count"], chain_B_count=len(chain_b),
                  cross_chain_pair_count=cross_json)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
