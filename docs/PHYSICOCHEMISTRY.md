# Original-Value Physicochemistry (Tasks 10-PC-B/C)

Strict MOLE `2.5.24.6.8` interoperability with source-level GUI visualization. No MOLE calculation, property recomputation, unit conversion, aligned comparative statistic, or biological inference is performed. Runtime dependencies remain Python 3.11+ standard library only; existing vendored Plotly/Mol* assets serve the GUI offline.

## Strict values and versions

Every scientific number is a `SourceValue`: exact `raw` decimal lexeme, convenience JSON `value`, stable unit ID, source-lexeme precision, and nullable missing reason. Decimal grammar is `-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?`. NaN/Infinity, malformed numbers, missing required fields, unreviewed object fields, and every schema version other than extension/source `1.0` fail closed.

The raw lexeme is authoritative. Non-integer `value` is exactly the correctly rounded finite IEEE-754 conversion of that lexeme; integer lexical forms remain integers. Validation rejects mismatched types/values, including one-ULP substitutions and zero-sign changes. Effective decimal places derive from the Decimal exponent and preserve trailing-zero/exponent information. High-precision genuine values therefore remain lossless through `raw`, while arbitrary raw/value pairs cannot be smuggled through semantic validation.

`summary`, `layer_weighted`, per-layer `properties`, and named scalar fields are separate namespaces. XML/JSON `Properties` is unweighted; `LayerWeightedProperties` and CSV `tunnels.csv` continuous fields are layer-weighted. Weighted Charge/Ionizable/NumPositives/NumNegatives are null + `not_exported`. CYP config is null + `not_embedded`; GPCR retains its own Config. Source distances/radii remain `_source_units`.

## Commands

```bash
# Independent source dataset from an existing CYP schema 1.1 manifest
python -m tunnelome_core.physicochemistry_cli prepare-cyp \
  --manifest /path/to/manifest.json --output-dir /path/to/new-cyp-source

# Full-run GPCR source dataset with representative/full-run provenance separation
python -m tunnelome_core.physicochemistry_cli prepare-gpcr \
  --run-dir /path/to/generated-tunnels-list_P07700-... \
  --representative-manifest /path/to/representative.json \
  --output-dir /path/to/new-gpcr-source

# Full semantic analysis and deterministic long-form exports
python -m tunnelome_core.physicochemistry_cli export \
  --source-dataset /path/to/source_dataset.json --output-dir /path/to/exports

# Relocatable source bundle and independent verification
python -m tunnelome_core.physicochemistry_cli bundle \
  --source-dataset /path/to/source_dataset.json --output-dir /path/to/new-bundle
python -m tunnelome_core.physicochemistry_cli verify-bundle --bundle-dir /path/to/new-bundle

# Optional CYP ensemble member extension; outer schema remains 1.1
python -m tunnelome_core.physicochemistry_cli extend-ensemble \
  --manifest /path/to/manifest.json --output-dir /path/to/new-extension

# Optional GPCR representative extension, reusing validated full-run sources
python -m tunnelome_core.physicochemistry_cli extend-gpcr-ensemble \
  --run-dir /path/to/generated-tunnels-list_P07700-... \
  --representative-manifest /path/to/representative.json \
  --source-dataset /path/to/full-run/source_dataset.json \
  --output-dir /path/to/new-gpcr-extension
```

Output directories for preparation/bundling must be empty. Genuine source files are read only and are never modified.

## Provenance and source analysis

Source analysis does not call aligned ensemble/comparative analysis and can therefore cover all source-valid 112 CYP and 489 GPCR tunnels independently of geometric QC. Representative-manifest membership, source integrity, profile/PDB association, run-evidence association, and full-run scope are separate. Asserted member/non-member status requires a pinned representative manifest; a passed profile/PDB check requires pinned profile evidence with exactly matching measurements; and independent run verification requires pinned run evidence whose structure identity and embedded geometry validate. When representative run evidence is declared, its manifest SHA256 must exactly equal the actual pinned crosscheck SHA256; membership presence alone is insufficient. Missing, ambiguous, wrong-role, or inconsistent evidence rejects the record during both source analysis and ensemble-member import. Unassociated synthetic records require none of these assertions. GPCR has 47 representative members and 442 `full_run_only` records. The representative manifest supplies no run evidence, so its records remain `curated_attested`; this legitimate attested status is not promoted to independent verification.

