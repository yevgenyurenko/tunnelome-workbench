"""Fixture-path helpers separating self-contained synthetic tests from external genuine data.

Genuine CYP3A4 / MOLE / OverProt / MapSci fixtures are intentionally excluded
from the Git repository (see ``docs/EXTERNAL_FIXTURES.md``). Set
``TUNNELOME_EXTERNAL_FIXTURES_DIR`` to the extracted Task 06 review package or
authorized local prototype root to execute the full genuine regression suite.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_MANIFEST_PATH = (
    REPO_ROOT / "examples" / "synthetic_ensemble" / "manifest.json"
)
EXTERNAL_FIXTURES_ENV = "TUNNELOME_EXTERNAL_FIXTURES_DIR"


def external_fixtures_root() -> Path | None:
    """Return the root directory providing genuine CYP3A4 fixtures, if available."""
    configured = os.environ.get(EXTERNAL_FIXTURES_ENV)
    if configured:
        candidate = Path(configured).expanduser().resolve()
        if candidate.is_dir():
            return candidate
        return None
    if (REPO_ROOT / "examples" / "cyp3a4_ensemble" / "manifest.json").is_file():
        return REPO_ROOT
    return None


def genuine_1tqn_profile_path() -> Path | None:
    root = external_fixtures_root()
    if root is None:
        return None
    path = root / "tests" / "data" / "1tqn_tunnel_1.pdb"
    return path if path.is_file() else None


def genuine_overprot_paths() -> tuple[Path, Path, Path] | None:
    root = external_fixtures_root()
    if root is None:
        return None
    rotation = root / "tests" / "data" / "1tqn_A_01-rotation.json"
    atoms = root / "tests" / "data" / "1tqn_overprot_atoms.tsv"
    profile = root / "tests" / "data" / "1tqn_tunnel_1.pdb"
    if rotation.is_file() and atoms.is_file() and profile.is_file():
        return rotation, atoms, profile
    return None


def genuine_ensemble_dir() -> Path | None:
    root = external_fixtures_root()
    if root is None:
        return None
    directory = root / "examples" / "cyp3a4_ensemble"
    if (directory / "manifest.json").is_file():
        return directory
    return None


EXTERNAL_SKIP_REASON = (
    f"External genuine CYP3A4 fixtures not configured; set {EXTERNAL_FIXTURES_ENV} "
    "to an authorized fixture root (see docs/EXTERNAL_FIXTURES.md)"
)
