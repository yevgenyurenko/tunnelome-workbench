# Changelog

All notable changes to Tunnelome Workbench are documented in this file.

## [v0.1.0-alpha.3] - 2026-12-22 (Task 08)

Targeted release corrections addressing every finding from Task 07C acceptance testing. All scientific algorithms, comparative schema `1.1`, numerical outputs, provenance, coordinate-frame safeguards and offline operation are unchanged.

### Fixed
- **Camera reset (Task 07C P1-1)**: `Reset camera` now restores a deterministic fitted whole-scene snapshot using the Mol* camera snapshot API (`camera.getInvariantFocus(...)` + `requestCameraReset({snapshot, durationMs})`). The fitted snapshot is recomputed on every dataset load, so rotation/zoom/focus and dataset reloads always have a reliable fitted baseline.
- **1366×768 layout overlap (P2-1)**: workspace height derives from the viewport so the footer is always in normal flow; compact short-height panel metrics keep the Synchronized Selection panel inside the viewport at 1366×768 with no footer overlap.
- **Typography readability (P2-2)**: all application text is now at least 11 px (previously 7–10 px annotations, unit badges, table headers/cells, selection details and footer); compact spacing preserves the dense scientific layout.
- **Metrics table visibility (P2-3)**: the Tunnel metrics table auto-sizes up to its scroll cap with compact rows, so all five CYP3A4 rows are visible without internal scrolling at 1920×1080 and 1366×768 while the 3D viewport keeps its size.
- **Occupied-port diagnostics (P3-1)**: the Windows server no longer silently double-binds; a busy port prints an actionable `ERROR: port ... is already in use` message with a `--port` example and exits with code 2.
- **Validation error detail (P3-2)**: dataset loader errors now surface the sanitized core validation reason, including the affected relative file and expected/actual SHA-256 mismatch, while remaining fail-closed with no partial dataset.
- **Genuine-data discoverability (P3-3)**: the catalog reason, Help dialog and a visible sidebar hint when unconfigured now include the exact Windows (`Start_Tunnelome_Workbench.bat --cyp3a4-root ...`) and Linux commands; validation and redistribution restrictions are unchanged.

### Changed
- Version `0.1.0-alpha.2` -> `0.1.0-alpha.3` (PEP 440 `0.1.0a3`) in `pyproject.toml`, `tunnelome_gui.__version__`, launchers, README, docs and release builder.
- Updated English quick-start/install/troubleshooting documentation and refreshed bundled synthetic/provenance screenshots.

### Unchanged
- Zero changes under `tunnelome_core/`; comparative schema `1.1`, Mol* 4.18.0, Plotly.js 2.35.3, loopback-only/offline operation and all existing tests remain.
- Genuine CYP3A4 fixtures remain excluded from the repository and downloadable package.

## [v0.1.0-alpha.2] - 2026-12-21 (Task 07B)

Downloadable, self-contained demonstrator release candidate. All Task 07A GUI functionality and every scientific algorithm are unchanged.

### Added
- One-click launchers: `Start_Tunnelome_Workbench.bat` (Windows; bundled unmodified Python 3.11.7 embeddable runtime, PSF license, automatic fallback to a system Python 3.11+) and `start_tunnelome_workbench.sh` (Linux; system Python 3.11+ detection). Options pass through; `TUNNELOME_NO_BROWSER=1` suppresses automatic browser opening.
- Deterministic release builder `scripts/build_release_package.py`: tracked-file allowlist, explicit exclusion of genuine CYP3A4 fixtures, fixed-timestamp reproducible ZIP with `SHA256SUMS.txt`, `PACKAGE_INFO.json` and `runtime/python/RUNTIME_INFO.txt`.
- Extracted-package verifier `verify_package.py`.
- Concise English documentation: `docs/INSTALL.md`, `docs/QUICKSTART.md`, `docs/TROUBLESHOOTING.md`; fresh actual application screenshots `docs/assets/07B_workbench_synthetic.png` and `docs/assets/07B_provenance_synthetic.png`.
- `tests/test_packaging.py`: version consistency, launcher, release-allowlist safety and checksum-verifier tests.

### Changed
- Version `0.1.0-alpha.1` -> `0.1.0-alpha.2` (PEP 440 `0.1.0a2`) in `pyproject.toml`, `tunnelome_gui.__version__`, README, docs and changelog.
- `.gitattributes` enforces CRLF for `.bat` and LF for `.sh`.

