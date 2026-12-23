"""Regression tests for the Task 09B-2A scientific dataset import adapter.

Self-contained tests build synthetic datasets in temporary directories from the
bundled synthetic ensemble fixtures (structures, aligned PDBs, MOLE profiles,
MapSci evidence, rotation JSONs) and exercise:

* the minimal mmCIF structure reader (``tunnelome_core.mmcif``),
* serial-independent MOLE structure-subset verification and the explicit
  ``mole_structure_chain_id`` cross-chain declaration,
* ``tunnelome_core.import_prepare`` for both ``prepared-cyp`` and
  ``channel-sorter`` layouts, including explicit compatibility reporting
  (no silent drops) and SHA256-pinned classification labels.

Genuine CYP3A4 / GPCR dataset regression tests are skipped unless the
authorized dataset paths are provided via ``TUNNELOME_09B2A_P450_ROOT`` and
``TUNNELOME_09B2A_GPCR_RUN_DIR``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import SYNTHETIC_MANIFEST_PATH
from tunnelome_core import EnsembleImportError, import_ensemble
from tunnelome_core.ensemble import (
    _pdb_atoms,
    _structure_atoms,
    _verify_mole_structure,
)
from tunnelome_core.import_prepare import (
    ImportPreparationError,
    prepare_dataset,
    write_preparation_result,
)
from tunnelome_core.mmcif import (
    MMcifStructureError,
    read_mmcif_atoms,
    read_mmcif_atoms_text,
    read_mmcif_entry_id,
)

SYNTHETIC_DIR = SYNTHETIC_MANIFEST_PATH.parent / "fixtures"
P450_ENV = "TUNNELOME_09B2A_P450_ROOT"
GPCR_ENV = "TUNNELOME_09B2A_GPCR_RUN_DIR"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pdb_to_mmcif(pdb_path: Path, entry_id: str) -> str:
    """Convert synthetic PDB ATOM records into a minimal author-numbered mmCIF."""
    columns = (
        "group_PDB", "id", "type_symbol", "label_atom_id", "label_alt_id",
        "label_comp_id", "label_asym_id", "label_entity_id", "label_seq_id",
        "pdbx_PDB_ins_code", "Cartn_x", "Cartn_y", "Cartn_z", "occupancy",
        "B_iso_or_equiv", "pdbx_formal_charge", "auth_seq_id", "auth_comp_id",
        "auth_asym_id", "auth_atom_id", "pdbx_PDB_model_num",
    )
    out = [
        f"data_{entry_id.upper()}",
        "#",
        f"_entry.id   {entry_id.upper()}",
        "#",
        "loop_",
        *[f"_atom_site.{name}" for name in columns],
    ]
    for line in pdb_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("ATOM  "):
            continue
        serial = int(line[6:11])
        atom = line[12:16].strip()
        altloc = line[16].strip() or "."
        component = line[17:20].strip()
        chain = line[21].strip()
        resseq = int(line[22:26])
        insertion = line[26].strip() or "?"
        x, y, z = line[30:38].strip(), line[38:46].strip(), line[46:54].strip()
        out.append(
            " ".join(
                [
                    "ATOM", str(serial), atom[0], atom, altloc, component, chain,
                    "1", "1", insertion, x, y, z, "1.00", "20.00", "?",
                    str(resseq), component, chain, atom, "1",
                ]
            )
        )
    out.append("#")
    return "\n".join(out) + "\n"


def _set_chain(line: str, chain: str, serial: int) -> str:
    return line[:6] + f"{serial:5d}" + line[11:21] + chain + line[22:]


def build_prepared_cyp(root: Path) -> None:
    """Create a synthetic ``prepared-cyp`` dataset directory from bundled fixtures."""
    for directory in (
        "pdb", "pdb_overprot_aligned", "overprot_out/domain_info",
        "overprot_out/cif_cealign", "overprot_out/mapsci",
    ):
        (root / directory).mkdir(parents=True, exist_ok=True)
    for pdb_id in ("9sy1", "9sy2"):
        upper = pdb_id.upper()
        domain = f"{pdb_id}_A_01"
        shutil.copyfile(SYNTHETIC_DIR / "structures" / f"{upper}.pdb", root / "pdb" / f"{upper}.pdb")
        shutil.copyfile(
            SYNTHETIC_DIR / "aligned" / f"{upper}_overprot.pdb",
            root / "pdb_overprot_aligned" / f"{upper}_overprot.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "overprot" / "domain_info" / f"{domain}.json",
            root / "overprot_out" / "domain_info" / f"{domain}.json",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "overprot" / "rotations" / f"{domain}-rotation.json",
            root / "overprot_out" / "cif_cealign" / f"{domain}-rotation.json",
        )
        mole_dir = root / "mole_out" / pdb_id
        for directory in ("pdb/profile", "pdb/structure", "pymol"):
            (mole_dir / directory).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1.pdb",
            mole_dir / "pdb" / "profile" / "tunnel_1.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1_structure.pdb",
            mole_dir / "pdb" / "structure" / "tunnel_1.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "complex.py",
            mole_dir / "pymol" / "complex.py",
        )
    for name in ("mapsci_input.txt", "alignment.log", "alignment.pir", "alignment.mat", "consensus.cif"):
        shutil.copyfile(
            SYNTHETIC_DIR / "overprot" / "mapsci" / name,
            root / "overprot_out" / "mapsci" / name,
        )


def add_chain_b_tunnel(root: Path) -> None:
    """Add a synthetic chain-B tunnel (renumbered serials) to a prepared-cyp dir."""
    structure = root / "pdb" / "9SY1.pdb"
    aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
    for path in (structure, aligned):
        lines = path.read_text(encoding="utf-8").splitlines()
        atom_lines = [line for line in lines if line.startswith("ATOM  ")]
        chain_b = [
            _set_chain(line, "B", 1000 + index + 1) for index, line in enumerate(atom_lines)
        ]
        rebuilt = [line for line in lines if not line.startswith("ATOM  ") and line != "END"]
        rebuilt.extend(atom_lines)
        rebuilt.extend(chain_b)
        rebuilt.append("END")
        path.write_text("\n".join(rebuilt) + "\n", encoding="utf-8")
    mole_dir = root / "mole_out" / "9sy1"
    profile_lines = (mole_dir / "pdb" / "profile" / "tunnel_1.pdb").read_text(
        encoding="utf-8"
    ).splitlines()
    tunnel_2_profile = []
    for line in profile_lines:
        if line.startswith("HETATM"):
            line = line[:22] + f"{2:4d}" + line[26:]
        tunnel_2_profile.append(line)
    (mole_dir / "pdb" / "profile" / "tunnel_2.pdb").write_text(
        "\n".join(tunnel_2_profile) + "\n", encoding="utf-8"
    )
    chain_b_lines = [
        line
        for line in structure.read_text(encoding="utf-8").splitlines()
        if line.startswith("ATOM  ") and line[21] == "B"
    ][:3]
    subset = [
        line[:6] + f"{index:5d}" + line[11:]
        for index, line in enumerate(chain_b_lines, start=1)
    ]
    (mole_dir / "pdb" / "structure" / "tunnel_2.pdb").write_text(
        "\n".join(subset) + "\n", encoding="utf-8"
    )
    (mole_dir / "pymol" / "complex.py").unlink()


def build_sorter_run(run_dir: Path) -> None:
    """Create a synthetic ``channel-sorter`` run directory from bundled fixtures."""
    for directory in (
        "tunnels", "overprot/mapsci", "overprot/domain_info",
        "overprot/cif_cealign", "annotation", "cifs", "s",
    ):
        (run_dir / directory).mkdir(parents=True, exist_ok=True)
    replacements = {"9sy1_A_01": "9sy1A00", "9sy2_A_01": "9sy2A00"}
    for name in ("mapsci_input.txt", "alignment.log", "alignment.pir", "alignment.mat", "consensus.cif"):
        text = (SYNTHETIC_DIR / "overprot" / "mapsci" / name).read_text(encoding="utf-8")
        for old, new in replacements.items():
            text = text.replace(old, new)
        (run_dir / "overprot" / "mapsci" / name).write_text(text, encoding="utf-8")
    for pdb_id in ("9sy1", "9sy2"):
        upper = pdb_id.upper()
        domain = f"{pdb_id}A00"
        (run_dir / "overprot" / "domain_info" / f"{domain}.json").write_text(
            json.dumps(
                {"pdb": pdb_id, "chain_id": "A", "domain": domain, "ranges": "1:6"},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "overprot" / "rotations" / f"{pdb_id}_A_01-rotation.json",
            run_dir / "overprot" / "cif_cealign" / f"{domain}-rotation.json",
        )
        (run_dir / "annotation" / f"{pdb_id}.cif").write_text(
            pdb_to_mmcif(SYNTHETIC_DIR / "structures" / f"{upper}.pdb", upper),
            encoding="utf-8",
        )
        (run_dir / "cifs" / f"{pdb_id}A_rot.cif").write_text(
            pdb_to_mmcif(SYNTHETIC_DIR / "aligned" / f"{upper}_overprot.pdb", upper),
            encoding="utf-8",
        )
        domain_dir = run_dir / "tunnels" / domain
        (domain_dir / "pdb" / "profile").mkdir(parents=True)
        (domain_dir / "pdb" / "structure").mkdir(parents=True)
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1.pdb",
            domain_dir / "pdb" / "profile" / "tunnel_1.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1_structure.pdb",
            domain_dir / "pdb" / "structure" / "tunnel_1.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1.pdb",
            domain_dir / "pdb" / "profile" / "pore_1.pdb",
        )
        shutil.copyfile(
            SYNTHETIC_DIR / "mole" / pdb_id / "tunnel_1.pdb",
            run_dir / "s" / f"tunnel_{domain}_1.pdb",
        )


def _env_dir(name: str) -> Path | None:
    value = os.environ.get(name)
    if not value:
        return None
    path = Path(value)
    return path if path.is_dir() else None


class MMcifReaderTests(unittest.TestCase):
    def test_mmcif_reader_matches_pdb_reader_for_same_atoms(self):
        pdb = SYNTHETIC_DIR / "structures" / "9SY1.pdb"
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "9sy1.cif"
            cif.write_text(pdb_to_mmcif(pdb, "9SY1"), encoding="utf-8")
            self.assertEqual(read_mmcif_entry_id(cif), "9SY1")
            pdb_atoms = _pdb_atoms(pdb, None, "pdb")
            cif_atoms = _structure_atoms(cif, None, "cif")
            self.assertEqual(set(cif_atoms), set(pdb_atoms))
            for key, value in pdb_atoms.items():
                self.assertEqual(cif_atoms[key], value)
            only_a = _structure_atoms(cif, "A", "cif")
            self.assertEqual(len(only_a), 6)
            self.assertEqual(len(read_mmcif_atoms(cif, chain_id="A")), 6)

    def test_entry_id_falls_back_to_data_block(self):
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "x.cif"
            cif.write_text(
                "data_9SY2\nloop_\n_atom_site.group_PDB\nATOM\n#\n", encoding="utf-8"
            )
            self.assertEqual(read_mmcif_entry_id(cif), "9SY2")

    def test_malformed_coordinate_raises(self):
        text = pdb_to_mmcif(SYNTHETIC_DIR / "structures" / "9SY1.pdb", "9SY1")
        broken = text.replace(" -10.000 ", " --5.424 ", 1)
        self.assertNotEqual(text, broken)
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "broken.cif"
            cif.write_text(broken, encoding="utf-8")
            with self.assertRaisesRegex(MMcifStructureError, "invalid numeric value"):
                read_mmcif_atoms(cif, chain_id="A")

    def test_duplicate_atom_identity_raises(self):
        text = pdb_to_mmcif(SYNTHETIC_DIR / "structures" / "9SY1.pdb", "9SY1")
        lines = text.splitlines()
        first_row = next(line for line in lines if line.startswith("ATOM "))
        duplicated = "\n".join(lines[:-1]) + "\n" + first_row + "\n#\n"
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "duplicate.cif"
            cif.write_text(duplicated, encoding="utf-8")
            with self.assertRaisesRegex(MMcifStructureError, "duplicate ATOM identity"):
                read_mmcif_atoms(cif)

    def test_missing_atom_site_loop_raises(self):
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "empty.cif"
            cif.write_text("data_9SY1\n_entry.id 9SY1\n", encoding="utf-8")
            with self.assertRaisesRegex(MMcifStructureError, "no _atom_site loop"):
                read_mmcif_atoms(cif)

    def test_text_reader_matches_path_reader(self):
        pdb = SYNTHETIC_DIR / "structures" / "9SY1.pdb"
        text = pdb_to_mmcif(pdb, "9SY1")
        with tempfile.TemporaryDirectory() as directory:
            cif = Path(directory) / "9sy1.cif"
            cif.write_text(text, encoding="utf-8")
            self.assertEqual(
                read_mmcif_atoms_text(text, chain_id="A"),
                read_mmcif_atoms(cif, chain_id="A"),
            )
            self.assertEqual(
                read_mmcif_atoms_text(text),
                read_mmcif_atoms(cif),
            )


class MoleStructureChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = _pdb_atoms(SYNTHETIC_DIR / "structures" / "9SY1.pdb", "A", "orig")
        cls.mole = _pdb_atoms(
            SYNTHETIC_DIR / "mole" / "9sy1" / "tunnel_1_structure.pdb", "A", "mole"
        )

    def test_exact_subset_accepts_re_serialised_atoms(self):
        renumbered = {}
        for index, (key, value) in enumerate(self.mole.items(), start=101):
            model, _serial, chain, atom, altloc, comp, resseq, icode = key
            renumbered[(model, index, chain, atom, altloc, comp, resseq, icode)] = value
        report = _verify_mole_structure(self.original, renumbered, chain_id="A")
        self.assertTrue(report["exact_source_subset"])
        self.assertEqual(report["matched_atom_count"], 3)
        self.assertEqual(report["serial_reserialised_atom_count"], 3)
        self.assertEqual(report["serial_preserving_matches"], 0)

    def test_coordinate_mismatch_is_rejected(self):
        tampered = dict(self.mole)
        key = next(iter(tampered))
        x, y, z = tampered[key]
        tampered[key] = (x + 0.001, y, z)
        with self.assertRaisesRegex(ValueError, "coordinate mismatches"):
            _verify_mole_structure(self.original, tampered, chain_id="A")

    def test_declared_chain_must_match_observed_single_chain(self):
        with self.assertRaisesRegex(
            ValueError, "do not equal the declared mole_structure_chain_id"
        ):
            _verify_mole_structure(self.original, self.mole, chain_id="B")

    def test_multiple_observed_chains_are_rejected(self):
        mixed = dict(self.mole)
        key, value = next(iter(self.mole.items()))
        model, serial, _chain, atom, altloc, comp, resseq, icode = key
        mixed[(model, serial + 50, "B", atom, altloc, comp, resseq, icode)] = value
        with self.assertRaisesRegex(
            ValueError, "do not equal the declared mole_structure_chain_id"
        ):
            _verify_mole_structure(self.original, mixed, chain_id="A")


class PreparedCypAdapterTests(unittest.TestCase):
    COMMON = {
        "dataset_kind": "prepared-cyp",
        "protein": "SYNTHETIC",
        "cross_member_max_rmsd": 1.0,
        "cross_member_min_matched": 6,
    }

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "prepared"
        build_prepared_cyp(cls.root)
        cls.result = prepare_dataset(
            root=cls.root, ensemble_id="synthetic-prepared", **cls.COMMON
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_manifest_imports_and_report_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = write_preparation_result(self.result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
        self.assertEqual(imported.qc_report["status"], "pass")
        self.assertEqual(imported.qc_report["accepted_member_count"], 2)
        self.assertEqual(imported.qc_report["rejected_input_count"], 0)
        summary = imported.qc_report["association_summary"]
        self.assertEqual(summary["independently_verified_count"], 2)
        self.assertEqual(summary["curated_attested_count"], 0)
        report = self.result["report"]
        self.assertEqual(report["inventory"]["structure_count"], 2)
        self.assertEqual(report["inventory"]["tunnel_count"], 2)
        self.assertEqual(report["inventory"]["compatible_member_count"], 2)
        self.assertEqual(report["inventory"]["incompatible_member_count"], 0)
        self.assertEqual(report["transform_residual_diagnostics"]["measured_domain_count"], 2)
        self.assertLessEqual(
            report["transform_residual_diagnostics"]["max_max_residual_angstrom"], 0.0015
        )
        self.assertEqual(report["classifications"]["labeled_member_count"], 0)
        for member in self.result["manifest"]["members"]:
            self.assertNotIn("classification_labels", member)
            self.assertNotIn("mole_structure_chain_id", member)

    def test_report_enumerates_incompatible_without_silent_drop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "prepared"
            shutil.copytree(self.root, root)
            (root / "mole_out" / "9sy2" / "pdb" / "structure" / "tunnel_1.pdb").unlink()
            result = prepare_dataset(
                root=root, ensemble_id="synthetic-prepared-incomplete", **self.COMMON
            )
            report = result["report"]
            self.assertEqual(report["inventory"]["compatible_member_count"], 1)
            self.assertEqual(report["inventory"]["incompatible_member_count"], 1)
            self.assertEqual(len(result["manifest"]["members"]), 1)
            incompatible = report["incompatible"]
            self.assertEqual(len(incompatible), 1)
            self.assertEqual(incompatible[0]["member_id"], "9sy2_A_01_tunnel_1")
            self.assertTrue(
                any(
                    blocker.startswith("missing_mole_structure")
                    for blocker in incompatible[0]["blockers"]
                )
            )
            self.assertIn("missing_mole_structure", report["inventory"]["blocker_counts"])
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
            self.assertEqual(imported.qc_report["accepted_member_count"], 1)

    def test_selection_filters_and_incompatible_selection_fails(self):
        selected = prepare_dataset(
            root=self.root, ensemble_id="sel", include_pdbs=["9sy2"], **self.COMMON
        )
        self.assertEqual(
            [member["member_id"] for member in selected["manifest"]["members"]],
            ["9sy2_A_01_tunnel_1"],
        )
        by_tunnel = prepare_dataset(
            root=self.root, ensemble_id="sel2", include_tunnels=["9sy1:1"], **self.COMMON
        )
        self.assertEqual(
            [member["member_id"] for member in by_tunnel["manifest"]["members"]],
            ["9sy1_A_01_tunnel_1"],
        )
        with self.assertRaisesRegex(ImportPreparationError, "matched nothing"):
            prepare_dataset(
                root=self.root, ensemble_id="sel3", include_pdbs=["9zzz"], **self.COMMON
            )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "prepared"
            shutil.copytree(self.root, root)
            (root / "mole_out" / "9sy2" / "pdb" / "structure" / "tunnel_1.pdb").unlink()
            with self.assertRaisesRegex(ImportPreparationError, "incompatible"):
                prepare_dataset(
                    root=root, ensemble_id="sel4", include_pdbs=["9sy2"], **self.COMMON
                )

    def test_chain_b_tunnel_requires_explicit_chain_and_imports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "prepared_chain_b"
            build_prepared_cyp(root)
            add_chain_b_tunnel(root)
            result = prepare_dataset(
                root=root,
                ensemble_id="synthetic-chain-b",
                association_policy="allow_attested",
                **self.COMMON,
            )
            report = result["report"]
            self.assertEqual(report["inventory"]["tunnel_count"], 3)
            self.assertEqual(report["inventory"]["compatible_member_count"], 3)
            self.assertEqual(report["inventory"]["cross_chain_mole_structure_count"], 1)
            chain_b_members = [
                member
                for member in result["manifest"]["members"]
                if member.get("mole_structure_chain_id") == "B"
            ]
            self.assertEqual(len(chain_b_members), 1)
            self.assertEqual(chain_b_members[0]["member_id"], "9sy1_A_01_tunnel_2")
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
            self.assertEqual(imported.qc_report["status"], "warnings")
            self.assertEqual(imported.qc_report["accepted_member_count"], 3)
            summary = imported.qc_report["association_summary"]
            self.assertEqual(summary["curated_attested_count"], 2)
            self.assertEqual(summary["independently_verified_count"], 1)
            members = {
                member["member_id"]: member for member in imported.ensemble["members"]
            }
            member = members["9sy1_A_01_tunnel_2"]
            self.assertEqual(member["mole_structure_chain_id"], "B")
            association = member["mole_structure_association"]
            self.assertEqual(association["observed_mole_structure_chains"], ["B"])
            self.assertEqual(association["mole_structure_chain_id"], "B")
            self.assertEqual(association["serial_reserialised_atom_count"], 3)
            self.assertEqual(association["matched_atom_count"], 3)
            manifest = json.loads(
                Path(paths["manifest"]["path"]).read_text(encoding="utf-8")
            )
            for member_spec in manifest["members"]:
                member_spec.pop("mole_structure_chain_id", None)
            stripped = Path(directory) / "manifest_no_chain.json"
            stripped.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            with self.assertRaises(EnsembleImportError) as ctx:
                import_ensemble(stripped)
            reasons = [entry["reason"] for entry in ctx.exception.report["rejected_inputs"]]
            self.assertTrue(
                any("do not equal the declared" in reason for reason in reasons)
            )


class ChannelSorterAdapterTests(unittest.TestCase):
    COMMON = {
        "dataset_kind": "channel-sorter",
        "protein": "SYNTHETIC",
        "association_policy": "allow_attested",
        "cross_member_max_rmsd": 1.0,
        "cross_member_min_matched": 6,
    }

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.run_dir = Path(cls._tmp.name) / "run"
        build_sorter_run(cls.run_dir)
        cls.result = prepare_dataset(
            root=cls.run_dir, ensemble_id="synthetic-sorter", **cls.COMMON
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_report_inventory_labels_and_pore_enumeration(self):
        report = self.result["report"]
        self.assertEqual(report["inventory"]["domain_count"], 2)
        self.assertEqual(report["inventory"]["tunnel_count"], 2)
        self.assertEqual(report["inventory"]["compatible_member_count"], 2)
        self.assertEqual(report["inventory"]["incompatible_member_count"], 0)
        self.assertEqual(report["classifications"]["class_directories"], ["s"])
        self.assertEqual(report["classifications"]["labeled_member_count"], 2)
        self.assertEqual(
            report["excluded_profile_files"],
            {"9sy1A00": ["pore_1.pdb"], "9sy2A00": ["pore_1.pdb"]},
        )
        self.assertEqual(report["overprot_domains_without_tunnel_directory"], [])
        self.assertEqual(report["transform_residual_diagnostics"]["measured_domain_count"], 2)
        self.assertEqual(report["inventory"]["run_evidence_present_count"], 0)
        for record in report["members"]:
            self.assertEqual(record["expected_association"], "curated_attested_only")

    def test_manifest_imports_attested_with_pinned_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = write_preparation_result(self.result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
        self.assertEqual(imported.qc_report["status"], "warnings")
        self.assertEqual(imported.qc_report["accepted_member_count"], 2)
        self.assertEqual(imported.qc_report["rejected_input_count"], 0)
        summary = imported.qc_report["association_summary"]
        self.assertEqual(summary["curated_attested_count"], 2)
        self.assertEqual(summary["independently_verified_count"], 0)
        members = {member["member_id"]: member for member in imported.ensemble["members"]}
        member = members["9sy1A00_tunnel_1"]
        self.assertEqual(len(member["classification_labels"]), 1)
        label = member["classification_labels"][0]
        self.assertEqual(label["label"], "s")
        self.assertEqual(label["scheme"], "channel_sorter_class_directory")
        self.assertNotIn("meaning", label)
        self.assertIn("not independently computed", label["verification"])
        self.assertIn("attested external classification label", label["verification"])
        self.assertEqual(
            label["source"]["sha256"],
            sha256(self.run_dir / "s" / "tunnel_9sy1A00_1.pdb"),
        )
        self.assertEqual(member["structure_evidence"]["structure_format"], "mmcif")
        self.assertTrue(member["mole_structure_association"]["exact_source_subset"])

    def test_selection_inventory_counts_labels_and_attested(self):
        report = self.result["report"]
        self.assertEqual(report["inventory"]["scope"], "dataset_wide_discovery")
        selection = report["selection_inventory"]
        self.assertEqual(selection["scope"], "selected_manifest_members")
        self.assertEqual(selection["tunnel_count"], 2)
        self.assertEqual(selection["structure_count"], 2)
        self.assertEqual(selection["domain_count"], 2)
        self.assertEqual(selection["labeled_member_count"], 2)
        self.assertEqual(selection["cross_chain_mole_structure_count"], 0)
        self.assertEqual(
            report["selection"]["selected_expected_association"]["curated_attested_only"], 2
        )
        self.assertEqual(len(report["selection"]["selection_digest"]), 64)

    def test_tampered_label_source_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory) / "run"
            shutil.copytree(self.run_dir, run_dir)
            result = prepare_dataset(
                root=run_dir, ensemble_id="synthetic-sorter-tampered", **self.COMMON
            )
            paths = write_preparation_result(result, directory)
            label_file = run_dir / "s" / "tunnel_9sy1A00_1.pdb"
            label_file.write_text(
                label_file.read_text(encoding="utf-8") + "\n", encoding="utf-8"
            )
            with self.assertRaises(EnsembleImportError) as ctx:
                import_ensemble(paths["manifest"]["path"])
            reasons = [entry["reason"] for entry in ctx.exception.report["rejected_inputs"]]
            self.assertTrue(any("SHA256 mismatch" in reason for reason in reasons))


@unittest.skipIf(
    _env_dir(P450_ENV) is None,
    f"Set {P450_ENV} to an authorized prepared CYP3A4 dataset root (P450) "
    "to run genuine CYP3A4 adapter tests",
)
class GenuineCypAdapterTests(unittest.TestCase):
    def test_full_p450_all_112_members_compatible(self):
        result = prepare_dataset(
            dataset_kind="prepared-cyp",
            root=_env_dir(P450_ENV),
            ensemble_id="genuine-cyp-all112",
            protein="CYP3A4",
            required_structure_text="CYTOCHROME P450 3A4",
        )
        report = result["report"]
        self.assertEqual(report["inventory"]["structure_count"], 11)
        self.assertEqual(report["inventory"]["tunnel_count"], 112)
        self.assertEqual(report["inventory"]["compatible_member_count"], 112)
        self.assertEqual(report["inventory"]["incompatible_member_count"], 0)
        self.assertEqual(report["inventory"]["cross_chain_mole_structure_count"], 14)
        self.assertEqual(report["inventory"]["run_evidence_present_count"], 112)
        self.assertEqual(len(result["manifest"]["members"]), 112)
        chain_b = [
            member
            for member in result["manifest"]["members"]
            if member.get("mole_structure_chain_id") == "B"
        ]
        self.assertEqual(len(chain_b), 14)
        self.assertTrue(all(member["domain_id"] == "7kvh_A_01" for member in chain_b))

    def test_7kvh_all_24_tunnels_import_independently_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            result = prepare_dataset(
                dataset_kind="prepared-cyp",
                root=_env_dir(P450_ENV),
                ensemble_id="genuine-cyp-7kvh-all24",
                protein="CYP3A4",
                required_structure_text="CYTOCHROME P450 3A4",
                include_pdbs=["7kvh"],
            )
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
        self.assertEqual(imported.qc_report["status"], "pass")
        self.assertEqual(imported.qc_report["accepted_member_count"], 24)
        self.assertEqual(imported.qc_report["rejected_input_count"], 0)
        summary = imported.qc_report["association_summary"]
        self.assertEqual(summary["independently_verified_count"], 24)
        self.assertEqual(summary["curated_attested_count"], 0)
        members = {
            member["member_id"]: member for member in imported.ensemble["members"]
        }
        self.assertEqual(len(members), 24)
        chain_b = [
            member for member in members.values() if member["mole_structure_chain_id"] == "B"
        ]
        self.assertEqual(len(chain_b), 14)
        member = members["7kvh_A_01_tunnel_7"]
        self.assertEqual(
            member["mole_structure_association"]["observed_mole_structure_chains"], ["B"]
        )
        self.assertGreater(
            member["mole_structure_association"]["serial_reserialised_atom_count"], 0
        )
        self.assertTrue(member["mole_association"]["independently_verified"])
        self.assertLess(member["transform_association"]["max_residual_angstrom"], 0.0015)


GPCR_REPRESENTATIVE_DOMAINS = (
    "2vt4A00",
    "3zpqA00",
    "4gpoA00",
    "5a8eA00",
    "6tkoA",
)


@unittest.skipIf(
    _env_dir(GPCR_ENV) is None,
    f"Set {GPCR_ENV} to the authorized GPCR channel_sorter run directory "
    "(generated-tunnels-list_P07700-...) to run genuine GPCR adapter tests",
)
class GenuineGpcrAdapterTests(unittest.TestCase):
    def test_full_run_inventory_and_representative_attested_import(self):
        with tempfile.TemporaryDirectory() as directory:
            result = prepare_dataset(
                dataset_kind="channel-sorter",
                root=_env_dir(GPCR_ENV),
                ensemble_id="genuine-gpcr-p07700-representative",
                protein="ADRB2 (P07700)",
                association_policy="allow_attested",
                atom_rms_tolerance=0.05,
                atom_max_tolerance=0.15,
                tolerance_basis=(
                    "measured OverProt rotated-CIF coordinate truncation envelope "
                    "across clean P07700 domains (max RMS 0.0287 A / max 0.1306 A); "
                    "explicit GPCR source-format tolerance, not the alpha.3 PDB default"
                ),
                cross_member_max_rmsd=2.5,
                cross_member_min_matched=250,
                cross_member_note=(
                    "Measured no-fit matched-CA RMSD across the five selected ADRB2 "
                    "domains in the shared OverProt/MapSci frame: 0.88-2.44 A "
                    "(min matched CA 266); dataset-specific QC values."
                ),
                include_domains=list(GPCR_REPRESENTATIVE_DOMAINS),
            )
            report = result["report"]
            self.assertEqual(report["inventory"]["domain_count"], 49)
            self.assertEqual(report["inventory"]["tunnel_count"], 489)
            self.assertEqual(
                report["inventory"]["compatible_member_count"]
                + report["inventory"]["incompatible_member_count"],
                489,
            )
            self.assertGreater(report["inventory"]["incompatible_member_count"], 0)
            self.assertIn(
                "mole_structure_multiple_chains_unsupported",
                report["inventory"]["blocker_counts"],
            )
            self.assertEqual(report["classifications"]["class_directories"], ["NO", "s"])
            self.assertEqual(len(result["manifest"]["members"]), 47)
            self.assertTrue(report["tolerances"]["non_default"])
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
        self.assertEqual(imported.qc_report["accepted_member_count"], 47)
        self.assertEqual(imported.qc_report["rejected_input_count"], 0)
        summary = imported.qc_report["association_summary"]
        self.assertEqual(summary["curated_attested_count"], 47)
        self.assertEqual(summary["independently_verified_count"], 0)
        members = {
            member["member_id"]: member for member in imported.ensemble["members"]
        }
        member = members["2vt4A00_tunnel_1"]
        self.assertEqual(member["classification_labels"][0]["label"], "s")
        self.assertTrue(member["mole_structure_association"]["exact_source_subset"])


class CrossChainTransformCoverageTests(unittest.TestCase):
    """Task 09B-3 / audit P2-1: rigid-transform coverage of declared subset chains."""

    COMMON = {
        "dataset_kind": "prepared-cyp",
        "protein": "SYNTHETIC",
        "association_policy": "allow_attested",
        "cross_member_max_rmsd": 1.0,
        "cross_member_min_matched": 6,
    }

    @staticmethod
    def _fixture(directory: Path) -> Path:
        root = directory / "prepared_chain_b"
        build_prepared_cyp(root)
        add_chain_b_tunnel(root)
        return root

    def _prepare(self, root: Path):
        return prepare_dataset(
            root=root, ensemble_id="synthetic-chain-coverage", **self.COMMON
        )

    def test_cross_chain_coverage_is_measured_and_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._fixture(Path(directory))
            result = self._prepare(root)
            record = next(
                item
                for item in result["report"]["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            self.assertEqual(record["status"], "compatible")
            coverage = record["cross_chain_transform_coverage"]
            self.assertIsNotNone(coverage)
            self.assertEqual(coverage["residual_status"], "measured")
            self.assertEqual(coverage["chain_id"], "B")
            self.assertEqual(coverage["shared_atom_keys"], 6)
            self.assertEqual(coverage["rms_residual_angstrom"], 0.0)
            self.assertEqual(coverage["max_residual_angstrom"], 0.0)
            summary = result["report"]["cross_chain_transform_coverage"]
            self.assertEqual(summary["checked_tunnel_count"], 1)
            self.assertEqual(summary["measured_count"], 1)
            self.assertEqual(summary["failed_count"], 0)
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
            member = next(
                item
                for item in imported.ensemble["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            evidence = member["cross_chain_transform_association"]
            self.assertEqual(evidence["matched_atom_count"], 6)
            self.assertEqual(evidence["chain_id"], "B")
            self.assertEqual(evidence["chain_role"], "declared_mole_structure_chain")
            self.assertLess(evidence["max_residual_angstrom"], 0.0015)

    def test_serial_renumbered_aligned_declared_chain_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._fixture(Path(directory))
            aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
            lines = aligned.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if line.startswith("ATOM  ") and line[21] == "B":
                    serial = int(line[6:11]) + 500
                    lines[index] = line[:6] + f"{serial:5d}" + line[11:]
            aligned.write_text("\n".join(lines) + "\n", encoding="utf-8")
            result = self._prepare(root)
            record = next(
                item
                for item in result["report"]["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            self.assertEqual(record["status"], "compatible")
            coverage = record["cross_chain_transform_coverage"]
            self.assertEqual(coverage["residual_status"], "measured")
            self.assertEqual(coverage["shared_atom_keys"], 6)
            self.assertEqual(coverage["serial_preserving_matches"], 0)
            self.assertEqual(coverage["rms_residual_angstrom"], 0.0)
            self.assertIn("serial-independent", coverage["atom_identity_basis"])
            paths = write_preparation_result(result, directory)
            imported = import_ensemble(paths["manifest"]["path"])
            member = next(
                item
                for item in imported.ensemble["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            evidence = member["cross_chain_transform_association"]
            self.assertEqual(evidence["matched_atom_count"], 6)
            self.assertEqual(evidence["serial_preserving_matches"], 0)
            self.assertIn("serial-independent", evidence["atom_identity_basis"])

    def test_missing_aligned_declared_chain_blocks_adapter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._fixture(Path(directory))
            aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
            lines = [
                line
                for line in aligned.read_text(encoding="utf-8").splitlines()
                if not (line.startswith("ATOM  ") and line[21] == "B")
            ]
            aligned.write_text("\n".join(lines) + "\n", encoding="utf-8")
            result = self._prepare(root)
            record = next(
                item
                for item in result["report"]["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            self.assertEqual(record["status"], "incompatible")
            self.assertTrue(
                any(
                    blocker.startswith(
                        "cross_chain_transform_coverage_missing_declared_chain:B"
                    )
                    for blocker in record["blockers"]
                ),
                record["blockers"],
            )
            self.assertEqual(
                result["report"]["cross_chain_transform_coverage"]["failed_count"], 1
            )
            self.assertEqual(
                [member["member_id"] for member in result["manifest"]["members"]],
                ["9sy1_A_01_tunnel_1", "9sy2_A_01_tunnel_1"],
            )
            with self.assertRaisesRegex(ImportPreparationError, "incompatible"):
                prepare_dataset(
                    root=root,
                    ensemble_id="chain-b-selected",
                    include_tunnels=["9sy1:2"],
                    **self.COMMON,
                )


class CrossChainTransformCoverageRejectionTests(CrossChainTransformCoverageTests):
    """Negative regression tests: missing/inconsistent aligned-chain evidence."""

    def test_inconsistent_aligned_declared_chain_blocks_adapter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._fixture(Path(directory))
            aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
            lines = aligned.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if line.startswith("ATOM  ") and line[21] == "B":
                    shifted = float(line[30:38]) + 0.05
                    lines[index] = line[:30] + f"{shifted:8.3f}" + line[38:]
                    break
            aligned.write_text("\n".join(lines) + "\n", encoding="utf-8")
            result = self._prepare(root)
            record = next(
                item
                for item in result["report"]["members"]
                if item["member_id"] == "9sy1_A_01_tunnel_2"
            )
            self.assertEqual(record["status"], "incompatible")
            self.assertTrue(
                any(
                    blocker.startswith(
                        "cross_chain_transform_residual_exceeds_manifest_tolerance:chain=B"
                    )
                    for blocker in record["blockers"]
                ),
                record["blockers"],
            )

    @staticmethod
    def _updated_manifest(base: Path, digest: str) -> Path:
        manifest_path = base / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for member in manifest["members"]:
            if member["pdb_id"] == "9sy1":
                member["aligned_structure"]["sha256"] = digest
        tampered = base / "manifest_tampered_aligned.json"
        tampered.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return tampered

    def test_importer_rejects_missing_aligned_declared_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = self._fixture(base)
            result = self._prepare(root)
            write_preparation_result(result, base)
            aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
            lines = [
                line
                for line in aligned.read_text(encoding="utf-8").splitlines()
                if not (line.startswith("ATOM  ") and line[21] == "B")
            ]
            aligned.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tampered = self._updated_manifest(base, sha256(aligned))
            with self.assertRaises(EnsembleImportError) as caught:
                import_ensemble(tampered)
            rejected = caught.exception.report["rejected_inputs"]
            self.assertTrue(
                any(
                    entry["member_id"] == "9sy1_A_01_tunnel_2"
                    and "cross-chain transform coverage cannot be verified"
                    in entry["reason"]
                    for entry in rejected
                ),
                rejected,
            )
            accepted_ids = [
                member["member_id"]
                for member in caught.exception.report["accepted_members"]
            ]
            self.assertEqual(accepted_ids, ["9sy1_A_01_tunnel_1", "9sy2_A_01_tunnel_1"])

    def test_importer_rejects_inconsistent_aligned_declared_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = self._fixture(base)
            result = self._prepare(root)
            write_preparation_result(result, base)
            aligned = root / "pdb_overprot_aligned" / "9SY1_overprot.pdb"
            lines = aligned.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if line.startswith("ATOM  ") and line[21] == "B":
                    shifted = float(line[30:38]) + 0.05
                    lines[index] = line[:30] + f"{shifted:8.3f}" + line[38:]
                    break
            aligned.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tampered = self._updated_manifest(base, sha256(aligned))
            with self.assertRaises(EnsembleImportError) as caught:
                import_ensemble(tampered)
            rejected = caught.exception.report["rejected_inputs"]
            self.assertTrue(
                any(
                    entry["member_id"] == "9sy1_A_01_tunnel_2"
                    and "cross-chain rigid-transform coverage failed" in entry["reason"]
                    and "incorrect structure-transform association" in entry["reason"]
                    for entry in rejected
                ),
                rejected,
            )


class ToleranceBasisAndInventoryTests(unittest.TestCase):
    """Task 09B-3 / audit P2-3, P2-4: selection-specific basis and inventories."""

    COMMON = {
        "dataset_kind": "prepared-cyp",
        "protein": "SYNTHETIC",
        "cross_member_max_rmsd": 1.0,
        "cross_member_min_matched": 6,
    }

    def test_non_default_tolerances_require_explicit_basis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "prepared"
            build_prepared_cyp(root)
            with self.assertRaisesRegex(ImportPreparationError, "tolerance-basis"):
                prepare_dataset(
                    root=root,
                    ensemble_id="tol-fail",
                    atom_rms_tolerance=0.05,
                    atom_max_tolerance=0.15,
                    **self.COMMON,
                )
            result = prepare_dataset(
                root=root,
                ensemble_id="tol-ok",
                atom_rms_tolerance=0.05,
                atom_max_tolerance=0.15,
                tolerance_basis="measured synthetic test envelope",
                **self.COMMON,
            )
            tolerances = result["report"]["tolerances"]
            self.assertTrue(tolerances["non_default"])
            self.assertEqual(tolerances["basis_scope"], "selection_specific")
            self.assertEqual(len(tolerances["selection_digest"]), 64)
            envelope = tolerances["measured_selection_envelope"]
            self.assertEqual(envelope["selected_member_count"], 2)
            self.assertEqual(envelope["selected_domain_count"], 2)
            self.assertEqual(envelope["measured_selected_domain_count"], 2)
            self.assertTrue(envelope["within_manifest_tolerances"])
            self.assertLessEqual(envelope["max_max_residual_angstrom"], 0.15)
            self.assertTrue(
                any(
                    "selection_digest=" + tolerances["selection_digest"] in note
                    for note in result["report"]["notes"]
                )
            )

    def test_selection_inventory_is_explicit_and_digest_tracks_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "prepared"
            build_prepared_cyp(root)
            full = prepare_dataset(root=root, ensemble_id="inv-full", **self.COMMON)
            full_report = full["report"]
            self.assertEqual(full_report["inventory"]["scope"], "dataset_wide_discovery")
            self.assertEqual(full_report["inventory"]["tunnel_count"], 2)
            self.assertEqual(full_report["selection"]["scope"], "selected_manifest_members")
            self.assertEqual(
                full_report["selection_inventory"]["scope"], "selected_manifest_members"
            )
            self.assertEqual(full_report["selection_inventory"]["tunnel_count"], 2)
            filtered = prepare_dataset(
                root=root,
                ensemble_id="inv-full",
                include_pdbs=["9sy2"],
                **self.COMMON,
            )
            report = filtered["report"]
            self.assertEqual(report["inventory"]["tunnel_count"], 2)
            self.assertEqual(report["inventory"]["compatible_member_count"], 2)
            self.assertEqual(report["selection"]["selected_member_count"], 1)
            self.assertEqual(report["selection_inventory"]["tunnel_count"], 1)
            self.assertEqual(report["selection_inventory"]["structure_count"], 1)
            self.assertEqual(report["selection_inventory"]["domain_count"], 1)
            self.assertNotEqual(
                report["selection"]["selection_digest"],
                full_report["selection"]["selection_digest"],
            )
            again = prepare_dataset(
                root=root,
                ensemble_id="inv-full",
                include_pdbs=["9sy2"],
                **self.COMMON,
            )
            self.assertEqual(
                again["report"]["selection"]["selection_digest"],
                report["selection"]["selection_digest"],
            )


if __name__ == "__main__":
    unittest.main()
