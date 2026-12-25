# Interactive Scientific GUI — Task 07A

![Verified synthetic Tunnelome Workbench interface](assets/07A_workbench_synthetic.png)

Additional delivery evidence: [synthetic provenance screenshot](assets/07A_provenance_synthetic.png), [complete browser audit](evidence/07A_browser_results.json), and [complete Python test logs](evidence/07A_python_tests.txt). The genuine CYP3A4 interface screenshot is retained in the authorized Drive Task 07A report rather than committed with source assets.

## Requirements and local launch

- Python 3.11 or newer.
- A current WebGL-capable browser (Chromium is used by the automated audit).
- No Node.js, npm, Python runtime dependency, CDN, or internet connection is required after checkout. Mol* 4.18.0 and Plotly.js 2.35.3 are vendored with their MIT licenses.

From the repository root:

```bash
python3 -m tunnelome_gui --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/**. Add `--open-browser` to request automatic browser opening. In the distributed package (or from this repository root) the same launch is available through `Start_Tunnelome_Workbench.bat` on Windows and `./start_tunnelome_workbench.sh` on Linux. Stop with `Ctrl+C`. The server accepts only `127.0.0.1` or `localhost`; it does not expose genuine data on a network interface or upload datasets.

The original, non-biological **Synthetic benchmark (9SY1/9SY2)** loads by default and is fully self-contained.

## Authorized local CYP3A4 data

Genuine structures, MOLE/OverProt/MapSci outputs, manifests, and derived comparative files are not committed. Configure an extracted, verified Task 06 package as described in [EXTERNAL_FIXTURES.md](EXTERNAL_FIXTURES.md), then run:

```bash
python3 -m tunnelome_gui \
  --cyp3a4-root /tmp/tunnelome_external_fixtures \
  --port 8000
```

Alternatively set `TUNNELOME_EXTERNAL_FIXTURES_DIR` to the same root. While genuine data is not configured, the selector shows `— setup required`, the sidebar displays a hint naming `--cyp3a4-root`, and the **?** Help dialog lists the exact Windows (`Start_Tunnelome_Workbench.bat --cyp3a4-root C:\path\to\extracted_Task06_package`) and Linux commands. Select **CYP3A4 comparative ensemble** and choose **Load dataset**. The application invokes the unchanged validated ensemble/comparative core, verifies comparative schema 1.1, member identity, shared alignment reference, final aligned-structure path/size/SHA256, and finite matrix values before creating the scene. A rejected load shows an actionable, path-sanitized error (including the affected relative file and expected/actual SHA-256 where applicable) and never substitutes partial or different data.

Dataset operations (load, reload, apply tolerance, open prepared dataset) run one at a time. While one is running, another request is rejected with a visible message and cannot change the selector, tolerances or displayed dataset; a failed load restores the selector to the dataset that is actually displayed. Choosing a different entry in the selector does not load it: the button then reads **Load selected dataset**. Export links are blocked while an operation is running and whenever they would refer to a different dataset or tolerance than the one on screen.

## Workbench controls

| Control | Behavior |
|---|---|
| Tunnel row/name | Selects the tunnel in the explorer, metrics table, radius plot, heatmap, and 3D scene. |
| Eye button / Hide all | Independently controls each tunnel's centerline, bottleneck marker, and radius traces; Show all restores them. |
| Aligned structures | Shows/hides final aligned molecular structures. |
| Tunnel centerlines | Shows/hides all centerlines without changing tunnel selection. |
| Bottleneck markers | Shows/hides configured bottleneck markers. |
| Reset camera / Focus selected | Reset camera restores a deterministic fitted whole-scene snapshot (recomputed on every dataset load; works after arbitrary rotation/zoom and Focus selected). Focus selected zooms to the selected centerline; focusing a hidden tunnel gives guidance. |
| Metrics headers | Sorts numerically or lexically; a second click reverses direction. |
| Radius trace/diamond | Selects a tunnel and identifies the exported point/bottleneck. |
| Heatmap cell | Shows the symmetric Hausdorff distance and tolerance coverage, and selects the column tunnel. |
| Mol* atom/centerline click | Selects the associated tunnel in all analytical views. |
| Scientific provenance | Shows member identity, frame/reference, transform direction, association/QC, relative source paths, and full SHA256 records. |

Aligned superposition is enforced. The GUI does not apply a new transformation or offer a raw/aligned coordinate mix.

## Scientific annotations and rendering boundary

| Quantity | Unit / interpretation |
|---|---|
| Raw and aligned Cartesian coordinates, geometric arc length, centerline length | ångström (Å) |
| Pairwise symmetric vertex-Hausdorff centerline distance and absolute tolerance | ångström (Å) |
| Stored MOLE distance, omit-start, radius, bottleneck radius, radius statistics | **unverified source units**, preserved verbatim |
| Relative tolerance | dimensionless; nonzero scaling remains caveated by the core contract |

Centerlines and single-point bottleneck markers are transported to Mol* as standard PDB records with 0.001 Å fixed-column coordinate precision. This is explicitly a **visualization transport**, not a conversion or modification of the comparative export. Plots, tables, provenance, and numerical tests retain the full exported JSON values. Browser tests extract actual Mol* coordinates and require agreement within 0.00050001 Å, while independently recomputed scientific values must agree within `1e-12`.

**Geometric similarity is not biological equivalence.** The viewer performs no tunnel detection, alignment, profile resampling, clustering, consensus inference, statistical inference, or unit conversion.

## Validation

Preserve and run the complete standard-library suite:

```bash
python3 -m unittest discover -s tests -v

