# Changelog

All notable changes to Tunnelome Workbench are documented in this file.

## [v0.1.0-beta.6] - 2026-12-31 (Release Candidate)

Tasks 19A, 19B-F, 19B-V, and 19C: external-review technical remediation and Windows beta.6 candidate.
Version: display/Windows `0.1.0-beta.6`, PEP 440 `0.1.0b6`, Debian `0.1.0~beta6-1`.

### Upgrade notice (from v0.1.0-beta.5)
- **Close any running `v0.1.0-beta.5` Workbench window manually before upgrading to `v0.1.0-beta.6`.**
  The hardened header-only `--stop` token protocol intentionally does not fall back to the legacy
  URL query token used by `beta.5`.

### Audit follow-up (Task 19B-F)

- Bundle roots and entries that are NTFS junctions are rejected like symlinks and
  never traversed. A linked folder in the datasets directory is no longer listed.
- Shutdown requires exactly one token header; rejected request bodies are
  drained; the local request helper refuses a caller-supplied `Host`.
- A failing Win32 message loop is reported. The folder chooser reports an
  incompatible COM apartment and raises only its own dialog.
- Launcher tests use temporary application state automatically.

### External review remediation (Task 19A)

- Verification reuse is keyed on full content hashes instead of file times, and
  parsers read the same bytes that were hashed. Fixes silent acceptance of a
  same-size rewrite with restored mtime on Windows.
- Local launcher requests bypass proxies and redirects. The shutdown token is sent
  in the `X-Tunnelome-Stop-Token` header, never in the URL. A Workbench started by
  an earlier build cannot be stopped by the new `--stop`; close its window.
- Win32 declarations, window-class cleanup, and a connection reset on rejected
  POST requests fixed.
- Faster vertex coverage with bit-identical results.
- Windows CI added; platform-dependent tests corrected.
- Documentation now describes the repository as a public preview without a
  general open-source license.

## [v0.1.0-beta.5] - 2026-12-26

Task 14A-P-UPGRADE: fix the ordinary-user upgrade workflow.
Version: display/Windows `0.1.0-beta.5`, PEP 440 `0.1.0b5`, Debian `0.1.0~beta5-1`.

### Fixed
- **Launcher no longer reconnects to an incompatible older server.** On second launch the
  desktop launcher now reuses an already-running Workbench instance only when its
  `/api/health` reports exactly the same `release_version` and `app_version` as the launcher
  being started. A still-running instance of a different (typically older) version is not
  reused; the launcher requests a clean authenticated shutdown of that instance via the
  loopback `/__desktop_shutdown` endpoint and then starts the newly installed version, so
  the browser is never left displaying stale application assets after an upgrade.

## [v0.1.0-beta.4] - 2026-12-25

Task 14A-P-UX: usable private beta — direct access to every bundled demonstration, a native
folder chooser for prepared datasets and genuinely readable scientific plots.
Version: display/Windows `0.1.0-beta.4`, PEP 440 `0.1.0b4`, Debian `0.1.0~beta4-1`.

### Added
- **Bundled demonstrations in the Dataset selector.** Every demonstration shipped in the
  installed `demos/` resources is registered at start-up through the existing SHA256-verified
  prepared-bundle pipeline: the default synthetic benchmark, Demo A (tunnel geometry), Demo B
  (physicochemistry) and QC Demos C1 (association and geometry), C2 (missing values) and C3
  (partial property record). Bundles are resolved relative to the installed application; no
  path entry, download or restart is required. The selector distinguishes synthetic
  demonstrations, synthetic QC demonstrations, genuine local data and opened bundles.
- **Browse button for prepared datasets.** The Open prepared dataset dialog now offers a
  Browse… action that shows the operating system's native folder chooser (Windows
  `IFileDialog` with `FOS_PICKFOLDERS` via ctypes COM; `zenity`/`kdialog` on Linux) through
  the loopback `POST /api/select-folder` route. The request carries no path, the chooser is
  user-mediated, cancelling changes nothing, and the same loopback Host/Origin/JSON guards
  apply. The absolute-path field remains as an advanced alternative and now accepts quoted
  Windows paths pasted from Explorer.
