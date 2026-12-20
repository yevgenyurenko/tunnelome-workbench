# Roadmap — Tunnelome Workbench

## Completed Milestones (Phase 1 — Scientific Core Baseline)

- **Task 01–02**: Technical inventory and `channel_sorter` provenance/interface audit (kept external; no upstream source copied).
- **Task 03 / 03F**: Standard-library MOLE profile parser, bottleneck analysis, vertex-Hausdorff centerline comparison, non-fatal QC, CLI (independently reviewed PASS).
- **Task 04 / 04F**: OverProt rigid-body transform adapter and coordinate-frame safety contracts (independently reviewed PASS).
- **Task 05 / 05F**: Manifest-driven SHA256-pinned ensemble importer, genuine MOLE run-export association validation, cross-entry reuse rejection, and direct no-fit C-alpha reference QC (independently reviewed PASS).
- **Task 06**: Read-only comparative geometry analysis and deterministic JSON/CSV GUI data exports (independently reviewed PASS pending unit-label clarification).
- **Task 06G (`v0.1.0-alpha.1`)**: Comparative schema `1.1` unit-label correction, asset/privacy/IP audit, self-contained synthetic benchmark and CI, and private GitHub alpha baseline.

## Planned Next Steps (Require Separate Authorization)

1. **Task 07 — Interactive Fixed-Data GUI Demonstrator** *(not started; requires separate authorization)*:
   - Read-only local browser UI consuming the deterministic schema `1.1` comparative exports (`comparative_analysis.json` and CSVs).
   - Interactive inspection of ordered raw/aligned tunnel points, radius profiles, bottleneck markers, per-tunnel metrics, pairwise distance/coverage matrices, provenance, association status, and QC warnings.
   - Strictly no new MOLE/OverProt computation, clustering, consensus inference, statistical inference, SSE classification, or biological-equivalence claims.

## Open Scientific & Governance Gates (Before Any Broader or Public Release)

- Confirm upstream MOLE `Distnm` vs ångström distance convention and exact radius-field semantics with collaborators (Ivana / Karel / MOLE experts).
- Resolve genuine compact-layout evidence (currently marked experimental, explicit opt-in only).
- Define collaborator-agreed scientific QC failure thresholds (beyond current non-fatal warnings and dataset-specific cross-member C-alpha demonstration tolerances).
- Establish explicit licensing, authorship, ownership, and data-redistribution permissions before any public repository release or external data bundling.
- Future Phase 2+ considerations (only after Phase 1 validation and collaborator agreement): broader engine adapters (CAVER, MOLE JSON, ChannelsDB/TransportTools interoperability), redundancy-aware ensemble statistics, and SSE-annotated pathway integration.
