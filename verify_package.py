#!/usr/bin/env python3
"""Verify the SHA256SUMS.txt manifest of an extracted Tunnelome Workbench package.

Standard library only. Run from the extracted package folder:

    python3 verify_package.py

Files created locally by running the application (``__pycache__`` bytecode) are
reported but never treated as failures. ``sha256sum -c SHA256SUMS.txt`` reaches
the same conclusion on Linux.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

IGNORED_EXTRA_NAMES = {"SHA256SUMS.txt", ".DS_Store"}
IGNORED_EXTRA_PARTS = {"__pycache__"}


def verify(root: Path) -> int:
    root = root.resolve()
    manifest = root / "SHA256SUMS.txt"
    if not manifest.is_file():
        print(f"ERROR: SHA256SUMS.txt not found in {root}. Run this script from the extracted package folder.")
        return 1
    checked = 0
    failures = 0
    listed: set[str] = set()
    for line_number, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        digest, separator, relative = raw.partition("  ")
        if not separator or len(digest) != 64 or not relative:
            print(f"ERROR: malformed line {line_number} in SHA256SUMS.txt")
            return 1
        target = (root / relative).resolve()
        if root not in target.parents or not target.is_file():
            print(f"MISSING  {relative}")
            failures += 1
            continue
        listed.add(relative)
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != digest:
            print(f"MISMATCH {relative}\n  expected {digest}\n  actual   {actual}")
            failures += 1
        else:
            checked += 1
    extras = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in listed or relative in IGNORED_EXTRA_NAMES:
            continue
        if IGNORED_EXTRA_PARTS.intersection(path.parts) or path.suffix in {".pyc", ".pyo"}:
            continue
        extras += 1
    total = checked + failures
    if failures:
        print(f"PACKAGE INVALID: {failures} of {total} listed files failed verification ({extras} extra files).")
        return 1
    print(f"PACKAGE VERIFIED: {checked}/{total} listed files match SHA256SUMS.txt; zero mismatches; {extras} unlisted files.")
    return 0


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parent
    return verify(root)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
