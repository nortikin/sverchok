# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate index-independent Euclidean geometry checks in the Bisect benchmark.

Run: python3 tests/test_mesh_bisect_benchmark_geometry.py
No Blender required; the benchmark imports Blender modules only when called.
"""
from pathlib import Path
import importlib.util
import unittest
import numpy as np

BENCH = Path(__file__).with_name('benchmark_mesh_bisect_matrix.py')
spec = importlib.util.spec_from_file_location('mesh_bisect_benchmark', BENCH)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class GeometryMatch(unittest.TestCase):
    def test_near_quantization_boundary_is_same_point(self):
        a = [[0.000049, 0, 0], [1, 0, 0]]
        b = [[-0.000049, 0, 0], [1, 0, 0]]
        self.assertTrue(bench._points_approx_equal(a, b))

    def test_order_and_sort_order_can_differ(self):
        a = [[0, 0, 0], [.00000001, 1, 0]]
        b = [[.00000001, 0, 0], [0, 1, 0]]
        self.assertTrue(bench._points_approx_equal(a, b))

    def test_real_shift_fails(self):
        self.assertFalse(bench._points_approx_equal([[0, 0, 0]], [[.00015, 0, 0]]))

    def test_duplicate_multiplicity_matters(self):
        a = [[0, 0, 0], [0, 0, 0], [1, 0, 0]]
        b = [[0, 0, 0], [1, 0, 0], [1, 0, 0]]
        self.assertFalse(bench._points_approx_equal(a, b))

    def test_ambiguous_near_matching_requires_reassignment(self):
        a = [[0, 0, 0], [0.05, 0, 0]]
        b = [[0.04, 0, 0], [-0.06, 0, 0]]
        self.assertTrue(bench._points_approx_equal(a, b, step=.1))

    def test_nan_fails(self):
        self.assertFalse(bench._points_approx_equal([[np.nan, 0, 0]], [[0, 0, 0]]))

    def test_empty_sets_match(self):
        self.assertTrue(bench._points_approx_equal([], []))

    def test_area_mismatch_reported_after_coordinates(self):
        verts = [[0,0,0], [1,0,0], [0,1,0]]
        with_face = (verts, [[0,1],[1,2],[0,2]], [[0,1,2]])
        without_face = (verts, [[0,1],[1,2],[0,2]], [])
        self.assertEqual(bench._verify(with_face, without_face, False), 'AREA_DIFF')


if __name__ == '__main__':
    unittest.main()
