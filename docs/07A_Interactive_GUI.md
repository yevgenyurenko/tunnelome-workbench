# Task 07A — Interactive Scientific GUI

**Status:** COMPLETE — verified local scientific GUI demonstrator
**Date:** 2026-12-20
**Baseline:** `v0.1.0-alpha.1` (`46e5c59150219d4101332356ac1ce70f873b268a`)
**Branch:** `task/07a-interactive-gui`
**Repository:** `yevgenyurenko/tunnelome-workbench` (PRIVATE; visibility independently checked as `PRIVATE`)

## Approved scope

Build a locally running, read-only scientific workbench over comparative export schema 1.1. Use Mol* for molecular rendering and Plotly.js for analytical plots. Reuse the validated core without changing scientific metrics, coordinate transformations, unit semantics, or numerical results. Provide the bundled original synthetic example and explicit authorized-local CYP3A4 loading; keep all restricted fixtures outside Git.

## Baseline evidence

- Clean `main` at the requested baseline tag.
- `python3 -m unittest discover -s tests`: **89 tests run, OK, 36 skipped** because optional restricted genuine fixtures were not yet configured.
- Canonical documentation retrieved from Drive file `1T4leFAgTuvqfLIB5Lfli5t_zYkB9RxGX`.
- Target Drive folder resolved as `Tunnelome_Software_Development` (`1nSeTWzFRKBSkbwvBGDUQSj7VltL9LGVF`).

## Implementation checklist

- [x] Standard-library local application server and reproducible launch command.
- [x] Fail-closed schema 1.1, member identity, aligned-structure, and coordinate checks.
- [x] Mol* aligned structures, centerlines, per-tunnel colors/visibility, and bottleneck markers.
- [x] Plotly radius vs geometric arc length and pairwise geometric-distance heatmap.
- [x] Sortable metrics table and synchronized selection across all views.
- [x] Visible provenance, association/QC status, angstrom/source-unit labels, and limitations.
- [x] Actionable loading/error states and self-contained synthetic default.
- [x] Authorized local CYP3A4 validation without committing restricted assets.
- [x] Scientific regression tests and real-browser interaction/numerical checks.
- [x] Real interface screenshots, launch documentation, working private GitHub branch.

## Scientific boundary

Geometric similarity is not biological equivalence. Cartesian coordinates, geometric arc lengths, centerline lengths, and Hausdorff distances are in angstroms. Stored MOLE distances and radii remain in unverified source units and are never silently converted. No tunnel detection, resampling, clustering, consensus inference, or biological interpretation is part of this task.

## Milestone 1 — local application implemented (verification in progress)

- Branch created: `task/07a-interactive-gui`; baseline scientific core remains unchanged.
- Added loopback-only Python server, strict synthetic/authorized-CYP3A4 dataset loader, aligned-structure SHA256 checks, shared-reference-frame checks, and actionable API errors.
- Added the professional three-panel interface, per-tunnel controls, sortable metrics, Mol* molecular scene, Plotly radius profiles and pairwise heatmap, selection state, and detailed provenance dialogs.
- Vendored unmodified Mol* 4.18.0 and Plotly.js 2.35.3 distributions with MIT license files; local launch requires neither Node.js nor CDN access.
- Authorized Task 06 archive SHA256 verified as `279812446cf170cd5517805658881c1d101acdbe69962c8d78c8cec9a09e27e4`; package verification passed **79/79 payload files, zero mismatches**. Restricted files remain under `/tmp`, outside Git.
- Initial Drive checkpoint (`f3c4975ed00b9e1a0c56f3defdf20d937f27d55f52a73db239bd8ed429eee69f`) was exported and compared byte-identically.
- Actual Chromium runs have rendered the application, molecular scene, both Plotly analyses, table, QC and source-unit labels. Browser-driven refinement is ongoing for synthetic structure emphasis and Mol* whole-structure selection; final functional and genuine-data claims are deliberately withheld until verified.

## Milestone 2 — scientific and server regression evidence

- Command: `TUNNELOME_EXTERNAL_FIXTURES_DIR=/tmp/tunnelome07_genuine/extracted python3 -m unittest discover -s tests -v`.
- Result: **98 tests run in 18.369 s — OK, zero skips**. This preserves all 89 baseline tests and adds 9 GUI loader/HTTP/independent-numerical tests.
- The genuine loader passed all five structures, 550 points, QC pass, pinned lengths and independent arc-length, radius-statistics, bottleneck and symmetric Hausdorff recomputation (`1e-12` tolerance).
- Browser checks already passed for exact synthetic Plotly arrays, table values, all actual Mol* centerline/marker coordinates and aligned-protein first atoms. Standard PDB visualization transport is explicitly bounded at 0.00050001 Å; exported JSON remains full precision.
- Full browser interaction and genuine-scene verification remains in progress. Launch and control documentation is now in `docs/GUI.md`.

