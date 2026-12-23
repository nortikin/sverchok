# SPDX-License-Identifier: GPL-3.0-or-later
"""Multi-plane cuts and sparse composed provenance."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_numpy import V,F,volume,incidence
import mesh_bisect_numpy as core


def step(point,normal,inner=True,outer=False,threshold=1e-5):
    return point,normal,threshold,inner,outer


class TestSequence(unittest.TestCase):
    def compare(self,v,f,steps,edges=None,fill=False):
        actual=core.bisect_sequence(v,f,steps,edges=edges,fill=fill,
                                   with_masks=True,with_provenance=True)
        a,b,c=v,f,edges
        for point,normal,t,inner,outer in steps:
            ref=core.bisect_mesh(a,b,point,normal,edges=c,fill=fill,
                                 threshold=t,clear_inner=inner,clear_outer=outer)
            a,b,c=ref.vertices,ref.faces,ref.edges
        np.testing.assert_array_equal(actual.vertices,a)
        np.testing.assert_array_equal(actual.edges,c)
        self.assertEqual(actual.faces,b)
        no_meta=core.bisect_sequence(v,f,steps,edges=edges,fill=fill)
        np.testing.assert_array_equal(actual.vertices,no_meta.vertices)
        np.testing.assert_array_equal(actual.edges,no_meta.edges)
        self.assertEqual(actual.faces,no_meta.faces)
        self.assertIsNone(no_meta.provenance)
        self.assertIsNone(no_meta.lineage)
        m,p=actual.masks,actual.provenance
        np.testing.assert_array_equal(m.new_vertices,p.original_vertex==-1)
        np.testing.assert_array_equal(m.cap_faces,p.original_face==-1)
        ids,weights=actual.weighted_sources()
        source=np.asarray(v,dtype=float).reshape(-1,3)
        for x,i,w in zip(actual.vertices,ids,weights):
            self.assertTrue(all(0<=j<len(source) for j in i))
            self.assertAlmostEqual(sum(w),1.)
            np.testing.assert_allclose(x,source[i].T@w,atol=1e-10)
        for face,i in zip(actual.faces,p.original_face):
            if i>=0:
                self.assertTrue({s for j in face for s in ids[j]}.issubset(f[i]))
        return actual

    def test_perpendicular_and_cumulative_caps(self):
        steps=[step((0,0,0),(0,0,1)),step((0,0,0),(1,0,0))]
        r=self.compare(V,F,steps,fill=True)
        self.assertAlmostEqual(volume(r.vertices,r.faces),2.)
        self.assertEqual(set(incidence(r.faces).values()),{2})
        self.assertEqual(int(r.masks.cap_faces.sum()),2)
        self.assertEqual(int(r.masks.new_vertices.sum()),6)
        self.assertEqual(int(r.masks.cut_vertices.sum()),6)
        np.testing.assert_array_equal(r.masks.cut_vertices,
                                     (r.vertices[:,0]==0)|(r.vertices[:,2]==0))
        self.assertEqual(int(r.last_cut_vertices.sum()),4)
        self.assertEqual(max(map(len,r.lineage)),4)
        self.assertTrue(np.any(r.provenance.vertex_sources<0))
        self.assertTrue(np.any(r.masks.cap_faces & (r.masks.face_side==1)))

    def test_between_parallel_reversed(self):
        a=((0,0,-.5),(0,0,3),1e-5)
        b=((0,0,.5),(0,0,-2),1e-5)
        for planes in ((a,b),(b,a)):
            r=self.compare(V,F,core.between_plane_steps(planes),fill=True)
            self.assertAlmostEqual(volume(r.vertices,r.faces),4.)
            np.testing.assert_allclose(r.vertices.min(axis=0),[-1,-1,-.5])
            np.testing.assert_allclose(r.vertices.max(axis=0),[1,1,.5])
            self.assertEqual(int(r.masks.cap_faces.sum()),2)
            self.assertTrue(r.masks.cut_vertices.all())
            self.assertEqual(int(r.last_cut_vertices.sum()),4)
            self.assertEqual(set(incidence(r.faces).values()),{2})
            self.assertTrue(np.all(r.provenance.vertex_sources>=0))
        for planes in ([],[a],[a,a],[a,((0,0,.5),(1,0,0),1e-5)],[a,b,b]):
            with self.assertRaises(ValueError):
                core.between_plane_steps(planes)

    def test_inverted_between_planes(self):
        a=((0,0,-.5),(0,0,3),1e-5)
        b=((0,0,.5),(0,0,-2),1e-5)
        edges=sorted({core._edge(x,y) for f in F for x,y in zip(f,f[1:]+f[:1])})
        for planes in ((a,b),(b,a)):
            steps=core.between_plane_steps(planes,invert=True)
            pieces=[core.bisect_sequence(V,F,[step],edges=edges,fill=True,
                                        with_masks=True,with_provenance=True,
                                        with_edge_provenance=True)
                    for step in steps]
            self.assertAlmostEqual(sum(volume(p.vertices,p.faces) for p in pieces),4.)
            self.assertEqual(sum(int(p.masks.cap_faces.sum()) for p in pieces),2)
            for p in pieces:
                self.assertEqual(set(incidence(p.faces).values()),{2})
                self.assertTrue(np.all(p.vertices[:,2]<=-.5) or np.all(p.vertices[:,2]>=.5))
                self.assertEqual(int((p.original_edge>=0).sum()),8)
                self.assertEqual(int(p.masks.cut_vertices.sum()),4)
                ids,weights=p.weighted_sources()
                for x,i,w in zip(p.vertices,ids,weights):
                    np.testing.assert_allclose(x,V[i].T@w,atol=1e-10)
            middle=core.bisect_sequence(V,F,core.between_plane_steps(planes),fill=True)
            self.assertAlmostEqual(volume(middle.vertices,middle.faces)+
                                   sum(volume(p.vertices,p.faces) for p in pieces),8.)
        with self.assertRaisesRegex(ValueError,'threshold'):
            core.between_plane_steps([((0,0,0),(0,0,1),.01),
                                      ((0,0,.01),(0,0,1),.01)],invert=True)

    def test_wires_empty_and_single(self):
        v=np.vstack((V,[[3,0,-1],[3,0,1]]))
        steps=[step((0,0,-.5),(0,0,1)),step((0,0,.5),(0,0,1),False,True)]
        r=self.compare(v,F,steps,edges=[[8,9]],fill=True)
        self.assertEqual(sum(all(r.vertices[i,0]==3 for i in e) for e in r.edges),1)
        self.compare([],[],steps)
        self.compare(V,F,[step((0,0,3),(0,0,1)),steps[0]],fill=True)
        self.compare(V,F,steps[:1])
        self.compare(V,[],steps,edges=[[0,4]])
        with self.assertRaises(ValueError):
            core.bisect_sequence(V,F,[])

    def test_retained_original_on_prior_plane(self):
        # A first plane touches original vertices. Those are cut vertices
        # even though they are not newly created, and survive the second cut.
        steps=[step((0,0,-1),(0,0,1)),step((0,0,0),(1,0,0))]
        r=self.compare(V,F,steps,fill=True)
        np.testing.assert_array_equal(r.masks.cut_vertices,
                                     (r.vertices[:,2]==-1)|(r.vertices[:,0]==0))
        self.assertGreater(int(r.masks.cut_vertices.sum()),int(r.masks.new_vertices.sum()))

    def test_optional_lineage_and_last_plane_masks(self):
        steps=[step((0,0,0),(0,0,1)),step((0,0,0),(1,0,0))]
        with patch.object(core,'_source_rows',side_effect=AssertionError):
            r=core.bisect_sequence(V,F,steps,fill=True,with_masks=True)
            self.assertIsNone(r.lineage)
            self.assertIsNone(r.provenance)
            self.assertEqual(int(r.masks.cap_faces.sum()),2)
            r=core.bisect_sequence(V,F,steps,fill=True)
            self.assertIsNone(r.masks)
        r=core.bisect_sequence(V,F,steps,fill=True,with_provenance=True)
        self.assertIsNone(r.masks)
        self.assertTrue(r.lineage)


if __name__ == '__main__':
    unittest.main()
