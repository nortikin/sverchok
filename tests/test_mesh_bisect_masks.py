# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional metadata must preserve geometry and refer to output indices."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_numpy import V, F
from test_mesh_bisect_batch_clip import prisms
import mesh_bisect_numpy as core


class TestMasks(unittest.TestCase):
    def compare(self,v,f,p=(0,0,0),n=(0,0,1),**kw):
        base=core.bisect_mesh(v,f,p,n,**kw)
        self.assertIsNone(base.masks)
        result=core.bisect_mesh(v,f,p,n,with_masks=True,**kw)
        np.testing.assert_array_equal(result.vertices,base.vertices)
        np.testing.assert_array_equal(result.edges,base.edges)
        self.assertEqual(result.faces,base.faces)
        m=result.masks
        self.assertEqual([len(a) for a in m.as_lists()],
                         [len(result.vertices),len(result.edges),len(result.vertices),
                          len(result.faces),len(result.faces)])
        self.assertTrue(np.all(~m.new_vertices | m.cut_vertices))
        self.assertTrue(np.all(m.cut_vertices[result.edges[m.cut_edges]]))
        return result

    def test_cube_modes(self):
        for ci,co,fill in ((False,False,False),(True,False,False),
                           (False,True,True),(True,False,True),(True,True,False)):
            r=self.compare(V,F,clear_inner=ci,clear_outer=co,fill=fill)
            m=r.masks
            self.assertEqual(int(m.new_vertices.sum()),4)
            self.assertEqual(int(m.cut_vertices.sum()),4)
            self.assertEqual(int(m.cut_edges.sum()),4)
            self.assertEqual(int(m.cap_faces.sum()),int(fill))
            self.assertEqual(set(m.face_side),set() if ci and co else
                             ({1,0} if ci and fill else {1} if ci else
                              {-1,0} if co and fill else {-1} if co else {-1,1}))

    def test_existing_coplanar_geometry_and_no_cut(self):
        for z in (-1,3):
            r=self.compare(V,F,p=(0,0,z),clear_inner=False,clear_outer=False)
            m=r.masks
            self.assertEqual(int(m.cut_vertices.sum()),4 if z==-1 else 0)
            self.assertEqual(int(m.cut_edges.sum()),4 if z==-1 else 0)
            self.assertFalse(m.new_vertices.any())
            self.assertFalse(m.cap_faces.any())
        r=self.compare(V,F,p=(0,0,3),clear_inner=True)
        self.assertEqual(r.masks.as_lists(),([],[],[],[],[]))
        r=self.compare([],[])
        self.assertEqual(r.masks.as_lists(),([],[],[],[],[]))

    def test_hollow_cap_excludes_diagonals(self):
        v=np.vstack((V,V*.4))
        f=F+[[i+8 for i in reversed(face)] for face in F]
        for ci,co in ((True,False),(False,True)):
            r=self.compare(v,f,clear_inner=ci,clear_outer=co,fill=True,
                           cap_mode='TRIANGLES')
            m=r.masks
            self.assertEqual(int(m.cut_vertices.sum()),8)
            self.assertEqual(int(m.cut_edges.sum()),8)
            self.assertEqual(int(m.cap_faces.sum()),8)
            self.assertGreater(int(np.all(m.cut_vertices[r.edges],axis=1).sum()),8)

    def test_batched_faces_and_prepared_results(self):
        v,f=prisms(128,4)
        r=self.compare(v,f,clear_inner=True,fill=True)
        self.assertEqual(int(r.masks.cap_faces.sum()),128)
        self.assertEqual(int(r.masks.cut_edges.sum()),512)
        with patch.object(core,'_batch_clip_faces',return_value=None):
            slow=core.bisect_mesh(v,f,(0,0,0),(0,0,1),
                                 clear_inner=True,fill=True,with_masks=True)
        self.assertEqual(r.masks.as_lists(),slow.masks.as_lists())
        p=core.PreparedBisectMesh(v,f)
        for z in (0.,3.,3.,.5):
            kw=dict(clear_inner=True,fill=True,with_masks=True)
            a=p.bisect((0,0,z),(0,0,1),**kw)
            b=core.bisect_mesh(v,f,(0,0,z),(0,0,1),**kw)
            self.assertEqual(a.masks.as_lists(),b.masks.as_lists())
            a.masks.cut_vertices[:]=False
            self.assertEqual(p.bisect((0,0,z),(0,0,1),**kw).masks.as_lists(),
                             b.masks.as_lists())

    def test_wire_and_tolerance(self):
        r=self.compare([[-1,0,0],[1,0,0],[0,1,0]],[[0,1],[1,2]],
                       n=(1,0,0),clear_inner=True,clear_outer=True)
        self.assertEqual(int(r.masks.cut_vertices.sum()),2)
        self.assertEqual(int(r.masks.new_vertices.sum()),1)
        self.assertFalse(r.masks.cut_edges.any())
        r=self.compare([[0,0,1e-6],[1,0,1e-6],[0,1,1e-6]],[[0,1,2]])
        self.assertTrue(r.masks.cut_vertices.all())
        self.assertTrue(r.masks.cut_edges.all())
        self.assertFalse(r.masks.new_vertices.any())
        self.assertFalse(r.masks.cap_faces.any())

    def test_unrequested_masks_not_calculated(self):
        with patch.object(core,'_attach_masks',side_effect=AssertionError):
            for z in (0.,3.):
                core.bisect_mesh(V,F,(0,0,z),(0,0,1),clear_inner=True,fill=True)


if __name__ == '__main__':
    unittest.main()
