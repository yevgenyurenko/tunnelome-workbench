#!/usr/bin/env python3
"""Validate a bundled synthetic manifest through the public path-based API."""
from __future__ import annotations

import json
import sys
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parents[1]
if str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))

from tunnelome_core.comparative import build_comparative_analysis  # noqa: E402


def validate_bundled_core(manifest_path: str | Path) -> dict[str, object]:
    """Pass a manifest path, never an EnsembleImportResult, to the public API."""
    analysis = build_comparative_analysis(Path(manifest_path))
    result: dict[str, object] = {
        "schema_version": analysis["schema_version"],
        "tunnels": analysis["tunnel_count"],
        "points": analysis["point_count_total"],
        "qc": analysis["qc"]["status"],
    }
    expected = {"schema_version": "1.1", "tunnels": 2, "points": 9, "qc": "pass"}
    if result != expected:
        raise ValueError(f"unexpected bundled synthetic analysis: {result!r}")
    return result


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("Usage: validate_bundled_core.py <synthetic-manifest.json>", file=sys.stderr)
        return 2
    result = validate_bundled_core(arguments[0])
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
