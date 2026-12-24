"""Sequential genuine Task 10-PC-C API and performance acceptance."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import resource
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tunnelome_gui.data import DatasetLoader  # noqa: E402
from tunnelome_gui.server import STATIC_ROOT, WorkbenchHTTPServer, WorkbenchRequestHandler  # noqa: E402


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1)]


def timing(values: list[float]) -> dict:
    return {
        "count": len(values), "min_ms": min(values) if values else None,
        "median_ms": statistics.median(values) if values else None,
        "p95_ms": percentile(values, 0.95), "max_ms": max(values) if values else None,
        "mean_ms": statistics.fmean(values) if values else None,
    }


class ApiAcceptance:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.loader = DatasetLoader(REPO_ROOT)
        handler = type("GenuinePCHandler", (WorkbenchRequestHandler,), {
            "loader": self.loader, "static_root": STATIC_ROOT,
        })
        self.server = WorkbenchHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.checks = []
        self.completed_datasets = 0

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def check(self, condition: bool, name: str, details=None):
        self.checks.append({"dataset": self.current, "name": name,
                            "status": "pass" if condition else "fail", "details": details})
        print(f"{'PASS' if condition else 'FAIL'} {self.current}: {name}", flush=True)
        if not condition:
            raise AssertionError(f"{self.current}: {name}: {details}")

    def request(self, path: str, raw: bool = False):
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(self.base + path, timeout=1800) as response:
                body = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            body, status = error.read(), error.code
        elapsed = (time.perf_counter() - started) * 1000
        if status != 200:
            raise AssertionError(f"HTTP {status} for {path}: {body[:1000]!r}")
        return (body if raw else json.loads(body)), elapsed

    def run_dataset(self, bundle: Path, member_id: str, expected: dict):
        self.current = expected["name"]
        opened = self.loader.open_bundle(bundle)
        dataset_id = opened["dataset_id"]
        root = f"/api/datasets/{dataset_id}"
        load_times = []
        payload, elapsed = self.request(root)
        load_times.append(elapsed)
        for _ in range(4):
            _payload, elapsed = self.request(root)
            load_times.append(elapsed)
        tolerance_times = []
        for tolerance in (0.0, 0.5, 1.0, 2.0, 5.0):
            _payload, elapsed = self.request(f"{root}?absolute_tolerance={tolerance}&relative_tolerance=0")
            tolerance_times.append(elapsed)
        analysis = payload["analysis"]
        self.check(analysis["tunnel_count"] == expected["tunnels"], "legacy tunnel count", analysis["tunnel_count"])
        if expected["name"] == "CYP3A4 canonical five":
            expected_lengths = [13.419456, 18.000034, 11.053345, 16.587870, 9.456680]
            lengths = [member["centerline_length_angstrom"] for member in analysis["members"]]
            self.check(analysis["point_count_total"] == 550, "legacy canonical-five point count", analysis["point_count_total"])
            self.check(all(abs(a - b) <= 1e-6 for a, b in zip(lengths, expected_lengths)),
                       "legacy canonical-five geometric lengths", lengths)
            self.check(analysis["qc"]["status"] == "pass", "legacy geometry QC remains pass")
        self.check(payload["physicochemistry"]["available"], "PC capability descriptor available")
        self.check(all("layers" not in item and "profile" not in item
                       for item in payload["physicochemistry"]["members"].values()),
                   "dataset descriptor excludes lazy layer payloads")
        summary, summary_first = self.request(f"{root}/physicochemistry/{member_id}/summary")
        namespaces = summary["namespaces"]
        self.check(namespaces["summary"]["properties"]["Hydropathy"]["raw"] == expected["summary_hydropathy"],
                   "original MOLE summary raw lexeme")
        self.check(namespaces["layer_weighted"]["properties"]["Hydropathy"]["raw"] == expected["weighted_hydropathy"],
                   "weighted MOLE summary raw lexeme")
        self.check(namespaces["layer_weighted"]["properties"]["Charge"]["missing_reason"] == "not_exported",
                   "weighted Charge is explicitly missing")
        self.check(namespaces["summary"]["properties"]["Charge"]["raw"] == expected["summary_charge"],
                   "valid summary Charge remains unmasked")
        self.check(summary["eligibility"]["source_analysis"]["eligible"], "source-analysis eligibility is independent")
        self.check(str(bundle) not in json.dumps(summary), "provenance DTO has no local absolute path")
        layer_times = []
        first_layers = None
        for index in range(12):
            property_name = ("Hydropathy", "LogP", "Charge")[index % 3]
            layers, elapsed = self.request(
                f"{root}/physicochemistry/{member_id}/layers?property={property_name}&start=0&limit=2000"
            )
            layer_times.append(elapsed)
            if first_layers is None:
                first_layers = layers
        self.check(first_layers["source_axis"]["unit"] == "_source_units", "layer axis remains MOLE source units")
        self.check(first_layers["layers"][0]["layer_id"] == f"{member_id}:layer:0", "stable layer identity")
        self.check(first_layers["layers"][0]["value"]["raw"] is not None, "valid layer Charge remains unmasked")
        self.check(all("residues" in layer for layer in first_layers["layers"]), "layer residue information present")
        self.check(any(layer["flags"]["Bottleneck"]["effective_value"] for layer in first_layers["layers"])
                   or any(layer["flags"]["LocalMinimum"]["effective_value"] for layer in first_layers["layers"]),
                   "source flags preserved")
        page, _ = self.request(f"{root}/physicochemistry/{member_id}/layers?property=Hydropathy&start=1&limit=2")
        self.check([layer["source_index"] for layer in page["layers"]] == [1, 2], "bounded layer range is stable")
        analytical, scalar_first = self.request(
            f"{root}/physicochemistry/{member_id}/scalar-fields/mole:Charge?view=analytical&start=0&limit=10000"
        )
        self.check(all(point["value"] is None for point in analytical["points"]), "analytical point Charge is null")
        self.check(all(point["missing_reason"] == expected["charge_reason"] for point in analytical["points"]),
                   "analytical point Charge reason")
        self.check(not analytical["analytical_color_scale_allowed"], "analytical point Charge colour disabled")
        raw, _ = self.request(f"{root}/physicochemistry/{member_id}/scalar-fields/mole:Charge?view=raw&start=0&limit=10000")
        if expected["name"].startswith("GPCR"):
            self.check(all(point["value"]["raw"] == "0.0" for point in raw["points"]),
                       "raw GPCR default-zero Charge preserved")
        else:
            self.check(all(point["value"]["missing_reason"] == "not_present" for point in raw["points"]),
                       "CYP raw point Charge absence is explicit")
        self.check(all("geometric_arc_length_angstrom" in point and point["source_distance"]["unit"] == "_source_units"
                       for point in raw["points"]), "source and Cartesian axes remain distinct")
        exports = {}
        export_times = []
        for name in payload["physicochemistry"]["export_documents"]:
            body, elapsed = self.request(f"{root}/physicochemistry/exports/{name}", raw=True)
            exports[name] = body
            export_times.append(elapsed)
        for name, expected_body in exports.items():
            body, _ = self.request(f"{root}/physicochemistry/exports/{name}", raw=True)
            self.check(hashlib.sha256(body).digest() == hashlib.sha256(expected_body).digest(),
                       f"deterministic export {name}")
        analysis_export = json.loads(exports["physicochemistry_source.json"])
        self.check(analysis_export["counts"]["record_count"] == expected["tunnels"], "export source record count")
        self.check(b"summary,Hydropathy," + expected["summary_hydropathy"].encode() in exports["physicochemistry_summary.csv"],
                   "CSV original namespace raw value")
        self.check(b"layer_weighted,Hydropathy," + expected["weighted_hydropathy"].encode() in exports["physicochemistry_summary.csv"],
                   "CSV weighted namespace raw value")
        diagnostics, _ = self.request(f"{root}/physicochemistry")
        pc_diagnostics = diagnostics["physicochemistry"]
        expected_reads = (self.completed_datasets + 1) * 2
        self.check(pc_diagnostics["payload_reads"] == expected_reads, "two lazy payload reads per dataset before property switching",
                   pc_diagnostics["payload_reads"])
        self.check(pc_diagnostics["mapping_computations"] == self.completed_datasets + 1,
                   "layer mapping computed once per member", pc_diagnostics["mapping_computations"])
        result = {
            "dataset": self.current, "dataset_id": dataset_id, "bundle_id": opened["bundle"]["bundle_id"],
            "member_id": member_id, "checks": list(self.checks),
            "latency": {
                "dataset_load": timing(load_times), "tolerance_variants": timing(tolerance_times),
                "summary_first": summary_first, "layer_property_switches": timing(layer_times),
                "scalar_first": scalar_first, "exports_first": timing(export_times),
            },
            "diagnostics": diagnostics, "export_sha256": {name: hashlib.sha256(body).hexdigest()
                                                            for name, body in exports.items()},
            "process_max_rss_kib_so_far": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        (self.output_dir / f"{expected['slug']}_api.json").write_text(json.dumps(result, indent=2) + "\n")
        self.completed_datasets += 1
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cyp-bundle", type=Path, required=True)
    parser.add_argument("--gpcr-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only", choices=("cyp", "gpcr", "both"), default="both")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    available = available_mib()
    print(f"MemAvailable={available} MiB; sequential genuine API acceptance", flush=True)
    if available < 1024:
        raise RuntimeError(f"Insufficient available RAM for API acceptance: {available} MiB")
    acceptance = ApiAcceptance(args.output_dir)
    try:
        results = []
        if args.only in {"cyp", "both"}:
            results.append(acceptance.run_dataset(args.cyp_bundle, "1tqn_A_01_tunnel_1", {
                "name": "CYP3A4 canonical five", "slug": "cyp5", "tunnels": 5,
                "summary_hydropathy": "-0.05", "weighted_hydropathy": "-0.13",
                "summary_charge": "0", "charge_reason": "not_present",
            }))
        acceptance.checks = []
        if args.only in {"gpcr", "both"}:
            results.append(acceptance.run_dataset(args.gpcr_bundle, "2vt4A00_tunnel_1", {
                "name": "GPCR P07700 representative 47", "slug": "gpcr47", "tunnels": 47,
                "summary_hydropathy": "0.1", "weighted_hydropathy": "-0.43",
                "summary_charge": "-3", "charge_reason": "empty_charge_source_default_zero",
            }))
    finally:
        acceptance.close()
    summary = {"status": "pass", "available_mib_at_start": available,
               "process_max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "datasets": results}
    (args.output_dir / "api_performance.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"API ACCEPTANCE PASS; maxRSS={summary['process_max_rss_kib']} KiB", flush=True)


if __name__ == "__main__":
    main()
