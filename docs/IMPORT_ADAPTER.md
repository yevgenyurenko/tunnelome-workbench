# Scientific Dataset Import Adapter (Task 09B-2A)

`tunnelome_core/import_prepare.py` is a standalone, read-only import-preparation
adapter for existing MOLE / OverProt / MapSci / channel-sorter outputs. It does
not detect tunnels, modify coordinates, resample, convert units, classify
proteins, cluster tunnels or execute external tools. It emits:

1. a strict SHA256-pinned **schema 1.1 ensemble manifest** consumable by
   `tunnelome_core.ensemble.import_ensemble` (and therefore by the existing
   ensemble/comparative CLIs);
2. an explicit **compatibility report** (`compatibility_report.json`) that
   enumerates every discovered domain and tunnel - compatible and incompatible,
   with blockers - so nothing is silently dropped.

## CLI

```bash
python3 -m tunnelome_core.import_prepare \
  --dataset-kind prepared-cyp \
  --root /path/to/P450 \
  --output-dir /path/to/prepared \
  --ensemble-id cyp3a4-example \
  --protein CYP3A4 \
  --required-structure-text "CYTOCHROME P450 3A4"

python3 -m tunnelome_core.import_prepare \
  --dataset-kind channel-sorter \
  --root /path/to/generated-tunnels-list_P07700-... \
  --output-dir /path/to/prepared \
  --ensemble-id gpcr-example \
  --protein "ADRB2 (P07700)" \
  --association-policy allow_attested \
  --include-domains 2vt4A00,3zpqA00,4gpoA00,5a8eA00,6tkoA \
  --atom-rms-tolerance 0.05 --atom-max-tolerance 0.15 \
  --tolerance-basis "measured OverProt rotated-CIF truncation envelope ..." \
  --cross-member-max-rmsd 2.5 --cross-member-min-matched 250
```

> **Note (Task 09B-3, audit P2-5):** the earlier example included `2y03A00`.
> That domain is **not** compatible as written: its genuine selection contains
> the multi-chain tunnel structure subsets 13 and 14
> (`mole_structure_multiple_chains_unsupported`), so requesting
> `--include-domains ...,2y03A00,...` fails closed with
> `ImportPreparationError` ("explicitly selected member is incompatible ..."),
> which is the correct behaviour. Use the five compatible representative domains
> listed above, or inspect the compatibility report for any other domain first.

Also available as the console script `tunnelome-import-prepare` after
`pip install -e .`. The relocatable bundle tool is `tunnelome-dataset-bundle`
(see `docs/DATASET_BUNDLES.md` and "Relocatable dataset bundles" below).

Key options: `--association-policy {require_verified,allow_attested}`,
`--omit-start`, `--start-boundary`, `--atom-rms-tolerance`,
`--atom-max-tolerance`, `--tolerance-basis`, `--cross-member-max-rmsd`,
`--cross-member-min-matched`, `--cross-member-note`, and selection filters
`--include-pdbs`, `--include-domains`, `--include-tunnels`
(`<domain_or_pdb>:<tunnel_id>`). Unknown filter entries fail closed. By default
the manifest contains every *compatible* member and the report lists the
incompatible ones; explicitly selecting an incompatible member fails closed.

## Supported dataset layouts

| Kind | Expected layout (read-only) |
|---|---|
| `prepared-cyp` | `pdb/<PDB>.pdb`, `pdb_overprot_aligned/<PDB>_overprot.pdb`, `overprot_out/domain_info/<domain>.json`, `overprot_out/cif_cealign/<domain>-rotation.json`, `overprot_out/mapsci/{mapsci_input.txt,alignment.log,alignment.pir,alignment.mat,consensus.cif}`, `mole_out/<pdb>/pdb/{profile,structure}/tunnel_<n>.pdb`, `mole_out/<pdb>/pymol/complex.py` |
| `channel-sorter` | `tunnels/<domain>/pdb/{profile,structure}/tunnel_<n>.pdb`, `overprot/{mapsci,domain_info,cif_cealign}`, `annotation/<pdb>.cif` (+ `*-rotation.json`), aligned mmCIF `cifs/<pdb><chain>_rot.cif`, class directories `<class>/tunnel_<domain>_<n>.pdb` |

Non-tunnel profile files (e.g. `pore_1.pdb`, combined `tunnels.pdb`) are
excluded from manifests but enumerated in the report under
`excluded_profile_files`. OverProt domains present in `domain_info` without a
`tunnels/<domain>` directory are enumerated under
`overprot_domains_without_tunnel_directory`.

## Manifest behaviour and optional extension fields

The manifest keeps `schema_version = "1.1"`; all extensions are optional and
backward compatible. Existing manifests are validated exactly as before.