- **Genuine CYP3A4 dataset without command-line flags.** A Configure genuine dataset…
  action opens a dialog with Browse and configures the authorized local Task 06 package root
  through `POST /api/genuine/configure`. An incompatible folder is rejected with an actionable
  message and the current dataset remains active; schema 1.1, shared-frame and SHA256
  validation still run on load. `--cyp3a4-root` remains supported but is no longer required.
- **Readable scientific plots.** The analytics column scrolls instead of crushing plots: the
  heatmap panel is 362 px tall (298 px plot) and the radius profile 286 px (222 px plot) in
  the standard layout and 334/270 and 258/194 px in the compact layout, up from 90 px and
  98 px in beta.3. The heatmap fills its panel with 11 px tick labels, a 14 px colour bar,
  11 px colour-bar ticks and the Å unit title; radius-profile axis labels and ticks are
  larger with automargins. Each plot panel has an accessible expand/restore control (Escape
  restores). The beta.3 adaptive colour-bar title placement and `Plotly.purge` before
  `Plotly.react` remain in place.

### Preserved
- No scientific algorithm, unit, tolerance, QC, provenance, export, CSP, vendor asset or
  loopback-only behaviour changed. Concurrency and dataset transaction protections unchanged.

## [v0.1.0-beta.3] - 2026-12-25

Task 14A-P-FIX: corrected beta.2 plotting failure and a visible version identifier.
Version: display/Windows `0.1.0-beta.3`, PEP 440 `0.1.0b3`, Debian `0.1.0~beta3-1`.

### Fixed
- **Plot rendering failure in short browser windows (owner report, beta.2).** In the compact
  layout (`@media (max-height: 850px)`, active on a 125 %-scaled 1080p display) the centreline
  distance heatmap is 90 px tall, leaving a 40 px plot area. Plotly.js 2.35.3 positions a
  vertical colorbar whose unit title sits above it (`title.side: 'top'`) by deriving the
  colorbar's pseudo-axis domain; at a plot area of 50 px or less that domain is inverted
  (`[0.375, 0.175]`), `_length` becomes negative and `setScale` throws
  "Something went wrong with axis scaling". Because the two charts render through one
  `Promise.all`, the failure cleared the radius profile, the heatmap and the physicochemistry
  panel and showed "Dataset loaded with errors". The heatmap now places the same unit title to
  the right of the colour bar when the plot area is shorter than 60 px (the unit "Å" stays on the
  colour bar; the panel header badge is unchanged). Taller layouts keep the top-side title.
  No scientific value, unit, axis, trace, export, CSP or vendor asset was changed.
- Stale `tests/test_packaging.py` assertion for the Inno Setup internal base name
  (`Tunnelome_Workbench_<version>_Setup`) corrected.

### Added
- Visible application version badge in the header (`v0.1.0-beta.3`), read at start-up from the
  existing version source through `GET /api/health` (`app_version` PEP 440 plus new
  `release_version` display form).
- `tests/browser_plot_layout_14apfix.py`: targeted browser regression that renders the default
  synthetic benchmark in the compact layout (1536×760) and at 1600×1000 and asserts real chart
  content (radius-profile traces and axes, heatmap matrix, colorbar, plotted values equal to the
  served payload). Fails on beta.2, passes on beta.3.

### Changed
- Third-party notices in the Windows installer and DEB builders corrected: Mol* 4.18.0 and
  Plotly.js 2.35.3 are **locally modified** for strict-CSP compatibility (upstream and patched
  SHA256 recorded, `CSP_PATCHES.md` referenced); licences unchanged (MIT).

## [Unreleased — Task 14A-F final beta.2 stabilization] - 2026-12-25

Continues the 14A-R (DS) candidate `980a2e67d06683a7cb5fb3eab8595273373c2c8f`. Source candidate only; not a built or accepted release.

