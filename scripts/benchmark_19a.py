#!/usr/bin/env python3
"""Task 19A benchmark: baseline tree against candidate tree, same machine.

Usage:
  python scripts/benchmark_19a.py --baseline <tree> --candidate <tree> \
      --output results.json [--bundle LABEL=DIR ...]

Each tree is measured in its own interpreter. Bundles are read locally; only
labels, sizes, timings and SHA256 digests of exports are written.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "n": len(ordered),
        "median_ms": statistics.median(ordered),
        "min_ms": ordered[0],
        "max_ms": ordered[-1],
        "stdev_ms": statistics.stdev(ordered) if len(ordered) > 1 else 0.0,
    }


BUDGET_SECONDS = 45.0


def note(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", file=sys.stderr, flush=True)


def timed(function, repeats: int, label: str = "") -> tuple[dict[str, float], object]:
    """Repeat up to ``repeats`` times; stop early once the time budget is spent."""
    samples, value = [], None
    for _ in range(repeats):
        gc.collect()
        started = time.perf_counter()
        value = function()
        samples.append((time.perf_counter() - started) * 1000)
        if sum(samples) > BUDGET_SECONDS * 1000:
            break
    if label:
        note(f"{label}: n={len(samples)} median={statistics.median(samples):.1f} ms")
    return summary(samples), value


def worker(tree: Path, bundles: dict[str, str]) -> dict:
    sys.path.insert(0, str(tree))
    from tunnelome_core.analysis import compare_profiles
    from tunnelome_core.models import FrameIdentity, ProfilePoint, TunnelProfile

    frame = FrameIdentity.structure_frame("raw", "synthetic-19a")

    result: dict = {"synthetic_pairwise": {}, "bundles": {}}

    generator = random.Random(19)
    for tunnels, points in ((10, 50), (24, 120), (47, 120), (47, 300)):
        cohort = [
            TunnelProfile(
                points=tuple(
                    ProfilePoint(*(generator.uniform(-30, 30) for _ in range(3)), float(i), 1.5)
                    for i in range(points)
                ),
                profile_id=f"s{index}",
                frame=frame,
            )
            for index in range(tunnels)
        ]

        def all_pairs():
            return [
                compare_profiles(cohort[i], cohort[j])
                for i in range(tunnels) for j in range(i + 1, tunnels)
            ]

        stats, pairs = timed(all_pairs, 7, f"pairs {tunnels}x{points}")
        digest = hashlib.sha256(repr([
            (p.max_nearest_a_to_b.hex(), p.max_nearest_b_to_a.hex(), p.uncovered_a, p.uncovered_b)
            for p in pairs
        ]).encode()).hexdigest()
        result["synthetic_pairwise"][f"{tunnels}x{points}"] = {**stats, "results_sha256": digest}

    if bundles:
        from tunnelome_core.comparative import comparative_csv_documents
        from tunnelome_core.comparative import build_comparative_analysis_from_import
        from tunnelome_core.dataset_bundle import bundle_generation, verify_bundle
        from tunnelome_core.ensemble import import_ensemble
        from tunnelome_gui.data import DatasetLoader
        from tunnelome_gui.server import create_server
        import urllib.request

    opener = None
    for label, directory in bundles.items():
        entry: dict = {}
        root = Path(directory)
        files = [p for p in root.rglob("*") if p.is_file()]
        entry["files"], entry["bytes"] = len(files), sum(p.stat().st_size for p in files)
        entry["generation_token"], _ = timed(lambda: bundle_generation(root), 7, f"{label} token")
        entry["full_verification"], _ = timed(lambda: verify_bundle(root), 5, f"{label} verify")
        entry["verify_and_parse"], imported = timed(
            lambda: (verify_bundle(root), import_ensemble(
                root / "manifest.json", allow_content_addressed_reuse=True))[1], 3, f"{label} verify+parse")
        entry["pairwise_analysis"], analysis = timed(
            lambda: build_comparative_analysis_from_import(imported), 3, f"{label} analysis")
        entry["members"] = len(analysis["members"])
        documents = comparative_csv_documents(analysis)
        entry["export_sha256"] = {
            name: hashlib.sha256(text if isinstance(text, bytes) else text.encode()).hexdigest()
            for name, text in sorted(documents.items())
        }
        entry["analysis_sha256"] = hashlib.sha256(
            json.dumps(analysis, sort_keys=True).encode()).hexdigest()

        cold, warm = [], []
        for _ in range(3):
            if sum(cold) > BUDGET_SECONDS * 1000:
                break
            loader = DatasetLoader(tree)
            gc.collect()
            started = time.perf_counter()
            dataset_id = loader.open_bundle(root)["dataset_id"]
            loader.load(dataset_id)
            cold.append((time.perf_counter() - started) * 1000)
            for _ in range(5):
                started = time.perf_counter()
                payload = loader.load(dataset_id)
                warm.append((time.perf_counter() - started) * 1000)
        entry["loader_cold"], entry["loader_warm"] = summary(cold), summary(warm)
        note(f"{label} loader cold={entry['loader_cold']['median_ms']:.0f} ms warm={entry['loader_warm']['median_ms']:.0f} ms")

        server = create_server(port=0, repo_root=tree)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            request = urllib.request.Request(
                base + "/api/datasets/open", data=json.dumps({"path": str(root)}).encode(),
                headers={"Content-Type": "application/json", "Origin": base}, method="POST")
            dataset_id = json.load(opener.open(request, timeout=900))["dataset_id"]
            url = f"{base}/api/datasets/{dataset_id}"
            opener.open(url, timeout=900).read()
            entry["server_warm_dataset"], _ = timed(lambda: opener.open(url, timeout=900).read(), 9)
            members = (payload.get("physicochemistry") or {}).get("members") or {}
            if members:
                member = sorted(members)[0]
                layers = f"{url}/physicochemistry/{member}/layers?property=Hydropathy"
                opener.open(layers, timeout=900).read()
                entry["server_warm_layers"], _ = timed(
                    lambda: opener.open(layers, timeout=900).read(), 9)
        finally:
            server.shutdown()
            server.server_close()
        result["bundles"][label] = entry
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--bundle", action="append", default=[])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    bundles = dict(item.split("=", 1) for item in args.bundle)
    if args.worker:
        print("@@RESULT@@" + json.dumps(worker(args.worker.resolve(), bundles)))
        return 0

    report = {
        "environment": {
            "python": platform.python_version(), "platform": platform.platform(),
            "processor": platform.processor(), "logical_cpus": os.cpu_count(),
        },
    }
    for label, tree in (("baseline", args.baseline.resolve()), ("candidate", args.candidate.resolve())):
        with tempfile.TemporaryDirectory() as state:
            command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(tree)]
            for item in args.bundle:
                command += ["--bundle", item]
            note(f"measuring {label}: {tree}")
            done = subprocess.run(
                command, stdout=subprocess.PIPE, text=True, cwd=state,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        line = next((l for l in done.stdout.splitlines() if l.startswith("@@RESULT@@")), None)
        if line is None:
            return 1
        report[label] = json.loads(line[len("@@RESULT@@"):])
        report[label]["commit"] = subprocess.run(
            ["git", "-C", str(tree), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
