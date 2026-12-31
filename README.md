# Tunnelome Workbench

**Interactive exploration, comparative geometry, and original-value physicochemical inspection of protein tunnel ensembles across structurally aligned conformations.**

![Version](https://img.shields.io/badge/candidate-v0.1.0--beta.6-0f766e)
![Platform](https://img.shields.io/badge/platform-Windows%20x64-1e3a5f)
![Access](https://img.shields.io/badge/access-Public%20Beta%20Preview-475569)
![Runtime](https://img.shields.io/badge/runtime-Local%20Offline%20%C2%B7%20Python%203.11%2B%20stdlib-334155)
![Schema](https://img.shields.io/badge/comparative%20schema-1.1-0f766e)

**Tunnelome Workbench** is a standalone scientific desktop application and standard-library Python suite designed for structural biologists, computational chemists, and molecular modelling researchers who need to compare protein tunnels across aligned structural ensembles with strict coordinate-frame provenance and reproducible exports. It combines interactive 3D molecular visualization (**Mol\***), synchronized comparative analytics (**Plotly**), original-value **MOLE** physicochemistry inspection, SHA256-pinned dataset verification, and deterministic JSON/CSV output — operating entirely locally and offline on `127.0.0.1` without uploading data.

> **Current Candidate:** **Tunnelome Workbench `v0.1.0-beta.6` (Release Candidate — not yet publicly released).** Last published public pre-release: **[`v0.1.0-beta.5`](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5)** (Windows x64 per-user installer; no Ubuntu `beta.5`/`beta.6` package exists). The source code is publicly accessible, but no general open-source license has yet been granted (see [Licence](#licence-status)).

![Tunnelome Workbench v0.1.0-beta.5 full workspace showing aligned synthetic protein structures, nine colour-coded tunnel centerlines, sortable metrics table, radius profiles, and pairwise Hausdorff distance heatmap](docs/images/readme/hero-workbench.png)
*Figure 1 — Tunnelome Workbench `v0.1.0-beta.5` (installed Windows application) displaying **SYNTHETIC Demo A – Tunnel geometry** (4 aligned synthetic structures, 9 independently verified tunnels, 202 profile points, 36 pairs). Synchronized views link the Explorer sidebar, Mol\* 3D molecular superposition, sortable Tunnel metrics table, Radius along centerline profile, pairwise symmetric vertex-Hausdorff distance matrix, and Deterministic Outputs panel. Synthetic demonstration data only; not experimentally derived biological structures.*

---

## Table of Contents

- [Scientific Motivation](#scientific-motivation)
- [What Tunnelome Workbench Does](#what-tunnelome-workbench-does)
- [Key Features](#key-features)
- [Interactive Application Gallery](#interactive-application-gallery)
  - [1. Molecular Exploration](#1-molecular-exploration)
  - [2. Comparative Geometry](#2-comparative-geometry)
  - [3. Physicochemical Analysis](#3-physicochemical-analysis)
  - [4. Layer and Residue Inspection](#4-layer-and-residue-inspection)
  - [5. Provenance and Quality Control](#5-provenance-and-quality-control)
  - [6. Dataset Management and Export](#6-dataset-management-and-export)
- [Typical Scientific Workflow](#typical-scientific-workflow)
- [Comparative Geometry](#comparative-geometry)
- [Physicochemistry](#physicochemistry)
- [Provenance and Scientific Quality Control](#provenance-and-scientific-quality-control)
- [Installation and System Requirements](#installation-and-system-requirements)
- [Quick Start (5-Minute Walkthrough)](#quick-start-5-minute-walkthrough)
- [Supported Datasets and Input Formats](#supported-datasets-and-input-formats)
- [Scientific Output and Export Formats](#scientific-output-and-export-formats)
- [Scientific Validation and Verification](#scientific-validation-and-verification)
- [Performance and Scalability](#performance-and-scalability)
- [Software Architecture](#software-architecture)
- [Running from Source](#running-from-source)
- [Reproducibility](#reproducibility)
- [Documentation Index](#documentation-index)
- [Scientific Scope and Limitations](#scientific-scope-and-limitations)
- [Project Status, Roadmap and Feedback](#project-status-roadmap-and-feedback)
- [Citation, Acknowledgements and Licence](#citation-acknowledgements-and-licence)

---

## Scientific Motivation

Access and egress tunnels connect buried active sites and orthosteric binding pockets to the bulk solvent or membrane environment in many pharmacologically and catalytically important proteins, including cytochrome P450 monooxygenases, G protein-coupled receptors (GPCRs), hydrolases, and transporters. Understanding how tunnel pathways vary across conformational ensembles is central to studying:

- **Substrate access and product release pathways** across ligand-bound, apo, and mutant crystal or cryo-EM structures.
- **Ligand accessibility and bottleneck geometry** across multiple structures of a protein family.
- **Conformational variation** of shared versus divergent spatial pathways after structural superposition.
- **Physicochemical microenvironments** (hydropathy, hydrophobicity, polarity, formal charge sums, and lining residues) along tunnel profiles.
- **Reproducible comparative structural analysis**, where source files, coordinate transformations, missing values, and unit semantics must remain traceable rather than silently altered.

Tunnelome Workbench addresses the analytical, provenance, and visualization gap between upstream tunnel-detection / structural-alignment pipelines (such as MOLE, OverProt, and MapSci) and rigorous comparative ensemble inspection. It focuses strictly on **read-only comparative analysis, verification, visualization, and export of prepared tunnel ensembles**; it does not claim *de novo* tunnel detection, automated biological pathway classification, or kinetic/thermodynamic prediction.

---

## What Tunnelome Workbench Does

Tunnelome Workbench operates downstream of external tunnel-calculation and structural-superposition tools:

1. **Consumes prepared tunnel ensembles** derived from MOLE-format tunnel profiles (and optional MOLE `2.5.24.6.8` XML/JSON physicochemistry exports), PDB or mmCIF structures, and OverProt/MapSci alignment metadata packaged into SHA256-pinned manifests or relocatable dataset bundles.
2. **Validates coordinate frames and provenance fail-closed**, verifying file checksums, proper rigid-body OverProt transformations, shared alignment reference identity, and tunnel–structure association evidence before displaying any geometry.
3. **Computes reproducible comparative geometry** (Cartesian centerline lengths, geometric arc lengths, configured bottlenecks, descriptive radius statistics, and pairwise symmetric vertex-Hausdorff centerline distances and tolerance matrices) without mutating or converting unverified upstream MOLE units.
4. **Presents synchronized 3D and 2D interactive views** locally in the browser using vendored Mol\* (`4.18.0`) and Plotly.js (`2.35.3`), including an original-value physicochemistry workspace with property-based 3D tunnel colouring and layer/residue inspection.
5. **Exports byte-deterministic CSV and JSON datasets** (six comparative geometry files plus four original-value physicochemistry files for PC-extended bundles) suitable for downstream analysis in Python, R, or spreadsheets.

Tunnelome Workbench **does not** execute MOLE, OverProt, or CAVER, detect tunnels from raw PDB/mmCIF files, resample profiles, cluster pathways, infer consensus tunnels, or perform statistical hypothesis testing.

---

## Key Features

| Area | Implemented Capabilities (`v0.1.0-beta.6` candidate) |
| --- | --- |
| **3D Molecular Visualization** | Interactive offline Mol\* (`4.18.0`) viewer; deduplicated lazy loading of aligned **PDB and mmCIF** protein structures; colour-coded tunnel centerlines and bottleneck markers; enforced shared-frame superposition (`LOCKED`); direct 3D picking synchronized with tables and plots; `Reset camera` fitted scene snapshots and `Focus selected`. |
| **Ensemble Explorer & Filtering** | Multi-structure ensemble browser with unambiguous identifiers (`PDB·Chain·Domain·Tunnel`); live search across structure, chain, domain, tunnel, association, and QC; filters by structure, association status (`Verified` / `Attested`), QC (`Pass` / `Warnings`), and attested external classification labels; per-tunnel eye toggles plus `Hide all`, `Show filtered`, and `Hide filtered`. |
| **Comparative Geometry** | Cartesian geometric arc length and centerline length (`Å`); preserved stored MOLE distance and radii (`_source_units`); configurable bottleneck calculation (`omit_start`, inclusive/exclusive boundary); interactive Plotly radius profiles (`⤢` expandable); pairwise symmetric vertex-Hausdorff centerline distance matrix (`Å`, `⤢` expandable); configurable `Absolute (Å)` and dimensionless `Relative` tolerance controls for pairwise equivalence matrices. |
| **Original-Value Physicochemistry** | Strict MOLE `2.5.24.6.8` interoperability across 11 source properties; separate **Original MOLE summary (`Tunnel.Properties`)**, **MOLE layer-weighted (`LayerWeightedProperties`)**, individual-layer, and named-scalar namespaces; authoritative raw decimal lexemes and precision preservation; disjoint `[start, end)` Decimal layer mapping; interactive source-distance step profiles; zero-length bottleneck markers; lining residue inspection; property-based 3D Mol\* tunnel colouring (`summary` or `layer_weighted`); explicit missing-value reasons (unavailable values displayed as grey, never silently zero). |
| **Provenance & Quality Control** | Fail-closed SHA256 verification of manifests, structures, transforms, and relocatable dataset bundles (`bundle.json` + relative POSIX paths); explicit `FrameIdentity` (`structure` vs `reference`); proper rigid-body OverProt transform verification (`q = R·p + t`, `det = +1`); explicit distinction between `independently_verified` and `curated_attested` associations; non-fatal structural QC diagnostics (`Dataset QC` and `View scientific provenance` dialogs). |
| **Exports & Standalone Desktop App** | Six deterministic Schema `1.1` geometry exports (`JSON` + 5 `CSV`s) and four deterministic original-value physicochemistry exports (`JSON` + 3 `CSV`s); standalone Windows x64 per-user installer with bundled Python `3.11.7` runtime (zero external Python/Node/Conda needed); loopback-only local server (`127.0.0.1:8000`); version-aware desktop launcher (`Open in Browser` / `Stop & Exit`) with authenticated token-redacted shutdown; native **Browse…** folder chooser; five bundled synthetic demonstration datasets. |

---

## Interactive Application Gallery

All screenshots below are **authentic, unedited captures** of the installed Windows **Tunnelome Workbench `v0.1.0-beta.5`** application rendered in Microsoft Edge (hardware WebGL, `1920 × 1080` viewport, lossless PNG optimization only). Every figure uses **authorized bundled synthetic demonstration datasets**; no genuine biological datasets (CYP3A4, 7KVH, or GPCR47) are depicted.

### 1. Molecular Exploration

![Close-up of the Mol* 3D molecular superposition viewport on SYNTHETIC Demo A](docs/images/readme/molecular-explorer.png)
*Figure 2 — Close-up of the Mol\* 3D molecular superposition panel (**SYNTHETIC Demo A – Tunnel geometry**). Four aligned synthetic helical structures are rendered together in the locked shared reference frame alongside nine colour-coded tunnel centerlines and orange bottleneck markers, with active tunnel badge `SYA1·A·D01·T1` synchronized across all analytical panels.*

### 2. Comparative Geometry

![Comparative geometry workspace showing 3D superposition, tunnel metrics table, radius profiles, and Hausdorff matrix](docs/images/readme/comparative-geometry.png)
*Figure 3 — Comparative geometry workspace (**SYNTHETIC Demo A – Tunnel geometry**). Aligned 3D tunnel trajectories are displayed directly above the sortable **Tunnel metrics** table (`Length (Å)`, `Bottleneck radius (source units)`, `At arc length (Å)`, `Points`, `QC`, `Labels`) and beside the synchronized **Radius along centerline** plot and **Centerline distance** matrix.*

![Expanded pairwise symmetric vertex-Hausdorff centerline distance heatmap](docs/images/readme/hausdorff-matrix.png)
*Figure 4 — Expanded **Centerline distance** heatmap (**SYNTHETIC Demo A – Tunnel geometry**, `9 × 9` symmetric vertex-Hausdorff matrix in ångströms). Selecting any cell highlights the row/column pair and populates the exact readout below (`sya2_A_01_tunnel_1 ↔ sya2_A_01_tunnel_2: 14.982950 Å · not covered at 2.00 Å`), accompanied by the explicit caveat `Geometric similarity ≠ biological equivalence`.*

### 3. Physicochemical Analysis

![Complete Original Physicochemistry workspace showing layer-weighted and summary namespaces, Hydropathy profile, residue card, layer table, and PC exports](docs/images/readme/physicochemistry-workspace.png)
*Figure 5 — **Original Physicochemistry · Source Level** workspace (**SYNTHETIC Demo B – Physicochemistry**, tunnel `SYB1·A·D01·T1`, property `Hydropathy — Kyte–Doolittle hydropathy index`). Left cards keep `LayerWeightedProperties` and unweighted `Tunnel.Properties` strictly separate (marking unexported weighted Charge/count fields `Unavailable · not_exported`); the central Plotly chart plots disjoint `[start, end)` source-distance intervals without smoothing or interpolation, showing the zero-length MOLE bottleneck marker (`◆`) and Workbench bottleneck line (orange dash-dot); the right card displays the selected layer's stable ID, raw lexeme, precision, source flags, mapped point indices, and lining residues (`ILE 105 A`, `LEU 305 A`, `PHE 505 A`).*

![Full workbench showing Mol* 3D tunnels coloured by MOLE layer-weighted Hydropathy](docs/images/readme/property-colouring.png)
*Figure 6 — Property-based molecular colouring (**SYNTHETIC Demo B – Physicochemistry**). Switching **Mol\* colour** to `Layer-weighted property` colours all six tunnels across the two aligned synthetic structures using the Kyte–Doolittle `Hydropathy` scale (`range -3.5 to 2.37`), synchronizing the property colours across the 3D Mol\* scene, Explorer list, Metrics table swatches, Radius profile traces, and Heatmap highlights.*

### 4. Layer and Residue Inspection

![Individual MOLE layers table highlighting a zero-length MOLE bottleneck layer and deterministic PC export buttons](docs/images/readme/layer-residue-inspection.png)
*Figure 7 — **Individual MOLE layers** table and deterministic physicochemistry export bar (**SYNTHETIC Demo B – Physicochemistry**, `SYB1·A·D01·T1`). Layer `3` (`[10.00000, 10.00000]` source units, raw Hydropathy `4.17`, `3` residues, `0` mapped interval points) is explicitly preserved as a selectable `MOLE bottleneck · zero length` marker without distorting adjacent positive-length layer intervals. Bottom-right buttons export `PC source.json`, `PC summary.csv`, `PC layers.csv`, and `PC scalars.csv`.*

![Missing-value handling on SYNTHETIC Demo C2 showing explicit missing reasons and unmapped tail points](docs/images/readme/missing-value-handling.png)
*Figure 8 — Explicit missing-value and tail-point semantics (**SYNTHETIC Demo C2 – Missing values**, `SYC4·A·D00·T1`, property `Charge`). Layer-weighted Charge/Ionizable/NumPositives/NumNegatives are explicitly labelled `Unavailable · not_exported`; analytical point Charge displays `null · empty_charge_source_default_zero · display disabled` while preserving valid summary/layer Charge (`0`); and two points beyond the terminal layer (`12.0` source units) appear explicitly as `Unmapped / tail` triangles (`2 tail points`) without extrapolation.*

### 5. Provenance and Quality Control

![Dataset QC and provenance dialog on SYNTHETIC Demo C1 showing association counts, classification labels, alignment frame SHA256, and deduplicated structures](docs/images/readme/provenance-qc.png)
*Figure 9 — **Dataset QC & provenance** dialog (**SYNTHETIC Demo C1 – Association and geometry**). Displays ensemble QC status (`warnings · ensemble warnings · cross-member pass`), explicit association counts (`2 independently verified · 4 curated attested`), attested external classification labels (`5/6 labelled · demo_axial_exit: 4, demo_side_exit: 1 · attested external labels, not biologically verified`), shared OverProt/MapSci alignment reference SHA256, selection-specific atom tolerance basis and digest, bundle metadata, and full SHA256 hashes of every deduplicated mmCIF structure.*

### 6. Dataset Management and Export

![Open prepared dataset modal dialog showing native Browse folder chooser and SHA256 bundle requirements](docs/images/readme/dataset-selection.png)
*Figure 10 — **Open prepared dataset** dialog with the native Windows **Browse…** folder chooser. Relocatable prepared bundles (`bundle.json` + `manifest.json` with relative SHA256-pinned paths) are re-verified before loading; cancelling **Browse…** leaves the active dataset unchanged.*

![Deterministic Outputs Exports & QC panel alongside Synchronized Selection details](docs/images/readme/scientific-exports.png)
*Figure 11 — **Deterministic Outputs (Exports & QC)** and **Synchronized Selection** cards (**SYNTHETIC Demo B – Physicochemistry**). Direct download links expose all six Schema `1.1` comparative geometry documents (`JSON`, `metrics CSV`, `profiles CSV`, `pairs CSV`, `distance CSV`, `equivalence CSV`) bound to the active dataset and tolerance, alongside `Dataset QC` and synchronized member identity details.*

---

## Typical Scientific Workflow

```mermaid
flowchart LR
    A["External Upstream Runs<br/>(MOLE profiles / XML / JSON,<br/>OverProt rotations, MapSci)"] --> B["Prepare & Pin<br/>(tunnelome-import-prepare /<br/>physicochemistry_cli)"]
    B --> C["Create Relocatable Bundle<br/>(tunnelome-dataset-bundle create<br/>relative SHA256 paths)"]
    C --> D["Open in Tunnelome Workbench<br/>(Open prepared dataset -> Browse...)"]
    D --> E["Fail-Closed Core Verification<br/>(SHA256, frame, rigid transform, QC)"]
    E --> F["Interactive Exploration<br/>(Mol* 3D, Radius Profiles,<br/>Hausdorff Matrix, Physicochemistry)"]
    F --> G["Deterministic Exports<br/>(6 Geometry + 4 PC JSON/CSV<br/>for Python / R / Spreadsheets)"]
```

1. **Generate tunnel profiles externally** using a supported MOLE workflow (e.g., MOLE `2.5.24.6.8` profiles and optional XML/JSON physicochemistry outputs) and align protein structures using OverProt/MapSci.
2. **Prepare a Schema `1.1` manifest** using `tunnelome-import-prepare` (and optional `tunnelome-physicochemistry` extension commands) to record SHA256 checksums, transformation tolerances, and association evidence.
3. **Package into a relocatable dataset bundle** with `tunnelome-dataset-bundle create` so all pinned files use relative POSIX paths inside a self-contained directory.
4. **Open the bundle in Tunnelome Workbench** via **Open prepared dataset… → Browse…** (no command-line flags required).
5. **Explore aligned structures and tunnels** in the Mol\* 3D scene using visibility toggles, search, structure/QC/association/label filters, `Focus selected`, and `Reset camera`.
6. **Compare geometric characteristics** in the sortable Tunnel metrics table, interactive radius profiles, and symmetric vertex-Hausdorff heatmap with configurable tolerances.
7. **Inspect original-value physicochemistry** (for PC-extended bundles): switch properties, compare `Tunnel.Properties` vs. `LayerWeightedProperties`, inspect individual layers and lining residues, and optionally colour 3D tunnels by property.
8. **Review QC and scientific provenance** via **Dataset QC** and **View scientific provenance** to confirm verified vs. attested status, warnings, alignment reference, and SHA256 hashes.
9. **Export reproducible CSV and JSON datasets** for downstream statistical analysis, scripting, or figure generation.

---

## Comparative Geometry

All comparative geometry outputs conform to **Comparative Schema `1.1`** (`tunnelome_core/comparative.py`).

### Implemented Quantities & Unit Discipline

Tunnelome Workbench enforces strict separation between verified Cartesian geometry and unverified upstream MOLE distance/radius units — **never performing implicit unit conversion**:

| Quantity Category | Unit / Suffix | Source & Semantics |
| --- | --- | --- |
| Cartesian coordinates (`raw_{x,y,z}`, `aligned_{x,y,z}`), `geometric_arc_length_angstrom`, `centerline_length_angstrom`, `bottleneck_arc_length_angstrom` | `_angstrom` (`Å`) | Verified Cartesian geometry computed directly from aligned 3D vertices. |
| Pairwise symmetric vertex-Hausdorff distance (`symmetric_hausdorff_distance_angstrom`), directional maxima (`max_nearest_{a_to_b,b_to_a}_angstrom`), `absolute_tolerance_angstrom` | `_angstrom` (`Å`) | Computed between aligned centerline vertex sets in the shared reference frame. |
| Stored MOLE along-profile distance (`stored_distance_source_units`), `omit_start_source_units`, `radius_source_units`, `bottleneck_radius_source_units`, descriptive radius statistics (`min`, `max`, `mean`, `median`, `population_std_dev`) | `_source_units` | Preserved verbatim from upstream MOLE outputs without conversion because upstream MOLE `Distnm`/radius unit conventions remain unresolved. |
| `relative_tolerance` | dimensionless (`default: 0.0`) | When nonzero, scales effective tolerance as $\varepsilon_{\text{eff}} = \varepsilon_{\text{abs}} + \varepsilon_{\text{rel}} \cdot \max(D_A, D_B, 1.0)$ where $D_A, D_B$ are maximum stored MOLE distances in unverified source units; nonzero scaling is explicitly caveated. |

### Bottleneck Identification

For each tunnel profile, the configured bottleneck is the minimum-radius point after omitting the start region defined by `omit_start` (default `1.0` source units) and `start_boundary` (`inclusive` or `exclusive`), cross-parameterized with both its `bottleneck_stored_distance_source_units` and its Cartesian `bottleneck_arc_length_angstrom`.

### Pairwise Vertex-Hausdorff Centerline Metric

Pairwise comparison uses the **symmetric vertex-set Hausdorff distance** (`criterion = "vertex_hausdorff_centerline"`, `radius_considered = false`) between two aligned finite 3D vertex sets $A = \{a_i\}$ and $B = \{b_j\}$ in the same declared reference frame:

$$d_H(A, B) = \max\!\left(\max_{a \in A}\min_{b \in B}\|a - b\|_2,\;\; \max_{b \in B}\min_{a \in A}\|b - a\|_2\right)$$

Two centerlines are marked geometrically covered/equivalent at effective tolerance $\varepsilon_{\text{eff}}$ iff $d_H(A, B) \le \varepsilon_{\text{eff}}$.

### Interpretation Boundaries

- **Metric vs. non-transitive threshold similarity:** $d_H(A, B)$ over non-empty finite vertex sets is a mathematical metric (satisfying symmetry and the triangle inequality), whereas **threshold-based similarity** ($A \sim_\varepsilon B \iff d_H(A, B) \le \varepsilon$) is **non-transitive** ($d_H(A, B) \le \varepsilon$ and $d_H(B, C) \le \varepsilon$ only implies $d_H(A, C) \le 2\varepsilon$).
- **Geometric similarity ≠ biological equivalence:** $d_H$ ignores tunnel **radius**, **direction** (start-to-end orientation), **path length**, and **path multiplicity**, depends on **vertex sampling density** and the **coordinate frame**, and makes no claim about ligand selectivity, catalysis, or transport mechanism. Exported pair records explicitly report `biological_equivalence = "not_assessed"`.
- **Not implemented:** continuous-curve Hausdorff distance, Fréchet distance, profile resampling, automated clustering, consensus pathway inference, and statistical hypothesis testing are not implemented.

---

## Physicochemistry

For PC-extended prepared bundles, Tunnelome Workbench provides strict **MOLE `2.5.24.6.8`** original-value interoperability (`tunnelome.mole_physicochemistry`, schema `1.0`, documented in [docs/PHYSICOCHEMISTRY.md](docs/PHYSICOCHEMISTRY.md)). No physicochemical property is recomputed by the GUI or silently unit-converted.

### Separate Namespaces

| Namespace | MOLE Source | Semantics |
| --- | --- | --- |
| **Original MOLE summary** | `Tunnel.Properties` (XML/JSON) | Unweighted source summary; source counts and layer-occurrence averages preserved verbatim. |
| **MOLE layer-weighted** | `LayerWeightedProperties` (and `tunnels.csv` continuous fields) | Layer-weighted continuous properties only. `Charge`, `Ionizable`, `NumPositives`, and `NumNegatives` are **never copied or averaged** here; they remain `null` with `missing_reason = "not_exported"`. |
| **Individual MOLE layers** | `Layers` | Per-layer `StartDistance` / `EndDistance` (`_source_units`), raw property lexemes, `LocalMinimum` and `Bottleneck` flags, and lining residue tokens. |
| **Named scalar fields** | Point-level `Charge` (`mole:Charge`) | Analytical point-level charge is separated from raw source inspection. On GPCR datasets where MOLE writes `0.0` with `Charges.Sources = []`, raw `"0.0"` is inspectable only as provenance, while analytical values are constant `null` with `empty_charge_source_default_zero` and colour scaling is disabled. On CYP datasets without point charge, analytical values carry `not_present`. |

### Supported Properties & Semantic Unit IDs

All 11 properties defined in `tunnelome_core/physicochemistry_model.py`:

| Property | Semantic Unit ID | `Tunnel.Properties` (Summary) | `LayerWeightedProperties` | Notes |
| --- | --- | :---: | :---: | --- |
| `Hydropathy` | `kyte_doolittle_hydropathy_index` | Supported | Supported | Kyte–Doolittle hydropathy scale (distinct from normalized Cid hydrophobicity). |
| `Hydrophobicity` | `cid_normalized_hydrophobicity_index` | Supported | Supported | Normalized Cid hydrophobicity index (distinct from Kyte–Doolittle hydropathy). |
| `LogP` | `chemicalize_fragment_logp` | Supported | Supported | Chemicalize fragment octanol–water partition coefficient. |
| `LogD` | `chemicalize_fragment_logd_ph7_4` | Supported | Supported | Chemicalize fragment distribution coefficient at pH 7.4. |
| `LogS` | `chemicalize_fragment_logs_log10_mol_l_ph7_4_unit_stripped` | Supported | Supported | Chemicalize solubility ($\log_{10}(\text{mol/L})$ at pH 7.4, source unit stripped). |
| `Polarity` | `zimmerman_residue_polarity_index` | Supported | Supported | Zimmerman residue polarity index. |
| `Mutability` | `jones_relative_mutability_index` | Supported | Supported | Jones relative mutability index. |
| `Charge` | `mole_formal_charge_table_sum` | Supported | `not_exported` | Formal-charge residue table sum — **not** an electrostatic potential calculation. |
| `Ionizable` | `mole_source_table_count` | Supported | `not_exported` | MOLE source-table ionizable-residue count. |
| `NumPositives` | `mole_source_table_count` | Supported | `not_exported` | MOLE source-table positive-residue count. |
| `NumNegatives` | `mole_source_table_count` | Supported | `not_exported` | MOLE source-table negative-residue count. |

### Exact Value Precision, Layer Mapping & Missingness

- **Authoritative raw lexemes (`SourceValue`):** Every numeric value stores its exact `raw` decimal string, correctly rounded IEEE-754 convenience `value` (integers remain integers; one-ULP mismatches reject), stable unit ID, source-lexeme decimal precision, and nullable `missing_reason`.
- **Valid zero vs. unavailable:** Genuine zeros reported by MOLE (e.g., summary `Charge = 0`) are preserved as `Available`. Unavailable values are never silently replaced by zero — they carry an explicit `missing_reason` from the closed vocabulary (`not_exported`, `not_present`, `not_embedded`, `empty_charge_source_default_zero`, `unmapped_tail`, `unmapped_head`, `unmapped_interval_gap`, `zero_length_no_interval`, etc.) and render in grey (`×`) on plots and in Mol\* property colouring.
- **Disjoint `[start, end)` Decimal layer mapping:** Layer intervals are mapped against MOLE `Distance` in `_source_units` (separate from Cartesian arc length in `Å`) using exact `Decimal` half-open `[start, end)` intervals with terminal inclusion at the end of the last positive-length layer. **Zero-length layers** (e.g., MOLE bottleneck layers where `StartDistance == EndDistance`) remain selectable markers (`◆`) and never own interval points or move the terminal endpoint; points beyond the last positive interval appear explicitly as `Unmapped / tail`.
- **Residue associations & 3D colouring:** Lining residue tokens preserve signed sequence numbers, case-sensitive chains, `Backbone` roles, and raw `FlowIndices`. Selecting **Mol\* colour** (`Original summary property` or `Layer-weighted property`) colours tunnel centerlines with property-specific scales and legends while showing unavailable values in grey.

---

## Provenance and Scientific Quality Control

Tunnelome Workbench enforces **fail-closed scientific integrity** throughout import and visualization:

- **SHA256-pinned manifests and bundles:** Every structure, MOLE profile, OverProt rotation JSON, MapSci alignment file, classification label source, and optional PC payload is pinned by SHA256 and byte size. Any missing file, path traversal, or hash mismatch rejects the dataset without displaying partial data.
- **Explicit coordinate-frame identity & rigid-body validation:** `FrameIdentity` distinguishes per-structure frames from shared alignment reference frames (`reference_id`). OverProt transforms (`q = R·p + t`) are validated for proper rotation (`det = +1`, orthogonality `<= 1e-6`), verified against original-to-aligned chain atoms, and checked for transformation invariants. Cross-chain members declare `mole_structure_chain_id` and validate rigid-transform coverage over that chain.
- **Verified vs. attested associations:**
  - `independently_verified`: tunnel–structure association and embedded geometry were independently verified against pinned MOLE run evidence (`complex.py` / run export).
  - `curated_attested`: association or external classification labels (e.g., `channel_sorter` labels) derive from SHA256-pinned curatorial metadata only; they are **never promoted** to `independently_verified` and are not biologically verified by the Workbench.
- **Non-fatal structural QC (`tunnelome_core/qc.py`):** Emits machine-readable warnings without altering or dropping source points: `nonpositive_radius` (`radius <= 0`), `negative_distance` (`distance < 0`), `nonmonotonic_distance`, `nonzero_initial_distance`, `duplicate_consecutive_points`, `zero_length_segment` (`<= 1e-12 Å`), and `distance_path_length_mismatch` (`|stored_distance - cumulative_geometric_length| > 0.01 Å`).
- **Scope of QC:** `QC pass` or `QC warnings` measures internal structural and numerical consistency of the loaded ensemble — it does **not** establish biological validity.

---

## Installation and System Requirements

### Windows x64 Pre-Release Installer (Recommended)

1. Download **`Tunnelome_Workbench_0.1.0-beta.5_Setup.exe`** (`14,851,231 bytes`) and its checksum sidecar from the public pre-release:
   **[v0.1.0-beta.5 — Public Beta Preview](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5)**
2. Verify the installer SHA256 in PowerShell before running:
   ```powershell
   (Get-FileHash .\Tunnelome_Workbench_0.1.0-beta.5_Setup.exe -Algorithm SHA256).Hash.ToLower()
   ```
   Expected SHA256:
   ```text
   4284bfb358e51768d342ec575af63901a49cf999d68fb113eeecd9ec14c67841
   ```
3. Run the installer. It installs **per-user** (no administrator privileges required) to `%LOCALAPPDATA%\Programs\Tunnelome Workbench` with a bundled, unmodified **Python `3.11.7` embeddable runtime** — **no separate Python, Node.js, or Conda installation is required**.
   - *Unsigned installer notice:* Because the beta installer is unsigned, Windows SmartScreen may show a prompt on first launch (*More info → Run anyway*).
4. Launch **Tunnelome Workbench** from the Start Menu or Desktop shortcut:
   - Starts a loopback-only local HTTP server on `http://127.0.0.1:8000/` (automatically picks an alternate free port if `8000` is occupied by another program) and opens your default browser.
   - A small native control window provides **Open in Browser** and **Stop & Exit** (clean authenticated loopback shutdown; tokens are redacted from request logs).
   - **Upgrading from `v0.1.0-beta.5`:** manually close any running `beta.5` Workbench window before launching `v0.1.0-beta.6`. Because `beta.6` enforces header-only shutdown tokens (`X-Tunnelome-Stop-Token`) without legacy query-token fallback, `--stop` cannot shut down a legacy `beta.5` server.

### Platform Support & Tested Environments

- **Windows x64 only:** Tested on Windows 10/11 x64. **Ubuntu / Linux `beta.5` does not exist** (no Linux package was built or verified for `v0.1.0-beta.5`; Linux users wishing to run the Python core or local server from source can use system Python `>= 3.11`, see [Running from Source](#running-from-source)).
- **Tested browsers (`v0.1.0-beta.5`):** Native Windows **Firefox `162.0.1`** and **Microsoft Edge `159.0.4402.78`** with hardware WebGL (`0` console errors). Chrome and Safari were not exercised for `beta.5`.
- **Network requirement:** None after installation; all visualization libraries (Mol\* `4.18.0`, Plotly.js `2.35.3`) are vendored locally.

---

## Quick Start (5-Minute Walkthrough)

For a formatted 3-page printable guide, download **`Tunnelome_Workbench_0.1.0-beta.5_Quick_Start.pdf`** from the [v0.1.0-beta.5 release page](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5).

1. **Launch:** Open **Tunnelome Workbench** from the Start Menu (or run `python -m tunnelome_gui` from source). Confirm the header badges read **Local only**, **Schema 1.1**, and **`v0.1.0-beta.6`**.
2. **Select a bundled demonstration:** In the **Dataset** dropdown, select **`SYNTHETIC Demo A - Tunnel geometry`** and click **Load selected dataset**.
3. **Explore 3D & synchronize selection:** Click any tunnel in the left **Explorer**, a row in **Tunnel metrics**, a trace in **Radius along centerline**, or a centerline directly inside the **Mol\*** 3D scene. Rotate/zoom the 3D scene, try **Focus selected**, and click **Reset camera** to return to the fitted view.
4. **Inspect pairwise geometry:** Click the expand icon (`⤢`) on **Centerline distance**, click any off-diagonal cell to inspect the symmetric vertex-Hausdorff distance (`Å`) and tolerance coverage, then press `Esc`. Adjust **Absolute (Å)** in the sidebar and click **Apply tolerance** to see equivalence updates.
5. **Explore original-value physicochemistry:** Load **`SYNTHETIC Demo B - Physicochemistry`**, scroll to **Physicochemical profiles & molecular context**, switch **Layer property** (e.g., `Hydropathy` vs. `Charge`), click individual rows in **Individual MOLE layers** to inspect lining residues, and switch **Mol\* colour** to `Layer-weighted property`.
6. **Inspect QC, provenance & export:** Click **Dataset QC** or **View scientific provenance** to inspect SHA256 records and verified/attested status. Click any download button in **Exports & QC** (or **PC source.json / summary.csv / layers.csv / scalars.csv**) to save deterministic outputs.
7. **Stop cleanly:** Click **Stop & Exit** in the Tunnelome Workbench launcher window (or press `Ctrl+C` in the terminal when running from source).

---

## Supported Datasets and Input Formats

### Bundled Synthetic Demonstrations (Included)

Only non-biological synthetic datasets ship with the repository and installer:

| Dataset | Purpose |
| --- | --- |
| `Synthetic benchmark · 9SY1 / 9SY2` | Default startup benchmark (2 structures, 2 tunnels, exact known rigid transforms). |
| `SYNTHETIC Demo A - Tunnel geometry` | 4 aligned synthetic structures, 9 independently verified tunnels, 36 pairs (geometry & Hausdorff workflow). |
| `SYNTHETIC Demo B - Physicochemistry` | 2 structures, 6 verified tunnels with full MOLE original-value physicochemistry, zero-length bottleneck layers, and lining residues. |
| `SYNTHETIC Demo C1 - Association and geometry` | 3 mmCIF structures, 6 tunnels demonstrating mixed `independently_verified` / `curated_attested` status, classification labels, and QC warnings. |
| `SYNTHETIC Demo C2 - Missing values` | Demonstrates explicit `missing_reason` codes (`not_exported`, `empty_charge_source_default_zero`) and unmapped tail points. |
| `SYNTHETIC Test C3 - One tunnel without a property record` | Demonstrates partial PC record availability without corrupting geometry views. |

### Prepared Dataset Bundles (User-Supplied Locally)

Tunnelome Workbench opens **prepared Schema `1.1` dataset bundles** — raw PDB, mmCIF, or MOLE files cannot be opened directly in the GUI because they lack verified alignment frames, SHA256 pins, and association metadata.

Minimal verified structure of a relocatable dataset bundle:

```text
<prepared_dataset_bundle>/
├── bundle.json                        # Bundle ID, label, preparation metadata, file SHA256/size index
├── manifest.json                      # Schema 1.1 manifest (relative POSIX paths only; optional PC extension)
└── sources/
    └── <aa>/<sha16>/<original-name>   # Byte-identical SHA256-pinned structures (PDB/mmCIF), MOLE profiles,
                                       # OverProt rotations, MapSci evidence, labels, and optional PC payloads
```

- **GUI workflow:** Click **Open prepared dataset…** → **Browse…** to pick a bundle directory, or pass `--datasets-dir <folder>` at startup to pre-list bundles in the catalog.
- **Authorized local Task 06 CYP3A4 layout:** Can be configured locally via **Configure genuine dataset…** in the sidebar or `--cyp3a4-root <path>` / `TUNNELOME_EXTERNAL_FIXTURES_DIR` (genuine fixtures are excluded from Git and release assets).
- **Bundle creation & verification CLI:** See [docs/DATASET_BUNDLES.md](docs/DATASET_BUNDLES.md), [docs/IMPORT_ADAPTER.md](docs/IMPORT_ADAPTER.md), and [docs/PHYSICOCHEMISTRY.md](docs/PHYSICOCHEMISTRY.md).

---

## Scientific Output and Export Formats

All exports are deterministic (sorted JSON keys, LF line endings, `allow_nan=False`, raw lexemes preserved) and identical between the GUI download routes and the CLI exporters.

### Comparative Geometry Exports (Schema `1.1` — 6 Files)

| Filename | Format | Scientific Content | Downstream Use |
| --- | --- | --- | --- |
| `comparative_analysis.json` | JSON | Complete ensemble metadata, alignment reference, member profiles (aligned/raw coordinates, arc lengths, radii), bottlenecks, radius statistics, pairwise Hausdorff metrics, tolerances, association status, and QC. | Programmatic inspection in Python/R; full archival record. |
| `tunnel_metrics.csv` | CSV | Per-tunnel summary: identity (`pdb_id`, `chain_id`, `mole_structure_chain_id`, `domain_id`, `tunnel_id`), `centerline_length_angstrom`, bottleneck radius (`_source_units`) & arc length (`Å`), point count, radius statistics, association status, and QC. | Tabular filtering, plotting, and summary tables in pandas, R, or Excel. |
| `radius_profiles.csv` | CSV | Point-by-point longitudinal profiles with Cartesian coordinates (`Å`), `geometric_arc_length_angstrom`, `stored_distance_source_units`, and `radius_source_units`. | Custom multi-tunnel profile plots and radius-distribution scripting. |
| `pairwise_similarity.csv` | CSV | Long-form pairwise records: `symmetric_hausdorff_distance_angstrom`, directional maxima, effective tolerance, geometric equivalence flag, cross-chain flag, and `biological_equivalence=not_assessed`. | Pairwise filtering, threshold sensitivity analysis, tidy-data workflows. |
| `pairwise_distance_matrix.csv` | CSV | Square symmetric matrix of pairwise vertex-Hausdorff centerline distances (`Å`). | Direct matrix import into heatmaps, SciPy, or R matrix workflows. |
| `pairwise_equivalence_matrix.csv` | CSV | Square binary/boolean matrix of pairwise geometric coverage at the active `(absolute, relative)` tolerance. | Connectivity/threshold audits at explicit tolerance settings. |

### Original-Value Physicochemistry Exports (PC-Extended Bundles — 4 Files)

| Filename | Format | Scientific Content | Downstream Use |
| --- | --- | --- | --- |
| `physicochemistry_source.json` | JSON | Full source-level PC dataset, four-axis provenance, `SourceValue` raw lexemes, unit IDs, precision metadata, missing reasons, and layer/scalar records. | Strict provenance auditing and programmatic PC parsing. |
| `physicochemistry_summary.csv` | CSV | Long-form `Tunnel.Properties` (summary) and `LayerWeightedProperties` values per member/property with raw lexemes, semantic unit IDs, and explicit `missing_reason` columns. | Cross-tunnel property summaries in Python, R, or spreadsheets. |
| `physicochemistry_layers.csv` | CSV | Per-layer `StartDistance`/`EndDistance` (`_source_units`), raw property lexemes, `LocalMinimum`/`Bottleneck` flags, zero-length indicators, residue tokens, and mapped point counts. | Longitudinal layer analysis and residue-lining correlation scripts. |
| `physicochemistry_scalars.csv` | CSV | Point-level named scalar records (e.g., `mole:Charge`) separating analytical availability (`missing_reason`) from raw source values. | Point-level provenance verification without silent zero-filling. |

---

## Scientific Validation and Verification

The frozen `v0.1.0-beta.5` release (`fba2bddbf574070c1bd5c82b08a51a8c1e8bc689`) underwent structured internal technical and scientific acceptance on the **installed Windows application** (Tasks 16A and 16B). This represents internal engineering and scientific verification — **not** independent peer-reviewed external validation.

- **Genuine ensembles evaluated locally (excluded from repository and release assets):**
  - **CYP3A4 canonical five + physicochemistry (`10pcc-cyp5`):** 5 structures, 5 tunnels, 550 profile points, 10 pairs; `QC pass`, `5/5 independently_verified`; exact match to pinned centerline lengths (`9.456680`–`18.000034 Å`), bottleneck radii (`1.42`–`1.85` source units), and `32/32` pinned physicochemistry checks.
  - **CYP3A4 7KVH (`cyp3a4-7kvh-all24-verified`):** 1 structure, 24 tunnels (10 chain-A + 14 chain-B cross-chain verified), 3,681 points, 276 pairs; `QC pass`, `24/24 independently_verified`; explicit `mole_structure_chain_id` preserved in API and `tunnel_metrics.csv`.
  - **GPCR P07700 representative 47 + physicochemistry (`10pcc-gpcr47`):** 5 mmCIF structures (`2VT4`, `3ZPQ`, `4GPO`, `5A8E`, `6TKO`), 47 tunnels, 9,390 points, 1,081 pairs; expected `QC warnings`, `47/47 curated_attested`; analytical point Charge correctly null (`empty_charge_source_default_zero`) with raw `"0.0"` preserved verbatim.
- **Native Windows browser & concurrency checks:** Verified on **Firefox `162.0.1`** and **Microsoft Edge `159.0.4402.78`** (hardware WebGL, `0` console errors); byte-identical browser vs. API exports; rapid dataset switching, mid-load reload, and export-click blocking verified (`23/23` checks passed on installed `beta.5`); structure filtering and native Browse cancel verified; version-aware upgrade from running `beta.4` to `beta.5` verified (`INST-03`).
- **Standard-library automated test suite:** Self-contained unit, CLI, frame-safety, HTTP caching, physicochemistry, and synthetic pipeline tests run cleanly without external data; tests requiring restricted genuine fixtures are intentionally skipped unless `TUNNELOME_EXTERNAL_FIXTURES_DIR` is configured locally.

---

## Performance and Scalability

Measured on the native Windows acceptance workstation (installed `v0.1.0-beta.5` server, `127.0.0.1:8000`, Task 16A):

| Dataset | Scale | Cold Server Load (HTTP API) | Payload Size | Notes |
| --- | --- | ---: | ---: | --- |
| Bundled synthetic demos (A, B, C1, C2, C3) | 2–9 tunnels | Seconds | Small | Interactive startup and switching. |
| Genuine CYP3A4 canonical five + PC | 5 structures, 5 tunnels, 550 points, 10 pairs | `2.37 s` | `214,898 B` | Full SHA256 validation + geometry + PC descriptors. |
| Genuine CYP3A4 7KVH all-24 | 1 structure, 24 tunnels, 3,681 points, 276 pairs | `18.57 s` | `1,310,825 B` | 24 tunnels, 14 cross-chain verified. |
| Genuine GPCR47 representative + PC | 5 mmCIF structures, 47 tunnels, 9,390 points, 1,081 pairs | `125.35 s` (~2 min) | `3,709,767 B` | **Known advisory limitation** on cold load; cohort not shipped. |

Key architectural scalability features already implemented:
- **Deduplicated lazy structure loading:** Identical aligned protein structures are fetched once per unique `structure_id` on demand rather than duplicated per tunnel.
- **Lazy PC endpoints & bounded caches:** Physicochemistry summaries, layer pages (capped at `2,000` rows), and scalar series (capped at `10,000` points) load lazily with thread-safe byte-accounted LRU caches (default 4 PC datasets / `256 MiB` total) and reuse verified generations across tolerance changes.
- **Unexercised scale:** Full 489-member GPCR ensemble scalability (`SC-06`) was not exercised for `beta.5`.

---

## Software Architecture

Tunnelome Workbench strictly separates its immutable, zero-dependency Python scientific core (`tunnelome_core/`) from its loopback-only local presentation server and browser UI (`tunnelome_gui/`):

```mermaid
flowchart TB
    subgraph Core["tunnelome_core (Python 3.11+ Standard Library Only)"]
        M["models.py · mole.py · mmcif.py"]
        T["transform.py · qc.py · analysis.py"]
        E["ensemble.py · comparative.py"]
        B["import_prepare.py · dataset_bundle.py"]
        PC["physicochemistry*.py (model, source, mapping, export, bundle)"]
    end

    subgraph GUI["tunnelome_gui (Loopback HTTP Server 127.0.0.1)"]
        S["server.py · data.py · physicochemistry.py · folder_picker.py"]
        UI["Static SPA (Vendored Mol* 4.18.0 + Plotly.js 2.35.3)"]
    end

    subgraph Pkg["packaging (Windows Desktop Installer & Launcher)"]
        L["desktop_launcher.py · build_windows_installer.py · Inno Setup"]
    end

    M --> T --> E
    B --> E
    PC --> S
    E --> S
    S --> UI
    L --> S
```

- **`tunnelome_core/`:** Pure Python standard library (`>= 3.11`), zero third-party dependencies. Owns all parsing, rigid-body math, SHA256/frame validation, comparative geometry, original-value physicochemistry, bundling, and deterministic JSON/CSV generation.
- **`tunnelome_gui/`:** Read-only loopback HTTP server (`127.0.0.1` / `localhost` only, same-origin JSON `POST /api/datasets/open`, strict CSP), client-safe DTO adapters, and vendored Mol\*/Plotly interface with no external CDN calls.
- **`packaging/`:** Windows Inno Setup installer builder, bundled Python `3.11.7` runtime staging, synthetic demo packaging, and version-aware desktop launcher (`desktop_launcher.py`).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete module map and data-flow diagrams.

---

## Running from Source

Python **3.11 or newer** is required (standard library only; `dependencies = []` in `pyproject.toml`).

```bash
# 1. Editable installation (registers all 6 CLI entry points)
python3 -m pip install -e .
```

```bash
# 2. Launch the local web workbench (opens at http://127.0.0.1:8000/)
python3 -m tunnelome_gui --host 127.0.0.1 --port 8000 --open-browser
```

```bash
# 3. Run the self-contained test suite (external genuine-fixture tests skip intentionally)
python3 -m unittest discover -s tests -v
```

```bash
# 4. Run CLI comparative geometry analysis on the bundled synthetic ensemble
python3 -m tunnelome_core.comparative_cli examples/synthetic_ensemble/manifest.json --output-dir /tmp/tunnelome_comparative --absolute-tolerance 2.0 --relative-tolerance 0.0
```

```bash
# 5. Verify a relocatable dataset bundle
python3 -m tunnelome_core.dataset_bundle verify /path/to/prepared_dataset_bundle
```

Registered CLI entry points (`pyproject.toml`):
- `tunnelome-core` (`tunnelome_core.cli:main`) — single-profile parsing, bottleneck calculation, rigid transform, and same-frame comparison.
- `tunnelome-ensemble` (`tunnelome_core.ensemble_cli:main`) — strict SHA256-pinned ensemble import and QC export.
- `tunnelome-comparative` (`tunnelome_core.comparative_cli:main`) — deterministic Schema `1.1` JSON and 5-CSV comparative export.
- `tunnelome-import-prepare` (`tunnelome_core.import_prepare:main`) — read-only manifest preparation adapter (`prepared-cyp` / `channel-sorter`).
- `tunnelome-dataset-bundle` (`tunnelome_core.dataset_bundle:main`) — `create` and `verify` relocatable dataset bundles.
- `tunnelome-physicochemistry` (`tunnelome_core.physicochemistry_cli:main`) — `prepare-cyp`, `prepare-gpcr`, `export`, `bundle`, `verify-bundle`, `extend-ensemble`, and `extend-gpcr-ensemble`.

---

## Reproducibility

Every released binary, source snapshot, and exported dataset is cryptographically pinned:

| Artifact | Verified Identity |
| --- | --- |
| **Frozen Release Tag** | `v0.1.0-beta.5` (annotated tag object `e0041a89aaecf37566bcac6e5217c1cc19508fec`) |
| **Frozen Source Commit** | `fba2bddbf574070c1bd5c82b08a51a8c1e8bc689` (`task/14ap-ux-beta4`) |
| **Frozen Source Tree** | `a9aa12f3b695f64f1c9920f347a16050f2dc50e5` |
| **Windows Installer** | `Tunnelome_Workbench_0.1.0-beta.5_Setup.exe` (`14,851,231 bytes`) |
| **Installer SHA256** | `4284bfb358e51768d342ec575af63901a49cf999d68fb113eeecd9ec14c67841` |
| **Release Checksums** | `SHA256SUMS.txt` and `RELEASE_MANIFEST.json` attached to [v0.1.0-beta.5](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5) |

- **Documentation-only commits on `main`:** Updates to `README.md` and `docs/images/readme/` are committed separately on `main` without altering application code or moving the frozen `v0.1.0-beta.5` release tag.
- **External genuine fixtures:** Deposited PDB/mmCIF structures, MOLE run exports, OverProt rotations, and MapSci outputs for genuine ensembles remain excluded from Git; authorized users reproduce full external tests via `TUNNELOME_EXTERNAL_FIXTURES_DIR` (see [docs/EXTERNAL_FIXTURES.md](docs/EXTERNAL_FIXTURES.md)).

---

## Documentation Index

| Document | Description |
| --- | --- |
| [Quick Start Tutorial](docs/QUICKSTART.md) | Step-by-step walkthrough of the local workbench interface (and printable PDF in the [v0.1.0-beta.5 release](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5)). |
| [Installation Guide](docs/INSTALL.md) | Runtime setup, launcher behaviour, and local environment notes. |
| [Interactive GUI Reference](docs/GUI.md) | Complete control reference, rendering boundaries, lazy APIs, and browser testing. |
| [Physicochemistry Specification](docs/PHYSICOCHEMISTRY.md) | Strict MOLE `2.5.24.6.8` original-value contract, layer mapping, missing reasons, and CLI commands. |
| [Dataset Bundles](docs/DATASET_BUNDLES.md) | Creating, verifying, and opening relocatable SHA256-pinned bundles. |
| [Import Adapter](docs/IMPORT_ADAPTER.md) | Preparing Schema `1.1` manifests from upstream `prepared-cyp` and `channel-sorter` layouts. |
| [Architecture](docs/ARCHITECTURE.md) | Module responsibilities, data-flow diagrams, and Schema `1.1` unit contracts. |
| [External Fixtures](docs/EXTERNAL_FIXTURES.md) | Excluded genuine CYP3A4 fixture policy and authorized local reproduction. |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Diagnostics for ports, runtime, WebGL, SmartScreen, and bundle validation errors. |
| [Changelog](CHANGELOG.md) | Release and milestone history across alpha and beta versions. |
| [Roadmap](docs/ROADMAP.md) | Project phases, completed milestones, and open scientific/licensing gates. |
| [Release Notes (`v0.1.0-beta.5`)](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5) | Verified release notes, known limitations, and dataset annotation caveats (attached to release). |

---

## Scientific Scope and Limitations

- **No *de novo* tunnel detection:** Requires pre-computed tunnel profiles and aligned structural ensembles; does not run MOLE, OverProt, or CAVER.
- **Geometry ≠ biological equivalence:** Symmetric vertex-Hausdorff distance ignores radius, orientation, path length, and multiplicity; threshold similarity is non-transitive; no biological equivalence is claimed.
- **No automated clustering, consensus inference, or statistical hypothesis testing:** Outputs descriptive geometry and original-value properties only.
- **Unverified MOLE distance/radius units:** Stored MOLE distances and radii remain explicitly labelled `_source_units` without conversion; nonzero `relative_tolerance` scaling remains caveated.
- **Charge ≠ electrostatic potential:** MOLE `Charge` values represent formal-charge residue table sums. Analytical point Charge is null/disabled where absent or source-default-zero.
- **Association status boundaries:** `curated_attested` records and external classification labels are not independently verified by the Workbench.
- **Platform & browser boundaries:** `v0.1.0-beta.5` ships for **Windows x64 only** (unsigned installer; no Ubuntu `beta.5` package). Verified on native Firefox `162.0.1` and Edge `159.0.4402.78`.
- **Performance & excluded dataset notes:** Cold loading of the excluded genuine GPCR 47-member cohort measured ~125 s on the acceptance host. Dataset-specific annotation issues on excluded genuine bundles (such as the P07700 turkey ADRB1 vs. ADRB2 text label) are documented in the [v0.1.0-beta.5 Release Notes](https://github.com/yevgenyurenko/tunnelome-workbench/releases/tag/v0.1.0-beta.5).

---

## Project Status, Roadmap and Feedback

Tunnelome Workbench is currently preparing **`v0.1.0-beta.6` (Release Candidate, Public Beta Preview; not yet publicly released)**.

Exploratory future directions (not scheduled or committed for `beta.5`) include aligned comparative physicochemistry statistics (pending separate scientific review), cross-platform Linux packaging parity, installer code signing, cold-load performance optimization for larger cohorts, and formal open-source or institutional licensing.

**Reporting problems:** Please include the version badge shown in the top-right header (`v0.1.0-beta.6`), the active dataset name, exact reproduction steps, expected vs. observed behaviour, a screenshot if relevant, and the launcher log located at:

```text
%LOCALAPPDATA%\TunnelomeWorkbench\logs\launcher.log
```

---

## Citation, Acknowledgements and Licence

### Provisional Citation

No peer-reviewed software publication or DOI exists yet. If referencing this internal preview in notes or collaborative discussions, please cite the frozen version and commit:

> Tunnelome Workbench `v0.1.0-beta.5` (commit `fba2bddbf574070c1bd5c82b08a51a8c1e8bc689`, Comparative Schema `1.1`, 2026). Public Beta Preview repository: `https://github.com/yevgenyurenko/tunnelome-workbench`.

### Third-Party Software & Upstream Interoperability

Tunnelome Workbench bundles the following third-party components (with documented local CSP/import-path modifications noted below) under their respective licences (see `THIRD_PARTY_NOTICES.txt` in the release assets and vendored `LICENSE` files):

- **Mol\* (`molstar`) `4.18.0`** — MIT License (`tunnelome_gui/static/vendor/molstar/LICENSE`; CSP compatibility patches documented in `tunnelome_gui/static/vendor/CSP_PATCHES.md`).
- **Plotly.js (`plotly.js-dist-min`) `2.35.3`** — MIT License (`tunnelome_gui/static/vendor/plotly/LICENSE`).
- **Python `3.11.7` Embeddable Runtime (Windows x64 installer)** — Python Software Foundation License Version 2 (`python311._pth` adds `..\..` so the bundled app imports; no other runtime file modified).

Tunnelome Workbench is designed for read-only interoperability with upstream outputs from **MOLE** (`2.5.24.6.8`), **OverProt**, and **MapSci**.

### Licence status

This repository and its pre-release are publicly accessible as a **Public Beta Preview**. **No general open-source license has yet been granted** for Tunnelome Workbench: all rights remain reserved by the owner. Public visibility does not by itself grant permission to redistribute or reuse the software, and nothing here grants rights to any external scientific datasets. Third-party components keep their own licences, listed above and in `THIRD_PARTY_NOTICES.txt`.
