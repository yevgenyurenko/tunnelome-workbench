#!/usr/bin/env python3
"""Reusable Ubuntu 24.04 LTS amd64 DEB package builder for Tunnelome Workbench.

Pure Python standard library + ``dpkg-deb``. Does not modify ``tunnelome_core``
or ``tunnelome_gui``. Builds strictly from the allowlisted repository files (no
restricted scientific fixtures).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

sys.dont_write_bytecode = True
from generate_icons import generate_all  # noqa: E402
from payload import add_demos_and_userdocs, product_files  # noqa: E402
from scripts.build_release_package import (  # noqa: E402
    VERSION,
    collect_files,
    normalize_staged_tree,
    sha256_file,
)


def _deb_version(version: str) -> str:
    """Convert semver alpha tag like 0.1.0-alpha.3 into Debian sorting version 0.1.0~alpha3-1."""
    return version.replace("-alpha.", "~alpha").replace("-beta.", "~beta").replace("-rc.", "~rc") + "-1"


def _write_exec(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _dir_size_kb(root: Path) -> int:
    total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    return max(1, (total + 1023) // 1024)


def build_deb(
    *,
    output_dir: Path,
    version: str = VERSION,
    arch: str = "amd64",
) -> Path:
    if shutil.which("dpkg-deb") is None:
        raise SystemExit("dpkg-deb is required to build the Linux DEB package.")

    assets_dir = REPO_ROOT / "packaging" / "assets"
    if not (assets_dir / "tunnelome.ico").is_file():
        generate_all(assets_dir)

    deb_ver = _deb_version(version)
    pkg_basename = f"tunnelome-workbench_{deb_ver}_{arch}"
    stage = output_dir / "deb_stage" / pkg_basename
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    app_dir = stage / "opt" / "tunnelome-workbench"
    app_dir.mkdir(parents=True)

    # Copy allowlisted tracked repo files (zero restricted fixtures).
    for relative in product_files(collect_files(REPO_ROOT)):
        src = REPO_ROOT / relative
        dst = app_dir / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    # Copy desktop launcher and icons.
    pkg_dst = app_dir / "packaging"
    pkg_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "packaging" / "desktop_launcher.py", pkg_dst / "desktop_launcher.py")
    shutil.copy2(REPO_ROOT / "packaging" / "validate_bundled_core.py", pkg_dst / "validate_bundled_core.py")
    shutil.copytree(assets_dir, pkg_dst / "assets")

    # Pre-build gate: verify the staged synthetic ensemble passes SHA256 validation.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(app_dir))
    from tunnelome_core import import_ensemble  # noqa: E402
    check = import_ensemble(app_dir / "examples" / "synthetic_ensemble" / "manifest.json")
    if check.qc_report.get("status") != "pass":
        raise SystemExit(f"Staged synthetic ensemble QC failed: {check.qc_report}")
    print(f"Pre-build gate PASS: synthetic ensemble ({check.qc_report['accepted_member_count']} members)")

    add_demos_and_userdocs(app_dir)

    # Preserve third-party license notices.
    notices = (
        "Tunnelome Workbench — Third-Party Notices\n"
        "=========================================\n\n"
        "Tunnelome Workbench itself is a private beta source candidate with no public license selected.\n\n"
        "Bundled third-party components:\n"
        "1. Mol* (molstar) 4.18.0 — MIT License; locally modified for strict-CSP compatibility\n"
        "   Upstream: molstar@4.18.0/build/viewer/molstar.js\n"
        "   Original SHA256: 0dba8aea4c75a6816bdf900ba52e379e103715e9efe4e533cd9e8d304110a27d\n"
        "   Patched  SHA256: 481b47968d5cfdb774127db4a1be5de61a3a4e06777adf9a2cdc5ae4e99c6916\n"
        "   Changes documented in tunnelome_gui/static/vendor/CSP_PATCHES.md\n"
        "   See: /opt/tunnelome-workbench/tunnelome_gui/static/vendor/molstar/LICENSE\n\n"
        "2. Plotly.js (plotly.js-dist-min) 2.35.3 — MIT License; locally modified for strict-CSP compatibility\n"
        "   Upstream: plotly.js-dist-min@2.35.3/plotly.min.js\n"
        "   Original SHA256: fc84e3cfa55d23d3654c562ea5deb3c274eb6972a6adf66941d1a821e34825e4\n"
        "   Patched  SHA256: 0d9d1209e4ef68b603f7b036e42dbe15fe4b19f9512db7c875292fb931b2ed9b\n"
        "   Changes documented in tunnelome_gui/static/vendor/CSP_PATCHES.md\n"
        "   See: /opt/tunnelome-workbench/tunnelome_gui/static/vendor/plotly/LICENSE\n\n"
        "Runtime: Uses Ubuntu system Python 3 (>= 3.11), standard library only.\n"
        "No Conda, venv, pip install, Node.js, or internet access is required.\n"
    )
    (app_dir / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8", newline="\n")

    # CLI launcher in /usr/bin/tunnelome-workbench
    launcher_sh = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'APP_DIR="/opt/tunnelome-workbench"\n'
        "export PYTHONDONTWRITEBYTECODE=1\n"
        'if [ -x "$APP_DIR/runtime/python/bin/python3" ]; then\n'
        '  PY="$APP_DIR/runtime/python/bin/python3"\n'
        "else\n"
        "  PY=\"\"\n"
        "  for c in python3.14 python3.13 python3.12 python3.11 python3; do\n"
        '    if command -v "$c" >/dev/null 2>&1 && "$c" -c \'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)\' >/dev/null 2>&1; then\n'
        '      PY="$c"\n'
        "      break\n"
        "    fi\n"
        "  done\n"
        "fi\n"
        'if [ -z "$PY" ]; then\n'
        '  echo "ERROR: Tunnelome Workbench requires Python 3.11 or newer." >&2\n'
        "  exit 1\n"
        "fi\n"
        'exec "$PY" "$APP_DIR/packaging/desktop_launcher.py" "$@"\n'
    )
    _write_exec(stage / "usr" / "bin" / "tunnelome-workbench", launcher_sh)

    # Desktop entries
    apps_dir = stage / "usr" / "share" / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    desktop_launch = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Tunnelome Workbench\n"
        "GenericName=Protein Tunnel Analysis Workbench\n"
        "Comment=Offline provenance-pinned comparative protein tunnel analysis (local GUI)\n"
        "Exec=/usr/bin/tunnelome-workbench\n"
        "Icon=tunnelome-workbench\n"
        "Terminal=false\n"
        "Categories=Science;Chemistry;Biology;\n"
        "Keywords=protein;tunnel;MOLE;OverProt;structural-biology;\n"
        "StartupNotify=false\n"
    )
    (apps_dir / "tunnelome-workbench.desktop").write_text(desktop_launch, encoding="utf-8", newline="\n")

    desktop_stop = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Stop Tunnelome Workbench\n"
        "Comment=Cleanly stop the running Tunnelome Workbench local server\n"
        "Exec=/usr/bin/tunnelome-workbench --stop\n"
        "Icon=tunnelome-workbench\n"
        "Terminal=false\n"
        "Categories=Science;Chemistry;Biology;\n"
        "NoDisplay=false\n"
    )
    (apps_dir / "tunnelome-workbench-stop.desktop").write_text(desktop_stop, encoding="utf-8", newline="\n")

    desktop_guide = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Tunnelome Workbench Quick Start\n"
        "Comment=Open the Quick Start guide (PDF)\n"
        "Exec=xdg-open /opt/tunnelome-workbench/userdocs/Tunnelome_Workbench_Quick_Start.pdf\n"
        "Icon=tunnelome-workbench\n"
        "Terminal=false\n"
        "Categories=Science;Chemistry;Biology;\n"
    )
    (apps_dir / "tunnelome-workbench-quickstart.desktop").write_text(desktop_guide, encoding="utf-8", newline="\n")

    # Hicolor icons
    for size in (64, 128, 256):
        icon_dst = stage / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        icon_dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(assets_dir / f"tunnelome-{size}.png", icon_dst / "tunnelome-workbench.png")

    # Copyright / license notice location per Debian convention
    doc_dir = stage / "usr" / "share" / "doc" / "tunnelome-workbench"
    doc_dir.mkdir(parents=True, exist_ok=True)
    (doc_dir / "copyright").write_text(notices, encoding="utf-8", newline="\n")

    # DEBIAN metadata and maintainer scripts
    debian_dir = stage / "DEBIAN"
    debian_dir.mkdir(parents=True, exist_ok=True)
    installed_kb = _dir_size_kb(stage)
    control = (
        f"Package: tunnelome-workbench\n"
        f"Version: {deb_ver}\n"
        f"Section: science\n"
        f"Priority: optional\n"
        f"Architecture: {arch}\n"
        f"Installed-Size: {installed_kb}\n"
        f"Maintainer: Tunnelome Project <noreply@example.invalid>\n"
        f"Depends: python3 (>= 3.11)\n"
        f"Recommends: xdg-utils, zenity | kdialog\n"
        f"Description: Local offline workbench for comparative protein tunnel analysis\n"
        f" Read-only modular Python scientific core and loopback-only Mol*/Plotly\n"
        f" workbench for provenance-pinned comparative protein tunnel analysis.\n"
        f" Private beta source candidate ({version}); no public license selected.\n"
        f" Self-contained synthetic dataset included; no network access required.\n"
    )
    (debian_dir / "control").write_text(control, encoding="utf-8", newline="\n")

    postinst = (
        "#!/bin/sh\n"
        "set -e\n"
        "# Drop bytecode that an older version's removal script may have written as root.\n"
        "find /opt/tunnelome-workbench -type f -path '*/__pycache__/*.pyc' -delete 2>/dev/null || true\n"
        "find /opt/tunnelome-workbench -type d -name '__pycache__' -empty -delete 2>/dev/null || true\n"
        "if command -v update-desktop-database >/dev/null 2>&1; then\n"
        "  update-desktop-database -q /usr/share/applications || true\n"
        "fi\n"
        "if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
        "  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true\n"
        "fi\n"
        "exit 0\n"
    )
    _write_exec(debian_dir / "postinst", postinst)

    prerm = (
        "#!/bin/sh\n"
        "set -e\n"
        "if [ -x /usr/bin/tunnelome-workbench ]; then\n"
        "  /usr/bin/tunnelome-workbench --stop >/dev/null 2>&1 || true\n"
        "fi\n"
        "exit 0\n"
    )
    _write_exec(debian_dir / "prerm", prerm)

    postrm = (
        "#!/bin/sh\n"
        "set -e\n"
        "case \"${1:-}\" in\n"
        "  remove|purge)\n"
        "    # Remove only application-generated bytecode inside /opt/tunnelome-workbench;\n"
        "    # never touch user datasets, settings, logs, or exports.\n"
        "    if [ -d /opt/tunnelome-workbench ]; then\n"
        "      find /opt/tunnelome-workbench -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true\n"
        "      find /opt/tunnelome-workbench -type f -name '*.py[co]' -delete 2>/dev/null || true\n"
        "      find /opt/tunnelome-workbench -depth -type d -empty -delete 2>/dev/null || true\n"
        "    fi\n"
        "    ;;\n"
        "esac\n"
        "if command -v update-desktop-database >/dev/null 2>&1; then\n"
        "  update-desktop-database -q /usr/share/applications || true\n"
        "fi\n"
        "if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
        "  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true\n"
        "fi\n"
        "exit 0\n"
    )
    _write_exec(debian_dir / "postrm", postrm)

    output_dir.mkdir(parents=True, exist_ok=True)
    normalize_staged_tree(stage)
    deb_path = output_dir / f"{pkg_basename}.deb"
    cmd = ["dpkg-deb", "--root-owner-group", "--build", str(stage), str(deb_path)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    digest = sha256_file(deb_path)
    (output_dir / f"{pkg_basename}.deb.sha256").write_text(f"{digest}  {deb_path.name}\n", encoding="utf-8")
    print(f"Built: {deb_path} ({deb_path.stat().st_size} bytes)")
    print(f"SHA256: {digest}")
    return deb_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Tunnelome Workbench Linux amd64 DEB package.")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "dist")
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--arch", default="amd64")
    args = parser.parse_args()
    build_deb(output_dir=args.output_dir, version=args.version, arch=args.arch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