When a representative MOLE JSON member supplies a run export, source preparation pins that exact file in `mole_run_evidence` crosschecks and verifies its parent structure and embedded geometry. Only a successful verification is recorded as `independently_verified`; absent evidence remains `curated_attested`, and contradictory evidence rejects the record.

The `source_inventory_sha256` identity is computed from a versioned canonical list of stable logical source IDs and their payload SHA256 values. CYP entries use member IDs and GPCR entries use run-relative paths; absolute preparation-directory names are never hashed. Relocating identical inputs therefore preserves identity, while changing any source payload changes its pin and the inventory identity. Existing per-file SHA256 and size checks remain mandatory.

Shared primary XML/JSON SHA256 values across tunnels are legitimate and expected. Selectors and member identities must still match. A member-specific normalized reference may not be shared across distinct identities; independently derived identical layer/profile content is allowed only after each selector independently passes primary-source consistency, including after content-addressed bundle relocation. Primary, representative manifest, profile, run evidence, CSV, exception XML, gzip, and normalized payloads are pinned and revalidated after bundle relocation.

Raw GPCR point Charge remains `0.0` with `Charges.Sources=[]`; analytical values are constant null with `empty_charge_source_default_zero` and display is disabled. CYP point Charge is absent with `not_present`. Other external scalar sources fail closed pending separate scientific review.

## Mapping and deterministic outputs

Layer mapping uses Decimal `[start,end)` intervals with terminal inclusion at the end of the last positive-length layer. Head/gap/tail states are explicit, gaps larger than one source quantum reject, and no boundary snapping or tail extrapolation occurs. Zero-length layers remain selectable markers and never own interval points. A trailing zero marker neither captures nor moves the positive terminal endpoint, including when an allowed one-quantum gap separates the marker; points beyond the positive endpoint remain explicit tails. Residue tokens preserve signed sequence numbers, case-sensitive chains, Backbone roles, and raw FlowIndices with validated token identity.

New files are `physicochemistry_source.json`, `physicochemistry_summary.csv`, `physicochemistry_layers.csv`, and `physicochemistry_scalars.csv`. Identity objects/CSV columns include `mole_structure_chain_id`; older identities default it to the domain `chain_id`. Existing ensemble/QC/comparative documents and five comparative CSVs are not modified by the PC writer. JSON is sorted/LF/no-timestamp/`allow_nan=False`; CSV preserves raw lexemes and explicit reason columns. Task 14A separately adds the same MOLE-chain field to geometry exports and cross-chain pair flags, plus `biological_equivalence=not_assessed` instead of a misleading tested `false`.

## Bundle, GUI and acceptance boundaries

Source bundles have a closed strict index and exact regular-file inventory (excluding only `source_bundle.json` itself). Dataset/analysis identity and pins must agree with their indexed entries, and every pinned source must be indexed with matching hash and size. Indexed and pinned paths are canonical relative POSIX paths safe on both POSIX and Windows: absolute/drive/home paths, backslashes, traversal, `.`/empty aliases, case-fold collisions, reserved Windows names, and trailing dots/spaces reject. Bundle-internal symlinks (files or directories) and special files are forbidden rather than followed. JSON Pointer/XPath `source_selector` and Config `source_pointer` fields are exempt only from filesystem absolute-path scanning; all other portable bundle strings remain subject to the path policy.

Task B covers core integrity, relocation, tamper, old/new schema, genuine/adversarial, and unchanged-geometry tests. Task C adds the lazy GUI/API/cache implementation and C-07 interaction tests described in [GUI.md](GUI.md#task-10-pc-c-original-physicochemistry-workspace), including verified reuse, bounded ranges, genuine canonical-five CYP3A4 and representative GPCR, deterministic exports and browser evidence. Aligned comparative property statistics remain deferred to a separately reviewed task; they are not silently waived or implemented by the source workspace.
