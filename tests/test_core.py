from __future__ import annotations

import hashlib
import unittest

from tests._fixtures import EXTERNAL_SKIP_REASON, genuine_1tqn_profile_path
from tunnelome_core import (
    FrameIdentity,
    MoleProfileError,
    ProfilePoint,
    TunnelProfile,
    bottleneck_radius,
    build_qc_report,
    calculate_bottleneck,
    compare_profiles,
    parse_mole_profile,
    profiles_equivalent,
    read_mole_profile,
)

REFERENCE_SHA256 = "0aaa3fe63dcc734bcdb7653b237d5e9700ef3202ec315e47cc7f9a5efd9b320c"


def mole_line(serial, x, y, z, distance, radius):
    prefix = f"HETATM{serial:5d}  X   TUN H   1".ljust(30)
    return (f"{prefix}{x:8.3f}{y:8.3f}{z:8.3f}"
            f"{distance:6.2f}{radius:6.2f}\n")


def synthetic_compact_line():
    """Synthetic writer only; this is not evidence for a real MOLE layout."""
    prefix = "HETATM    1  X   TUN H   1".ljust(30)
    return (f"{prefix}{1.0:8.3f}{2.0:8.3f}{3.0:8.3f}"
            f"{0.0:4.1f}{1.25:5.2f}\n")


def profile_from_records(records, profile_id="synthetic", frame=None):
    if frame is None:
        frame = FrameIdentity.structure_frame(
            "raw", "synthetic-structure", "test-domain"
        )
    return TunnelProfile(
        points=tuple(ProfilePoint(*record) for record in records),
        profile_id=profile_id,
        frame=frame,
    )


class ParsingTests(unittest.TestCase):
    def test_standard_parse_preserves_original_values_and_order(self):
        lines = ["REMARK synthetic\n",
                 mole_line(1, -23.335, -12.144, -11.072, 0.0, 2.51),
                 mole_line(2, 1.25, -2.5, 3.75, 4.5, 1.25)]
        profile = parse_mole_profile(lines, layout="standard")
        self.assertEqual(profile.layout, "standard")
        self.assertEqual(len(profile), 2)
        self.assertEqual(profile.points[0],
                         ProfilePoint(-23.335, -12.144, -11.072, 0.0, 2.51))
        self.assertEqual(profile.points[1].distance, 4.5)
        self.assertEqual(profile.points[1].radius, 1.25)

    def test_compact_layout_requires_explicit_experimental_opt_in(self):
        line = synthetic_compact_line()
        profile = parse_mole_profile([line], layout="compact")
        self.assertEqual(profile.layout, "compact")
        self.assertEqual(profile.points[0].distance, 0.0)
        self.assertEqual(profile.points[0].radius, 1.25)
        with self.assertRaisesRegex(MoleProfileError, "truncated standard"):
            parse_mole_profile([line], layout="auto")

    def test_truncated_standard_radius_is_rejected_without_fallback(self):
        line = mole_line(1, 0, 0, 0, 0, 2.44).rstrip("\n")
        for layout in ("standard", "auto"):
            for columns in (63, 64, 65):
                with self.subTest(layout=layout, columns=columns):
                    with self.assertRaisesRegex(
                        MoleProfileError,
                        f"truncated standard.*expected at least 66.*got {columns}",
                    ):
                        parse_mole_profile([line[:columns] + "\n"], layout=layout)

    def test_truncated_explicit_compact_record_is_rejected(self):
        line = synthetic_compact_line().rstrip("\n")
        with self.assertRaisesRegex(
            MoleProfileError, "truncated compact.*expected at least 63.*got 62"
        ):
            parse_mole_profile([line[:62] + "\n"], layout="compact")

    def test_no_profile_records_is_an_error(self):
        with self.assertRaises(MoleProfileError):
            parse_mole_profile(["REMARK no points\n"], layout="standard")

    def test_malformed_record_reports_line_number(self):
        with self.assertRaisesRegex(MoleProfileError, ":2:"):
            parse_mole_profile(["REMARK\n", "HETATM invalid\n"], layout="standard")

    def test_nonfinite_value_is_rejected(self):
        with self.assertRaises(MoleProfileError):
            parse_mole_profile([mole_line(1, 0, 0, 0, 0, float("nan"))],
                               layout="standard")