TUNNELOME_EXTERNAL_FIXTURES_DIR=/tmp/tunnelome_external_fixtures \
  python3 -m unittest discover -s tests -v
```

The optional real-browser audit requires Playwright only in a separate test environment:

```bash
python3 -m venv /tmp/tunnelome-gui-test
/tmp/tunnelome-gui-test/bin/pip install playwright==1.66.1
/tmp/tunnelome-gui-test/bin/playwright install chromium

/tmp/tunnelome-gui-test/bin/python tests/browser_gui.py \
  --cyp3a4-root /tmp/tunnelome_external_fixtures \
  --output-dir /tmp/tunnelome07_evidence
```

Omit `--cyp3a4-root` for a self-contained synthetic run, including the unconfigured-genuine error path. The audit starts its own loopback server, exercises actual controls, independently recomputes core metrics, compares exact Plotly arrays, extracts Mol* coordinates, and writes `07A_browser_results.json` plus real interface screenshots. Failures retain `07A_failure.png` and a traceback. Browser dependencies are test-only and are not application runtime requirements.

For the downloadable Task 07B demonstrator (launchers, bundled Windows runtime, verified archive), see [INSTALL.md](INSTALL.md), [QUICKSTART.md](QUICKSTART.md) and [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Task 09B-1 scalable workbench controls

![Task 09B-1 synthetic workbench with search, filters, tolerance, exports and QC](assets/09B1_workbench_synthetic.png)

Fresh evidence: [synthetic provenance](assets/09B1_provenance_synthetic.png) and
[synthetic Dataset QC dialog](assets/09B1_qc_synthetic.png).

- **Deduplicated and lazy aligned structures.** The dataset JSON now lists each identical aligned protein representation once (`structure_id`, PDB IDs, chains, domains, associated tunnel IDs, path, SHA-256) without embedding PDB text. Structures are fetched on demand from `/api/datasets/<id>/structures/<structure_id>` and loaded once in Mol*, preserving tunnel associations. The 98-tunnel attested benchmark has 98 members and 11 unique aligned structures, so only 11 protein loads are performed.
- **Unambiguous identifiers.** Tunnel labels use structure, chain, domain and tunnel tokens (for example `1TQN·A·D01·T1`); selection and provenance dialogs show the explicit PDB ID, chain, domain ID, tunnel number and member/tunnel ID. Heatmap axis labels are unique per tunnel and hover text includes both tunnel IDs.
- **Search, filters and visibility.** The explorer provides text search across structure/chain/domain/tunnel/association/QC, structure/association/QC filters, per-tunnel visibility toggles, Hide all/Show all, and Show filtered/Hide filtered.
- **Configurable comparison tolerance.** Absolute tolerance (Å, default 2.0) and dimensionless relative tolerance (default 0.0) can be applied from the sidebar. The request is validated and passed to the unchanged core `build_comparative_analysis`; distances remain unchanged and only tolerance-dependent equivalence fields update. Nonzero relative tolerance keeps its source-unit caveat.
- **Deterministic exports and QC.** The Exports & QC panel links the byte-identical schema 1.1 `comparative_analysis.json` and five CSV documents from the existing core exporter for the active tolerance. The Dataset QC button shows global QC, cross-member status, association counts, structure deduplication, tolerance/bottleneck configuration, member statuses and warnings.

All scientific algorithms and QC acceptance rules are unchanged. Task 09B-1 benchmark fixtures that use relaxed cross-member QC (3.0 Å for the 11- and 98-tunnel benchmarks) are explicitly labelled benchmark-only; verified and attested association statuses are preserved from the core.

## Task 09B-3 integrated workbench: prepared datasets, mmCIF and explicit provenance

- **Open prepared datasets without CLI configuration.** The header now has an **Open prepared dataset…** button. Enter the absolute folder of a relocatable dataset bundle (`tunnelome_core.dataset_bundle`, see [DATASET_BUNDLES.md](DATASET_BUNDLES.md)) and choose **Open dataset**. The loopback server verifies the bundle (`POST /api/datasets/open`, JSON content type, same-origin only), registers it in the dataset selector and loads it through the unchanged strict core. The optional `--datasets-dir` flag pre-lists bundles placed in a folder at startup. Bundles contain only relative SHA256-pinned paths (no developer-specific absolute paths) and are re-verified on load.
- **PDB and mmCIF rendering in Mol\*.** Each unique aligned structure carries a validated `format` (`pdb` or `mmcif`). `.cif`/`.mmcif` sources are validated by the fail-closed `tunnelome_core.mmcif` `_atom_site` reader and parsed by Mol\* with its `mmcif` parser; PDB structures keep the `pdb` parser. Both render in the shared reference frame with the tunnel–structure associations unchanged. (Centerlines/bottleneck markers remain standard PDB visualization transport.)
- **Classification labels and chain identity.** Attested external classification labels (e.g. channel_sorter `s`, `NO`, `e`, `b`) are shown as chips in the explorer, as a **Labels** column in the tunnel metrics table, in the synchronized selection panel and in the provenance/QC dialogs (with pinned source path, SHA256 and the "attested, not biologically verified" note). An **All labels / Labeled / Unlabeled / `<label>`** filter is available. Cross-chain members show their declared **MOLE subset chain** (`mole_structure_chain_id`).
- **QC and provenance.** The Dataset QC dialog adds classification counts, the number of cross-chain declared subsets, structure formats, bundle metadata (bundle id, manifest SHA256, file count, strict import validation status), and the selection-specific atom tolerance basis + selection digest recorded by the adapter. The provenance dialog shows classification label evidence and the cross-chain transform-coverage policy.
- **Scientific rules unchanged.** Default QC thresholds, source units, comparison algorithms and deterministic schema 1.1 exports are unchanged; GUI exports remain byte-identical to the unchanged core exporter.

## Task 10-PC-C original physicochemistry workspace

Open a PC-extended prepared dataset with **Open prepared dataset…**. The lower **Physicochemical profiles & molecular context** workspace provides:

- separate **Original MOLE summary (`Tunnel.Properties`)**, **layer-weighted (`LayerWeightedProperties`)**, individual-layer and named-scalar views, with raw source lexemes, semantic unit IDs, source-lexeme precision and explicit missing reasons;
- property selection, disjoint source-distance layer intervals, half-open boundary/terminal rules, zero-length markers, MOLE bottleneck-layer flags, distinct Workbench bottleneck points, residue tokens/roles and stable tunnel/layer/point identities;
- synchronized layer-table, Plotly and Mol* centerline-point selection, plus optional original-summary or layer-weighted property colouring with property-specific legends and grey unavailable values (never zero);
- full four-axis provenance and deterministic `physicochemistry_source.json`, summary/layer/scalar CSV downloads. The six geometry export routes are unchanged; Task 14A adds MOLE-chain identity/cross-chain fields and `not_assessed` semantics without changing geometry algorithms.

MOLE `Distance`, `StartDistance` and `EndDistance` always use `_source_units` and determine layer ownership. Cartesian geometric arc length in ångströms is a separate display field and never controls mapping. Missing, gap, head and tail values are not interpolated, extrapolated, snapped or replaced by zero. GPCR raw default-zero point Charge is inspectable only as provenance; analytical values remain null with `empty_charge_source_default_zero` and cannot be selected as a colour scale. Valid summary/layer Charge is not masked and is not electrostatic potential.

Source-value and aligned-geometry eligibility remain independent. No aligned comparative property statistics, biological inference, unit conversion, new MOLE calculation or Task D analysis is performed.

### Lazy API and integrity

Routes below `/api/datasets/<dataset_id>/physicochemistry` are:

```text
/<member_id>/summary
/<member_id>/layers?property=Hydropathy&start=0&limit=500
/<member_id>/scalar-fields/mole:Charge?view=analytical&start=0&limit=5000
/exports/<filename>
```

Layer responses are capped at 2,000 rows and scalar responses at 10,000 points. Unknown members/properties/fields and invalid ranges fail closed. Every bundle request checks a complete-inventory metadata generation. A stable generation may reuse the bounded verification result; any added, removed, replaced, mode-changed or ordinarily content-mutated file forces full SHA256 verification. Generation is also compared before and after full verification to reject concurrent writes, and relocation creates a new cache identity. Same-size writes with restored mtime are detected through change metadata. Lazy payload materialization rechecks pinned SHA256 before caching. Thread-safe byte-accounted LRU caches default to four PC datasets, 256 MiB total, 128 MiB per dataset and 16 MiB per series; geometry uses a separate eight-entry/256 MiB bound and verification metadata uses an eight-entry/16 MiB bound. Oversized objects bypass the cache. Five tolerance variants reuse the same verified PC generation and do not refetch layer/profile data in the browser.

### Acceptance utilities

The self-contained GUI/API/cache regressions are in `tests/test_physicochemistry_gui.py`. Genuine sequential API and browser harnesses are `tests/physicochemistry_api_acceptance.py` and `tests/browser_physicochemistry.py`; they accept explicit authorized bundle paths and an output directory. Browser execution requires Playwright only in an isolated test environment, runs CYP3A4 then bounded representative GPCR sequentially, checks at least 4096 MiB available before each launch, and records an explicit blocked result instead of launching when memory is insufficient. No full 112/489 preparation suite is needed for Task C acceptance.
