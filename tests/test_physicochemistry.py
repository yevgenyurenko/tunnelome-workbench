"""Self-contained original-value physicochemistry and adversarial tests."""
from __future__ import annotations
import copy
import gzip
import json
import math
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal
from unittest.mock import patch
from pathlib import Path

from tunnelome_core.physicochemistry import (
    assert_primary_consistency, compare_profile_to_pdb, import_member_extension,
    mapping_for_member, materialize_collection, read_mole_json, read_mole_xml,
    validate_member_extension, verify_gzip_pair,
)
from tunnelome_core.physicochemistry_bundle import create_source_bundle, verify_source_bundle
from tunnelome_core.ensemble import EnsembleImportError, import_ensemble
from tunnelome_core.comparative import build_comparative_analysis
from tunnelome_core.import_prepare import prepare_dataset, write_preparation_result
from tests.test_import_prepare import build_prepared_cyp
from tunnelome_core.physicochemistry_mapping import map_layers_to_points, source_quantum
from tunnelome_core.physicochemistry_export import write_physicochemistry_outputs
from tunnelome_core.physicochemistry_model import (
    PhysicochemistryError, load_json, sha256_file, source_ref, source_value,
    validate_source_value, write_json,
)
from tunnelome_core.physicochemistry_source import (
    _write_normalized, build_source_analysis, prepare_gpcr_ensemble_extension, unassociated_provenance,
)

PROPERTIES = {
    "Charge": "0", "Ionizable": "4", "NumPositives": "2", "NumNegatives": "2",
    "Hydrophobicity": "0.11", "Hydropathy": "-0.05", "LogP": "0.74", "LogD": "0.06",
    "LogS": "0.03", "Polarity": "15.09", "Mutability": "75",
}
WEIGHTED = {name: PROPERTIES[name] for name in (
    "Hydrophobicity", "Hydropathy", "LogP", "LogD", "LogS", "Polarity", "Mutability",
)}
WEIGHTED.update({"Hydropathy": "-0.13", "Hydrophobicity": "0.10", "Mutability": "72"})
RESIDUES = ["ARG -2 A", "GLY 3 B Backbone"]


def _number(value: str) -> int | float:
    return int(value) if value.lstrip("-").isdigit() else float(value)


def _property_numbers(values: dict[str, str]) -> dict[str, int | float]:
    return {key: _number(value) for key, value in values.items()}


def _layer_properties(tunnel_id: int) -> dict[str, str]:
    values = dict(PROPERTIES)
    values["Charge"] = str(tunnel_id)
    return values


def write_xml(path: Path, tunnel_ids: tuple[int, ...] = (1, 2)) -> None:
    root = ET.Element("Tunnels", {"Version": "2.5.24.6.8"})
    for tunnel_id in tunnel_ids:
        tunnel = ET.SubElement(root, "Tunnel", {"Id": str(tunnel_id), "Cavity": "1", "Auto": "1"})
        ET.SubElement(tunnel, "Properties", _layer_properties(tunnel_id))
        layers = ET.SubElement(tunnel, "Layers")
        ET.SubElement(layers, "LayerWeightedProperties", WEIGHTED)
        ET.SubElement(layers, "ResidueFlow").text = ",".join(RESIDUES)
        ET.SubElement(layers, "HetResidues").text = "HEM 9 A"
        for index, (start, end, local) in enumerate((("0.00000", "1.00000", "0"), ("1.00000", "1.00000", "1"), ("1.00000", "2.00000", "0"))):
            layer = ET.SubElement(layers, "Layer", {
                "MinRadius": "2.50845", "MinFreeRadius": "2.66845", "MinBRadius": "3.70040",
                "StartDistance": start, "EndDistance": end, "LocalMinimum": local,
                **({"Bottleneck": "1"} if index == 1 else {}),
            })
            ET.SubElement(layer, "Properties", _layer_properties(tunnel_id))
            ET.SubElement(layer, "Residues").text = ",".join(RESIDUES)
            ET.SubElement(layer, "FlowIndices").text = "0,1"
        profile = ET.SubElement(tunnel, "Profile")
        for index, distance in enumerate(("0.000", "1.000", "2.000", "2.100")):
            ET.SubElement(profile, "Node", {
                "Radius": "2.508", "FreeRadius": "2.668", "BRadius": "3.700", "T": str(index),
                "Distance": distance, "X": f"{tunnel_id}.000", "Y": "0.000", "Z": "0.000",
            })
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

