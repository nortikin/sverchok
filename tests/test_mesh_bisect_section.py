# SPDX-License-Identifier: GPL-3.0-or-later
"""Section-only geometry: grazing edges and disjoint concave intersections."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_batch_fastpath import cube_grid, equal_result
import mesh_bisect_numpy as core


def section(v,f,point,normal):
    return core.bisect_mesh(v,f,point,normal,clear_inner=True,clear_outer=True)


class TestBisectSection(unittest.TestCase):
    def test_one_sided_existing_edge_both_normals(self):
        v=[(0,0,0),(0,1,0),(1,1,0),(1,0,0)]
        for sign in (-1,1):
            result=section(v,[[0,1,2,3]],(0,0,0),(sign,0,0))
            np.testing.assert_array_equal(result.vertices,v[:2])
            np.testing.assert_array_equal(result.edges,[[0,1]])
            self.assertEqual(result.faces,[])

    def test_tangent_vertex_without_edge(self):
        v=[(0,0,0),(1,1,0),(1,-1,0)]
        result=section(v,[[0,1,2]],(0,0,0),(1,0,0))
        np.testing.assert_array_equal(result.vertices,[v[0]])
        self.assertEqual(result.edges.shape,(0,2))

    def test_concave_disjoint_intervals(self):
        # A U-shaped polygon; y=2 crosses only the two arms.
        v=[(0,0,0),(4,0,0),(4,4,0),(3,4,0),
           (3,1,0),(1,1,0),(1,4,0),(0,4,0)]
        for f in ([list(range(8))],[list(reversed(range(8)))]):
            for sign in (-1,1):
                r=section(v,f,(0,2,0),(0,sign,0))
                self.assertEqual(r.faces,[])
                self.assertTrue(np.allclose(r.vertices[:,1],2))
                self.assertTrue(np.allclose(r.vertices[:,2],0))
                length=0.
                for a,b in r.edges:
                    p,q=sorted((r.vertices[a,0],r.vertices[b,0]))
                    self.assertTrue((p>=-1e-10 and q<=1+1e-10) or
                                    (p>=3-1e-10 and q<=4+1e-10))
                    length+=q-p
                self.assertAlmostEqual(length,2.)

    def test_section_through_existing_grid_ring(self):
        v,f=cube_grid(8)
        r=section(v,f,(0,0,0),(0,0,1))
        self.assertEqual(r.faces,[])
        self.assertTrue(np.allclose(r.vertices[:,2],0))
        # One closed square around the cube, including subdivided edges.
        self.assertEqual(len(r.vertices),32)
        self.assertEqual(len(r.edges),32)
        degree=np.bincount(r.edges.ravel(),minlength=len(r.vertices))
        np.testing.assert_array_equal(degree,2)
        self.assertAlmostEqual(np.linalg.norm(r.vertices[r.edges[:,0]]-
                                             r.vertices[r.edges[:,1]],axis=1).sum(),8.)
        prepared=core.PreparedBisectMesh(v,f)
        for z in (0.,.25,-.25):
            args=((0,0,z),(0,0,1))
            expected=section(v,f,*args)
            equal_result(self,expected,prepared.bisect(*args,clear_inner=True,clear_outer=True))

    def test_filled_section_exports_only_cap_metadata(self):
        v,f=cube_grid(8)
        args=((0,0,.137),(0,0,1))
        for mode in ('NGONS','TRIANGLES'):
            half=core.bisect_mesh(v,f,*args,clear_outer=True,fill=True,cap_mode=mode,
                                  with_masks=True,with_provenance=True)
            selected=np.flatnonzero(half.masks.cap_faces)
            faces=[half.faces[i] for i in selected]
            ids=sorted({i for face in faces for i in face})
            mapping={j:i for i,j in enumerate(ids)}
            expected_faces=[[mapping[i] for i in face] for face in faces]
            opts=dict(clear_inner=True,clear_outer=True,fill=True,cap_mode=mode)
            with patch.object(core,'_attach_masks',wraps=core._attach_masks) as masks:
                bare=core.bisect_mesh(v,f,*args,**opts)
                self.assertEqual(masks.call_count,0)
                section=core.bisect_mesh(v,f,*args,**opts,with_masks=True,
                                         with_provenance=True)
                self.assertEqual(masks.call_count,1)
                self.assertIs(masks.call_args.args[0],section)
            equal_result(self,bare,section)
            np.testing.assert_array_equal(section.vertices,half.vertices[ids])
            self.assertEqual(section.faces,expected_faces)
            np.testing.assert_array_equal(section.provenance.original_vertex,
                                          half.provenance.original_vertex[ids])
            np.testing.assert_array_equal(section.provenance.vertex_sources,
                                          half.provenance.vertex_sources[ids])
            np.testing.assert_array_equal(section.provenance.vertex_factor,
                                          half.provenance.vertex_factor[ids])
            np.testing.assert_array_equal(section.provenance.original_face,
                                          [-1]*len(faces))
            cut_edges={tuple(e) for e in half.edges[half.masks.cut_edges]}
            expected_mask=[tuple(sorted((ids[a],ids[b]))) in cut_edges for a,b in section.edges]
            np.testing.assert_array_equal(section.masks.cut_edges,expected_mask)
            self.assertTrue(np.all(section.masks.cap_faces))
            self.assertTrue(np.all(section.masks.face_side==0))

    def test_crossing_and_coincident_edges(self):
        v=[(-1,0,0),(0,0,0),(0,1,0),(1,1,0),(1,2,0),(-1,2,0)]
        # Crossing polygon with one entire edge on the plane.
        r=section(v,[list(range(6))],(0,0,0),(1,0,0))
        self.assertTrue(np.allclose(r.vertices[:,0],0))
        self.assertAlmostEqual(np.linalg.norm(r.vertices[r.edges[:,0]]-
                                             r.vertices[r.edges[:,1]],axis=1).sum(),2.)


if __name__=='__main__':
    unittest.main()
