# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for deferred, batched edge intersections."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'utils' / 'mesh'))
from mesh_bisect_numpy import bisect_mesh, _intersection_coordinates


class TestIntersectionFast(unittest.TestCase):
    def test_batch_against_scalar(self):
        rng = np.random.default_rng(42)
        point = np.array([.3, -.2, .5])
        normal = np.array([1., 2., 3.]) / np.sqrt(14.)
        # Cross the plane with more than one internal chunk of intersections.
        for count in (0, 1, 31, 32, 65, 65539):
            xyz = rng.normal(size=(2 * count + 2, 3))
            signed = (xyz - point) @ normal
            pos = np.flatnonzero(signed > 0)
            neg = np.flatnonzero(signed < 0)
            pairs = list(zip(np.resize(pos, count).tolist(),
                             np.resize(neg, count).tolist())) if count else []
            pairs = [(b, a) if i % 2 else (a, b) for i, (a, b) in enumerate(pairs)]
            result = _intersection_coordinates(xyz, signed, point, normal, pairs)
            expected = []
            for a, b in pairs:
                s0, s1 = signed[a], signed[b]
                t = float(s0 / (s0 - s1))
                p = xyz[a] + t * (xyz[b] - xyz[a])
                expected.append(p - np.dot(p - point, normal) * normal)
            np.testing.assert_array_equal(result[:len(xyz)], xyz)
            np.testing.assert_allclose(result[len(xyz):], np.asarray(expected).reshape(-1, 3),
                                       atol=1e-13, rtol=1e-13)
            self.assertFalse(np.shares_memory(result, xyz))

    def test_wire_order_and_section(self):
        n = 64
        xyz = [[i, 0, -1.] for i in range(n)] + [[i, 0, 3.] for i in range(n)]
        edges = [[i+n, i] for i in reversed(range(n))]
        for ci, co in ((False, False), (True, False), (False, True), (True, True)):
            r = bisect_mesh(xyz, edges, (0, 0, 0), (0, 0, 1), clear_inner=ci, clear_outer=co)
            np.testing.assert_array_equal(r.vertices[-n:], [[i, 0, 0] for i in reversed(range(n))])
            self.assertEqual(len(r.edges), 0 if ci and co else n if ci or co else 2*n)
            self.assertEqual(r.faces, [])

    def test_shared_edges_and_fill(self):
        v, f = [], []
        for i in range(40):
            base = len(v)
            v.extend([(3*i+x, y, z) for z in (-1.,1.) for x,y in ((0,0),(1,0),(1,1),(0,1))])
            f.extend([[base+j for j in ring] for ring in
                      ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7))])
        for ci,co in ((False,False),(True,False),(False,True)):
            r = bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=ci,clear_outer=co,fill=True)
            self.assertEqual(len(r.vertices),40*(8 if ci or co else 12))
            self.assertEqual(len(r.faces),40*(6 if ci or co else 10))
            self.assertEqual(len(r.edges),40*(12 if ci or co else 20))
            self.assertEqual(len(np.unique(r.vertices,axis=0)),len(r.vertices))
            self.assertEqual(np.count_nonzero(r.vertices[:,2]==0),160)


if __name__ == '__main__':
    unittest.main()
