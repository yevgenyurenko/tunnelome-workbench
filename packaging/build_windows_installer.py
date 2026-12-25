#!/usr/bin/env python3
"""Reusable Windows EXE installer builder for Tunnelome Workbench (Inno Setup 6).

Reuses the existing allowlist and pinned Python 3.11.7 embeddable runtime from
``scripts/build_release_package.py`` without modifying ``tunnelome_core`` or
``tunnelome_gui``.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_icons import generate_all  # noqa: E402
from payload import add_demos_and_userdocs, product_files  # noqa: E402
from scripts.build_release_package import (  # noqa: E402
    VERSION,
    collect_files,
    ensure_runtime_archive,
    extract_runtime,
    normalize_staged_tree,
    sha256_file,
)


def find_iscc(explicit: Path | None = None) -> Path:
    if explicit and explicit.is_file():
        return explicit
    on_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if on_path:
        return Path(on_path)
    candidates = [
        Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise SystemExit("Inno Setup 6 (ISCC.exe) not found. Install Inno Setup 6 or pass --iscc.")


def write_third_party_notices(stage: Path) -> None:
    notices = (
        "Tunnelome Workbench — Third-Party Notices\n"
        "=========================================\n\n"
        "Tunnelome Workbench itself is a private beta source candidate with no public license selected.\n\n"
        "Bundled third-party components:\n"
        "1. Python 3.11.7 Embeddable Runtime (Windows x64) — unmodified\n"
        "   License: Python Software Foundation License Version 2\n"
        "   See: runtime\\python\\LICENSE.txt and runtime\\python\\RUNTIME_INFO.txt\n\n"
        "2. Mol* (molstar) 4.18.0 — MIT License; locally modified for strict-CSP compatibility\n"
        "   Upstream: molstar@4.18.0/build/viewer/molstar.js\n"
        "   Original SHA256: 0dba8aea4c75a6816bdf900ba52e379e103715e9efe4e533cd9e8d304110a27d\n"
        "   Patched  SHA256: 481b47968d5cfdb774127db4a1be5de61a3a4e06777adf9a2cdc5ae4e99c6916\n"
        "   Every change (label -> closure/static-syntax replacements of runtime code generation;\n"
        "   embedded WASM data: URI no longer fetched) is documented in\n"
        "   tunnelome_gui\\static\\vendor\\CSP_PATCHES.md. No scientific behaviour is altered.\n"
        "   See: tunnelome_gui\\static\\vendor\\molstar\\LICENSE\n\n"
        "3. Plotly.js (plotly.js-dist-min) 2.35.3 — MIT License; locally modified for strict-CSP compatibility\n"
        "   Upstream: plotly.js-dist-min@2.35.3/plotly.min.js\n"
        "   Original SHA256: fc84e3cfa55d23d3654c562ea5deb3c274eb6972a6adf66941d1a821e34825e4\n"
        "   Patched  SHA256: 0d9d1209e4ef68b603f7b036e42dbe15fe4b19f9512db7c875292fb931b2ed9b\n"
        "   Patches (global-object fallback, function-bind polyfill and generator probe replaced by\n"
        "   equivalent static syntax) are documented in tunnelome_gui\\static\\vendor\\CSP_PATCHES.md.\n"
        "   Rendering/numeric behaviour is unchanged.\n"
        "   See: tunnelome_gui\\static\\vendor\\plotly\\LICENSE\n"
    )
    (stage / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8")


def build_installer(
    *,
    output_dir: Path,
    version: str = VERSION,
    runtime_archive: Path | None = None,
    iscc_path: Path | None = None,
    stage_only: bool = False,
) -> Path:
    iscc = None if stage_only else find_iscc(iscc_path)
    assets_dir = REPO_ROOT / "packaging" / "assets"
    if not (assets_dir / "tunnelome.ico").is_file():
        generate_all(assets_dir)

    archive = None if stage_only else ensure_runtime_archive(runtime_archive)

    stage = output_dir / "windows_stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    # Copy allowlisted tracked repo files (never copies restricted fixtures).
    for relative in product_files(collect_files(REPO_ROOT)):
        src = REPO_ROOT / relative
        dst = stage / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    # Copy desktop launcher and generated icons.
    pkg_dst = stage / "packaging"
    pkg_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "packaging" / "desktop_launcher.py", pkg_dst / "desktop_launcher.py")
    shutil.copy2(REPO_ROOT / "packaging" / "validate_bundled_core.py", pkg_dst / "validate_bundled_core.py")
    shutil.copytree(assets_dir, pkg_dst / "assets")

    # Extract pinned Python embeddable runtime and ensure pythonw works identically.
    if archive is not None:
        extract_runtime(archive, stage / "runtime" / "python")
    add_demos_and_userdocs(stage)
    write_third_party_notices(stage)

    # Pre-build gate: verify the staged synthetic ensemble passes SHA256 validation.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(stage))
    from tunnelome_core import import_ensemble  # noqa: E402
    check = import_ensemble(stage / "examples" / "synthetic_ensemble" / "manifest.json")
    if check.qc_report.get("status") != "pass":
        raise SystemExit(f"Staged synthetic ensemble QC failed: {check.qc_report}")
    print(f"Pre-build gate PASS: synthetic ensemble ({check.qc_report['accepted_member_count']} members)")

    normalize_staged_tree(stage)

    if stage_only:
        print(f"Stage only (no runtime, no installer): {stage}")
        return stage

    # Output EXE
    base_name = f"Tunnelome_Workbench_{version}_Setup"
    iss_path = REPO_ROOT / "packaging" / "windows" / "tunnelome_workbench.iss"
    cmd = [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DSourceDir={stage.resolve()}",
        f"/DOutputDir={output_dir.resolve()}",
        f"/DOutputBaseFilename={base_name}",
        f"/DIconFile={(assets_dir / 'tunnelome.ico').resolve()}",
        str(iss_path),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    exe_path = output_dir / f"{base_name}.exe"
    if not exe_path.is_file():
        raise SystemExit(f"Expected installer not found: {exe_path}")
    digest = sha256_file(exe_path)
    (output_dir / f"{base_name}.exe.sha256").write_text(f"{digest}  {exe_path.name}\n", encoding="utf-8")
    print(f"Built: {exe_path} ({exe_path.stat().st_size} bytes)")
    print(f"SHA256: {digest}")
    return exe_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Tunnelome Workbench Windows EXE installer.")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "dist")
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--runtime-archive", type=Path)
    parser.add_argument("--iscc", type=Path)
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    build_installer(
        output_dir=args.output_dir,
        version=args.version,
        runtime_archive=args.runtime_archive,
        iscc_path=args.iscc,
        stage_only=args.stage_only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