def write_json_source(path: Path, tunnel_ids: tuple[int, ...] = (1, 2)) -> None:
    tunnels = []
    for tunnel_id in tunnel_ids:
        layers = []
        for index, (start, end, local) in enumerate(((0.0, 1.0, False), (1.0, 1.0, True), (1.0, 2.0, False))):
            layers.append({
                "LayerGeometry": {
                    "MinRadius": 2.508, "MinFreeRadius": 2.668, "MinBRadius": 3.7,
                    "StartDistance": start, "EndDistance": end, "LocalMinimum": local,
                    **({"Bottleneck": True} if index == 1 else {}),
                },
                "Properties": _property_numbers(_layer_properties(tunnel_id)),
                "Residues": RESIDUES, "FlowIndices": ["0", "1"],
            })
        profile = [{
            "Radius": 2.508, "FreeRadius": 2.668, "BRadius": 3.7, "T": float(index),
            "Distance": distance, "X": float(tunnel_id), "Y": 0.0, "Z": 0.0, "Charge": 0.0,
        } for index, distance in enumerate((0.0, 1.0, 2.0, 2.1))]
        tunnels.append({
            "Id": tunnel_id, "Properties": _property_numbers(_layer_properties(tunnel_id)),
            "Layers": {
                "LayerWeightedProperties": _property_numbers(WEIGHTED), "LayersInfo": layers,
                "ResidueFlow": RESIDUES, "HetResidues": ["HEM 9 A"],
            },
            "Profile": profile,
        })
    payload = {
        "Version": "2.5.24.6.8", "FoundOrigin": True, "Timing": 0.0,
        "Channels": {"Tunnels": tunnels, "MergedPores": [], "Pores": [], "Paths": []},
        "Config": {
            "Charges": {"Sources": []}, "Input": {"ReadAllModels": False, "SpecificChains": None},
            "Params": {"Parameters": {"IgnoreHETAtoms": True, "IgnoreHydrogens": False}},
            "Export": {"Parameters": {"FormatCSV": False}},
        },
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def identity(tunnel_id: int) -> dict:
    return {
        "member_id": f"syn_A_01_tunnel_{tunnel_id}", "pdb_id": "syn", "chain_id": "A",
        "domain_id": "syn_A_01", "tunnel_id": str(tunnel_id), "structure_unit_id": "pdb:syn",
        "redundancy_group_id": None, "redundancy_provenance": None,
    }


def make_dataset(directory: Path, source_format: str = "mole_json", *, overwrite: bool = True) -> Path:
    source = directory / ("data.json" if source_format == "mole_json" else "tunnels.xml")
    if source_format == "mole_json":
        if overwrite:
            write_json_source(source)
        reader = read_mole_json
    else:
        if overwrite:
            write_xml(source)
        reader = read_mole_xml
    records = []
    for tunnel_id in (1, 2):
        extension = reader(source, str(tunnel_id), unassociated_provenance())
        normalized = _write_normalized(extension, directory, f"syn_A_01_tunnel_{tunnel_id}")
        records.append({"identity": identity(tunnel_id), "physicochemistry": normalized})
    dataset = {"source_dataset_schema_version": "1.0", "dataset_id": "synthetic",
               "dataset_scope": "other_reviewed_source_scope", "records": records}
    path = directory / "source_dataset.json"
    write_json(path, dataset)
    return path


class PrimitiveTests(unittest.TestCase):
    def test_decimal_exponent_precision_and_negative_zero(self):
        value = source_value("1.2300e-2", "test")
        self.assertEqual(value["raw"], "1.2300e-2")
        self.assertEqual(value["source_precision"]["decimal_places"], 6)
        self.assertEqual(source_value("1e3", "test")["source_precision"]["decimal_places"], 0)
        self.assertEqual(source_value("-0.0", "test")["raw"], "-0.0")

    def test_malformed_raw_values_fail(self):
        for raw in ("garbage", "NaN", "Infinity", "+1", ".5", "01", "1.", "1e", "", None):
            with self.subTest(raw=raw), self.assertRaises(PhysicochemistryError):
                source_value(raw, "test")

    def test_raw_value_precision_and_missingness_are_enforced(self):
        valid = source_value("1.0", "test")
        for mutation in (
            {"value": 99}, {"source_precision": None}, {"missing_reason": "not_present"},
            {"raw": "1.2300e-2", "source_precision": {"basis": "source_lexeme", "decimal_places": 2}},
        ):
            candidate = {**valid, **mutation}
            with self.subTest(mutation=mutation), self.assertRaises(PhysicochemistryError):
                validate_source_value(candidate, "adversarial")
        precise = source_value("1.234567890123456789", "test")
        self.assertEqual(precise["raw"], "1.234567890123456789")
        self.assertEqual(precise["value"], float(Decimal(precise["raw"])))
        with self.assertRaises(PhysicochemistryError):
            validate_source_value({**precise, "value": math.nextafter(precise["value"], 2.0)}, "one_ulp_mismatch")
        missing = {"raw": None, "value": None, "unit": "test", "source_precision": None,
                   "missing_reason": "not_present"}
        self.assertEqual(validate_source_value(missing, "missing"), missing)

    def test_duplicate_json_keys_and_nonfinite_numbers_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "bad.json"
            for text in ('{"x": 1, "x": 2}', '{"x": NaN}', '{"x": Infinity}'):
                path.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(PhysicochemistryError):
                    load_json(path, raw_numbers=True)

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.xml = self.root / "tunnels.xml"
        self.json = self.root / "data.json"
        write_xml(self.xml)
        write_json_source(self.json)
        self.xml_extension = read_mole_xml(self.xml, "1", unassociated_provenance())
        self.json_extension = read_mole_json(self.json, "1", unassociated_provenance())

    def tearDown(self):
        self.temp.cleanup()

    def test_xml_namespaces_flags_residues_and_mapping(self):
        validate_member_extension(self.xml_extension, self.root)
        assert_primary_consistency(self.xml_extension, "1", self.root)
        self.assertEqual(self.xml_extension["summary"]["Hydropathy"]["raw"], "-0.05")
        self.assertEqual(self.xml_extension["layer_weighted"]["Hydropathy"]["raw"], "-0.13")
        self.assertEqual(self.xml_extension["layer_weighted"]["Charge"]["missing_reason"], "not_exported")
        self.assertEqual(self.xml_extension["layer_collection"]["layers"][0]["properties"]["Charge"]["raw"], "1")
        self.assertEqual(self.xml_extension["layer_collection"]["residue_flow"][0]["sequence_number"]["raw"], "-2")
        self.assertTrue(self.xml_extension["layer_collection"]["residue_flow"][1]["backbone_only"])
        self.assertEqual(self.xml_extension["layer_collection"]["layers"][0]["flags"]["LocalMinimum"]["raw"], "0")
        mapping = mapping_for_member(self.xml_extension, self.root)
        self.assertEqual(mapping["mapping_counts"], {"mapped": 3, "unmapped_tail": 1})
        self.assertEqual(mapping["zero_length_layer_indices"], [1])

    def test_json_default_zero_charge_is_raw_but_analytically_null(self):
        validate_member_extension(self.json_extension, self.root)
        field = self.json_extension["scalar_fields"][0]
        self.assertEqual(field["charge_source_count"], 0)
        self.assertEqual(field["analytical_series"]["missing_reason"], "empty_charge_source_default_zero")
        self.assertFalse(field["display_allowed"])
        self.assertTrue(all(point["scalar_values"]["Charge"]["raw"] == "0.0"
                            for point in self.json_extension["profile"]["points"]))
        self.assertIsNone(self.json_extension["config"]["values"]["Input"]["SpecificChains"])

    def test_shared_primary_hashes_are_legitimate(self):
        for source_format in ("mole_xml", "mole_json"):
            directory = self.root / source_format
            directory.mkdir()
            dataset = make_dataset(directory, source_format)
            payload = json.loads(dataset.read_text())
            extensions = [record["physicochemistry"] for record in payload["records"]]
            self.assertEqual(extensions[0]["primary_source"]["sha256"], extensions[1]["primary_source"]["sha256"])
            analysis = build_source_analysis(dataset)
            self.assertEqual(analysis["counts"]["record_count"], 2)
            self.assertEqual(analysis["counts"]["layer_count"], 6)
            self.assertEqual(analysis["counts"]["point_count"], 8)

    def test_independently_derived_identical_payloads_are_legitimate(self):
        payload = json.loads(self.json.read_text())
        payload["Channels"]["Tunnels"][1] = copy.deepcopy(payload["Channels"]["Tunnels"][0])
        payload["Channels"]["Tunnels"][1]["Id"] = 2
        self.json.write_text(json.dumps(payload), encoding="utf-8")
        dataset = make_dataset(self.root, overwrite=False)
        analysis = build_source_analysis(dataset)
        self.assertEqual(analysis["counts"]["duplicate_normalized_layer_content_group_count"], 1)
        self.assertEqual(analysis["counts"]["duplicate_normalized_profile_content_group_count"], 1)
        bundle = create_source_bundle(dataset, self.root / "duplicates-bundle")
        self.assertEqual(verify_source_bundle(bundle["bundle_dir"])["counts"]["record_count"], 2)

    def test_member_normalized_hash_reuse_is_rejected(self):
        dataset = make_dataset(self.root)
        payload = json.loads(dataset.read_text())
        payload["records"][1]["physicochemistry"]["layer_collection"] = copy.deepcopy(
            payload["records"][0]["physicochemistry"]["layer_collection"]
        )
        write_json(dataset, payload)
        with self.assertRaisesRegex(PhysicochemistryError, "normalized layer_collection reference reused"):
            build_source_analysis(dataset)

    def test_malformed_raw_and_raw_value_mismatch_fail_semantic_validation(self):
        candidate = copy.deepcopy(self.json_extension)
        candidate["summary"]["Hydropathy"].update(raw="garbage", value=99, source_precision=None)
        with self.assertRaises(PhysicochemistryError):
            validate_member_extension(candidate, self.root)

    def test_unknown_schema_version_and_fields_fail_closed(self):
        for mutation in ({"extension_schema_version": "1.1"}, {"unreviewed_minor_field": True}):
            candidate = copy.deepcopy(self.json_extension)
            candidate.update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(PhysicochemistryError):
                validate_member_extension(candidate, self.root)

    def test_primary_and_normalized_tampering_fail(self):
        dataset = make_dataset(self.root)
        self.json.write_text(self.json.read_text() + "\n", encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "SHA256 mismatch"):
            build_source_analysis(dataset)
        dataset = make_dataset(self.root)
        layers = next((self.root / "normalized").rglob("layers.json"))
        layers.write_text(layers.read_text() + "\n", encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "SHA256 mismatch"):
            build_source_analysis(dataset)

    def test_nonzero_default_charge_and_missing_required_property_fail(self):
        payload = json.loads(self.json.read_text())
        payload["Channels"]["Tunnels"][0]["Profile"][0]["Charge"] = 1.0
        self.json.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "nonzero raw Charge"):
            read_mole_json(self.json, "1", unassociated_provenance())
        root = ET.parse(self.xml).getroot()
        del root.find("Tunnel/Properties").attrib["Hydropathy"]
        ET.ElementTree(root).write(self.xml, encoding="utf-8")
        with self.assertRaises(PhysicochemistryError):
            read_mole_xml(self.xml, "1", unassociated_provenance())

    def test_crossfield_provenance_availability_and_count_constraints(self):
        provenance = unassociated_provenance()
        provenance["representative_manifest"].update(membership="member", profile_sha256_verified=True)
        provenance["run_provenance"]["scope"] = "full_run_only"
        with self.assertRaisesRegex(PhysicochemistryError, "conflicts with representative membership"):
            validate_member_extension({**self.json_extension, "provenance": provenance}, self.root)
        scalar = copy.deepcopy(self.json_extension)
        scalar["scalar_fields"][0]["analytical_series"]["point_count"] += 1
        with self.assertRaisesRegex(PhysicochemistryError, "point counts"):
            validate_member_extension(scalar, self.root)
        availability_conflict = copy.deepcopy(self.json_extension)
        availability_conflict["availability"][0].update(status="unavailable", reason="not_present")
        with self.assertRaises(PhysicochemistryError):
            validate_member_extension(availability_conflict, self.root)

    def test_duplicate_source_tunnel_ids_rejected(self):
        payload = json.loads(self.json.read_text())
        payload["Channels"]["Tunnels"].append(copy.deepcopy(payload["Channels"]["Tunnels"][0]))
        self.json.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "missing or duplicated"):
            read_mole_json(self.json, "1", unassociated_provenance())
        root = ET.parse(self.xml).getroot()
        root.append(copy.deepcopy(root.find("Tunnel")))
        ET.ElementTree(root).write(self.xml, encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "missing or duplicated"):
            read_mole_xml(self.xml, "1", unassociated_provenance())

    def test_version_exception_and_gzip_validation(self):
        payload = json.loads(self.json.read_text())
        payload["Version"] = "2.6"
        self.json.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "unsupported_mole_version"):
            read_mole_json(self.json, "1", unassociated_provenance())
        exception = self.root / "exception.xml"
        exception.write_text('<Tunnels Version="2.5.24.6.8"><Exception Text="internal error"/></Tunnels>')
        with self.assertRaisesRegex(PhysicochemistryError, "xml_export_exception"):
            read_mole_xml(exception, "1", unassociated_provenance())
        compressed = self.root / "data.json.gz"
        with gzip.open(compressed, "wb") as handle:
            handle.write(self.json.read_bytes())
        verify_gzip_pair(self.json, compressed)
        with gzip.open(compressed, "ab") as handle:
            handle.write(b" ")
        with self.assertRaises(PhysicochemistryError):
            verify_gzip_pair(self.json, compressed)


class ProvenanceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dataset_path = make_dataset(self.root)
        self.dataset = json.loads(self.dataset_path.read_text(encoding="utf-8"))

    def tearDown(self):
        self.temp.cleanup()

    def evidenced_record(self, manifest_member_update=None):
        record = copy.deepcopy(self.dataset["records"][0])
        extension = record["physicochemistry"]
        profile = materialize_collection(extension, "profile", self.root)
        pdb = self.root / "synthetic_profile.pdb"
        lines = []
        for point in profile["points"]:
            geometry = point["geometry"]
            lines.append(
                "HETATM" + " " * 24
                + f"{float(geometry['X']['raw']):8.3f}{float(geometry['Y']['raw']):8.3f}"
                + f"{float(geometry['Z']['raw']):8.3f}{float(geometry['Distance']['raw']):6.3f}"
                + f"{float(geometry['Radius']['raw']):6.3f}"
            )
        pdb.write_text("\n".join(lines) + "\n", encoding="utf-8")
        profile_reference = source_ref(pdb, role="mole_profile")
        manifest_member = dict(record["identity"])
        manifest_member["mole_profile"] = source_ref(pdb, role="mole_profile")
        if manifest_member_update:
            manifest_member.update(manifest_member_update)
        manifest = {
            "schema_version": "1.1", "ensemble_id": "synthetic-representative",
            "members": [manifest_member],
        }
        manifest_path = self.root / "representative.json"
        write_json(manifest_path, manifest)
        manifest_reference = source_ref(manifest_path, role="representative_manifest")
        extension["crosscheck_sources"] = [manifest_reference, profile_reference]
        provenance = extension["provenance"]
        provenance["representative_manifest"].update(
            membership="member", manifest_id=manifest["ensemble_id"],
            manifest_sha256=sha256_file(manifest_path), profile_sha256_verified=True,
            run_evidence_membership="absent",
        )
        provenance["geometric_association"]["profile_pdb_check"] = compare_profile_to_pdb(profile, pdb)
        provenance["run_provenance"].update(
            scope="representative_manifest", run_id=manifest["ensemble_id"],
        )
        return record

    def assert_import_rejected(self, record, pattern):
        member = dict(record["identity"])
        member["physicochemistry"] = record["physicochemistry"]
        with self.assertRaisesRegex(PhysicochemistryError, pattern):
            import_member_extension(member, self.root)

    def test_valid_member_profile_evidence_imports_and_analyzes(self):
        record = self.evidenced_record()
        member = dict(record["identity"])
        member["physicochemistry"] = record["physicochemistry"]
        self.assertIs(import_member_extension(member, self.root), record["physicochemistry"])
        self.dataset["records"][0] = record
        write_json(self.dataset_path, self.dataset)
        analysis = build_source_analysis(self.dataset_path)
        self.assertEqual(analysis["provenance_counts"]["representative_member_count"], 1)
        self.assertEqual(analysis["provenance_counts"]["profile_pdb_passed_count"], 1)
        self.assertEqual(analysis["provenance_counts"]["independently_verified_count"], 0)

    def test_unsupported_independent_claim_rejected_by_import_and_analysis(self):
        record = copy.deepcopy(self.dataset["records"][0])
        record["physicochemistry"]["provenance"]["geometric_association"]["run_evidence_association"] = {
            "status": "independently_verified", "run_evidence_present": True,
        }
        record["physicochemistry"]["crosscheck_sources"] = []
        self.assert_import_rejected(record, "independent run verification requires")
        self.dataset["records"][0] = record
        write_json(self.dataset_path, self.dataset)
        with self.assertRaisesRegex(PhysicochemistryError, "independent run verification requires"):
            build_source_analysis(self.dataset_path)

    def test_profile_and_membership_assertions_require_their_roles(self):
        record = self.evidenced_record()
        record["physicochemistry"]["crosscheck_sources"] = [
            ref for ref in record["physicochemistry"]["crosscheck_sources"]
            if ref["role"] != "mole_profile"
        ]
        self.assert_import_rejected(record, "passed profile/PDB check requires")
        record = self.evidenced_record()
        record["physicochemistry"]["crosscheck_sources"] = [
            ref for ref in record["physicochemistry"]["crosscheck_sources"]
            if ref["role"] != "representative_manifest"
        ]
        self.assert_import_rejected(record, "representative membership requires")

    def test_profile_measurements_and_manifest_identity_must_match_evidence(self):
        record = self.evidenced_record()
        record["physicochemistry"]["provenance"]["geometric_association"]["profile_pdb_check"]["point_count"] += 1
        self.assert_import_rejected(record, "recorded profile/PDB provenance differs")
        record = self.evidenced_record()
        record["physicochemistry"]["provenance"]["representative_manifest"]["manifest_id"] = "false-id"
        self.assert_import_rejected(record, "manifest ID differs")
        record = self.evidenced_record({"chain_id": "B"})
        self.assert_import_rejected(record, "member identity differs for chain_id")

    def test_duplicate_required_evidence_role_is_ambiguous(self):
        record = self.evidenced_record()
        profile = next(ref for ref in record["physicochemistry"]["crosscheck_sources"]
                       if ref["role"] == "mole_profile")
        record["physicochemistry"]["crosscheck_sources"].append(copy.deepcopy(profile))
        self.assert_import_rejected(record, "ambiguous multiple pinned references")

    def test_unassociated_and_attested_synthetic_records_remain_legitimate(self):
        for status in ("not_assessed", "curated_attested"):
            record = copy.deepcopy(self.dataset["records"][0])
            record["physicochemistry"]["provenance"]["geometric_association"]["run_evidence_association"] = {
                "status": status, "run_evidence_present": False,
            }
            member = dict(record["identity"])
            member["physicochemistry"] = record["physicochemistry"]
            with self.subTest(status=status):
                self.assertIs(import_member_extension(member, self.root), record["physicochemistry"])


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        source = root / "data.json"
        write_json_source(source)
        self.extension = read_mole_json(source, "1", unassociated_provenance())
        self.layers = self.extension["layer_collection"]["layers"]
        self.points = self.extension["profile"]["points"]

    def tearDown(self):
        self.temp.cleanup()

    def test_trailing_zero_length_does_not_capture_terminal_point(self):
        layers = [self.layers[0], self.layers[2], copy.deepcopy(self.layers[1])]
        layers[2]["geometry"]["StartDistance"]["raw"] = "2.0"
        layers[2]["geometry"]["EndDistance"]["raw"] = "2.0"
        for index, layer in enumerate(layers):
            layer["source_index"] = index
        result = map_layers_to_points(layers, self.points, quantum=Decimal("0.001"))
        self.assertEqual(result["point_mappings"][2]["layer_index"], 1)
        self.assertEqual(result["point_mappings"][2]["zero_length_layer_indices"], [2])
        self.assertEqual(result["point_mappings"][3]["missing_reason"], "unmapped_tail")

    def test_trailing_zero_marker_gap_does_not_move_positive_terminal_endpoint(self):
        layers = [self.layers[0], self.layers[2], copy.deepcopy(self.layers[1])]
        for index, layer in enumerate(layers):
            layer["source_index"] = index
        layers[2]["geometry"]["StartDistance"]["raw"] = "2.0005"
        layers[2]["geometry"]["EndDistance"]["raw"] = "2.0005"
        result = map_layers_to_points(layers, self.points, quantum=Decimal("0.001"))
        self.assertEqual(result["point_mappings"][2]["layer_index"], 1)
        self.assertIsNone(result["point_mappings"][2]["missing_reason"])
        self.assertEqual(result["point_mappings"][3]["missing_reason"], "unmapped_tail")

    def test_all_zero_length_layers_have_explicit_no_interval_reason(self):
        layer = copy.deepcopy(self.layers[0])
        layer["geometry"]["EndDistance"]["raw"] = "0.0"
        point = [self.points[0]]
        result = map_layers_to_points([layer], point, quantum=Decimal("0.001"))
        self.assertEqual(result["point_mappings"][0]["missing_reason"], "zero_length_no_interval")
        self.assertIsNone(result["point_mappings"][0]["layer_index"])

    def test_source_quantum_gap_is_not_snapped_and_large_gap_rejects(self):
        layers = [self.layers[0], copy.deepcopy(self.layers[2])]
        layers[1]["source_index"] = 1
        layers[1]["geometry"]["StartDistance"]["raw"] = "1.0005"
        points = [copy.deepcopy(self.points[0])]
        points[0]["geometry"]["Distance"]["raw"] = "1.0002"
        result = map_layers_to_points(layers, points, quantum=Decimal("0.001"))
        self.assertEqual(result["point_mappings"][0]["missing_reason"], "unmapped_interval_gap")
        layers[1]["geometry"]["StartDistance"]["raw"] = "1.002"
        with self.assertRaisesRegex(PhysicochemistryError, "exceeds source quantum"):
            map_layers_to_points(layers, points, quantum=Decimal("0.001"))

    def test_negative_length_and_overlap_reject(self):
        layers = copy.deepcopy(self.layers[:2])
        layers[0]["geometry"]["EndDistance"]["raw"] = "-0.1"
        with self.assertRaises(PhysicochemistryError):
            map_layers_to_points(layers, self.points, quantum=Decimal("0.001"))
        layers = [self.layers[0], self.layers[2]]
        layers[1]["source_index"] = 1
        layers[0]["geometry"]["EndDistance"]["raw"] = "1.5"
        with self.assertRaisesRegex(PhysicochemistryError, "overlaps"):
            map_layers_to_points(layers, self.points, quantum=Decimal("0.001"))

class BundleAndExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def make_bundle(self, label="bundle"):
        source = self.root / f"{label}-source"
        source.mkdir()
        dataset = make_dataset(source)
        return Path(create_source_bundle(dataset, self.root / label)["bundle_dir"])

    def mutate_index(self, bundle, mutation):
        path = bundle / "source_bundle.json"
        index = json.loads(path.read_text(encoding="utf-8"))
        mutation(index)
        write_json(path, index)

    def test_bundle_relocation_and_analysis_are_exact(self):
        for source_format in ("mole_xml", "mole_json"):
            source_dir = self.root / source_format
            source_dir.mkdir()
            dataset = make_dataset(source_dir, source_format)
            summary = create_source_bundle(dataset, self.root / f"bundle-{source_format}")
            bundle = Path(summary["bundle_dir"])
            analysis_before = (bundle / "physicochemistry_source.json").read_bytes()
            moved = self.root / f"moved-{source_format}"
            shutil.move(str(bundle), moved)
            verified = verify_source_bundle(moved)
            self.assertEqual(verified["counts"]["record_count"], 2)
            self.assertEqual((moved / "physicochemistry_source.json").read_bytes(), analysis_before)
            self.assertNotIn(str(source_dir), (moved / "source_dataset.json").read_text())

    def test_bundle_tampering_fails_after_relocation(self):
        dataset = make_dataset(self.root)
        bundle = Path(create_source_bundle(dataset, self.root / "bundle")["bundle_dir"])
        moved = self.root / "moved"
        shutil.move(str(bundle), moved)
        targets = [next((moved / "sources").rglob("data.json")), next((moved / "sources").rglob("layers.json"))]
        for target in targets:
            original = target.read_bytes()
            try:
                target.write_bytes(original + b"\n")
                with self.subTest(target=target.name), self.assertRaises(PhysicochemistryError):
                    verify_source_bundle(moved)
            finally:
                target.write_bytes(original)

    def test_bundle_removed_source_index_entry_is_rejected(self):
        bundle = self.make_bundle()
        def remove_profile(index):
            entry = next(item for item in index["files"]
                         if item["path"].startswith("sources/") and item["path"].endswith("/profile.json"))
            index["files"].remove(entry)
        self.mutate_index(bundle, remove_profile)
        with self.assertRaisesRegex(PhysicochemistryError, "inventory mismatch"):
            verify_source_bundle(bundle)

    def test_bundle_dataset_identity_mutation_is_rejected(self):
        bundle = self.make_bundle()
        self.mutate_index(bundle, lambda index: index.update(dataset_id="false-id"))
        with self.assertRaisesRegex(PhysicochemistryError, "dataset identity differs"):
            verify_source_bundle(bundle)

    def test_bundle_unindexed_extra_file_is_rejected(self):
        bundle = self.make_bundle()
        (bundle / "extra.txt").write_text("unindexed\n", encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "inventory mismatch"):
            verify_source_bundle(bundle)

    def test_bundle_strict_index_and_mandatory_reference_pins(self):
        mutations = (
            ("unknown-field", lambda index: index.update(unreviewed=True)),
            ("missing-size", lambda index: index["files"][0].pop("size_bytes")),
            ("analysis-ref", lambda index: index["analysis"].update(size_bytes=0)),
            ("verification-counts", lambda index: index["verification"].update(counts={})),
        )
        for label, mutation in mutations:
            bundle = self.make_bundle(f"strict-{label}")
            self.mutate_index(bundle, mutation)
            with self.subTest(mutation=label), self.assertRaises(PhysicochemistryError):
                verify_source_bundle(bundle)

    def test_bundle_cross_platform_path_aliases_are_rejected(self):
        aliases = (
            "../source_dataset.json", "./source_dataset.json", "sources//profile.json",
            "sources/./profile.json", "sources\\profile.json", "C:/temp/profile.json",
            "C:temp/profile.json", "//server/share/profile.json", "CON/profile.json",
            "sources/profile.json ", "sources/profile.json.",
        )
        for position, alias in enumerate(aliases):
            bundle = self.make_bundle(f"alias-{position}")
            self.mutate_index(bundle, lambda index, value=alias: index["files"][0].update(path=value))
            with self.subTest(alias=alias), self.assertRaises(PhysicochemistryError):
                verify_source_bundle(bundle)

    def test_bundle_absolute_local_strings_reject_on_creation(self):
        values = ("/tmp/source", "//server/share", "\\\\server\\share", "C:/temp", "C:temp", "~/source")
        for position, value in enumerate(values):
            source = self.root / f"absolute-{position}-source"
            source.mkdir()
            dataset = make_dataset(source)
            payload = json.loads(dataset.read_text(encoding="utf-8"))
            payload["dataset_id"] = value
            write_json(dataset, payload)
            with self.subTest(value=value), self.assertRaises(PhysicochemistryError):
                create_source_bundle(dataset, self.root / f"absolute-{position}-bundle")

    def test_bundle_symlink_policy_rejects_file_and_directory_links(self):
        bundle = self.make_bundle()
        try:
            (bundle / "file-link").symlink_to(bundle / "source_dataset.json")
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        with self.assertRaisesRegex(PhysicochemistryError, "symlinks are forbidden"):
            verify_source_bundle(bundle)
        (bundle / "file-link").unlink()
        (bundle / "directory-link").symlink_to(bundle / "sources", target_is_directory=True)
        with self.assertRaisesRegex(PhysicochemistryError, "symlinks are forbidden"):
            verify_source_bundle(bundle)

    def test_bundle_case_folded_inventory_collision_is_rejected(self):
        # The inventory rule is exercised on every filesystem: a listing that
        # returns two spellings of one name must be rejected.
        bundle = self.make_bundle().resolve()
        listing = [bundle / "source_dataset.json", bundle / "SOURCE_DATASET.JSON"]
        (bundle / "SOURCE_DATASET.JSON").write_bytes((bundle / "source_dataset.json").read_bytes())
        with patch("tunnelome_core.physicochemistry_bundle.walk_entries",
                   return_value=[(path, False) for path in listing]), \
                self.assertRaisesRegex(PhysicochemistryError, "case-folded bundle path collision"):
            verify_source_bundle(bundle)

    def test_bundle_case_variant_index_entry_is_rejected(self):
        bundle = self.make_bundle()
        index_path = bundle / "source_bundle.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        duplicate = dict(next(item for item in index["files"] if item["path"] == "source_dataset.json"))
        duplicate["path"] = "SOURCE_DATASET.JSON"
        index["files"] = sorted([*index["files"], duplicate], key=lambda item: item["path"])
        index_path.write_text(json.dumps(index), encoding="utf-8")
        with self.assertRaisesRegex(PhysicochemistryError, "case-folded bundle index collision"):
            verify_source_bundle(bundle)

    def test_bundle_case_folded_collision_on_case_sensitive_filesystem(self):
        bundle = self.make_bundle()
        variant = bundle / "SOURCE_DATASET.JSON"
        if variant.exists():
            self.skipTest("case-insensitive filesystem cannot hold both spellings")
        variant.write_bytes((bundle / "source_dataset.json").read_bytes())
        with self.assertRaisesRegex(PhysicochemistryError, "case-folded bundle path collision"):
            verify_source_bundle(bundle)

    def test_deterministic_exports_and_analytical_nulls(self):
        dataset = make_dataset(self.root)
        first = write_physicochemistry_outputs(dataset, self.root / "export1")
        second = write_physicochemistry_outputs(dataset, self.root / "export2")
        self.assertEqual(first, second)
        self.assertEqual(set(first), {
            "physicochemistry_source.json", "physicochemistry_summary.csv",
            "physicochemistry_layers.csv", "physicochemistry_scalars.csv",
        })
        scalar = (self.root / "export1" / "physicochemistry_scalars.csv").read_text()
        self.assertIn("empty_charge_source_default_zero", scalar)
        summary = (self.root / "export1" / "physicochemistry_summary.csv").read_text()
        self.assertIn("layer_weighted,Hydropathy,-0.13", summary)
        self.assertIn("summary,Hydropathy,-0.05", summary)

    def test_nested_index_named_source_remains_in_exact_inventory(self):
        source = self.root / "index-name-source"
        source.mkdir()
        dataset = make_dataset(source)
        renamed = source / "source_bundle.json"
        (source / "data.json").rename(renamed)
        payload = json.loads(dataset.read_text(encoding="utf-8"))
        for record in payload["records"]:
            reference = record["physicochemistry"]["primary_source"]
            reference["path"] = str(renamed)
            reference["origin_path"] = str(renamed)
        write_json(dataset, payload)
        bundle = Path(create_source_bundle(dataset, self.root / "index-name-bundle")["bundle_dir"])
        index = json.loads((bundle / "source_bundle.json").read_text(encoding="utf-8"))
        self.assertTrue(any(item["path"].startswith("sources/") and item["path"].endswith("/source_bundle.json")
                            for item in index["files"]))
        self.assertEqual(verify_source_bundle(bundle)["status"], "pass")

    def test_nested_pinned_source_is_not_silently_ignored(self):
        dataset = make_dataset(self.root)
        payload = json.loads(dataset.read_text())
        primary = payload["records"][0]["physicochemistry"]["primary_source"]
        primary["nested_source"] = copy.deepcopy(primary)
        write_json(dataset, payload)
        with self.assertRaises(PhysicochemistryError):
            create_source_bundle(dataset, self.root / "nested-bundle")