### Fixed
- **15A-APP-01 (scientific correctness).** `loadDataset` used to return silently when another load was running, while `openPreparedDataset` had already moved the selector to the new dataset, so selector and every view disagreed with no warning. Dataset operations are now serialized behind one busy lock; a request that arrives while another is running is rejected with a visible message and never changes the selector, tolerances or displayed dataset. A load fetches and validates first (server identity must equal the requested id, at least one tunnel), then commits payload, selector, tables, plots inputs, exports and provenance synchronously. A failed load restores the selector to the committed dataset and leaves all state untouched; a failure after commit is reported with the exact unfinished view. Selecting a tunnel is invalidated by a newer commit, late structure responses are validated against the dataset that requested them, and export links carry (and are checked against) the dataset and tolerance they were built for and are blocked while an operation is running. The load button reads "Load selected dataset" when the selector names a not-yet-loaded dataset.
- **Mol\* WASM startup console errors (14DR-APP-01 residual).** Mol* embeds its WebAssembly as a `data:` URI and tried to `fetch` it, which `connect-src 'self'` correctly blocks (two console errors per startup, then a silent fallback). The loader now decodes the embedded bytes directly. The CSP is unchanged. See `tunnelome_gui/static/vendor/CSP_PATCHES.md` patch 7.

### Added
- `tests/frontend_dataset_concurrency_14af.mjs` (+ `run_dataset_concurrency_14af.py`): 11 deterministic gated-network regression tests on real 14C payloads.
- `tests/browser_concurrency_14af.py`: real offline Chrome/Chromium verification (Mol* WebGL, Plotly SVG, C1/C2/C3, concurrency scenarios, hostile labels, console/page errors, no external requests).

## [Unreleased — Task 14A-R residual integrated beta remediation] - 2026-12-24

Proposed source version: Windows/display `0.1.0-beta.2`, PEP 440 `0.1.0b2`, Debian `0.1.0~beta2-1`. This is not a built or accepted release.

### Fixed
- Missing per-tunnel physicochemistry records now invalidate pending selection/colour work, clear stale values/badges/layer selections, show an explicit unavailable state, and use grey missing-property colour without fabricating zero. Dataset changes and delayed responses cannot restore an older selection; geometry-only datasets retain their palette and functions.
- MOLE JSON representative members with run exports now pin and verify that evidence instead of failing on an attested/verified contradiction. Source inventory hashes use stable logical source IDs and payload SHA256 values rather than absolute host paths; content mutations still change identity and fail pinned-source validation.
- Zero-length zero-valued property markers have a dark visible outline. Scientific JSON Pointer/XPath fields remain distinct from local paths, actual MOLE subset-chain export identity is `mole_structure_chain_id`, and pair-specific effective tolerance remains visible.
- Health metadata reports the same PEP 440 version as the package metadata. Packaging hygiene and personal-path checks remain mandatory; no installer was built.

### Deferred acceptance
- POSIX mode assertions do not validate Windows session-token ACLs. Native Windows ACL inspection, Chromium/WebGL interaction, genuine-data performance, and installed-package acceptance remain NOT RUN/BLOCKED for Task 14A-V. No test was skipped or weakened to claim release acceptance.

## [Unreleased — Task 14A integrated beta hardening] - 2026-12-24

### Fixed
- Preserve declared MOLE subset-chain identity and cross-chain pair metadata in geometry and physicochemical exports; biological equivalence is `not_assessed`, not a tested `false` result.
- Bundle creation rejects every existing/overlapping output destination without deleting sentinels. Verification now requires exact portable inventory and retains pre-bundle origin-path SHA256 evidence.
- Dataset options use safe DOM construction. Loopback Host allowlisting, restrictive browser security headers, effective pair-specific tolerance reporting, second-launch reuse and private shutdown-token permissions are implemented without changing scientific defaults.
- Bundle verification reuse is bounded and generation-checked, with full SHA256 validation on any change and concurrent-mutation refusal. Normalized PC payload reuse requires verified bundle context.
- Packaging staging rejects bytecode/symlinks and uses explicit 0644/0755 modes. The bundled-core validator now passes a manifest path to the public API. Metadata identifies the private-beta source candidate and includes `tunnelome_gui` in Python packaging.