## Final verification evidence

- **Python:** self-contained run: **98 tests in 16.800 s, OK, 37 intentional external-fixture skips**. Authorized genuine-fixture run: **98 tests in 18.369 s, OK, zero skips**. All 89 baseline tests are preserved; 9 GUI tests were added. Complete logs are in `docs/evidence/07A_python_tests.txt`.
- **Real browser:** Chromium `161.0.8219.4`, **74 checks passed**, zero JavaScript/WebGL errors. The audit starts the actual loopback application and exercises synthetic and genuine loading, table/explorer/Plotly/heatmap selection, a real Mol* canvas pick, visibility, sorting, focus/reset, provenance/help, loading and actionable errors.
- **Independent numerical agreement:** zero observed error for geometric arc lengths, centerline lengths, radius statistics, configured bottlenecks and symmetric Hausdorff distances at the required `1e-12` tolerance; exact Plotly arrays, heatmap matrices and displayed table values also passed for both datasets.
- **Coordinate agreement:** all 559 synthetic + genuine centerlines and all bottleneck markers passed actual Mol* coordinate extraction within `0.00050001 Å` (standard PDB visualization transport only). Every aligned protein coordinate multiset matched its source PDB at source precision for two synthetic and five genuine structures. Full-precision JSON remains unchanged.
- **Scientific core:** zero diff under `tunnelome_core/`; no scientific metric, transformation or unit semantics was changed. Restricted genuine fixtures and the genuine screenshot were not staged for GitHub.

## Reproducible local launch

From the private repository root on the working branch:

```bash
python3 -m tunnelome_gui --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000/
```

The original synthetic example loads by default with no Node.js, npm, CDN or internet dependency. For an authorized, verified Task 06 extraction:

```bash
python3 -m tunnelome_gui \
  --cyp3a4-root /path/to/authorized_fixtures \
  --port 8000
```

See `docs/GUI.md` for all controls, unit contracts, test-only Playwright installation and the exact browser-audit command. Stop the server with `Ctrl+C`. Task 07B packaging/distribution was not started.

## Drive artifacts — independently read back byte-identically

| Artifact | Drive file ID | SHA256 |
|---|---|---|
| `07A_workbench_synthetic.png` | `10HGFBREdYd2l6-ETKPEgEoU35s39ItIE` | `0654d608331b9a9d2cd399b916ff522ea47f992fa7b5d39ff647470cc56eaa42` |
| `07A_provenance_synthetic.png` | `166EuMqKUsVImW-DZXH3JLrMGfNel5UmU` | `1069ce875cdda1c88511ef6e267ae04f3ff5b78d7002e7b8f7865ede59a6a3ec` |
| `07A_workbench_CYP3A4.png` | `1pi6q_9LRPVWtjy5BSajFfxYVP7lyAPdi` | `6485c618509621aa427180b8494756506f07fb7d85b1201f4ac9a1578685bd2d` |
| `07A_browser_results.json` | `16mmLk7-9rFJKyU4JLGi9krVOjciKsaYp` | `38fd351c7b4688f5775f8f200ba923a11ecd296ae680fbbbdcf818d5d051f19a` |
| `07A_python_tests.txt` | `1GvKRsdUOEJyum3jIo3RnnemxqywmogIb` | `6167f77638cc7e7298a72de812fc99be371c4dbfa726f428cfc168ec4565b220` |

Direct links use `https://drive.google.com/file/d/<ID>/view`. Synthetic screenshots and complete numerical logs are also versioned under `docs/assets/` and `docs/evidence/`; the genuine screenshot remains Drive-only.

## Delivery boundary

The working branch contains the complete demonstrator, vendored MIT-licensed Mol* 4.18.0 and Plotly.js 2.35.3 distributions, source documentation, synthetic screenshots and test evidence. The repository remains PRIVATE and no release tag, public deployment, collaborator invitation, packaging, or unrelated functionality was created. Geometric similarity is not biological equivalence; source-unit radii/distances are not silently converted or interpreted as angstroms.