class BottleneckTests(unittest.TestCase):
    def setUp(self):
        self.profile = profile_from_records([
            (0, 0, 0, 0, 2.0), (1, 0, 0, 1, 1.5),
            (2, 0, 0, 2, 1.2), (4, 0, 0, 4, 3.0),
        ])

    def test_default_includes_all_points(self):
        result = calculate_bottleneck(self.profile)
        self.assertEqual(result.radius, 1.2)
        self.assertEqual(result.point_index, 2)
        self.assertEqual(result.considered_points, 4)
        self.assertEqual(bottleneck_radius(self.profile), 1.2)

    def test_inclusive_and_exclusive_boundaries_are_distinct(self):
        inclusive = calculate_bottleneck(self.profile, 2.0, boundary="inclusive")
        exclusive = calculate_bottleneck(self.profile, 2.0, boundary="exclusive")
        self.assertEqual(inclusive.radius, 1.2)
        self.assertEqual(inclusive.omitted_points, 2)
        self.assertEqual(exclusive.radius, 3.0)
        self.assertEqual(exclusive.omitted_points, 3)

    def test_empty_eligible_set_and_negative_omission_are_errors(self):
        with self.assertRaises(ValueError):
            calculate_bottleneck(self.profile, 99)
        with self.assertRaises(ValueError):
            calculate_bottleneck(self.profile, -0.1)


class EquivalenceTests(unittest.TestCase):
    def setUp(self):
        self.a = profile_from_records([
            (0, 0, 0, 0, 1), (2, 0, 0, 2, 1), (4, 0, 0, 4, 1)], "a")
        self.b = profile_from_records([
            (0, 0.5, 0, 0, 1), (2, 0.5, 0, 2, 1), (4, 0.5, 0, 4, 1)], "b")

    def test_absolute_tolerance_boundary_and_symmetry(self):
        self.assertTrue(profiles_equivalent(self.a, self.b, absolute_tolerance=0.5))
        result = compare_profiles(self.a, self.b, absolute_tolerance=0.49)
        self.assertFalse(result.equivalent)
        self.assertEqual(result.uncovered_a, 3)
        self.assertEqual(result.uncovered_b, 3)
        self.assertAlmostEqual(result.max_nearest_a_to_b, 0.5)

    def test_extra_outlier_fails_reverse_coverage(self):
        origin_a = profile_from_records([(0, 0, 0, 0, 1)], "a")
        origin_b = profile_from_records([(0, 0, 0, 0, 1), (10, 0, 0, 10, 1)], "b")
        result = compare_profiles(origin_a, origin_b, absolute_tolerance=0.1)
        self.assertEqual(result.uncovered_a, 0)
        self.assertEqual(result.uncovered_b, 1)
        self.assertFalse(result.equivalent)

    def test_relative_tolerance_uses_documented_profile_scale(self):
        a = profile_from_records([(0, 0, 0, 0, 1), (10, 0, 0, 10, 1)], "a")
        b = profile_from_records([(0.5, 0, 0, 0, 1), (10.5, 0, 0, 10, 1)], "b")
        result = compare_profiles(a, b, absolute_tolerance=0, relative_tolerance=0.05)
        self.assertAlmostEqual(result.effective_tolerance, 0.5)
        self.assertTrue(result.equivalent)
        self.assertFalse(profiles_equivalent(
            a, b, absolute_tolerance=0, relative_tolerance=0.01))

    def test_negative_tolerance_is_an_error(self):
        with self.assertRaises(ValueError):
            compare_profiles(self.a, self.b, absolute_tolerance=-1)