- **mmCIF structure sources**: `structure` and `aligned_structure` may be PDB
  (any non-`.cif`/`.mmcif` suffix) or mmCIF (`.cif`, `.mmcif`). mmCIF identity
  is checked through `_entry.id`/`data_<ID>` against the declared PDB ID.
  Single-model PDB (model 0) and mmCIF (model 1) files are normalised to one
  canonical model index so atom keys compare identically; multi-model files
  must still match explicitly. The mmCIF reader is minimal, standard-library
  only and fail-closed (malformed numeric values, duplicate ATOM identities,
  multiline `;` fields inside `_atom_site` and missing loops raise).
- **`mole_structure_chain_id`** (optional member field): explicitly declares
  the chain of the MOLE `mole_structure` subset. Default is the member
  `chain_id`. The subset is verified with serial-independent atom identity
  `(model, chain, atom name, altloc, resname, resseq, insertion code)` and
  **exact coordinate equality** against the deposited structure; all subset
  atoms must be in the declared chain (multi-chain subsets are rejected);
  serial-preservation is reported for transparency. This makes genuine
  cross-chain tunnels representable (e.g. 14 `7kvh` tunnels whose MOLE
  structure subset contains only chain B atoms and whose ATOM serials MOLE
  re-assigned) without weakening provenance validation.
- **`classification_labels`** (optional member field): a list of SHA256-pinned
  attested external labels (`label`, `scheme`, optional `meaning`/`source_kind`,
  and a `source` object verified by the importer). The importer copies them
  into `ensemble.json`/`qc_report.json` with an explicit `verification` note:
  they are attested external classification output, not independently computed
  or biologically verified by the Workbench. Labels with family-ambiguous names
  (`s` is GPCR "start polygon" and cytochrome "solvent") intentionally carry no
  `meaning`.

## Cross-chain rigid-transform coverage (Task 09B-3, audit P2-1)

A member with `mole_structure_chain_id != chain_id` (a MOLE structure subset in
another chain of the same deposited entry, e.g. the 14 `7kvh` chain-B tunnels)
must be covered by the same verified domain rigid transform `R·p+t` as the
domain chain. Both stages enforce this fail-closed:

- **Adapter (preflight blocker):** the declared chain's deposited atoms are
  transformed with the domain rotation JSON and compared to the aligned
  structure atoms of that same chain. Missing aligned chain, missing transform,
  key mismatch, or residuals above the manifest atom tolerances produce
  explicit blockers (`cross_chain_transform_coverage_missing_declared_chain`,
  `cross_chain_transform_coverage_missing_aligned_structure`,
  `cross_chain_transform_coverage_unverifiable`,
  `cross_chain_transform_residual_exceeds_manifest_tolerance`). Per-tunnel
  measurements are recorded under `cross_chain_transform_coverage` in the
  report (`measured_count`, `failed_count`, `rows`).
- **Strict importer (`import_ensemble`):** `_import_member` re-derives the same
  check from the pinned sources and rejects the member with
  "cross-chain transform coverage cannot be verified" (missing aligned chain)
  or "cross-chain rigid-transform coverage failed" (inconsistent aligned
  coordinates). The accepted evidence is stored as
  `cross_chain_transform_association` on the member.

Cross-chain coverage matches atoms by **serial-independent** identity
`(model, chain, atom name, altloc, resname, resseq, insertion code)` because an
OverProt aligned PDB can renumber a non-domain chain while preserving every
atom identity and coordinate (genuine `7kvh`: original chain-B serials start at
3659, aligned at 3755; 3540/3540 identities shared, 0 serial-preserving
matches). Identity-set equality is exact, ambiguous identities fail closed and
coordinates are compared exactly; the domain-chain verification keeps its
serial-inclusive contract. Negative regression tests cover missing and tampered
aligned-chain evidence, and a serial-renumbered positive case
(`tests/test_import_prepare.py`). Members without `mole_structure_chain_id`
(domain-chain subsets) are unchanged.

## Tolerance and QC policy (no silent relaxation)

- Defaults stay exactly the alpha.3 values: `atom_rms_tolerance = 0.001 A`,
  `atom_max_tolerance = 0.0015 A`, `cross_member_reference.max_rmsd_angstrom =
  2.0 A`, `min_matched_residues = 400` (dataset-specific CYP3A4 convention).
- Non-default tolerances must be passed explicitly and are recorded with the
  mandatory `--tolerance-basis` string and `non_default: true` in the report.
  **Task 09B-3 / audit P2-3:** requesting a non-default atom tolerance with the
  default basis string fails closed; an explicit measured basis is required.
  The report records `tolerances.basis_scope = "selection_specific"`, a
  deterministic `selection_digest` over the selected member IDs and thresholds,
  and `tolerances.measured_selection_envelope` (measured `R·p+t` residuals for
  the selected domains only). Re-measure and re-derive tolerances whenever the
  selected domain set changes; the digest makes a changed selection explicit.
