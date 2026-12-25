"""14A-P: payload rules shared by the DEB and EXE builders (packaging only)."""
from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent

# Developer material that is not part of the installed product.
EXCLUDED_PREFIXES = ("tests/", "docs/evidence/", "docs/assets/", "scripts/")
EXCLUDED_FILES = {
    "docs/IMPORT_ADAPTER.md",      # carries the unresolved P07700 receptor label
    "docs/EXTERNAL_FIXTURES.md",
    "docs/ROADMAP.md",
    "verify_package.py",           # verifies the demonstrator ZIP, not an install
}

DEMOS = {
    "14C_Demo_A_Geometry.zip": "91301c4fb8ffdfc201600a92f1eabcd93b64645a1ff16ba97412f8e9c89d8bb2",
    "14C_Demo_B_Physicochemistry.zip": "b6a215b16cafb39ac7e98bc37609bffb78fee9400283649da83f9c11033da621",
    "14C_Demo_C_Quality_Control.zip": "de9576a6d63d2aad77a652ba58a3581f3237c584b3ba2a64dc736b090566623c",
}


def product_files(files: list[str]) -> list[str]:
    return [f for f in files if f not in EXCLUDED_FILES and not f.startswith(EXCLUDED_PREFIXES)]


def add_demos_and_userdocs(app_dir: Path) -> None:
    """Unpack only the openable bundles and READMEs of the frozen 14C archives."""
    for name, digest in DEMOS.items():
        archive = PACKAGING / "demos" / name
        actual = hashlib.sha256(archive.read_bytes()).hexdigest()
        if actual != digest:
            raise SystemExit(f"demo archive SHA256 mismatch: {name}")
        with zipfile.ZipFile(archive) as handle:
            for info in handle.infolist():
                parts = info.filename.split("/")
                if info.is_dir() or ".." in parts or len(parts) < 2:
                    continue
                if not (parts[1] == "README.md" or parts[1].startswith("bundle")):
                    continue
                target = app_dir / "demos" / Path(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(handle.read(info))
    userdocs = PACKAGING / "userdocs"
    if userdocs.is_dir():
        (app_dir / "userdocs").mkdir(parents=True, exist_ok=True)
        for pdf in sorted(userdocs.glob("*.pdf")):
            shutil.copyfile(pdf, app_dir / "userdocs" / pdf.name)
