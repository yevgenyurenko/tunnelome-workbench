# Relocatable Dataset Bundles and the GUI Open Workflow (Task 09B-3)

The scientific import adapter (`tunnelome-import-prepare`, Task 09B-2A) emits
schema 1.1 manifests that pin **absolute local paths** of the authorized source
dataset. Those manifests validate in place but are not portable and are rejected
by the GUI loader, which only accepts relative paths inside the dataset
directory (audit P2-2).

`tunnelome_core.dataset_bundle` turns a prepared manifest into a self-contained,
relocatable **dataset bundle** that can be moved/copied anywhere and opened
directly in the GUI without command-line configuration.

## Creating and verifying a bundle

```bash
python3 -m tunnelome_core.dataset_bundle create \
  --manifest /path/to/prepared/manifest.json \
  --report /path/to/prepared/compatibility_report.json \
  --output-dir /path/to/bundle \
  --label "CYP3A4 · 7KVH all 24"

python3 -m tunnelome_core.dataset_bundle verify /path/to/bundle
```

Or, after `pip install -e .`, use `tunnelome-dataset-bundle create ...` /
`tunnelome-dataset-bundle verify ...`.

`create` requires a new, non-existing destination and rejects overlap with the
source dataset; it never cleans an existing output or its sentinels. It validates
every pinned source (SHA256), copies it byte-for-byte to
`sources/<aa>/<sha16>/<original-filename>`, rewrites every `path` and
`origin_path` to a relative POSIX path, and stores `pre_bundle_origin_sha256`
to preserve evidence of the exact pre-relocation origin without retaining a
personal absolute path. It verifies that no absolute path remains,
runs the strict `import_ensemble` validation on the bundled manifest and writes
`bundle.json` (bundle id, label, source manifest hash, preparation metadata,
every bundled file hash/size, validation outcome). The original name is kept so
filename-based strict checks (e.g. `"<domain>-rotation.json"`) behave
identically. `--skip-import-check` skips the strict import; a rejected strict
import requires the explicit `--allow-rejected-import` opt-in and is recorded in
`bundle.json` (such a bundle cannot be loaded by the GUI, which uses the same
strict core validation).

## Bundle layout

```
<bundle>/
  bundle.json                        # file index + preparation metadata (relative paths only)
  manifest.json                      # schema 1.1 manifest with relative SHA256-pinned sources
  sources/<aa>/<sha16>/<filename>    # byte-identical pinned sources (structures, profiles,
                                     # MOLE subsets, transforms, MapSI evidence, labels, ...)
```

## Verifying a bundle (fail-closed)

`verify_bundle(bundle_dir)` (and `tunnelome-dataset-bundle verify`) checks:

- the exact regular-file inventory matches `bundle.json` (only `bundle.json`
  itself is excluded): extra unindexed files, missing files, symlinks, NTFS
  junctions (including empty ones and a linked bundle root), special
  entries, non-portable paths and case-fold collisions reject;
- every file listed in `bundle.json` exists, stays inside the bundle directory,
  matches its SHA256 and size;
- `manifest.json` matches its pinned hash and parses as schema 1.1;
- the bundled manifest contains **no absolute paths**;
- every pinned manifest source is relative, resolves inside the bundle and
  matches its SHA256.

Any mismatch raises `DatasetBundleError`; the GUI surfaces it as an actionable
error and never loads partial data.

## Opening in the GUI (no command-line configuration)

1. Start the GUI normally (`python3 -m tunnelome_gui`, or the platform launcher).
2. Click **Open prepared dataset…** in the header.
3. Enter the absolute folder path of the bundle and press **Open dataset**
   (or Enter).

The browser sends `POST /api/datasets/open` with `Content-Type: application/json`
(the loopback server rejects non-JSON or cross-origin requests). The server
verifies the bundle, registers it as dataset `bundle:<bundle-id>`, refreshes the
dataset catalog and loads it. Each request checks the complete metadata generation;
any changed inventory or file metadata triggers full SHA256 re-verification,
so ordinary file mutation after opening is rejected. A stable generation uses
the bounded verification cache; relocation always creates a new cache identity.

Optional: launch with `--datasets-dir <folder>` to list bundles already placed
in that folder at startup (the GUI open dialog still works without any CLI
flag). The same `datasets_dir` argument is available on
`tunnelome_gui.data.DatasetLoader` for tests/embedding.

## What the GUI shows for prepared datasets

- Structure / domain / chain / tunnel identities (`2VT4·A·D00·T1`),
  association status (`independently verified` vs `curated attested`) and member
  QC warnings for every tunnel.
- Attested external **classification labels** (e.g. channel_sorter class labels
  `s`, `NO`, `e`, `b`) as chips in the explorer/table, in synchronized selection
  and in the provenance/QC dialogs, with their pinned source path + SHA256 and
  the explicit note that they are not independently verified or interpreted as
  biological equivalence. Labels with ambiguous family meaning (`s`) carry no
  meaning.
- The declared **MOLE subset chain** (`mole_structure_chain_id`) for cross-chain
  members, with the cross-chain rigid-transform coverage policy (the strict
  importer verifies `R·p+t` over the declared chain's aligned atoms).
- Aligned structures in **PDB or mmCIF** format: the GUI validates the format
  from the source suffix (`mmcif` for `.cif`/`.mmcif`), validates mmCIF through
  the fail-closed `_atom_site` reader, and Mol* parses each structure with the
  matching `pdb`/`mmcif` parser in the shared reference frame, preserving
  tunnel–structure associations.
- Dataset-level provenance: bundle id, manifest SHA256, file count, preparation
  selection counts, dataset-wide inventory scope, selection-specific atom
  tolerance basis + selection digest, and strict import validation status.

## Verification trust model

**What is checked.** Before a bundle is used, every file is checked against the
SHA256 recorded in `bundle.json`, and every source pinned in `manifest.json`
against its own SHA256.

**Reuse.** A successful verification is reused only while a content generation
token is unchanged. The token is computed on every access from the full SHA256,
size and relative path of every file. Modification time, change time, inode
identity and sampled content are not used: on NTFS `st_ctime_ns` is the creation
time, so a same-size rewrite with a restored modification time leaves stat
metadata unchanged. The cost is one read of the whole bundle per access.

**Verified bytes are parsed bytes.** Within one operation each input file is read
once; the bytes that are hashed are the bytes that are parsed. A later operation
reads the files again.

**Limits.**

- `bundle.json` is not signed or pinned from outside. Anyone who can write the
  folder can change files and rewrite the index and manifest consistently; such a
  bundle verifies. Compare `manifest_sha256` with the value you received through a
  separate channel.
- A process running as the same user can modify the application itself; that is
  outside this model.
- Link checks are made on paths before they are used. An entry swapped for a
  link between a check and a later read is not detected by the link check; file
  content is still compared with its pinned SHA256.
- Only symlinks and junctions are rejected. Other reparse-point types (for
  example cloud-file placeholders) are read like ordinary entries, and folders
  above the bundle root may be links.
- Verification establishes file integrity, not scientific correctness.
  `curated_attested` associations remain attested, not independently verified.