class GpcrExtensionPreparationTests(unittest.TestCase):
    def test_reuse_of_validated_full_run_sources_preserves_outer_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = make_dataset(root)
            payload = json.loads(dataset.read_text())
            payload["dataset_scope"] = "gpcr_p07700_full_run"
            write_json(dataset, payload)
            manifest = {
                "schema_version": "1.1", "ensemble_id": "gpcr-synthetic",
                "members": [
                    {"member_id": "syn_A_01_tunnel_1", "geometry_token": "unchanged-a"},
                    {"member_id": "syn_A_01_tunnel_2", "geometry_token": "unchanged-b"},
                ],
            }
            manifest_path = root / "representative.json"
            write_json(manifest_path, manifest)
            extended = prepare_gpcr_ensemble_extension(
                root / "unused-run", manifest_path, root / "extended", source_dataset_path=dataset,
            )
            result = json.loads(extended.read_text())
            self.assertEqual(result["schema_version"], "1.1")
            self.assertEqual([member["geometry_token"] for member in result["members"]],
                             ["unchanged-a", "unchanged-b"])
            self.assertEqual(len(result["members"]), 2)
            self.assertTrue(all("physicochemistry" in member for member in result["members"]))
            self.assertNotIn("physicochemistry", json.loads(manifest_path.read_text())["members"][0])


class EnsembleExtensionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        source = self.root / "prepared"
        build_prepared_cyp(source)
        result = prepare_dataset(
            dataset_kind="prepared-cyp", root=source, ensemble_id="synthetic-pc",
            protein="SYNTHETIC", cross_member_max_rmsd=1.0, cross_member_min_matched=6,
        )
        paths = write_preparation_result(result, self.root / "manifest")
        self.original = Path(paths["manifest"]["path"])
        self.manifest = json.loads(self.original.read_text())
        primary = self.root / "tunnels.xml"
        write_xml(primary)
        for member in self.manifest["members"]:
            member["physicochemistry"] = read_mole_xml(
                primary, member["tunnel_id"], unassociated_provenance()
            )
        self.extended = self.root / "extended.json"
        write_json(self.extended, self.manifest)

    def tearDown(self):
        self.temp.cleanup()

    def test_optional_extension_preserves_geometry_and_stays_separate(self):
        original = import_ensemble(self.original)
        extended = import_ensemble(self.extended)
        self.assertEqual(original.physicochemistry_members, {})
        self.assertEqual(len(extended.physicochemistry_members), 2)
        self.assertEqual(original.ensemble["members"], extended.ensemble["members"])
        old_analysis = build_comparative_analysis(self.original)
        new_analysis = build_comparative_analysis(self.extended)
        self.assertEqual(old_analysis["members"], new_analysis["members"])
        self.assertEqual(old_analysis["pairwise_similarity"], new_analysis["pairwise_similarity"])
        self.assertNotIn("physicochemistry", new_analysis["members"][0])

    def test_ensemble_allows_independently_derived_identical_payloads(self):
        primary = self.root / "tunnels.xml"
        extension = read_mole_xml(primary, "1", unassociated_provenance())
        first = _write_normalized(extension, self.root, "independent-a")
        second = _write_normalized(extension, self.root, "independent-b")
        for member, normalized in zip(self.manifest["members"], (first, second)):
            member["physicochemistry"] = normalized
        write_json(self.extended, self.manifest)
        imported = import_ensemble(self.extended)
        self.assertEqual(len(imported.physicochemistry_members), 2)

    def test_declared_extension_tampering_rejects_whole_ensemble(self):
        primary = self.root / "tunnels.xml"
        primary.write_text(primary.read_text() + "\n", encoding="utf-8")
        with self.assertRaises(EnsembleImportError):
            import_ensemble(self.extended)

    def test_ensemble_rejects_member_normalized_reuse(self):
        primary = self.root / "tunnels.xml"
        extension = read_mole_xml(primary, "1", unassociated_provenance())
        normalized = _write_normalized(extension, self.root, "shared-normalized")
        for member in self.manifest["members"]:
            member["physicochemistry"] = copy.deepcopy(normalized)
        write_json(self.extended, self.manifest)
        with self.assertRaises(EnsembleImportError) as caught:
            import_ensemble(self.extended)
        self.assertIn("normalized layer_collection payload is reused",
                      str(caught.exception.report["rejected_inputs"]))


if __name__ == "__main__":
    unittest.main()
