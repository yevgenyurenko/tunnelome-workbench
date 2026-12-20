from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from tests._fixtures import EXTERNAL_SKIP_REASON, genuine_overprot_paths
from tunnelome_core import (
    FRAME_KIND_REFERENCE,
    FRAME_KIND_STRUCTURE,
    UNSPECIFIED_FRAME_ID,
    FrameIdentity,
    ProfilePoint,
    RigidTransform,
    TransformError,
    TunnelProfile,
    calculate_bottleneck,
    compare_profiles,
    read_mole_profile,
    read_overprot_rotation_json,
    transformation_invariants,
)

IDENTITY_ROTATION = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
Z90_ROTATION = ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
STRUCTURE_FRAME = FrameIdentity.structure_frame("raw", "synthetic-structure", "test-domain")
SOURCE_FRAME = FrameIdentity.structure_frame("original", "synthetic-structure", "test-domain")
TARGET_FRAME = FrameIdentity.reference_frame("overprot_aligned", "reference-run-1")


def make_profile(records, profile_id="synthetic", frame=STRUCTURE_FRAME):
    return TunnelProfile(
        points=tuple(ProfilePoint(*record) for record in records),
        profile_id=profile_id,
        frame=frame,
    )


def sample_profile():
    return make_profile(
        [
            (0.0, 0.0, 0.0, 0.0, 2.0),
            (1.0, 0.0, 0.0, 1.0, 1.5),
            (2.0, 0.0, 0.0, 2.0, 1.2),
            (2.0, 3.0, 1.0, 5.0, 3.0),
        ]
    )


