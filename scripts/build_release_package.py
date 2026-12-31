#!/usr/bin/env python3
"""Build the deterministic downloadable Tunnelome Workbench demonstrator package.

Standard library only. Run inside the repository working tree:

    python3 scripts/build_release_package.py --output-dir /tmp/tunnelome07b_release

The archive ships only tracked repository files from the explicit allowlist
below plus the unmodified Python 3.11.7 embeddable runtime for Windows (PSF
license). Genuine CYP3A4 fixtures and derived genuine outputs are never
included. Repeated builds are byte-identical (fixed ZIP timestamps, sorted
entries, no build-time timestamps in generated metadata).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

VERSION = "0.1.0-beta.6"
PEP440_VERSION = "0.1.0b6"
RELEASE_DATE = "2026-12-31"
PACKAGE_NAME = f"Tunnelome_Workbench_v{VERSION}"
ARCHIVE_NAME = f"{PACKAGE_NAME}_Demonstrator.zip"
ZIP_TIMESTAMP = (2026, 12, 31, 0, 0, 0)

ROOT_FILES = (
    "README.md",
    "CHANGELOG.md",
    "pyproject.toml",
    "Start_Tunnelome_Workbench.bat",
    "start_tunnelome_workbench.sh",
    "verify_package.py",
)
DIRECTORIES = (
    "tunnelome_core",
    "tunnelome_gui",
    "examples/synthetic_ensemble",
    "tests",
    "docs",
    "scripts",
)
DIRECTORY_PREFIXES = tuple(tuple(entry.split("/")) for entry in DIRECTORIES)
REQUIRED_FILES = (
    "examples/synthetic_ensemble/manifest.json",
    "tunnelome_gui/static/vendor/molstar/molstar.js",
    "tunnelome_gui/static/vendor/plotly/plotly.min.js",
    "tests/browser_gui.py",
    "docs/INSTALL.md",
    "docs/QUICKSTART.md",
    "docs/TROUBLESHOOTING.md",
    "docs/assets/07B_workbench_synthetic.png",
    "docs/assets/07B_provenance_synthetic.png",
)
FORBIDDEN_FRAGMENTS = ("cyp3a4", "tests/data/", "_cyp3a4", "__pycache__")
FORBIDDEN_SUFFIXES = (".pyc", ".pyo", ".zip", ".sha256")

PYTHON_EMBED_VERSION = "3.11.7"
PYTHON_EMBED_FILENAME = "python-3.11.7-embed-amd64.zip"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/{PYTHON_EMBED_FILENAME}"
PYTHON_EMBED_SHA256 = "a5288b63b6218902e9184d75b5ab2aaa1d37b8aa57098193464d6a48aba01496"
RUNTIME_DIR = "runtime/python"
RUNTIME_CACHE = Path.home() / ".cache" / "tunnelome-release" / PYTHON_EMBED_FILENAME
RUNTIME_INFO = (
    f"Python {PYTHON_EMBED_VERSION} embeddable runtime for Windows (64-bit)\n"
    f"Source archive: {PYTHON_EMBED_URL}\n"
    f"Source archive SHA256: {PYTHON_EMBED_SHA256}\n"
    "License: Python Software Foundation License Version 2 (see LICENSE.txt in this folder)\n"
    'Local modification: python311._pth adds "..\\.." (the package root) so that\n'
    '"runtime\\python\\python.exe -m tunnelome_gui" imports the bundled application\n'
    "modules. No other file in this runtime was modified.\n"
)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def collect_files(repo_root: Path = REPO_ROOT) -> list[str]:
    """Return the sorted repository-relative paths allowed in a release package."""
    completed = subprocess.run(["git", "ls-files", "-z"], cwd=repo_root, capture_output=True)
    if completed.returncode == 0:
        tracked = [item for item in completed.stdout.decode("utf-8").split("\0") if item]
    else:
        # Extracted package without .git: mirror the allowlist from the filesystem.
        tracked = []
        for path in sorted(repo_root.rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            tracked.append(path.relative_to(repo_root).as_posix())
    selected: list[str] = []
    for relative in tracked:
        parts = Path(relative).parts
        if len(parts) == 1 and relative in ROOT_FILES:
            selected.append(relative)
        elif len(parts) > 1 and any(parts[: len(prefix)] == prefix for prefix in DIRECTORY_PREFIXES):
            selected.append(relative)
    missing_root = [name for name in ROOT_FILES if name not in selected]
    if missing_root:
        raise SystemExit(f"Release aborted: tracked root files missing: {missing_root}. Stage or commit them first.")
    missing_required = [name for name in REQUIRED_FILES if name not in selected]
    if missing_required:
        raise SystemExit(f"Release aborted: required release files missing: {missing_required}")
    for relative in selected:
        lowered = relative.lower()
        if any(fragment in lowered for fragment in FORBIDDEN_FRAGMENTS) or lowered.endswith(FORBIDDEN_SUFFIXES):
            raise SystemExit(f"Release aborted: restricted or generated path would be shipped: {relative}")
    return sorted(selected)


_STAGE_EXECUTABLES = {
    "DEBIAN/postinst",
    "DEBIAN/prerm",
    "DEBIAN/postrm",
    "packaging/desktop_launcher.py",
    "start_tunnelome_workbench.sh",
    "usr/bin/tunnelome-workbench",
}


def normalize_staged_tree(root: Path) -> None:
    """Enforce package-owned permissions and reject staged bytecode/symlinks.

    This inspects a fresh staging directory only; it never deletes user data or
    builds an installer. Regular payloads are 0644 and declared executables 0755.
    """
    if root.is_symlink() or not root.is_dir():
        raise SystemExit(f"unsafe package staging root: {root}")
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise SystemExit(f"staging symlink is forbidden: {relative}")
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            raise SystemExit(f"generated bytecode must not be staged: {relative}")
        if path.is_dir():
            path.chmod(0o755)
        elif path.is_file():
            path.chmod(0o755 if relative in _STAGE_EXECUTABLES else 0o644)
        else:
            raise SystemExit(f"special staging entry is forbidden: {relative}")


def ensure_runtime_archive(explicit: Path | None) -> Path:
    candidate = explicit if explicit else RUNTIME_CACHE
    if not candidate.is_file():
        if explicit:
            raise SystemExit(f"Runtime archive not found: {candidate}")
        candidate.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {PYTHON_EMBED_URL} -> {candidate}")
        with urllib.request.urlopen(PYTHON_EMBED_URL, timeout=180) as response:
            candidate.write_bytes(response.read())
    digest = sha256_file(candidate)
    if digest != PYTHON_EMBED_SHA256:
        raise SystemExit(f"Runtime archive SHA256 mismatch: {digest} != {PYTHON_EMBED_SHA256}")
    return candidate


def extract_runtime(runtime_archive: Path, runtime_dir: Path) -> None:
    runtime_dir.mkdir(parents=True, exist_ok=True)
    root = runtime_dir.resolve()
    with zipfile.ZipFile(runtime_archive) as archive:
        for member in archive.infolist():
            target = (root / member.filename).resolve()
            if root not in target.parents and target != root:
                raise SystemExit(f"Refusing unsafe runtime entry: {member.filename}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
    pth = runtime_dir / "python311._pth"
    lines = pth.read_text(encoding="utf-8").splitlines()
    entry = r"..\.."
    if entry not in lines:
        lines.insert(2, entry)
        pth.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (runtime_dir / "RUNTIME_INFO.txt").write_text(RUNTIME_INFO, encoding="utf-8")


def write_checksums(staging_root: Path) -> int:
    files = sorted(
        path for path in staging_root.rglob("*") if path.is_file() and path.name != "SHA256SUMS.txt"
    )
    lines = [f"{sha256_file(path)}  {path.relative_to(staging_root).as_posix()}" for path in files]
    (staging_root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def stage_package(output_dir: Path, runtime_archive: Path) -> tuple[Path, int]:
    staging_root = output_dir / PACKAGE_NAME
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True)
    for relative in collect_files():
        source = REPO_ROOT / relative
        target = staging_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = source.read_bytes()
        if relative.endswith(".bat"):
            payload = payload.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        elif relative.endswith(".sh"):
            payload = payload.replace(b"\r\n", b"\n")
        target.write_bytes(payload)
        if relative.endswith(".sh"):
            target.chmod(0o755)
    extract_runtime(runtime_archive, staging_root / RUNTIME_DIR)
    package_info = {
        "name": "Tunnelome Workbench",
        "version": VERSION,
        "pep440_version": PEP440_VERSION,
        "release_date": RELEASE_DATE,
        "repository": "https://github.com/yevgenyurenko/tunnelome-workbench (Public Beta Preview; no general open-source license)",
        "supported_platforms": [
            "Windows 10/11 x64 - Start_Tunnelome_Workbench.bat (bundled Python 3.11.7 embeddable runtime)",
            "Linux x86_64 - start_tunnelome_workbench.sh (system Python >= 3.11, standard library only)",
        ],
        "windows_runtime": {
            "path": RUNTIME_DIR,
            "python": PYTHON_EMBED_VERSION,
            "source_url": PYTHON_EMBED_URL,
            "source_sha256": PYTHON_EMBED_SHA256,
            "license": "PSF-2.0 (runtime/python/LICENSE.txt)",
        },
        "genuine_cyp3a4_included": False,
        "genuine_cyp3a4_note": "Redistribution permission is not established; load authorized local fixtures with --cyp3a4-root.",
        "bundled_frontend": ["Mol* 4.18.0 (MIT)", "Plotly.js 2.35.3 (MIT)"],
        "synthetic_example": "examples/synthetic_ensemble (9SY1/9SY2, SHA256-pinned, non-biological)",
    }
    (staging_root / "PACKAGE_INFO.json").write_text(
        json.dumps(package_info, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    checksum_count = write_checksums(staging_root)
    return staging_root, checksum_count


def build_archive(staging_root: Path, archive_path: Path) -> dict:
    entries = sorted(path for path in staging_root.rglob("*") if path.is_file())
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in entries:
            arcname = path.relative_to(staging_root.parent).as_posix()
            info = zipfile.ZipInfo(arcname, date_time=ZIP_TIMESTAMP)
            info.create_system = 3
            info.external_attr = (0o100755 if path.suffix == ".sh" else 0o100644) << 16
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    return {
        "archive": str(archive_path),
        "archive_sha256": sha256_file(archive_path),
        "archive_bytes": archive_path.stat().st_size,
        "archive_entries": len(entries),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="/tmp/tunnelome07b_release")
    parser.add_argument("--runtime-zip", help="Optional local copy of the pinned Python embeddable archive")
    args = parser.parse_args(argv)
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    runtime_archive = ensure_runtime_archive(Path(args.runtime_zip).resolve() if args.runtime_zip else None)
    staging_root, checksum_count = stage_package(output_dir, runtime_archive)
    archive_path = output_dir / ARCHIVE_NAME
    if archive_path.exists():
        archive_path.unlink()
    summary = build_archive(staging_root, archive_path)
    checksum_path = output_dir / f"{ARCHIVE_NAME}.sha256"
    checksum_path.write_text(f"{summary['archive_sha256']}  {ARCHIVE_NAME}\n", encoding="utf-8")
    summary.update(
        {
            "package": PACKAGE_NAME,
            "version": VERSION,
            "checksum_file": str(checksum_path),
            "checksum_file_sha256": sha256_file(checksum_path),
            "checksum_entries": checksum_count,
        }
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
