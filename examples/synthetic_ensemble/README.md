# Synthetic Two-Structure Benchmark Ensemble (`9SY1`, `9SY2`)

This directory contains a 100% original, non-biological synthetic two-structure ensemble created specifically for self-contained testing, documentation, and continuous integration without redistributing genuine PDB, MOLE, or OverProt files.

- **Structures**: `9SY1` and `9SY2` (6 synthetic chain-A C-alpha coordinates each; aligned frames offset by exactly `0.25 Å` along X).
- **Rigid transforms**:
  - `9sy1_A_01`: identity rotation with translation `(10.0, -5.0, 2.0) Å`.
  - `9sy2_A_01`: 90° Z-axis rotation with translation `(-3.0, 4.0, 1.0) Å`.
- **Synthetic tunnel profiles**:
  - `9sy1_A_01_tunnel_1`: 5 points along `y=0, z=0` (centerline length `8.0 Å`, bottleneck `1.35` source units at index 2).
  - `9sy2_A_01_tunnel_1`: 4 points along `y=1, z=0` (centerline length `6.0 Å`, bottleneck `1.50` source units at index 2).
- **Expected pairwise symmetric Hausdorff distance**: `sqrt(5) ≈ 2.2360679775 Å` (not covered at default `absolute_tolerance=2.0 Å`, `relative_tolerance=0.0`).

## Reproducible Commands

```bash
python3 -m tunnelome_core.ensemble_cli \
  examples/synthetic_ensemble/manifest.json \
  --output-dir /tmp/tunnelome_synthetic_ensemble

python3 -m tunnelome_core.comparative_cli \
  examples/synthetic_ensemble/manifest.json \
  --output-dir /tmp/tunnelome_synthetic_comparative \
  --absolute-tolerance 2.0 \
  --relative-tolerance 0.0
```
