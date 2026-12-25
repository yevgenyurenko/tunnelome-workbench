# Architecture — Tunnelome Workbench (`v0.1.0-beta.4`)

## Design Principles

1. **Read-only, zero-mutation scientific core**: source files and parsed `TunnelProfile` instances are immutable. No silent unit conversion, resampling, duplicate removal, or coordinate repair is performed.
2. **Standard-library isolation**: `tunnelome_core` depends exclusively on the Python 3.11+ standard library, ensuring deterministic execution and minimal supply-chain surface.
3. **Explicit provenance and frame safety**: coordinate frames, alignment references, file hashes, and tunnel–structure associations are first-class validated contracts rather than implicit filenames or labels.
4. **Fail-closed ensemble validation**: any invalid or unverifiable member rejects the entire ensemble import and emits structured rejection QC rather than partial scientific outputs.

## Module Map

| Module | Responsibility |
|---|---|
| `tunnelome_core/models.py` | Immutable `ProfilePoint`, `FrameIdentity` (`structure` vs `reference`), and `TunnelProfile`. |
| `tunnelome_core/mole.py` | Fixed-column MOLE PDB-like profile parser (`standard` default/auto, explicit experimental `compact` opt-in); rejects truncated records without silent fallback. |
| `tunnelome_core/analysis.py` | Bottleneck calculation (`omit_start` + inclusive/exclusive boundary) and frame-guarded symmetric vertex-Hausdorff centerline similarity (`compare_profiles`). |
| `tunnelome_core/transform.py` | Immutable proper rigid-body `RigidTransform` (`q = R @ p + t`, `det=+1`, orthogonality `<= 1e-6`), OverProt rotation JSON reader, source-frame enforcement, and verified `transformation_invariants`. |
| `tunnelome_core/qc.py` | Non-fatal profile QC checks (`nonpositive_radius`, `nonmonotonic_distance`, `nonzero_initial_distance`, `duplicate_consecutive_points`, `zero_length_segment`, `distance_path_length_mismatch`). |
| `tunnelome_core/cli.py` | Single-profile JSON CLI supporting bottleneck analysis, same-frame comparison, and explicit OverProt forward/inverse transformation. |
| `tunnelome_core/ensemble.py` | Strict SHA256-pinned manifest importer (`schema_version = "1.1"`): MapSci alignment-run evidence, per-domain full-chain atom residual verification, MOLE run-export (`complex.py`) content binding, cross-entry reuse rejection, PDB-entry nesting, and direct no-fit matched C-alpha cross-member reference QC. |
| `tunnelome_core/ensemble_cli.py` | Ensemble CLI writing `ensemble.json` and `qc_report.json` atomically; writes `qc_report.json` only on rejection. |
| `tunnelome_core/comparative.py` | Read-only comparative analysis and deterministic JSON/CSV export (`schema_version = "1.1"`): geometric arc lengths (Å), separate preserved stored MOLE distances/radii (`_source_units`), bottleneck cross-parameterisation, radius statistics (`_source_units`), symmetric pairwise centerline matrices, provenance, and QC. |
| `tunnelome_core/comparative_cli.py` | Comparative CLI exporting `comparative_analysis.json` and five deterministic CSV files. |
| `tunnelome_core/mmcif.py` | Task 09B-2A minimal standard-library mmCIF `_atom_site` reader (author-numbered atom identity matching the PDB reader keys; fail-closed on malformed/duplicate/no-loop input). |
| `tunnelome_core/import_prepare.py` | Task 09B-2A/09B-3 read-only import-preparation adapter (`prepared-cyp` / `channel-sorter` layouts): SHA256-pinned schema `1.1` manifests + explicit compatibility reports with per-member blockers and pinned class labels; no silent drops. Task 09B-3 adds fail-closed cross-chain rigid-transform coverage of the declared `mole_structure_chain_id` chain, selection-specific tolerance basis/digest and explicit dataset-vs-selection inventory scopes (audit P2-1/P2-3/P2-4). |
| `tunnelome_core/dataset_bundle.py` | Task 09B-3 secure relocatable dataset bundling: copies every SHA256-pinned source byte-for-byte to `sources/<aa>/<sha16>/<name>`, rewrites all pinned paths to relative POSIX paths, pins `bundle.json`, and verifies bundles fail-closed (hash/size/path/absolute-path checks). |
| `tunnelome_core/physicochemistry_model.py`, `physicochemistry.py`, `physicochemistry_mapping.py` | Task 10-PC-B strict original-value MOLE XML/JSON adapters: exact raw lexemes, correctly rounded raw/value consistency, units/precision/missingness, closed schema versions, source/provenance validation, residue identity and Decimal layer mapping. |
| `tunnelome_core/physicochemistry_source.py`, `physicochemistry_export.py`, `physicochemistry_bundle.py` | Independent full-run source preparation/analysis, separate deterministic exports and relocatable source bundles with representative/full-run provenance and post-relocation evidence validation. |
| `tunnelome_gui/physicochemistry.py` | Task 10-PC-C lazy client-safe summary/layer/scalar DTOs, stable identities, deterministic in-memory exports and thread-safe byte-accounted bounded LRU storage. Content keys bind root generation, manifest SHA256 and PC payload hashes; geometry tolerances are excluded. |
| `tunnelome_gui/data.py` | Read-only local dataset adapter: bundled synthetic, explicitly configured CYP3A4 root, or locally opened/registered prepared dataset bundles; schema, identity, shared-frame, safe-path, structure-format (PDB/mmCIF) and SHA256 checks; per-member display annotations (classification labels, MOLE subset chain) read from the validated manifest. |
| `tunnelome_gui/server.py` | Loopback-only standard-library HTTP server for comparative JSON, vendored interface assets and the JSON same-origin `POST /api/datasets/open` bundle registration endpoint; no uploads or scientific recalculation. |
| `tunnelome_gui/static/` | Mol*/Plotly workbench: shared selection/visibility state, molecular presets, exact exported plot arrays, sortable table, provenance and QC presentation. |
| `scripts/build_release_package.py` | Task 07B deterministic release builder: tracked-file allowlist, bundled Windows Python 3.11.7 embeddable runtime, fixed-timestamp reproducible ZIP, `SHA256SUMS.txt`. |
| `Start_Tunnelome_Workbench.bat`, `start_tunnelome_workbench.sh`, `verify_package.py` | One-click launchers (bundled Windows runtime / system Python 3.11+) and extracted-package integrity verifier. |

