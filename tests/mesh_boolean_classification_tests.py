# SPDX-License-Identifier: GPL-3.0-or-later
"""classification accelerator regressions, without Blender.

Run: python3 tests/mesh_boolean_classification_tests.py -q
This exercises the actual optimized Boolean and checks all output arrays, face loops,
source labels, and cut-edge masks against the established scalar classifier.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest import mock
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'utils' / 'mesh'), str(root / 'tests')]
import mesh_boolean_helpers as common
import mesh_boolean as engine
import mesh_boolean_classification as accel
from mesh_boolean_fixtures import box_grid, icosphere
from mesh_boolean_numpy_tests import box, assert_closed


def same_result(tc, left, right):
    np.testing.assert_array_equal(left.vertices, right.vertices)
    np.testing.assert_array_equal(left.edges, right.edges)
    tc.assertEqual(left.faces, right.faces)
    np.testing.assert_array_equal(left.face_sources, right.face_sources)
    np.testing.assert_array_equal(left.cut_edges_mask, right.cut_edges_mask)
    tc.assertEqual(left.acceleration, right.acceleration)
    tc.assertEqual(left.numba_used, right.numba_used)
    assert_closed(tc, right.vertices, right.faces)


def with_classifier(use_batch, a, b, operation='DIFFERENCE', **kw):
    old = engine.face_selection_v2
    try:
        engine.face_selection_v2 = (old if use_batch else common._face_selection)
        return engine.mesh_boolean(*a, *b, operation=operation, **kw)
    finally:
        engine.face_selection_v2 = old


@unittest.skipUnless(accel.HAS_CLASSIFICATION_NUMBA, 'Numba is not available')
class ClassificationTests(unittest.TestCase):
    def test_surface_mask_matches_numpy_random_and_boundary_points(self):
        rng = np.random.default_rng(20261202)
        triangles = rng.normal(size=(64, 3, 3))
        # Many points outside, near bbox, on triangle, near triangle plane,
        # and just across vertex/edge tolerance thresholds.
        random_points = rng.normal(size=(450, 3)) * 2
        bary = rng.random((300, 3))
        bary /= bary.sum(axis=1, keepdims=True)
        on = np.einsum('mi,mij->mj', bary,
                       triangles[np.arange(300) % len(triangles)])
        tangent = []
        for i in range(24):
            a, b, c = triangles[i]
            n = np.cross(b - a, c - a)
            n /= np.linalg.norm(n)
            center = (a + b + c) / 3
            for dist in (-2.6e-6, -2.4e-6, -1.0e-6, 0.,
                         1.0e-6, 2.4e-6, 2.6e-6):
                tangent.append(center + dist * n)
        points = np.vstack((random_points, on, tangent))
        mins, maxs = triangles.min(axis=1), triangles.max(axis=1)
        for tol in (1e-8, 1e-6, 1e-3):
            with self.subTest(tolerance=tol):
                old = np.asarray([common._point_on_surface(p, triangles, tol, mins, maxs)
                                  for p in points])
                new = accel.surface_mask(points, triangles, tol)
                np.testing.assert_array_equal(new, old)

    def test_surface_mask_empty_and_coplanar(self):
        triangles = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                              [[1., 0., 0.], [1., 1., 0.], [0., 1., 0.]]])
        points = np.array([[.25, .25, 0.], [1., 1., 0.],
                           [.5, .5, 2e-6], [.5, .5, 3e-6],
                           [0., 0., 0.], [0., 0., 1.]])
        for tol in (1e-6, 1e-5):
            expected = [common._point_on_surface(p, triangles, tol) for p in points]
            np.testing.assert_array_equal(accel.surface_mask(points, triangles, tol), expected)
        np.testing.assert_array_equal(accel.surface_mask(np.empty((0, 3)), triangles, 1e-6),
                                      np.empty(0, dtype=bool))
        np.testing.assert_array_equal(accel.surface_mask(points, np.empty((0, 3, 3)), 1e-6),
                                      np.zeros(len(points), dtype=bool))

    def test_winding_batch_matches_single_numba(self):
        rng = np.random.default_rng(20261203)
        verts, faces = icosphere(level=2)
        from mesh_intersections import triangulate_faces
        tri, _ = triangulate_faces(verts, faces)
        t = verts[tri]
        points = rng.uniform(-1.5, 1.5, (200, 3))
        expected = [common._winding_inside_fast(p, t, 1e-6) for p in points]
        got = accel._winding_mask_kernel(np.ascontiguousarray(points),
                                         np.ascontiguousarray(t), 1e-6)
        np.testing.assert_array_equal(got, expected)

    def test_box_icosphere_all_operations(self):
        a, b = box_grid(n=10), icosphere(level=3)
        for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
            with self.subTest(operation=operation):
                kw = dict(preserve_polygons=True, use_numba=True)
                same_result(self, with_classifier(False, a, b, operation, **kw),
                            with_classifier(True, a, b, operation, **kw))

    def test_two_icospheres_all_operations(self):
        a = icosphere(level=2)
        bv, bf = icosphere(level=2)
        b = bv + [0.6, 0., 0.], bf
        for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
            with self.subTest(operation=operation):
                kw = dict(preserve_polygons=True, use_numba=True)
                same_result(self, with_classifier(False, a, b, operation, **kw),
                            with_classifier(True, a, b, operation, **kw))

    def test_icosphere_without_preserve(self):
        a = icosphere(level=2)
        bv, bf = icosphere(level=2)
        b = (bv + [0.6, 0., 0.], bf)
        for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
            with self.subTest(operation=operation):
                kw = dict(preserve_polygons=False, use_numba=True)
                same_result(self, with_classifier(False, a, b, operation, **kw),
                            with_classifier(True, a, b, operation, **kw))

    def test_coplanar_disjoint_containment_and_identical(self):
        inputs = [(box(), box((.5, .6, .7))),
                  (box(), box((2., 0., 0.))),
                  (box(), box((0., 0., 0.))),
                  (box(), box((4., 0., 0.))),
                  (box(size=4.), box()),
                  (box(), box(size=4.))]
        for a, b in inputs:
            for operation in ('DIFFERENCE', 'UNION', 'INTERSECT'):
                with self.subTest(operation=operation, bounds=b[0].mean(axis=0).tolist()):
                    kw = dict(preserve_polygons=True, use_numba=True)
                    same_result(self, with_classifier(False, a, b, operation, **kw),
                                with_classifier(True, a, b, operation, **kw))

    def test_random_rotated_boxes(self):
        rng = np.random.default_rng(812)
        a = box()
        for i in range(8):
            b = box(tuple(rng.uniform(-.6, .6, 3)))
            theta = float(rng.uniform(-.45, .45))
            matrix = np.array([[np.cos(theta), -np.sin(theta), 0.],
                               [np.sin(theta), np.cos(theta), 0.],
                               [0., 0., 1.]])
            center = b[0].mean(axis=0)
            b = ((b[0] - center) @ matrix.T + center, b[1])
            for op in ('DIFFERENCE', 'UNION', 'INTERSECT'):
                with self.subTest(case=i, operation=op):
                    kw = dict(use_numba=True)
                    try:
                        reference = with_classifier(False, a, b, op, **kw)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            with_classifier(True, a, b, op, **kw)
                        continue
                    same_result(self, reference, with_classifier(True, a, b, op, **kw))

    def test_disabled_numba_is_original_path(self):
        a, b = box(), box((.5, .6, .7))
        with mock.patch.object(accel, 'surface_mask',
                               side_effect=AssertionError('unexpected compiled path')):
            r = engine.mesh_boolean(*a, *b, use_numba=False)
        assert_closed(self, r.vertices, r.faces)

    def test_missing_numba_is_original_path(self):
        a, b = box(), box((.5, .6, .7))
        with mock.patch.object(accel, 'HAS_CLASSIFICATION_NUMBA', False):
            with mock.patch.object(common, '_face_selection', wraps=common._face_selection) as fn:
                r = engine.mesh_boolean(*a, *b, use_numba=True)
                self.assertEqual(fn.call_count, 2)
        assert_closed(self, r.vertices, r.faces)

    def test_numba_only_replaces_classifier_not_reconstructor(self):
        a, b = box(), box((.5, .6, .7))
        with mock.patch.object(engine, '_cut_precomputed', wraps=engine._cut_precomputed) as called:
            engine.mesh_boolean(*a, *b, use_numba=True)
        self.assertEqual(called.call_count, 2)


    def test_numba_winding_matches_numpy_on_closed_meshes(self):
        """The scalar JIT predicate must match the NumPy reference, also for reversed winding."""
        from mesh_boolean_helpers import _winding_inside_fast
        from mesh_cut_parts import _winding_inside
        from mesh_intersections import triangulate_faces
        from mesh_boolean_numpy_tests import octahedron

        if _winding_inside_fast is None:
            self.skipTest('Numba is optional and is not installed')
        for verts, faces in (box(), octahedron(size=1.3)):
            tri_indices, _ = triangulate_faces(verts, faces)
            triangles = np.ascontiguousarray(verts[tri_indices])
            reversed_triangles = np.ascontiguousarray(triangles[::-1, ::-1, :])
            for point in ((0., 0., 0.), (0.25, 0.1, 0.2),
                          (3., 0., 0.), (-2., -2., -2.), (1.7, 0.4, -0.5)):
                point = np.asarray(point, dtype=np.float64)
                for mesh_triangles in (triangles, reversed_triangles):
                    with self.subTest(point=tuple(point), reversed=mesh_triangles is reversed_triangles):
                        self.assertEqual(
                            bool(_winding_inside_fast(point, mesh_triangles, 1e-6)),
                            bool(_winding_inside(point, mesh_triangles, 1e-6)),
                        )

    def test_numba_winding_boundary_rejection_matches_numpy(self):
        """A point exactly on a mesh vertex must raise in both winding implementations."""
        from mesh_boolean_helpers import _winding_inside_fast
        from mesh_cut_parts import _winding_inside
        from mesh_intersections import triangulate_faces

        if _winding_inside_fast is None:
            self.skipTest('Numba is optional and is not installed')
        verts, faces = box()
        tri_indices, _ = triangulate_faces(verts, faces)
        triangles = np.ascontiguousarray(verts[tri_indices])
        for point in (verts[0], verts[1]):
            with self.assertRaises(ValueError):
                _winding_inside_fast(point, triangles, 1e-6)
            with self.assertRaises(ValueError):
                _winding_inside(point, triangles, 1e-6)


if __name__ == '__main__':
    unittest.main(verbosity=2)