class QCTests(unittest.TestCase):
    def test_warnings_and_json_shape(self):
        profile = profile_from_records(
            [(0, 0, 0, 1, 0), (1, 0, 0, 0, -1), (2, 0, 0, 2, 1)]
        )
        report = build_qc_report(profile, calculate_bottleneck(profile))
        self.assertEqual(report["profile"]["units"], "angstrom")
        self.assertEqual(report["profile"]["point_count"], 3)
        self.assertEqual(report["qc"]["status"], "warnings")
        self.assertEqual(
            {warning["code"] for warning in report["qc"]["warnings"]},
            {"nonpositive_radius", "nonmonotonic_distance",
             "nonzero_initial_distance", "distance_path_length_mismatch"},
        )
        self.assertTrue(all(
            warning["severity"] == "warning"
            for warning in report["qc"]["warnings"]
        ))
        self.assertEqual(report["qc"]["tolerances"], {
            "zero_length_segment_angstrom": 1e-12,
            "distance_path_length_angstrom": 0.01,
        })

    def test_exact_duplicate_consecutive_point_is_not_silent(self):
        profile = profile_from_records([
            (0, 0, 0, 0, 2), (0, 0, 0, 0, 2), (1, 0, 0, 1, 2),
        ])
        report = build_qc_report(profile, calculate_bottleneck(profile))
        warnings = {w["code"]: w for w in report["qc"]["warnings"]}
        self.assertEqual(set(warnings), {
            "duplicate_consecutive_points", "zero_length_segment",
        })
        self.assertEqual(warnings["duplicate_consecutive_points"]["point_indices"], [1])
        self.assertEqual(warnings["zero_length_segment"]["point_indices"], [1])

    def test_zero_length_segment_with_advancing_distance_is_not_silent(self):
        profile = profile_from_records([
            (0, 0, 0, 0, 2), (0, 0, 0, 1, 2), (1, 0, 0, 2, 2),
        ])
        report = build_qc_report(profile, calculate_bottleneck(profile))
        warnings = {w["code"]: w for w in report["qc"]["warnings"]}
        self.assertEqual(set(warnings), {
            "zero_length_segment", "distance_path_length_mismatch",
        })
        self.assertEqual(warnings["zero_length_segment"]["segment_lengths"], [0.0])
        self.assertEqual(warnings["zero_length_segment"]["tolerance"], 1e-12)

    def test_scaled_stored_distance_is_not_silent(self):
        profile = profile_from_records([
            (0, 0, 0, 0, 2), (1, 0, 0, 10, 2), (2, 0, 0, 20, 2),
        ])
        report = build_qc_report(profile, calculate_bottleneck(profile))
        warnings = {w["code"]: w for w in report["qc"]["warnings"]}
        self.assertEqual(set(warnings), {"distance_path_length_mismatch"})
        mismatch = warnings["distance_path_length_mismatch"]
        self.assertEqual(mismatch["max_deviation_point_index"], 2)
        self.assertEqual(mismatch["max_absolute_deviation"], 18.0)
        self.assertEqual(mismatch["cumulative_geometric_length"], 2.0)
        self.assertEqual(mismatch["stored_final_distance"], 20.0)
        self.assertEqual(mismatch["tolerance"], 0.01)


@unittest.skipIf(genuine_1tqn_profile_path() is None, EXTERNAL_SKIP_REASON)
class ReferenceCYP3A4Tests(unittest.TestCase):
    def test_1tqn_profile_characterization(self):
        reference = genuine_1tqn_profile_path()
        assert reference is not None
        self.assertEqual(
            hashlib.sha256(reference.read_bytes()).hexdigest(), REFERENCE_SHA256
        )
        profile = read_mole_profile(reference, layout="auto")
        self.assertEqual(profile.layout, "standard")
        self.assertEqual(len(profile), 108)
        self.assertEqual(profile.points[0], ProfilePoint(
            -23.335, -12.144, -11.072, 0.00, 2.51,
        ))
        self.assertEqual(profile.points[-1], ProfilePoint(
            -22.517, -9.021, -2.486, 13.42, 2.44,
        ))
        self.assertEqual(
            (min(p.distance for p in profile.points),
             max(p.distance for p in profile.points)),
            (0.00, 13.42),
        )
        self.assertEqual(
            (min(p.radius for p in profile.points),
             max(p.radius for p in profile.points)),
            (1.85, 3.05),
        )

        result = calculate_bottleneck(profile, 1.0, boundary="inclusive")
        self.assertEqual(result.radius, 1.85)
        self.assertEqual(result.point_index, 95)
        self.assertEqual(result.considered_points, 90)
        self.assertEqual(result.omitted_points, 18)
        tied_indices = [
            i for i, point in enumerate(profile.points)
            if point.distance >= 1.0 and point.radius == 1.85
        ]
        self.assertEqual(tied_indices, [95, 96])

        cumulative_length = 0.0
        deviations = [abs(profile.points[0].distance)]
        for i in range(1, len(profile)):
            cumulative_length += profile.points[i - 1].euclidean_distance_to(
                profile.points[i]
            )
            deviations.append(abs(profile.points[i].distance - cumulative_length))
        self.assertAlmostEqual(cumulative_length, 13.419456435274917, places=12)
        self.assertAlmostEqual(max(deviations), 0.005244611754815, places=12)
        self.assertLessEqual(max(deviations), 0.01)

        comparison = compare_profiles(profile, profile, absolute_tolerance=0.0)
        self.assertTrue(comparison.equivalent)
        self.assertEqual(comparison.criterion, "vertex_hausdorff_centerline")
        self.assertFalse(comparison.radius_considered)
        self.assertEqual(comparison.max_nearest_a_to_b, 0.0)
        self.assertEqual(comparison.max_nearest_b_to_a, 0.0)
        report = build_qc_report(profile, result, comparison)
        self.assertEqual(report["qc"]["status"], "pass")
        self.assertEqual(report["qc"]["warnings"], [])


if __name__ == "__main__":
    unittest.main()