## Data Flow

```text
SHA256-pinned manifest.json
        │
        ▼
tunnelome_core.ensemble.import_ensemble()
  ├── Verify alignment run (MapSci member_list, log, PIR, alignment.mat SHA256 -> reference_id, consensus.cif)
  ├── Pre-check cross-entry reuse of mole_profile / mole_run_evidence payloads
  ├── Per-member validation:
  │     ├── PDB HEADER + chain ATOMs + exact MOLE structure subset
  │     ├── MOLE profile parse + MOLEonline run-export binding (independently_verified | curated_attested)
  │     ├── OverProt RigidTransform verified against original -> aligned chain ATOMs
  │     └── Apply forward transform + verify transformation_invariants
  └── Cross-member direct no-fit matched C-alpha RMSD QC (dataset-specific tolerance)
        │
        ▼
tunnelome_core.comparative.build_comparative_analysis()
  ├── Geometric arc length & centerline length (Cartesian angstroms)
  ├── Configured bottleneck & descriptive radius statistics (unverified source units)
  ├── Pairwise symmetric vertex-Hausdorff centerline matrix (Cartesian angstroms; dimensionless relative_tolerance)
  └── Atomic deterministic exports (JSON + 5 CSVs, LF endings, sorted keys)
```

### Task 10-PC-C source-value branch

```text
verified manifest + optional PC member extension
         │ strict import once per verified bundle generation
         ├── unchanged geometry analysis / six legacy exports
         └── PC capability descriptors only
                    │ member summary / bounded property range / scalar request
                    ▼
         complete-inventory generation check
          ├── stable → bounded verified generation + cached payloads
          └── changed/concurrent → full SHA256 revalidation or fail closed
                    ▼
         byte-accounted LRU + cached Decimal mapping
                    ▼
         stable member/layer/point DTOs → Plotly + Mol* + deterministic PC exports
```

`build_comparative_analysis_from_import` is an I/O-free cache boundary used only after the same strict `import_ensemble` validation as the public builder. PC source values never enter tolerance-keyed geometry objects. Source-distance mapping and Cartesian arc-length display remain separate, and source-analysis eligibility is not derived from aligned-geometry eligibility.

## Comparative Export Schema (`1.1`) Unit Contract

- **Cartesian ångströms (`_angstrom`)**: `raw_{x,y,z}_angstrom`, `aligned_{x,y,z}_angstrom`, `geometric_arc_length_angstrom`, `centerline_length_angstrom`, `raw_centerline_length_angstrom`, `raw_aligned_centerline_length_difference_angstrom`, `bottleneck_arc_length_angstrom`, `bottleneck_{raw,aligned}_{x,y,z}_angstrom`, `absolute_tolerance_angstrom`, `effective_tolerance_angstrom` (caveated when `relative_tolerance > 0`), `symmetric_hausdorff_distance_angstrom`, `max_nearest_{a_to_b,b_to_a}_angstrom`.
- **Unverified source units (`_source_units`)**: `stored_distance_source_units`, `radius_source_units`, `omit_start_source_units`, `bottleneck_radius_source_units`, `bottleneck_stored_distance_source_units`, `radius_{min,max,mean,median,population_std_dev}_source_units`, and `radius_statistics.*_source_units`.
- **Dimensionless**: `relative_tolerance` (`relative_tolerance_units = "dimensionless"`).
- **Determinism**: Within one Python environment, repeated runs write byte-identical JSON and CSV documents. Across Python versions/platforms, numerical reproducibility within floating-point round-off (`~1e-14`) is expected; cross-environment byte identity is not claimed.