### Unchanged / deferred
- MOLE source-unit semantics, geometry algorithms, scientific defaults and validation thresholds are unchanged. Empirical distance/arc-length agreement is not treated as authoritative unit confirmation. No Task D work, MOLE calculation, aligned physicochemistry pilot, installer rebuild, `main` merge, tag or public push.


## [Unreleased — Task 10-PC-C] - 2026-12-24 (isolated branch `task/10-pc-c-physicochemistry-gui`)

### Added
- Polished original-value physicochemistry workspace with separate original/weighted summaries, raw precision/unit/missingness displays, interactive source-distance layer profiles, residue details, stable layer selection and property-specific Mol* colouring.
- Lazy member summary, bounded layer/scalar range and deterministic PC export API routes; synchronized table/Plotly/Mol* tunnel/layer selection and genuine CYP3A4/GPCR acceptance harnesses.
- Thread-safe byte-accounted bounded PC/geometry caches, verified bundle reuse across tolerance variants, per-read payload hash checks, client request deduplication and API/interaction/memory benchmarks.

### Fixed
- Representative-manifest run-evidence SHA256 is now compared with the actual pinned run-evidence payload rather than checking membership alone.
- MOLE XML/JSON scientific selectors are distinguished from filesystem paths during ensemble bundling. Independently validated identical normalized values may share content-addressed bundle bytes without weakening non-bundle reuse rejection.

### Unchanged / deferred
- Legacy geometry algorithms, defaults, schemas, numerical arrays and six comparative exports remain unchanged. No aligned comparative property statistics, Task D implementation, new MOLE calculation, installer build, main merge or public push.

## [Unreleased — Task 10-PC-B] - 2026-12-23 (isolated branch `task/10-pc-b-original-value-import`)

### Added
- Core-only original-value MOLE XML/JSON adapters with strict Decimal/raw/value/precision/unit/missingness validation and closed extension/source schema `1.0` versions.
- Independent CYP3A4/GPCR source-level preparation and analysis with representative-manifest, source-integrity, geometric-association and full-run provenance separation (47 representative plus 442 full-run-only GPCR records).
- Separate summary, layer-weighted, layer and named-scalar namespaces; raw default-zero GPCR Charge retained while analytical values are null with `empty_charge_source_default_zero`.
- Decimal layer mapping, signed/backbone residue identity, deterministic PC exports, relocatable source bundles and optional backward-compatible ensemble member extensions.
- `docs/PHYSICOCHEMISTRY.md`, `tunnelome-physicochemistry` CLI and self-contained/genuine acceptance tests.

### Deferred / unchanged
- GUI, HTTP property endpoints, GUI cache refactoring, GUI C-07 tests and aligned comparative statistics are deferred. Existing geometry algorithms, QC defaults, schema 1.1 exports and legacy output files are unchanged. No MOLE calculation, installer build, main merge or public push.

## [Unreleased — Task 09B-3] - 2026-12-23 (isolated branch `task/09b3-integration`)

Integrated collaborator-preview candidate combining the reviewed 09B-1 scalable GUI (`b0ffb23`), the reviewed 09B-2A scientific import adapter (`a43989f`) and the recovered/verified 09B-1P/09B-1P-F HTTP performance corrections (`3a0bc09`, `c986641`) on one isolated branch. Scientific algorithms, source units and default QC thresholds are unchanged; no merge into `main`, no release, no installer rebuild.

