# External Genuine Fixtures & Reproducibility Guide

## Why Genuine Scientific Fixtures Are Excluded from Git

This private alpha repository (`tunnelome-workbench`, `v0.1.0-alpha.3`) intentionally excludes all genuine biological structure files, third-party tool outputs, unpublished derived datasets, and local manifests containing personal filesystem paths:

| Excluded Asset Group | Reason for Exclusion | Authorized Archive Location |
|---|---|---|
| `examples/cyp3a4_ensemble/fixtures/structures/*.pdb` (`1TQN`, `1W0E`, `3TJS`, `4D75`, `6DA5`) | Third-party deposited PDB structures; kept out of software repo pending explicit redistribution policy | Authorized Drive Task 06 review ZIP (`1FCtFOO8JdBgqS8g7GE_pmHSVcS9-2y9E`) |
| `examples/cyp3a4_ensemble/fixtures/aligned/*_overprot.pdb`, `fixtures/overprot/**` | Genuine OverProt/MapSci alignment outputs (domain info, rotation JSONs, `alignment.{log,mat,pir}`, `consensus.cif`) | Authorized Drive Task 06 review ZIP |
| `examples/cyp3a4_ensemble/fixtures/mole/**` | Genuine MOLEonline profile PDBs, structure subsets, and MOLEonline-generated PyMOL scripts (`complex.py`) | Authorized Drive Task 06 review ZIP |
| `examples/cyp3a4_ensemble/manifest.json`, `output/`, `comparative_output/`, `*.log` | Contains local personal `origin_path` strings and derived outputs from genuine fixtures | Authorized Drive Task 06 review ZIP |
| `tests/data/1tqn_tunnel_1.pdb`, `1tqn_A_01-rotation.json`, `1tqn_overprot_atoms.tsv` | Genuine 1TQN MOLE/OverProt reference fixtures (`1tqn_overprot_atoms.tsv` header also contained local personal paths) | Authorized Drive Task 06 review ZIP |
| `Tunnelome_Task06_Review_Package.zip`, `*.sha256`, task reports | Review packaging archives maintained on canonical Google Drive folder | Canonical Drive folder (`1nSeTWzFRKBSkbwvBGDUQSj7VltL9LGVF`) |

## Reproducing the Full Genuine CYP3A4 Suite Locally

Authorized project members with access to the canonical Google Drive folder can reproduce all external-fixture tests (zero skips) and the genuine five-structure CYP3A4 comparative demonstration:

1. **Retrieve and verify the frozen Task 06 review package** (contains the byte-identical genuine fixtures):
   ```bash
   gdoc-read export 1FCtFOO8JdBgqS8g7GE_pmHSVcS9-2y9E --format zip --out Tunnelome_Task06_Review_Package.zip
   sha256sum Tunnelome_Task06_Review_Package.zip
   # Expected SHA256:
   # 279812446cf170cd5517805658881c1d101acdbe69962c8d78c8cec9a09e27e4
   ```
2. **Extract safely into an external directory outside this Git working tree** (or point directly to an authorized local prototype directory):
   ```bash
   mkdir -p /tmp/tunnelome_external_fixtures
   unzip Tunnelome_Task06_Review_Package.zip -d /tmp/tunnelome_external_fixtures
   python3 /tmp/tunnelome_external_fixtures/verify_package.py
   ```
3. **Run the complete test suite with external fixtures enabled**:
   ```bash
   TUNNELOME_EXTERNAL_FIXTURES_DIR=/tmp/tunnelome_external_fixtures \
     python3 -m unittest discover -s tests -v
   ```
   All tests (self-contained unit + synthetic pipeline + all genuine CYP3A4 tests) run with **zero skips and zero failures**.
4. **Run the genuine five-structure CYP3A4 comparative demonstration (Schema `1.1`)**:
   ```bash
   python3 -m tunnelome_core.comparative_cli \
     /tmp/tunnelome_external_fixtures/examples/cyp3a4_ensemble/manifest.json \
     --output-dir /tmp/tunnelome_cyp3a4_comparative_v1_1 \
     --absolute-tolerance 2.0 \
     --relative-tolerance 0.0
   ```
   Expected numerical invariants (unchanged from Task 06):
   - QC `pass`, 5 tunnels (`1tqn`, `1w0e`, `3tjs`, `4d75`, `6da5`), 550 ordered points, 10 unordered pairs, all 5 `independently_verified`.
   - Centerline lengths (Å): `13.419456`, `18.000034`, `11.053345`, `16.587870`, `9.456680`.
   - Bottlenecks (unverified source units): `1.85` (idx 95), `1.42` (idx 14), `1.79` (idx 13), `1.82` (idx 6), `1.80` (idx 69).
   - Pairwise symmetric Hausdorff distances (Å): `4.973382` to `17.130858`; `0/10` covered at `2.0 Å` (`relative_tolerance=0.0`).
