# Tunnelome Workbench (`v0.1.0-beta.3`)

Read-only, standard-library Python scientific core and CLI suite for provenance-pinned protein tunnel profile parsing, OverProt rigid-body coordinate transformation, manifest-driven ensemble import, tunnel–structure association verification, and deterministic comparative geometry export — with a local Mol*/Plotly interactive workbench (`tunnelome_gui/`) and a downloadable, self-contained demonstrator package.

> **Private Beta Source Candidate — No Public License Selected**
> This repository is an internal private-beta source candidate (`v0.1.0-beta.3`, PEP 440 `0.1.0b3`). No open-source or public license has been selected; redistribution rights and collaborator licensing remain pending explicit agreement. Historical alpha/beta documents and installers remain preserved under their original names.
>
> **`v0.1.0-beta.3` (Task 14A-P-FIX)** corrects the beta.2 plotting failure seen in short browser windows (compact layout on a 125 %-scaled display): the centreline-distance heatmap's colorbar unit title is placed to the right of the colour bar when the plot area is shorter than 60 px, so both profile panels and the physicochemistry panel render again. A visible version badge was added to the header. Scientific values, units, exports, CSP and vendor assets are unchanged. See `CHANGELOG.md`.

## Scope and Scientific Boundaries

- **Pure Python standard library (`>=3.11`)**: zero third-party runtime dependencies; does not detect tunnels, execute MOLE/OverProt/CAVER, resample profiles, classify secondary structure elements (SSEs), cluster tunnels, infer consensus pathways, or perform statistical hypothesis testing.
- **Explicit unit-labeling discipline (Comparative Schema `1.1`)**:
  - **Cartesian ångströms (`_angstrom`)**: PDB/OverProt Cartesian coordinates (`raw_x/y/z`, `aligned_x/y/z`), cumulative `geometric_arc_length_angstrom`, `centerline_length_angstrom`, pairwise vertex-Hausdorff centerline distances, and `absolute_tolerance_angstrom`.
  - **Unverified source units (`_source_units`)**: stored MOLE along-profile distance (`stored_distance_source_units`), bottleneck `omit_start_source_units`, parsed MOLE radius values (`radius_source_units`), and descriptive radius statistics (`min`/`max`/`mean`/`median`/`population_std_dev_source_units`). Retained verbatim without conversion because upstream MOLE `Distnm`/radius conventions remain unresolved.
  - **Dimensionless (`relative_tolerance`)**: dimensionless scaling factor (demonstration default `0.0`). Nonzero values compute `effective_tolerance_angstrom = absolute_tolerance_angstrom + relative_tolerance * max(max_stored_distance_a, max_stored_distance_b, 1.0)`, scaling by stored MOLE distance in unverified source units; nonzero scaling is explicitly caveated until upstream MOLE distance units are confirmed.
- **Geometric similarity is not biological equivalence**: pairwise comparison uses symmetric vertex-set Hausdorff centerline coverage (`criterion="vertex_hausdorff_centerline"`, `radius_considered=false`). It ignores radius, direction, path length, and path multiplicity, depends on coordinate frame and vertex sampling, and is non-transitive.

## Installation

Python 3.11 or newer is required.

```bash
# Editable install (exposes tunnelome-core, tunnelome-ensemble, tunnelome-comparative)
python3 -m pip install -e .
```

Because the package uses only the Python standard library, modules can also be run directly from the repository root without installation (`python3 -m tunnelome_core ...`).

## Downloadable Demonstrator (Task 07B / 08, `v0.1.0-alpha.3`)

The distributable archive adds one-click launchers to the Task 07A workbench. `v0.1.0-alpha.3` is a targeted correction release addressing the Task 07C acceptance findings without scientific changes: reliable `Reset camera` to a fitted scene snapshot, clean 1366×768 layout without footer overlap, 11 px minimum text, a fully visible metrics table at 1366×768 and 1920×1080, actionable occupied-port and sanitized SHA-256 validation messages, and clearer discoverability of the existing `--cyp3a4-root` genuine-data workflow.

- **Windows 10/11 (x64):** extract and double-click `Start_Tunnelome_Workbench.bat`. A bundled, unmodified Python 3.11.7 embeddable runtime is used automatically — no Python, Node.js or Conda installation is required.
- **Linux:** extract and run `./start_tunnelome_workbench.sh` (system Python 3.11+; standard library only).

Both launchers live at this repository root, forward normal `tunnelome_gui` options (for example `--port 8010` or `--cyp3a4-root <dir>`) and honour `TUNNELOME_NO_BROWSER=1`. See [docs/INSTALL.md](docs/INSTALL.md), [docs/QUICKSTART.md](docs/QUICKSTART.md) and [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). The release archive is built deterministically by `scripts/build_release_package.py` (tracked-file allowlist, fixed timestamps, `SHA256SUMS.txt`) and checked with `verify_package.py`. Genuine CYP3A4 fixtures are **not** part of the package (redistribution permission is not established); authorized collaborators load them separately via `--cyp3a4-root`.

## Interactive Scientific GUI (Task 07A)

Run the local Mol*/Plotly workbench from the repository root:

```bash
python3 -m tunnelome_gui --port 8000
# Open http://127.0.0.1:8000/
```

