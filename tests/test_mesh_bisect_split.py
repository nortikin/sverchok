# SPDX-License-Identifier: GPL-3.0-or-later
"""Split must produce exactly the same geometry and metadata as two cuts."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_numpy import V,F,volume,incidence
from test_mesh_bisect_batch_clip import prisms
import mesh_bisect_numpy as core


class TestSplit(unittest.TestCase):
    def compare(self,v,f,point=(0,0,0),normal=(0,0,1),edges=None,fill=False):
        kw=dict(edges=edges,fill=fill,with_masks=True,with_provenance=True)
        a,b=core.split_mesh(v,f,point,normal,**kw)
        for actual,ci,co in ((a,True,False),(b,False,True)):
            expected=core.bisect_mesh(v,f,point,normal,clear_inner=ci,clear_outer=co,**kw)
            np.testing.assert_array_equal(actual.vertices,expected.vertices)
            np.testing.assert_array_equal(actual.edges,expected.edges)
            self.assertEqual(actual.faces,expected.faces)
            self.assertEqual(actual.masks.as_lists(),expected.masks.as_lists())
            self.assertEqual(actual.provenance.as_lists(),expected.provenance.as_lists())
        self.assertFalse(np.shares_memory(a.vertices,b.vertices))
        self.assertFalse(np.shares_memory(a.edges,b.edges))
        return a,b

    def test_cube_and_shared_intersections(self):
        for z in (-1.,-.137,0.,.137,1.,3.):
            for fill in (False,True):
                self.compare(V,F,point=(0,0,z),fill=fill)
        with patch.object(core,'_intersection_coordinates',wraps=core._intersection_coordinates) as call:
            a,b=self.compare(V,F,fill=True)
            self.assertEqual(call.call_count,3)  # one split + two reference cuts
        self.assertAlmostEqual(volume(a.vertices,a.faces),4.)
        self.assertAlmostEqual(volume(b.vertices,b.faces),4.)
        self.assertEqual(set(incidence(a.faces).values()),{2})
        self.assertEqual(set(incidence(b.faces).values()),{2})

    def test_large_batched_and_mixed_mesh(self):
        v,f=prisms(128,4)
        self.compare(v,f,fill=True)
        self.compare(v,f,normal=(.3,.4,1.))
        x=len(v)
        v=np.vstack((v,[[500,0,-1],[500,0,1],[500,1,1]]))
        self.compare(v,f,edges=[[x,x+1],[x+1,x+2]],fill=True)

    def test_shared_batch_clip_and_fallback(self):
        v,f=prisms(128,4)
        for fill in (False,True):
            with patch.object(core,'_batch_clip_faces',
                              wraps=core._batch_clip_faces) as call:
                self.compare(v,f,fill=fill)
                # Exactly one combined batch plus two independent references.
                self.assertEqual(call.call_count,3)
                self.assertEqual(call.call_args_list[0].args[-2:],(False,False))
            # Compare the new combined batch with the scalar clipping route.
            actual=core.split_mesh(v,f,(0,0,0),(0,0,1),fill=fill,
                                   with_masks=True,with_provenance=True)
            with patch.object(core,'_batch_clip_faces',return_value=None):
                expected=core.split_mesh(v,f,(0,0,0),(0,0,1),fill=fill,
                                         with_masks=True,with_provenance=True)
            for a,b in zip(actual,expected):
                np.testing.assert_array_equal(a.vertices,b.vertices)
                np.testing.assert_array_equal(a.edges,b.edges)
                self.assertEqual(a.faces,b.faces)
                self.assertEqual(a.masks.as_lists(),b.masks.as_lists())
                self.assertEqual(a.provenance.as_lists(),b.provenance.as_lists())
        # Batch eligibility must not depend on both halves being requested.
        v=list(v);v[0]=(*v[0][:2],0.)
        with patch.object(core,'_batch_clip_faces',
                          wraps=core._batch_clip_faces) as call:
            self.compare(v,f)
            self.assertEqual(call.call_count,3)

    def test_hollow_and_concave(self):
        self.compare(np.vstack((V,V*.4)),
                     F+[[i+8 for i in reversed(f)] for f in F],fill=True)
        v=[(0,0,0),(3,0,0),(3,1,0),(1,1,0),(1,3,0),(0,3,0)]
        self.compare(v,[[0,1,2,3,4,5]],point=(1.5,0,0),normal=(1,0,0))

    def test_coplanar_wire_empty_and_degenerate(self):
        self.compare([],[])
        self.compare(V,[],edges=[])
        self.compare(V,[[0,4],[1,5],[2,3]])
        self.compare(V,[[0,0,4,5]])
        a,b=self.compare(V+np.asarray((0,0,1)),F,point=(0,0,0))
        self.assertEqual(len(b.vertices),4)
        a,b=self.compare([(0,0,0),(1,0,0),(0,1,0)],[[0,1,2]])
        a.vertices[0]=99
        a.faces[0][0]=99
        self.assertEqual(b.faces,[[0,1,2]])
        self.assertEqual(b.vertices[0].tolist(),[0,0,0])

    def test_prepared_results_do_not_alias(self):
        p=core.PreparedBisectMesh(V,F)
        for z in (0.,3.,3.,.5):
            a,b=p.split((0,0,z),(0,0,1),fill=True,with_provenance=True)
            for actual,inner in ((a,True),(b,False)):
                ref=p.bisect((0,0,z),(0,0,1),clear_inner=inner,
                             clear_outer=not inner,fill=True,with_provenance=True)
                np.testing.assert_array_equal(actual.vertices,ref.vertices)
                self.assertEqual(actual.faces,ref.faces)
                self.assertEqual(actual.provenance.as_lists(),ref.provenance.as_lists())
            a.vertices[:]=99
            a.provenance.original_vertex[:]=99
            if len(a.faces):
                a.faces[0][:]=[]
            self.assertFalse(np.any(p.split((0,0,z),(0,0,1))[0].vertices==99))


if __name__ == '__main__':
    unittest.main()
