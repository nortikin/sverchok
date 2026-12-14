# SPDX-License-Identifier: GPL-3.0-or-later
"""polygon recovery equivalence; no Blender needed.

Run: python3 tests/mesh_boolean_polygons_tests.py -q
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest import mock
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'utils' / 'mesh'), str(root / 'tests')]
import mesh_boolean as engine
from mesh_boolean_polygons import restore_polygons_v2
from mesh_cut import _restore_polygons
from mesh_boolean_numpy_tests import box, octahedron
from mesh_boolean_fixtures import box_grid, icosphere


def same_results(test, before, after):
    np.testing.assert_array_equal(before.vertices, after.vertices)
    np.testing.assert_array_equal(before.edges, after.edges)
    test.assertEqual(before.faces, after.faces)
    np.testing.assert_array_equal(before.face_sources, after.face_sources)
    np.testing.assert_array_equal(before.cut_edges_mask, after.cut_edges_mask)


def call_boolean_with(restorer, a, b, operation='DIFFERENCE', **opts):
    original = engine.restore_polygons_v2
    try:
        engine.restore_polygons_v2 = restorer
        return engine.mesh_boolean(*a, *b, operation=operation, **opts)
    finally:
        engine.restore_polygons_v2 = original


class PolygonRecoveryTests(unittest.TestCase):
    def compare_recovery(self, vertices, faces, origins, seams, originals, tol=1e-6):
        a, oa = _restore_polygons(vertices, faces, origins, seams, originals, tol)
        b, ob = restore_polygons_v2(vertices, faces, origins, seams, originals, tol)
        self.assertEqual(a, b)
        np.testing.assert_array_equal(oa, ob)

    def test_many_synthetic_fans_and_seams(self):
        rng = np.random.default_rng(20261203)
        for trial in range(250):
            n = int(rng.integers(3, 10))
            theta = np.linspace(0, 2 * np.pi, n, endpoint=False)
            rad = rng.uniform(.7, 1.0, n)
            ring = np.stack((rad * np.cos(theta), rad * np.sin(theta), np.zeros(n)), axis=1)
            center = np.array([[0., 0., 0.]])
            verts = np.vstack((ring, center))
            faces = [[i, (i + 1) % n, n] for i in range(n)]
            originals = [list(range(n))]
            # Some source polygons are nonplanar, degenerate, or have a
            # collinear boundary point; compare original acceptance/rejection.
            if trial % 11 == 0:
                verts[0, 2] += .2
            if trial % 13 == 0:
                verts[1] = (verts[0] + verts[2]) / 2
            if trial % 7 == 0:
                faces = list(reversed(faces))
            origins = np.zeros(len(faces), dtype=np.int64)
            seams = set()
            for i in range(n):
                if rng.random() < .25:
                    j = (i + 1) % n
                    seams.add(tuple(sorted((j, n))))
            if trial % 17 == 0:
                faces = faces[:-1]  # leave open boundary
                origins = origins[:-1]
            with self.subTest(trial=trial):
                self.compare_recovery(verts, faces, origins, seams, originals)

    def test_mixed_source_faces_and_groups(self):
        verts = np.array([
            [0,0,0], [1,0,0], [1,1,0], [0,1,0],
            [2,0,0], [2,1,0], [3,0,0], [3,1,.05],
            [.5,.5,0], [2.5,.5,0],
        ], dtype=float)
        originals = [[0,1,2,3], [1,4,5,2], [4,6,7,5]]
        faces = [[0,1,8],[1,2,8],[2,3,8],[3,0,8],
                 [1,4,5],[1,5,2],[4,6,9],[6,7,9],[7,5,9],[5,4,9]]
        orig = [0]*4+[1]*2+[2]*4
        for seams in (set(), {(1,8)}, {(1,8),(2,8)}, {(1,8),(4,5)}, {(4,9),(6,9)}):
            with self.subTest(seams=seams):
                self.compare_recovery(verts, faces, orig, seams, originals)

    def test_empty_singleton_and_duplicate_faces(self):
        v = np.array([[0,0,0],[1,0,0],[0,1,0]],float)
        for faces, origins in (([], []), ([[0,1,2]], [0]),
                               ([[0,1,2],[0,1,2]], [0,0]),
                               ([[0,1,2],[0,2,1]], [0,0])):
            with self.subTest(faces=faces):
                self.compare_recovery(v, faces, origins, set(), [[0,1,2]])

    def test_boolean_equivalence_all_operations(self):
        fixtures = [
            (box(), box((.5,.6,.7))),
            (box(), box((2,0,0))),
            (box(), box((0,0,0))),
            (box(size=4), box()),
            (box(), box((5,0,0))),
            (box(), octahedron((.2,.3,.4),1.31)),
        ]
        for a,b in fixtures:
            for op in ('DIFFERENCE','UNION','INTERSECT'):
                with self.subTest(op=op, face_counts=(len(a[1]),len(b[1]))):
                    baseline = call_boolean_with(_restore_polygons, a,b,op, use_numba=False)
                    fast = call_boolean_with(restore_polygons_v2,a,b,op,use_numba=False)
                    same_results(self, baseline, fast)

    def test_large_box_and_icosphere_exact_outputs(self):
        a,b = box_grid(),icosphere()
        for operation in ('DIFFERENCE','UNION','INTERSECT'):
            with self.subTest(operation=operation):
                old = call_boolean_with(_restore_polygons,a,b,operation,use_numba=True)
                new = call_boolean_with(restore_polygons_v2,a,b,operation,use_numba=True)
                same_results(self,old,new)

    def test_icosphere_pair_and_nonplanar_options(self):
        a = icosphere(); vb, fb = icosphere()
        b = (vb + np.array([.6,0.,0.]), fb)
        for operation in ('DIFFERENCE','UNION','INTERSECT'):
            with self.subTest(operation=operation):
                old = call_boolean_with(_restore_polygons,a,b,operation,use_numba=True)
                new = call_boolean_with(restore_polygons_v2,a,b,operation,use_numba=True)
                same_results(self,old,new)



if __name__ == '__main__':
    unittest.main(verbosity=2)