- The adapter *measures* `R·p+t(original)` vs aligned structure residuals per
  domain (diagnostic only; authoritative verification remains in
  `import_ensemble`). Measured residuals that exceed the requested tolerances
  become explicit blockers (`transform_residual_exceeds_manifest_tolerance`).
- Genuine GPCR finding: OverProt rotated CIFs (`cifs/*_rot.cif`) truncate
  coordinates to fit a narrow field (e.g. `-17.4613 -> -17.4`), so even clean
  domains deviate from exact `R·p+t` by RMS <= 0.0287 A / max <= 0.1306 A,
  far above the PDB-rounding default. GPCR preparations therefore use explicit
  documented tolerances (e.g. 0.05/0.15 A) and measured cross-member values.
- Genuine P07700 run heterogeneity (reported, not hidden): 29 clean domains,
  13 domains with gross transform mismatches, and 7 unmeasurable domains (6
  missing `*_rot.cif`; `2ycwA00` has a malformed `--5.424` value in its
  rotated CIF - the parser fails closed and never repairs data). In addition,
  40 of the 489 tunnel structure subsets span two chains (A,B / B,D / A,E)
  across 12 domains; the single explicit `mole_structure_chain_id` schema
  blocks these explicitly (`mole_structure_multiple_chains_unsupported`)
  pending the collaborator multi-chain policy decision.

## Dataset-wide vs selection inventory (Task 09B-3, audit P2-4)

The compatibility report explicitly separates the two scopes:

- `inventory` — **dataset-wide discovery** scope (`inventory.scope =
  "dataset_wide_discovery"`): every domain/tunnel discovered under `--root`,
  compatible or not (e.g. the 7kvh all-24 report shows dataset inventory 112).
- `selection` / `selection_inventory` — **selected manifest members** scope
  (`scope = "selected_manifest_members"`): counts for the emitted manifest
  only (`tunnel_count`, `structure_count`, `domain_count`,
  `labeled_member_count`, `cross_chain_mole_structure_count`,
  `selected_expected_association`, `selection_digest`).

Downstream summary artifacts must keep these two scopes separate (do not put
dataset-wide inventory next to a filtered manifest without the selection
counts).

## Relocatable dataset bundles (Task 09B-3, audit P2-2)

Adapter manifests pin absolute local paths of the authorized source dataset and
therefore are not portable. `tunnelome_core.dataset_bundle` creates a
self-contained, relocatable bundle for the GUI:

```bash
python3 -m tunnelome_core.dataset_bundle create \
  --manifest /path/to/prepared/manifest.json \
  --report /path/to/prepared/compatibility_report.json \
  --output-dir /path/to/bundle --label "CYP3A4 7KVH all 24"

python3 -m tunnelome_core.dataset_bundle verify /path/to/bundle
```

Every SHA256-pinned source (alignment evidence, structures, profiles, MOLE
subsets, transform, domain metadata, run evidence, classification labels) is
copied byte-for-byte to `sources/<aa>/<sha16>/<original-name>` and every
`path`/`origin_path` is rewritten to a relative POSIX path. `bundle.json` pins
the bundle id, source manifest hash, preparation metadata and every file hash.
No scientific data, source units or labels are modified. Verification fails
closed on missing/tampered files, unsafe paths, leftover absolute paths, or
manifests whose pinned sources escape the bundle directory. See
`docs/DATASET_BUNDLES.md` for the GUI workflow.

## Association status separation

`independently_verified` (genuine MOLEonline `complex.py` binding) versus
`curated_attested` (no binding run evidence) is decided only by the strict
importer from the pinned evidence. The adapter never upgrades a member; it
reports whether run evidence is present and flags the policy consequence
(`missing_mole_run_evidence_for_require_verified_policy` when
`require_verified` is requested without run evidence).

## Tests

- Self-contained synthetic tests: `python3 -m unittest tests.test_import_prepare -v`
  (mmCIF reader equivalence/failure modes, serial-independent MOLE subset
  verification, explicit chain-B member import and rejection without the
  declaration, prepared-cyp and channel-sorter preparation with explicit
  incompatibility enumeration, SHA256-pinned label enforcement).
- Genuine gated tests: set `TUNNELOME_09B2A_P450_ROOT` (prepared CYP3A4 P450
  root) and/or `TUNNELOME_09B2A_GPCR_RUN_DIR` (P07700 channel_sorter run
  directory) and run the same module; genuine data is never stored in Git.