### Unchanged
- Zero changes under `tunnelome_core/`; GUI scientific behaviour, comparative schema `1.1`, vendored Mol* 4.18.0 and Plotly.js 2.35.3 and all Task 07A tests remain unchanged.
- Genuine CYP3A4 fixtures and the genuine screenshot remain excluded from GitHub and from the distributed package.

## [v0.1.0-alpha.1] - 2026-12-20 (Task 06G)

First private GitHub baseline (`tunnelome-workbench`, PEP 440 package version `0.1.0a1`).

### Fixed
- **Comparative export unit labeling (Schema `1.0` -> `1.1`)**: addressed the independent Task 06 review release-blocking schema finding without altering algorithms, source values, or numerical outputs:
  - Renamed stored MOLE distance, `omit_start`, bottleneck radius, and descriptive radius statistics fields in JSON and CSV exports from `*_angstrom` to `*_source_units` (`stored_distance_source_units`, `radius_source_units`, `omit_start_source_units`, `bottleneck_radius_source_units`, `bottleneck_stored_distance_source_units`, `radius_{min,max,mean,median,population_std_dev}_source_units`, and `radius_statistics.*_source_units`).
  - Renamed pairwise `relative_tolerance_angstrom` to dimensionless `relative_tolerance` in JSON and `pairwise_similarity.csv`, added `relative_tolerance_units = "dimensionless"`, retained `0.0` demonstration default, and explicitly caveated nonzero scaling against unverified stored profile distance units.
  - Replaced the generic `conventions.units` string with a structured unit declaration separating Cartesian ångströms (`geometric_coordinates_and_lengths`), unverified source units (`stored_mole_values`), and dimensionless `relative_tolerance`.
  - Preserved `_angstrom` strictly for confirmed Cartesian geometric coordinates, arc lengths, centerline lengths, vertex-Hausdorff distances, and `absolute_tolerance_angstrom`.

### Added
- Clean repository packaging (`pyproject.toml`, `.gitignore`, GitHub Actions CI for Python 3.11 and 3.12).
- Original self-contained synthetic two-structure ensemble (`examples/synthetic_ensemble/`) and end-to-end synthetic pipeline tests (`tests/test_synthetic_pipeline.py`) for CI execution without restricted third-party/private fixtures.
- External fixture discovery hook (`TUNNELOME_EXTERNAL_FIXTURES_DIR`) and reproducibility documentation (`docs/EXTERNAL_FIXTURES.md`).
- Architecture and roadmap documentation (`docs/ARCHITECTURE.md`, `docs/ROADMAP.md`).

### Unchanged
- Core modules `models.py`, `mole.py`, `analysis.py`, `transform.py` (Task 04F SHA256 `7920699780da49d2715444ee3d58da4e199c04af53be417fcbbbdcf35bf9f467`), `qc.py`, `cli.py`, `ensemble.py`, and `ensemble_cli.py` remain byte-identical to the independently reviewed Task 06 baseline.
- Genuine five-structure CYP3A4 comparative demonstration numerical outputs verified unchanged against frozen Task 06 exports (zero differing numerical values across JSON and all five CSVs).

## Pre-Alpha Prototype Milestones (2026-12-20, Local & Drive Tracked)

- **Task 06**: Read-only comparative analysis layer (`comparative.py`, `comparative_cli.py`), deterministic JSON/CSV GUI exports, 82 tests; independently reviewed PASS pending unit-label correction.
- **Task 05F**: Genuine MOLEonline run-export (`pymol/complex.py`) tunnel–structure association validation (`independently_verified` vs `curated_attested`), cross-entry payload reuse rejection, dataset-specific no-fit matched C-alpha cross-member reference QC; 69 tests; independently reviewed PASS.
- **Task 05**: Manifest-driven SHA256-pinned five-PDB CYP3A4 ensemble importer (`ensemble.py`, `ensemble_cli.py`) with PDB-entry nesting; 59 tests; independently reviewed CONDITIONAL PASS (defect F1 fixed in Task 05F).
- **Task 04F**: Coordinate-frame safety corrections (`FrameIdentity`, source-frame enforcement on `apply_profile`, verified indexed point correspondence in `transformation_invariants`); 48 tests; independently reviewed PASS.
- **Task 04**: OverProt rigid-body transformation adapter (`transform.py`, verified column-vector convention `q = R @ p + t`); 35 tests.
- **Task 03 / 03F**: Isolated standard-library MOLE profile parser, bottleneck analysis, vertex-Hausdorff centerline comparison, non-fatal QC reporting, and JSON CLI; 21 tests; independently reviewed PASS.
