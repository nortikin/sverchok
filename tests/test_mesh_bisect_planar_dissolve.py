# SPDX-License-Identifier: GPL-3.0-or-later
"""Planar dissolve regression tests, independent of Blender."""
import unittest
from collections import Counter
import numpy as np
from test_mesh_bisect_numpy import CORE
from mesh_planar_dissolve import dissolve_planar_faces
import mesh_bisect_caps as caps


def boundary(faces):
    uses=Counter(tuple(sorted((a,b))) for f in faces for a,b in caps.edge_pairs(f))
    return {e for e,n in uses.items() if n==1}


class TestPlanarDissolve(unittest.TestCase):
    def verify(self,xy,faces,expected=None,protected=()):
        out,groups=dissolve_planar_faces(faces,xy,protected_edges=protected)
        if expected is not None:
            self.assertEqual(len(out),expected)
        self.assertEqual(boundary(faces),boundary(out))
        self.assertEqual(sorted(i for g in groups for i in g),list(range(len(faces))))
        self.assertEqual(set(i for f in faces for i in f),set(i for f in out for i in f))
        self.assertEqual((out,groups),dissolve_planar_faces(faces,xy,protected_edges=protected))
        for face,group in zip(out,groups):
            caps.validate_contours([face],xy)
            self.assertAlmostEqual(caps.area2(xy[face]),
                                   sum(caps.area2(xy[faces[i]]) for i in group))
        return out

    def test_concave_l(self):
        xy=np.array([(0,0),(2,0),(2,1),(1,1),(1,2),(0,2)],float)
        faces=[[0,1,3],[1,2,3],[0,3,5],[3,4,5]]
        self.verify(xy,faces,1)
        self.verify(xy,faces,2,protected=[(0,3)])
        self.verify(xy,[f[::-1] for f in faces],1)

    def test_annuli(self):
        for n in (4,8,16,48,128):
            t=np.arange(n)*2*np.pi/n
            outer=np.column_stack((np.cos(t),np.sin(t)))*2
            inner=outer*.55
            xy=np.vstack((outer,inner))
            outer_ids=list(range(n));inner_ids=list(range(n,2*n))
            triangles=caps.triangulate_region(outer_ids,[inner_ids],xy)
            out=self.verify(xy,triangles,2)
            self.assertFalse(any(caps.inside((0.,0.),f,xy) for f in out))

    def test_nonmanifold_winding_and_disconnected(self):
        xy=np.array([(0,0),(1,0),(0,1),(0,-1),(.5,.2),(3,0),(4,0),(3,1)],float)
        self.assertEqual(dissolve_planar_faces([[0,1,2],[0,1,3]],xy)[0],
                         [[0,1,2],[0,1,3]])
        self.assertEqual(dissolve_planar_faces([[0,1,2],[1,0,3],[0,1,4]],xy)[0],
                         [[0,1,2],[1,0,3],[0,1,4]])
        self.verify(xy,[[0,1,2],[5,6,7]],2)

if __name__=='__main__':
    unittest.main()
