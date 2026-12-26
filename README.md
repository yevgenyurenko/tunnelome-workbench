# Tunnelome Workbench (`v0.1.0-beta.5`)

Read-only, standard-library Python scientific core and local interactive workbench (`tunnelome_gui/`) for provenance-pinned protein tunnel profile parsing, OverProt rigid-body coordinate transformation, manifest-driven ensemble import, tunnel–structure association verification, comparative geometry analysis, original-value physicochemistry inspection, and deterministic JSON/CSV export.

> **Internal Scientific Preview — Private Repository — No Public License Selected**
> Current pre-release: **`v0.1.0-beta.5`** (PEP 440 `0.1.0b5`, Comparative Schema `1.1`, **Windows x64 only**).
> Frozen release tag `v0.1.0-beta.5` and branch `task/14ap-ux-beta4` point to commit `fba2bddbf574070c1bd5c82b08a51a8c1e8bc689` (tree `a9aa12f3b695f64f1c9920f347a16050f2dc50e5`).
> No open-source or public license has been selected; redistribution rights remain pending explicit owner authorization.

## Intended Scientific Applications

Tunnelome Workbench supports structural biologists and computational chemists inspecting protein tunnel ensembles across aligned structures:
- **Comparative tunnel geometry** across enzyme and receptor conformations in a shared OverProt reference frame (centerline lengths, bottleneck radii, radius profiles, pairwise vertex-Hausdorff centerline distances).
- **Original-value physicochemistry inspection** for PC-extended prepared bundles (layer-weighted and summary properties, source-distance property profiles, synchronized residue/layer/Mol* selection, missingness preserved verbatim).
- **Provenance and QC verification** (SHA256-pinned manifests, non-fatal structural QC reporting, explicit distinction between `independently_verified` and `curated_attested` associations).

## Download & Install (Windows x64 Pre-Release)

1. Open the private pre-release: [`v0.1.0-beta.5` — Internal Scientific Preview](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5).
2. Download `Tunnelome_Workbench_0.1.0-beta.5_Setup.exe` (`14,851,231 bytes`, SHA256 `4284bfb358e51768d342ec575af63901a49cf999d68fb113eeecd9ec14c67841`) and verify it against `Tunnelome_Workbench_0.1.0-beta.5_Setup.exe.sha256` / `SHA256SUMS.txt`.
3. Run the per-user Inno Setup installer (installs to `%LOCALAPPDATA%\Programs\Tunnelome Workbench` with a bundled Python `3.11.7` runtime — no separate Python, Node.js, or Conda install required). Because the installer is unsigned, Windows SmartScreen may warn on first run (*More info → Run anyway*).
4. Launch **Tunnelome Workbench** from the Start Menu or desktop shortcut. The server runs locally on loopback `127.0.0.1:8000` with a version-aware launcher (`Open in Browser` / `Stop & Exit`).

> **Note:** **Ubuntu/Linux `beta.5` is not available.** No Linux package was built or verified for `v0.1.0-beta.5`.

## Bundled Demonstrations

Only **synthetic demonstration datasets** ship with the release (no genuine biological data is included):
- `Synthetic benchmark · 9SY1 / 9SY2` (default on startup)
- **SYNTHETIC Demo A** (geometry), **Demo B** (physicochemistry), **Demo C1** (association/QC), **Demo C2** (missing values)

Switch between demos directly from the dataset selector in the header. See `Tunnelome_Workbench_0.1.0-beta.5_Quick_Start.pdf` attached to the release for a step-by-step walkthrough.

## Opening Prepared Scientific Datasets

Authorized local users can open relocatable SHA256-pinned prepared dataset bundles (containing `bundle.json` and `manifest.json` with relative paths) directly in the GUI via **Open prepared dataset…** and the native **Browse…** folder chooser — or pass `--datasets-dir <folder>` / `--cyp3a4-root <dir>` at startup. See [docs/DATASET_BUNDLES.md](docs/DATASET_BUNDLES.md).

## Geometry Comparison & Physicochemical Analysis

- **Explicit unit-labeling discipline (Schema `1.1`):** Cartesian coordinates, `geometric_arc_length_angstrom`, `centerline_length_angstrom`, pairwise vertex-Hausdorff distances, and `absolute_tolerance_angstrom` use `_angstrom` (`Å`). Stored MOLE along-profile distances, bottleneck `omit_start_source_units`, and radii retain `_source_units` verbatim without conversion. Nonzero `relative_tolerance` values scale by stored MOLE distance in unverified source units and remain explicitly caveated.
- **Physicochemistry workspace (PC-extended bundles):** displays MOLE-reported summary, layer-weighted, scalar, and point-level values alongside Workbench-computed point-level charge inspection. Missing values carry explicit `missing_reason` markers and are never silently replaced by zero. See [docs/PHYSICOCHEMISTRY.md](docs/PHYSICOCHEMISTRY.md).

## CSV & JSON Exports

Deterministic comparative exports are available from the **Exports & QC** panel (and via `tunnelome_core.comparative_cli`):
- `comparative_analysis.json`, `tunnel_metrics.csv`, `radius_profiles.csv`, `pairwise_similarity.csv`, `pairwise_distance_matrix.csv`, `pairwise_equivalence_matrix.csv` (plus deterministic PC exports for PC-extended bundles).

## Current Limitations

- **Windows x64 only** — no Ubuntu/Linux `beta.5` installer exists.
- **Unsigned Windows installer** — SmartScreen may prompt on first run.
- **Tested browsers:** native Windows **Firefox 162.0.1** and **Microsoft Edge 159.0.4402.78**. Chrome and Safari were not exercised for `beta.5`.
- **No genuine datasets included** — CYP3A4, 7KVH, and GPCR47 bundles are excluded from Git and release assets.
- **Scientific interpretation boundaries:** geometric similarity (`vertex_hausdorff_centerline`, `radius_considered=false`) is **not** biological equivalence; `curated_attested` is **not** `independently_verified`; QC `pass`/`warnings` reflects internal consistency only; no tunnel detection, clustering, consensus inference, or statistical hypothesis testing is performed.
- **Performance & annotation notes:** cold load of the genuine GPCR 47-member cohort measured ~125 s (advisory; cohort not shipped). The excluded frozen GPCR bundle labels `P07700` as `"ADRB2 (P07700)"`; UniProt `P07700` is turkey **ADRB1** (`ADRB2` is human `P07550`).

## Running from Source & Testing

Python 3.11 or newer is required (zero third-party runtime dependencies):

```bash
python3 -m pip install -e .
python3 -m tunnelome_gui --port 8000
python3 -m unittest discover -s tests -v
```

See [docs/INSTALL.md](docs/INSTALL.md), [docs/GUI.md](docs/GUI.md), [docs/EXTERNAL_FIXTURES.md](docs/EXTERNAL_FIXTURES.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/ROADMAP.md](docs/ROADMAP.md), and [CHANGELOG.md](CHANGELOG.md).

## Repository Layout

- `tunnelome_core/`: standard-library Python scientific core, ensemble importer, comparative engine, dataset bundles, and CLI tools
- `tunnelome_gui/`: loopback-only local workbench server and vendored Mol*/Plotly static interface
- `packaging/`: Windows Inno Setup installer builder, desktop launcher, and synthetic demo packaging
- `tests/`: unit, CLI, frame-safety, HTTP caching, and synthetic pipeline tests
- `examples/synthetic_ensemble/`: self-contained synthetic benchmark fixtures (`9SY1`, `9SY2`)
- `docs/`: architecture, GUI, physicochemistry, dataset bundle, external fixture, and troubleshooting documentation