### Added
- `tunnelome_core/dataset_bundle.py` + CLI `tunnelome-dataset-bundle`: secure, relocatable dataset bundles (byte-identical sources under content-addressed relative paths, `bundle.json` file index, fail-closed verification, no leftover absolute paths) so prepared 09B-2A manifests can be opened in the GUI without developer-specific paths (audit P2-2).
- GUI **Open prepared dataset…** dialog and loopback `POST /api/datasets/open` endpoint (JSON content type + same-origin check); optional `--datasets-dir` startup listing.
- Mol* rendering of aligned **mmCIF** structures (format validated by `tunnelome_core.mmcif`; parsed with Mol*'s `mmcif` parser) alongside PDB, preserving coordinate frames and tunnel associations.
- GUI exposure of attested external **classification labels** (explorer chips, metrics Labels column, selection panel, provenance/QC dialogs, label filter), declared **MOLE subset chain**, association status, QC, structure formats, bundle metadata, tolerance basis/selection digest.
- `docs/DATASET_BUNDLES.md`; tests `tests/test_dataset_bundle.py`.
- Tests for cross-chain transform coverage (positive and missing/inconsistent negative cases), explicit non-default tolerance basis, selection envelope/digest and dataset-vs-selection inventory scopes.

### Changed
- `tunnelome_core/ensemble.py`: strict importer verifies the declared `mole_structure_chain_id` chain against the domain rigid transform (`cross_chain_transform_association`) and rejects missing or inconsistent aligned-chain evidence (audit P2-1).
- `tunnelome_core/import_prepare.py`: cross-chain coverage blockers/diagnostics; non-default atom tolerances require an explicit `--tolerance-basis` and record `basis_scope`, `selection_digest` and `measured_selection_envelope` (P2-3); report separates dataset-wide `inventory` from `selection`/`selection_inventory` (P2-4); `docs/IMPORT_ADAPTER.md` stale `2y03A00` example corrected (P2-5).
- `tunnelome_core/mmcif.py`: added text-based `read_mmcif_atoms_text` (used by the GUI for the already hash-verified structure payload).
- `tunnelome_gui/{data.py,server.py,static/*}`: prepared-bundle loading/verification, format-aware structures, annotations, label UI and dialogs.

### Unchanged
- `tunnelome_core/{analysis,transform,qc,mole,models,comparative,cli,comparative_cli,ensemble_cli}.py` scientific algorithms, source-unit semantics, deterministic schema 1.1 exports and default QC thresholds (0.001/0.0015 Å, 2.0 Å / 400 residues).

## [Unreleased — Task 09B-2A] - 2026-12-23 (isolated branch `task/09b2a-scientific-import`)

Standalone scientific dataset import-preparation adapter and strict importer extensions. No GUI files, scientific comparison algorithms or installer files were modified; no release was published and no merge into `main` was performed.

### Added
- `tunnelome_core/mmcif.py`: minimal standard-library mmCIF `_atom_site` structure reader with the same author-numbered atom identity key as the PDB reader; fail-closed on malformed rows, duplicate identities, missing atom loops and multiline loop fields.
- `tunnelome_core/import_prepare.py` + CLI `tunnelome-import-prepare` (`python -m tunnelome_core.import_prepare`): read-only import-preparation adapter for `prepared-cyp` (P450) and `channel-sorter` run layouts. Emits SHA256-pinned schema `1.1` manifests and an explicit compatibility report enumerating every domain/tunnel with blockers (no silent drops), MapSci membership pre-checks, per-domain transform-residual diagnostics and SHA256-pinned channel_sorter class-directory labels.
- `docs/IMPORT_ADAPTER.md`: adapter usage, manifest extension fields, tolerance policy and genuine-dataset findings.
- `tests/test_import_prepare.py`: synthetic mmCIF, chain-B MOLE-structure and sorter-layout regression tests plus environment-gated genuine CYP3A4 / GPCR tests.

### Changed
- `tunnelome_core/ensemble.py`: `structure`/`aligned_structure` sources may be PDB or mmCIF (`.cif`/`.mmcif`) with mmCIF entry-ID identity check; single-model normalisation across formats; new optional manifest member fields `mole_structure_chain_id` (explicit cross-chain MOLE structure subsets, e.g. the 14 previously rejected `7kvh` chain-B tunnels) and `classification_labels` (attested external labels pinned by SHA256). MOLE structure-subset verification is serial-independent but still requires exact atom identity and exact coordinate equality. Defaults, tolerances and existing manifest behaviour are unchanged.

### Unchanged
- `tunnelome_gui/`, `tunnelome_core/{analysis,transform,qc,mole,models,comparative,cli,comparative_cli,ensemble_cli}.py`, installer files and `v0.1.0-alpha.3` release artifacts; scientific comparison algorithms and QC defaults untouched.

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
