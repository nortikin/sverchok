# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for packed topology and homogeneous quad classification."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'utils' / 'mesh'))
from mesh_bisect_numpy import bisect_mesh, _face_edges, _quad_concavity, _is_concave


def reference_edges(faces, keep_self=False):
    return np.asarray(sorted({tuple(sorted((a, b))) for f in faces
                             for a,b in zip(f, f[1:]+f[:1])
                             if keep_self or a != b}), dtype=np.int64).reshape(-1,2)


def prisms(count, sides):
    v, f = [], []
    for i in range(count):
        start = len(v)
        for z in (-1.,1.):
            for k in range(sides):
                theta = 2*np.pi*k/sides
                v.append((i*3+np.cos(theta), np.sin(theta), z))
        f.extend([list(range(start+sides-1,start-1,-1)),
                  list(range(start+sides,start+2*sides))])
        for k in range(sides):
            j = (k+1)%sides
            f.append([start+k,start+j,start+sides+j,start+sides+k])
    return v, f


class TestTopologyFast(unittest.TestCase):
    def test_packed_edges(self):
        rng = np.random.default_rng(42)
        for width in (3,4,8,None):
            faces = [rng.integers(0,113,size=width or int(rng.integers(3,10))).tolist()
                     for _ in range(300)]
            for keep in (False,True):
                for dense in (False,True) if width else (False,):
                    for n in (113, 3037000500):
                        e,c = _face_edges(faces,n,array=np.asarray(faces) if dense else None,
                                          keep_self=keep)
                        np.testing.assert_array_equal(e, reference_edges(faces,keep))
                        np.testing.assert_array_equal(c,[i for f in faces for i in f])

    def test_concavity_matches_scalar(self):
        rng = np.random.default_rng(44)
        xyz = rng.normal(size=(4096,3))
        quads = np.arange(len(xyz)).reshape(-1,4)
        xyz[:4] = [[0,0,0],[1,0,0],[.25,.25,0],[0,1,0]]
        xyz[4:8] = [[0,0,0],[1,0,0],[1,0,0],[0,1,0]]
        xyz[8:12] = [[0,0,0],[1,0,0],[2,0,0],[3,0,0]]
        for eps in (0.,1e-5,0.1):
            expected = [_is_concave(q.tolist(),xyz,eps) for q in quads]
            np.testing.assert_array_equal(_quad_concavity(xyz,quads,eps),expected)

    def test_large_prism_topology_and_isolated_vertices(self):
        for sides in (4,8):
            v,f = prisms(64,sides)
            v.extend([(0,0,0),(0,0,-2),(0,0,2)])
            for ci,co,fill in ((False,False,False),(True,False,False),
                               (False,True,False),(True,False,True),
                               (False,True,True)):
                r = bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=ci,clear_outer=co,fill=fill)
                np.testing.assert_array_equal(r.edges,reference_edges(r.faces))
                n = 64*sides
                self.assertEqual(len(r.vertices), (2*n+2) if ci or co else (3*n+3))
                self.assertEqual(len(r.faces), 64*(sides+1+int(fill)) if ci or co else 64*(2*sides+2))
                self.assertTrue(any(np.array_equal(x,[0,0,0]) for x in r.vertices))
                if ci: self.assertTrue(np.all(r.vertices[:,2]>=0))
                if co: self.assertTrue(np.all(r.vertices[:,2]<=0))

    def test_no_cut_and_degenerate_rings(self):
        v = [[0,0,0],[1,0,0],[0,1,0],[0,0,2]]
        f = [[0,0,1,2] for _ in range(128)] + [[2,2,2,2]]
        r = bisect_mesh(v,f,(0,0,10),(0,0,1))
        np.testing.assert_array_equal(r.vertices,v)
        np.testing.assert_array_equal(r.edges,reference_edges(f,True))
        self.assertEqual(r.faces,f)
        r.faces[0][0]=3
        self.assertEqual(f[0][0],0)
        r = bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=True)
        np.testing.assert_array_equal(r.edges,reference_edges(f))
        self.assertEqual(r.faces,f)

if __name__ == '__main__':
    unittest.main()