class SyntheticTransformTests(unittest.TestCase):
    def test_identity_transformation_is_exact(self):
        transform = RigidTransform(
            IDENTITY_ROTATION, (0.0, 0.0, 0.0), SOURCE_FRAME, TARGET_FRAME
        )
        self.assertEqual(transform.apply_xyz(3.5, -2.25, 7.0), (3.5, -2.25, 7.0))
        self.assertEqual(transform.properties()["determinant"], 1.0)
        point = ProfilePoint(1.0, 2.0, 3.0, 4.0, 5.0)
        self.assertEqual(transform.apply_point(point), point)

    def test_known_rotation_and_translation(self):
        transform = RigidTransform(
            Z90_ROTATION, (1.0, 2.0, 3.0), SOURCE_FRAME, TARGET_FRAME
        )
        self.assertEqual(transform.apply_xyz(1.0, 0.0, 0.0), (1.0, 3.0, 3.0))
        self.assertEqual(transform.apply_xyz(0.0, 1.0, 0.0), (0.0, 2.0, 3.0))

    def test_forward_inverse_round_trip(self):
        rotation = (
            (0.03781149528956472, -0.9992717113633754, 0.005132026196100846),
            (0.08546644169083314, -0.001882996643358551, -0.9963392703634385),
            (0.9956233113827109, 0.038111693645800485, 0.08533299853382674),
        )
        transform = RigidTransform(
            rotation, (-22.5, -12.9, 21.37), SOURCE_FRAME, TARGET_FRAME
        )
        inverse = transform.inverse()
        x, y, z = transform.apply_xyz(12.3, -4.5, 6.7)
        back = inverse.apply_xyz(x, y, z)
        for got, expected in zip(back, (12.3, -4.5, 6.7)):
            self.assertAlmostEqual(got, expected, places=10)
        self.assertEqual(inverse.source_frame, transform.target_frame)
        self.assertEqual(inverse.target_frame, transform.source_frame)

    def test_invalid_shapes_and_nonfinite_values_are_rejected(self):
        bad_rotations = [
            ((1.0, 0.0), (0.0, 1.0), (0.0, 0.0)),
            ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((float("nan"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            ((float("inf"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            (("a", 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        ]
        for rotation in bad_rotations:
            with self.subTest(rotation=rotation):
                with self.assertRaises(TransformError):
                    RigidTransform(rotation, (0.0, 0.0, 0.0), SOURCE_FRAME, TARGET_FRAME)
        with self.assertRaises(TransformError):
            RigidTransform(IDENTITY_ROTATION, (0.0, float("nan"), 0.0), SOURCE_FRAME, TARGET_FRAME)
        with self.assertRaises(TransformError):
            RigidTransform(IDENTITY_ROTATION, (0.0, 0.0), SOURCE_FRAME, TARGET_FRAME)

    def test_reflection_and_scaling_are_rejected(self):
        reflection = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0))
        with self.assertRaisesRegex(TransformError, "reflection"):
            RigidTransform(reflection, (0.0, 0.0, 0.0), SOURCE_FRAME, TARGET_FRAME)
        scale = ((2.0, 0.0, 0.0), (0.0, 2.0, 0.0), (0.0, 0.0, 2.0))
        with self.assertRaises(TransformError):
            RigidTransform(scale, (0.0, 0.0, 0.0), SOURCE_FRAME, TARGET_FRAME)
        shear = ((1.0, 0.1, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        with self.assertRaisesRegex(TransformError, "orthogonal"):
            RigidTransform(shear, (0.0, 0.0, 0.0), SOURCE_FRAME, TARGET_FRAME)

    def test_pairwise_distances_radii_distances_and_bottleneck_preserved(self):
        profile = sample_profile()
        transform = RigidTransform(
            Z90_ROTATION,
            (5.0, -2.0, 1.0),
            SOURCE_FRAME,
            TARGET_FRAME,
            provenance="synthetic-known",
        )
        original_snapshot = profile.points
        bottleneck_before = calculate_bottleneck(profile)
        transformed = transform.apply_profile(profile)
        bottleneck_after = calculate_bottleneck(transformed)
        invariants = transformation_invariants(
            profile, transformed, bottleneck_before, bottleneck_after, transform=transform
        )
        self.assertEqual(profile.points, original_snapshot)
        self.assertTrue(invariants["point_order_preserved"])
        self.assertTrue(invariants["point_correspondence_verified"])
        self.assertEqual(invariants["point_order_verification"], "verified")
        self.assertTrue(invariants["radii_unchanged"])
        self.assertTrue(invariants["stored_distances_unchanged"])
        self.assertTrue(invariants["bottleneck_radius_unchanged"])
        self.assertTrue(invariants["bottleneck_point_index_unchanged"])
        self.assertTrue(invariants["pairwise_distances_preserved"])
        self.assertLess(invariants["max_pairwise_distance_residual"], 1e-12)
        for before, after in zip(profile.points, transformed.points):
            self.assertEqual(before.radius, after.radius)
            self.assertEqual(before.distance, after.distance)

    def test_coordinate_frame_provenance_and_incompatible_comparison_guard(self):
        transform = RigidTransform(
            IDENTITY_ROTATION,
            (1.0, 0.0, 0.0),
            SOURCE_FRAME,
            TARGET_FRAME,
            provenance="unit-test-provenance",
        )
        profile = sample_profile()
        transformed = transform.apply_profile(profile)
        self.assertEqual(profile.frame.name, "raw")
        self.assertEqual(profile.frame.kind, FRAME_KIND_STRUCTURE)
        self.assertEqual(profile.frame.structure_id, "synthetic-structure")
        self.assertEqual(transformed.frame.name, "overprot_aligned")
        self.assertEqual(transformed.frame.kind, FRAME_KIND_REFERENCE)
        self.assertEqual(transformed.frame.reference_id, "reference-run-1")
        self.assertEqual(transformed.frame_provenance, "unit-test-provenance")
        self.assertEqual(transformed.frame_transform_id, transform.transform_id)
        self.assertEqual(transformed.frame_direction, "forward")
        with self.assertRaisesRegex(ValueError, "different coordinate frames"):
            compare_profiles(profile, transformed)
        self.assertTrue(compare_profiles(transformed, transformed).equivalent)


class OverProtJsonReaderTests(unittest.TestCase):
    def test_missing_keys_and_malformed_payload_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            only_rotation = {"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
            path.write_text(json.dumps(only_rotation), encoding="utf-8")
            with self.assertRaisesRegex(TransformError, "missing required key"):
                read_overprot_rotation_json(path, source_frame=SOURCE_FRAME, target_frame=TARGET_FRAME)
            path.write_text("not json", encoding="utf-8")
            with self.assertRaises(TransformError):
                read_overprot_rotation_json(path, source_frame=SOURCE_FRAME, target_frame=TARGET_FRAME)
            malformed = {"rotation": [[1, 0], [0, 1]], "translation": [0, 0, 0]}
            path.write_text(json.dumps(malformed), encoding="utf-8")
            with self.assertRaisesRegex(TransformError, "3-row"):
                read_overprot_rotation_json(path, source_frame=SOURCE_FRAME, target_frame=TARGET_FRAME)

    def test_translation_accepts_column_and_flat_forms(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rot.json"
            payload = {
                "rotation": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                "translation": [[1.0], [2.0], [3.0]],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            column = read_overprot_rotation_json(path, source_frame=SOURCE_FRAME, target_frame=TARGET_FRAME)
            payload["translation"] = [1.0, 2.0, 3.0]
            path.write_text(json.dumps(payload), encoding="utf-8")
            flat = read_overprot_rotation_json(path, source_frame=SOURCE_FRAME, target_frame=TARGET_FRAME)
            self.assertEqual(column.translation, (1.0, 2.0, 3.0))
            self.assertEqual(flat.translation, (1.0, 2.0, 3.0))


GENUINE_SOURCE = FrameIdentity.structure_frame("original", "1tqn", "A")
GENUINE_TARGET = FrameIdentity.reference_frame("overprot_aligned", "1tqn_A_01_alignment")


@unittest.skipIf(genuine_overprot_paths() is None, EXTERNAL_SKIP_REASON)
class GenuineOverProtTests(unittest.TestCase):
    """Validation against genuine OverProt output and matching structures."""

    @classmethod
    def setUpClass(cls):
        paths = genuine_overprot_paths()
        assert paths is not None
        cls.rotation_json, cls.atoms_tsv, cls.profile_pdb = paths

    def _load_atoms(self):
        rows = []
        for line in self.atoms_tsv.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or line.startswith("serial"):
                continue
            fields = line.split("\t")
            orig = tuple(float(v) for v in fields[3:6])
            aligned = tuple(float(v) for v in fields[6:9])
            rows.append((fields[0], orig, aligned))
        return rows

    def test_genuine_rotation_json_properties(self):
        self.assertTrue(self.rotation_json.is_file(), "genuine rotation fixture missing")
        self.assertTrue(self.atoms_tsv.is_file(), "genuine atoms fixture missing")
        transform = read_overprot_rotation_json(
            self.rotation_json,
            source_frame=GENUINE_SOURCE,
            target_frame=GENUINE_TARGET,
            provenance="1tqn_A_01-rotation.json",
        )
        properties = transform.properties()
        self.assertAlmostEqual(properties["determinant"], 1.0, places=9)
        self.assertLess(properties["orthogonality_max_deviation"], 1e-12)
        self.assertEqual(transform.translation[0], -22.50920159878046)
        self.assertEqual(transform.source_frame, GENUINE_SOURCE)
        self.assertEqual(transform.target_frame, GENUINE_TARGET)
        self.assertEqual(transform.source_frame.name, "original")
        self.assertEqual(transform.target_frame.name, "overprot_aligned")

    def test_genuine_transform_matches_aligned_atom_coordinates(self):
        transform = read_overprot_rotation_json(
            self.rotation_json,
            source_frame=GENUINE_SOURCE,
            target_frame=GENUINE_TARGET,
            provenance="1tqn_A_01-rotation.json",
        )
        inverse = transform.inverse()
        rows = self._load_atoms()
        self.assertGreaterEqual(len(rows), 20)
        forward_residuals = []
        inverse_residuals = []
        for _serial, orig, aligned in rows:
            qx, qy, qz = transform.apply_xyz(*orig)
            forward_residuals.append(
                math.sqrt(
                    (qx - aligned[0]) ** 2
                    + (qy - aligned[1]) ** 2
                    + (qz - aligned[2]) ** 2
                )
            )
            bx, by, bz = inverse.apply_xyz(*aligned)
            inverse_residuals.append(
                math.sqrt(
                    (bx - orig[0]) ** 2 + (by - orig[1]) ** 2 + (bz - orig[2]) ** 2
                )
            )
        forward_rms = math.sqrt(
            sum(r * r for r in forward_residuals) / len(forward_residuals)
        )
        forward_max = max(forward_residuals)
        inverse_max = max(inverse_residuals)
        self.assertLess(forward_rms, 0.001)
        self.assertLess(forward_max, 0.0015)
        self.assertLess(inverse_max, 0.002)

    def test_genuine_transform_preserves_reference_profile_invariants(self):
        profile = read_mole_profile(
            self.profile_pdb, structure_id="1tqn", domain_id="A"
        )
        transform = read_overprot_rotation_json(
            self.rotation_json,
            source_frame=GENUINE_SOURCE,
            target_frame=GENUINE_TARGET,
            provenance="1tqn_A_01-rotation.json",
        )
        transformed = transform.apply_profile(profile)
        before = calculate_bottleneck(profile, 1.0, boundary="inclusive")
        after = calculate_bottleneck(transformed, 1.0, boundary="inclusive")
        invariants = transformation_invariants(
            profile, transformed, before, after, transform=transform
        )
        self.assertEqual(len(transformed), 108)
        for key in (
            "point_order_preserved",
            "point_correspondence_verified",
            "radii_unchanged",
            "stored_distances_unchanged",
            "bottleneck_radius_unchanged",
            "bottleneck_point_index_unchanged",
            "pairwise_distances_preserved",
        ):
            self.assertTrue(invariants[key], key)
        self.assertEqual(invariants["point_order_verification"], "verified")
        self.assertLess(invariants["max_pairwise_distance_residual"], 1e-9)
        self.assertEqual(before.radius, after.radius)


class FrameSafetyRegressionTests(unittest.TestCase):
    def _forward(self, source=SOURCE_FRAME, target=TARGET_FRAME):
        return RigidTransform(
            Z90_ROTATION, (5.0, -2.0, 1.0), source, target, provenance="regression"
        )

    def test_repeated_forward_transform_is_rejected(self):
        transform = self._forward()
        aligned = transform.apply_profile(sample_profile())
        with self.assertRaisesRegex(TransformError, "refusing repeated forward"):
            transform.apply_profile(aligned)

    def test_inverse_accepts_only_target_frame_and_round_trips(self):
        transform = self._forward()
        profile = sample_profile()
        aligned = transform.apply_profile(profile)
        inverse = transform.inverse()
        self.assertEqual(inverse.direction, "inverse")
        with self.assertRaisesRegex(TransformError, "wrong-direction"):
            inverse.apply_profile(profile)
        restored = inverse.apply_profile(aligned)
        self.assertTrue(restored.frame.is_compatible_with(profile.frame))
        self.assertEqual(restored.frame_direction, "inverse")
        self.assertEqual(restored.frame_transform_id, inverse.transform_id)
        for before, after in zip(profile.points, restored.points):
            self.assertAlmostEqual(before.x, after.x, places=9)
            self.assertAlmostEqual(before.y, after.y, places=9)
            self.assertAlmostEqual(before.z, after.z, places=9)

    def test_wrong_structure_source_is_rejected(self):
        other_source = FrameIdentity.structure_frame(
            "original", "other-structure", "test-domain"
        )
        transform = RigidTransform(
            IDENTITY_ROTATION, (0.0, 0.0, 0.0), other_source, TARGET_FRAME
        )
        with self.assertRaisesRegex(
            TransformError, "not compatible with transform source"
        ):
            transform.apply_profile(sample_profile())

    def test_unestablished_frame_identity_is_rejected(self):
        unestablished = FrameIdentity.structure_frame(
            "original", UNSPECIFIED_FRAME_ID
        )
        with self.assertRaisesRegex(TransformError, "not established"):
            RigidTransform(
                IDENTITY_ROTATION, (0.0, 0.0, 0.0), unestablished, TARGET_FRAME
            )
        a = TunnelProfile(points=sample_profile().points, profile_id="a")
        b = TunnelProfile(points=sample_profile().points, profile_id="b")
        with self.assertRaisesRegex(ValueError, "different coordinate frames"):
            compare_profiles(a, b)

    def test_distinct_raw_structures_are_not_comparable(self):
        a = make_profile(
            [(0, 0, 0, 0, 1)], "a", FrameIdentity.structure_frame("raw", "struct-a")
        )
        b = make_profile(
            [(0, 0, 0, 0, 1)], "b", FrameIdentity.structure_frame("raw", "struct-b")
        )
        with self.assertRaisesRegex(ValueError, "different coordinate frames"):
            compare_profiles(a, b)

    def test_distinct_alignment_references_are_not_comparable(self):
        a = make_profile(
            [(0, 0, 0, 0, 1)],
            "a",
            FrameIdentity.reference_frame("overprot_aligned", "run-a"),
        )
        b = make_profile(
            [(0, 0, 0, 0, 1)],
            "b",
            FrameIdentity.reference_frame("overprot_aligned", "run-b"),
        )
        with self.assertRaisesRegex(ValueError, "different coordinate frames"):
            compare_profiles(a, b)

    def test_independently_transformed_domains_sharing_reference_compare(self):
        points = sample_profile().points
        frame_a = FrameIdentity.structure_frame("raw", "struct-a", "domain-1")
        frame_b = FrameIdentity.structure_frame("raw", "struct-b", "domain-2")
        profile_a = TunnelProfile(points=points, profile_id="a", frame=frame_a)
        profile_b = TunnelProfile(points=points, profile_id="b", frame=frame_b)
        with self.assertRaisesRegex(ValueError, "different coordinate frames"):
            compare_profiles(profile_a, profile_b)
        reference_a = FrameIdentity.reference_frame(
            "overprot_aligned", "shared-verified-reference"
        )
        reference_b = FrameIdentity.reference_frame(
            "overprot_aligned", "shared-verified-reference"
        )
        transform_a = RigidTransform(
            IDENTITY_ROTATION,
            (0.0, 0.0, 0.0),
            FrameIdentity.structure_frame("original", "struct-a", "domain-1"),
            reference_a,
        )
        transform_b = RigidTransform(
            IDENTITY_ROTATION,
            (0.0, 0.0, 0.0),
            FrameIdentity.structure_frame("original", "struct-b", "domain-2"),
            reference_b,
        )
        aligned_a = transform_a.apply_profile(profile_a)
        aligned_b = transform_b.apply_profile(profile_b)
        self.assertTrue(
            compare_profiles(aligned_a, aligned_b, absolute_tolerance=1e-9).equivalent
        )

    def test_mismatched_lengths_invariants_are_safe(self):
        transform = self._forward()
        profile = sample_profile()
        transformed = transform.apply_profile(profile)
        shorter = TunnelProfile(
            points=transformed.points[:2],
            profile_id="short",
            frame=transformed.frame,
        )
        invariants = transformation_invariants(
            profile,
            shorter,
            calculate_bottleneck(profile),
            calculate_bottleneck(shorter),
            transform=transform,
        )
        for key in (
            "point_count_preserved",
            "point_order_preserved",
            "point_correspondence_verified",
            "radii_unchanged",
            "stored_distances_unchanged",
            "pairwise_distances_preserved",
        ):
            self.assertFalse(invariants[key], key)
        self.assertEqual(invariants["point_order_verification"], "count_mismatch")
        self.assertIsNone(invariants["max_pairwise_distance_residual"])
        self.assertIsNone(invariants["max_point_correspondence_residual"])

    def test_reordered_points_with_equal_count_fail_order_verification(self):
        profile = make_profile(
            [(0.0, 0.0, 0.0, 1.0, 2.0), (1.0, 0.0, 0.0, 1.0, 2.0)],
            profile_id="paired",
        )
        transform = self._forward()
        transformed = transform.apply_profile(profile)
        reordered = TunnelProfile(
            points=(transformed.points[1], transformed.points[0]),
            profile_id="reordered",
            frame=transformed.frame,
        )
        invariants = transformation_invariants(
            profile,
            reordered,
            calculate_bottleneck(profile),
            calculate_bottleneck(reordered),
            transform=transform,
        )
        self.assertTrue(invariants["point_count_preserved"])
        self.assertTrue(invariants["radii_unchanged"])
        self.assertTrue(invariants["stored_distances_unchanged"])
        self.assertTrue(invariants["pairwise_distances_preserved"])
        self.assertFalse(invariants["point_order_preserved"])
        self.assertFalse(invariants["point_correspondence_verified"])
        self.assertEqual(invariants["point_order_verification"], "coordinate_mismatch")
        self.assertGreaterEqual(invariants["max_point_correspondence_residual"], 1.0)

    def test_invariants_without_transform_do_not_claim_order(self):
        transform = self._forward()
        profile = sample_profile()
        transformed = transform.apply_profile(profile)
        invariants = transformation_invariants(
            profile,
            transformed,
            calculate_bottleneck(profile),
            calculate_bottleneck(transformed),
        )
        self.assertFalse(invariants["point_order_preserved"])
        self.assertFalse(invariants["point_correspondence_verified"])
        self.assertEqual(
            invariants["point_order_verification"], "transform_not_supplied"
        )
        self.assertIsNone(invariants["max_point_correspondence_residual"])


if __name__ == "__main__":
    unittest.main()
