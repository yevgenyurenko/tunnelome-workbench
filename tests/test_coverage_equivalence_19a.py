"""Differential test: optimized vertex coverage against the beta.5 implementation.

Acceptance criterion, fixed before measuring: exact float equality (no tolerance)
and identical uncovered counts.
"""
from __future__ import annotations

import math
import random
import unittest

from tunnelome_core.analysis import _coverage
from tunnelome_core.models import ProfilePoint, TunnelProfile


def reference_coverage(source, target, effective_tolerance):
    """Verbatim copy of ``_coverage`` at release v0.1.0-beta.5 (fba2bdd)."""
    max_nearest = 0.0
    uncovered = 0
    for source_point in source.points:
        nearest = min(
            source_point.euclidean_distance_to(target_point)
            for target_point in target.points
        )
        max_nearest = max(max_nearest, nearest)
        if nearest > effective_tolerance:
            uncovered += 1
    return max_nearest, uncovered


def profile(coordinates, name="synthetic"):
    return TunnelProfile(
        points=tuple(
            ProfilePoint(x, y, z, float(index), 1.0)
            for index, (x, y, z) in enumerate(coordinates)
        ),
        profile_id=name,
    )


class CoverageEquivalenceTests(unittest.TestCase):
    def assert_same(self, a, b, tolerances=(0.0, 2.0)):
        for source, target in ((a, b), (b, a)):
            nearest = [
                min(p.euclidean_distance_to(q) for q in target.points) for p in source.points
            ]
            # Include exact ties and their floating-point neighbours.
            ties = [t for value in nearest[:5]
                    for t in (value, math.nextafter(value, 0.0), math.nextafter(value, math.inf))]
            for tolerance in (*tolerances, *ties):
                expected = reference_coverage(source, target, tolerance)
                actual = _coverage(source, target, tolerance)
                self.assertEqual((actual[0].hex(), actual[1]), (expected[0].hex(), expected[1]))

    def test_identical_reversed_single_and_duplicate_points(self):
        line = [(float(i), 0.5 * i, -float(i)) for i in range(20)]
        a = profile(line)
        self.assert_same(a, a)
        self.assert_same(a, profile(line[::-1]))
        self.assert_same(profile(line[:1]), a)
        self.assert_same(profile(line[:1]), profile(line[:1]))
        self.assert_same(profile([line[0]] * 7), profile(line[:3] * 3))

    def test_exact_boundary_distance(self):
        a, b = profile([(0.0, 0.0, 0.0)]), profile([(3.0, 4.0, 0.0)])
        self.assertEqual(_coverage(a, b, 5.0), (5.0, 0))
        self.assertEqual(_coverage(a, b, math.nextafter(5.0, 0.0)), (5.0, 1))

    def test_extreme_magnitudes(self):
        for scale in (1e-300, 1e-12, 1e6, 1e150, 1e300):
            a = profile([(scale, 2 * scale, -scale), (0.0, 0.0, 0.0)])
            b = profile([(-scale, scale, 3 * scale), (scale, scale, scale)])
            self.assert_same(a, b)

    def test_randomized_unequal_cohorts(self):
        generator = random.Random(19)
        for trial in range(200):
            spread = generator.choice((1e-3, 1.0, 40.0, 1e5))
            clouds = [
                [tuple(generator.uniform(-spread, spread) for _ in range(3))
                 for _ in range(generator.randint(1, 40))]
                for _side in range(2)
            ]
            with self.subTest(trial=trial):
                self.assert_same(profile(clouds[0]), profile(clouds[1]))


if __name__ == "__main__":
    unittest.main()
