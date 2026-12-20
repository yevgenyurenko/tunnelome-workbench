# Changelog

All notable changes to Tunnelome Workbench are documented in this file.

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
