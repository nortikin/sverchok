# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact provenance without coordinate-based source matching."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_numpy import V,F
from test_mesh_bisect_batch_clip import prisms
import mesh_bisect_numpy as core


class TestProvenance(unittest.TestCase):
    def compare(self,v,f,p=(0,0,0),n=(0,0,1),**kw):
        base=core.bisect_mesh(v,f,p,n,**kw)
        self.assertIsNone(base.provenance)
        r=core.bisect_mesh(v,f,p,n,with_provenance=True,with_masks=True,**kw)
        np.testing.assert_array_equal(r.vertices,base.vertices)
        np.testing.assert_array_equal(r.edges,base.edges)
        self.assertEqual(r.faces,base.faces)
        m=r.provenance
        self.assertEqual([len(a) for a in m.as_lists()],
                         [len(r.vertices)]*3+[len(r.faces)])
        np.testing.assert_array_equal(m.original_vertex == -1,r.masks.new_vertices)
        np.testing.assert_array_equal(m.original_face == -1,r.masks.cap_faces)
        a,b=m.vertex_sources.T
        xyz=np.asarray(v,dtype=float).reshape(-1,3)
        reconstructed=xyz[a]+m.vertex_factor[:,None]*(xyz[b]-xyz[a])
        np.testing.assert_allclose(reconstructed,r.vertices,atol=1e-10)
        self.assertTrue(np.all((m.vertex_factor>=0)&(m.vertex_factor<=1)))
        for face,source in zip(r.faces,m.original_face):
            if source>=0:
                self.assertTrue(set(m.vertex_sources[face].ravel()).issubset(f[source]))
        old=m.original_vertex>=0
        np.testing.assert_array_equal(m.vertex_sources[old,0],m.original_vertex[old])
        np.testing.assert_array_equal(m.vertex_sources[old,1],m.original_vertex[old])
        self.assertTrue(np.all(m.vertex_factor[old]==0))
        return r

    def test_cube_modes(self):
        for ci,co,fill in ((False,False,False),(True,False,True),
                           (False,True,True),(True,True,False)):
            r=self.compare(V,F,p=(0,0,.137),clear_inner=ci,clear_outer=co,fill=fill)
            self.assertEqual(int((r.provenance.original_vertex==-1).sum()),4)
            self.assertEqual(int((r.provenance.original_face==-1).sum()),int(fill))

    def test_miss_coplanar_and_empty(self):
        for z in (-1,3):
            r=self.compare(V,F,p=(0,0,z))
            np.testing.assert_array_equal(r.provenance.original_vertex,np.arange(8))
            np.testing.assert_array_equal(r.provenance.original_face,np.arange(6))
        self.compare([],[])
        self.compare(V,F,p=(0,0,3),clear_inner=True)

    def test_concave_and_duplicate_coordinates(self):
        v=np.asarray([(0,0,0),(3,0,0),(3,1,0),(1,1,0),(1,3,0),(0,3,0)])
        r=self.compare(v,[[0,1,2,3,4,5]],p=(1.5,0,0),n=(1,0,0))
        self.assertTrue(np.all(r.provenance.original_face==0))
        # Two disconnected coincident triangles must not share source IDs.
        r=self.compare([[-1,0,0],[1,0,0],[0,1,0]]*2,[[0,1,2],[3,4,5]],n=(1,0,0))
        self.assertEqual(set(r.provenance.original_face),{0,1})
        self.assertEqual(int((r.provenance.original_vertex==-1).sum()),2)

    def test_batch_and_prepared(self):
        v,f=prisms(128,4)
        for kw in ({},{'clear_inner':True,'fill':True},{'clear_outer':True}):
            r=self.compare(v,f,**kw)
            with patch.object(core,'_batch_clip_faces',return_value=None):
                scalar=core.bisect_mesh(v,f,(0,0,0),(0,0,1),with_provenance=True,**kw)
            self.assertEqual(r.provenance.as_lists(),scalar.provenance.as_lists())
            p=core.PreparedBisectMesh(v,f)
            for z in (0.,3.,3.,.5):
                args=((0,0,z),(0,0,1))
                a=p.bisect(*args,with_provenance=True,**kw)
                b=core.bisect_mesh(v,f,*args,with_provenance=True,**kw)
                self.assertEqual(a.provenance.as_lists(),b.provenance.as_lists())
                a.provenance.original_vertex[:]=-99
                self.assertEqual(p.bisect(*args,with_provenance=True,**kw).provenance.as_lists(),
                                 b.provenance.as_lists())

    def test_optional_groups_independent(self):
        with patch.object(core,'_attach_provenance',side_effect=AssertionError):
            r=core.bisect_mesh(V,F,(0,0,0),(0,0,1),with_masks=True)
            self.assertIsNone(r.provenance)
        with patch.object(core,'_attach_masks',side_effect=AssertionError):
            r=core.bisect_mesh(V,F,(0,0,0),(0,0,1),with_provenance=True)
            self.assertIsNone(r.masks)


if __name__ == '__main__':
    unittest.main()