The self-contained synthetic dataset loads by default. For an authorized, verified local CYP3A4 package, add `--cyp3a4-root /path/to/authorized_fixtures`. Genuine fixtures remain outside Git. The GUI is loopback-only, requires no Node.js/CDN, and uses the unchanged comparative core and schema 1.1 labels. It provides aligned Mol* structures, colored centerlines and bottlenecks, synchronized radius profiles/metrics/heatmap selection, per-tunnel visibility, sorting, provenance and QC.

PC-extended prepared bundles additionally expose an original-value physicochemistry workspace: separate original/weighted summaries, exact-precision layer tables, interactive source-distance property profiles, synchronized layer/residue/Mol* selection, property-specific colouring and deterministic PC exports. Lazy hash-verified APIs and bounded caches preserve missingness and raw GPCR default-zero Charge masking without changing geometry or legacy exports. See [docs/GUI.md](docs/GUI.md#task-10-pc-c-original-physicochemistry-workspace) and [docs/PHYSICOCHEMISTRY.md](docs/PHYSICOCHEMISTRY.md).

See [docs/GUI.md](docs/GUI.md) for controls, scientific/unit boundaries, genuine-data setup, and the optional real-browser Playwright audit. The packaged download-and-run demonstrator is described above (Task 07B).

## Reproducible Commands (Self-Contained Synthetic Example)

An original two-structure synthetic ensemble (`9SY1`, `9SY2`; synthetic non-biological data with exact known rigid transforms) is bundled under `examples/synthetic_ensemble/`:

```bash
# 1. Strict SHA256-pinned ensemble import and QC
python3 -m tunnelome_core.ensemble_cli \
  examples/synthetic_ensemble/manifest.json \
  --output-dir /tmp/tunnelome_synthetic_ensemble

# 2. Comparative geometry analysis and deterministic JSON/CSV export (Schema 1.1)
python3 -m tunnelome_core.comparative_cli \
  examples/synthetic_ensemble/manifest.json \
  --output-dir /tmp/tunnelome_synthetic_comparative \
  --absolute-tolerance 2.0 \
  --relative-tolerance 0.0

# 3. Single-profile CLI inspection with OverProt rigid transformation
python3 -m tunnelome_core \
  examples/synthetic_ensemble/fixtures/mole/9sy1/tunnel_1.pdb \
  --structure-id 9sy1 --domain-id 9sy1_A_01 \
  --overprot-transform examples/synthetic_ensemble/fixtures/overprot/rotations/9sy1_A_01-rotation.json \
  --transform-reference-id synthetic-demo \
  --omit-start 1.0 --start-boundary inclusive
```

## Testing and External Genuine Fixtures

### Self-contained test suite (runs in CI)

```bash
python3 -m unittest discover -s tests -v
```

In a clean checkout without external genuine fixtures, all self-contained unit tests, CLI tests, frame-safety regressions, and end-to-end synthetic pipeline tests execute and pass. Tests that require restricted genuine CYP3A4 / MOLE / OverProt / MapSci fixtures are explicitly skipped with a message pointing to `TUNNELOME_EXTERNAL_FIXTURES_DIR`.

### Full test suite with authorized external CYP3A4 fixtures

Genuine scientific fixtures (deposited PDB structures, MOLE profiles and `complex.py` run exports, OverProt rotation JSONs, and MapSci alignment outputs) are intentionally excluded from this Git repository. Authorized users can run the complete suite (zero skips) by pointing `TUNNELOME_EXTERNAL_FIXTURES_DIR` to an extracted Task 06 review package or authorized local fixture directory:

```bash
TUNNELOME_EXTERNAL_FIXTURES_DIR=/path/to/authorized_fixtures \
  python3 -m unittest discover -s tests -v
```

See [docs/EXTERNAL_FIXTURES.md](docs/EXTERNAL_FIXTURES.md) for full details on excluded assets, SHA256 verification, and genuine CYP3A4 reproduction commands.

## Repository Layout

- `tunnelome_core/`: modular standard-library Python core (`models.py`, `mole.py`, `analysis.py`, `transform.py`, `qc.py`, `cli.py`, `ensemble.py`, `ensemble_cli.py`, `comparative.py`, `comparative_cli.py`)
- `tests/`: unit, CLI, frame-safety, synthetic end-to-end, and external-fixture regression tests
- `examples/synthetic_ensemble/`: self-contained synthetic benchmark fixtures and manifest
- `docs/ARCHITECTURE.md`: module boundaries, coordinate-frame safety model, and schema contracts
- `docs/ROADMAP.md`: project phases, completed milestones, and open scientific/licensing gates
- `docs/EXTERNAL_FIXTURES.md`: reproducibility guide for excluded genuine CYP3A4 fixtures
- `CHANGELOG.md`: version and milestone history
- `tunnelome_gui/`: loopback-only local workbench server, dataset loader and vendored static interface
- `scripts/build_release_package.py`: deterministic Task 07B release builder (allowlist, bundled Windows runtime, ZIP + SHA256SUMS)
- `Start_Tunnelome_Workbench.bat`, `start_tunnelome_workbench.sh`, `verify_package.py`: launchers and extracted-package verifier
- `.github/workflows/ci.yml`: GitHub Actions CI for Python 3.11 and 3.12
