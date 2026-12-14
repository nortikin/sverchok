# SPDX-License-Identifier: GPL-3.0-or-later
"""numerical-origin regression tests, without Blender.

Run: python3 tests/mesh_boolean_origin_tests.py -q
"""
from pathlib import Path
import sys
import unittest
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'utils' / 'mesh'), str(root / 'tests')]
import mesh_boolean as engine
from mesh_boolean_numpy_tests import box, assert_closed


class LargeOriginTests(unittest.TestCase):
    def test_invariant_boolean_for_overlapping_translated_boxes(self):
        a, b = box(), box((0.4, 0.4, 0.4))
        offset = np.array([1e6, 7e5, 1.25e6])
        for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
            for use_numba in (True, False):
                for preserve in (True, False):
                    with self.subTest(operation=operation, numba=use_numba, polygons=preserve):
                        opts = dict(operation=operation, use_numba=use_numba,
                                    preserve_polygons=preserve)
                        origin_result = engine.mesh_boolean(*a, *b, **opts)
                        shifted_result = engine.mesh_boolean(
                            a[0] + offset, a[1], b[0] + offset, b[1], **opts)
                        assert_closed(self, shifted_result.vertices, shifted_result.faces)
                        np.testing.assert_allclose(shifted_result.vertices - offset,
                                                   origin_result.vertices,
                                                   atol=2e-10, rtol=0)
                        np.testing.assert_array_equal(shifted_result.edges,
                                                      origin_result.edges)
                        np.testing.assert_array_equal(shifted_result.face_sources,
                                                      origin_result.face_sources)
                        np.testing.assert_array_equal(shifted_result.cut_edges_mask,
                                                      origin_result.cut_edges_mask)
                        self.assertEqual(shifted_result.faces, origin_result.faces)

    def test_normal_coordinate_path_is_unchanged(self):
        a, b = box(), box((0.5, 0.6, 0.7))
        for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
            with self.subTest(operation=operation):
                opts = dict(operation=operation, use_numba=True)
                original = engine._mesh_boolean_local(*a, *b, **opts)
                wrapped = engine.mesh_boolean(*a, *b, **opts)
                np.testing.assert_array_equal(original.vertices, wrapped.vertices)
                np.testing.assert_array_equal(original.edges, wrapped.edges)
                self.assertEqual(original.faces, wrapped.faces)
                np.testing.assert_array_equal(original.face_sources, wrapped.face_sources)
                np.testing.assert_array_equal(original.cut_edges_mask, wrapped.cut_edges_mask)


if __name__ == '__main__':
    unittest.main(verbosity=2)
