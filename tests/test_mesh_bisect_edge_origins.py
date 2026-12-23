# SPDX-License-Identifier: GPL-3.0-or-later
"""Original edge indices, independent of vertex coordinates or output order."""
import unittest
from unittest.mock import patch
import numpy as np
from test_mesh_bisect_numpy import V,F
import mesh_bisect_numpy as core


def boundary(faces):
    return sorted({tuple(sorted((a,b))) for face in faces
                   for a,b in zip(face,face[1:]+face[:1]) if a!=b})


class TestEdgeOrigins(unittest.TestCase):
    def verify(self,r,v,edges):
        self.assertEqual(len(r.original_edge),len(r.edges))
        for (a,b),i in zip(r.edges,r.original_edge):
            if i>=0:
                u,w=edges[i]
                p,q=np.asarray(v)[[u,w]]
                d=q-p
                for x in r.vertices[[a,b]]:
                    if np.dot(d,d)==0:
                        np.testing.assert_allclose(x,p)
                    else:
                        t=np.dot(x-p,d)/np.dot(d,d)
                        self.assertTrue(-1e-9<=t<=1+1e-9)
                        np.testing.assert_allclose(x,p+t*d,atol=1e-9)

    def test_explicit_reordered_duplicates_and_modes(self):
        edges=boundary(F)[::-1]
        edges.insert(1,edges[0][::-1])
        for ci,co,fill in ((False,False,False),(True,False,True),
                           (False,True,True),(True,True,False),(True,True,True)):
            kw=dict(edges=edges,clear_inner=ci,clear_outer=co,fill=fill,
                    cap_mode='TRIANGLES')
            a=core.bisect_mesh(V,F,(0,0,0),(0,0,1),**kw)
            r=core.bisect_mesh(V,F,(0,0,0),(0,0,1),with_edge_provenance=True,**kw)
            np.testing.assert_array_equal(a.vertices,r.vertices)
            np.testing.assert_array_equal(a.edges,r.edges)
            self.assertEqual(a.faces,r.faces)
            self.assertIsNone(r.provenance)
            self.assertNotIn(1,r.original_edge)
            self.verify(r,V,edges)
            if ci and co:
                self.assertTrue(np.all(r.original_edge==-1))
            else:
                self.assertEqual(int((r.original_edge>=0).sum()),8 if ci or co else 16)

    def test_wire_coplanar_and_implicit_edges(self):
        edges=boundary(F)
        r=core.bisect_mesh(V,F,(0,0,3),(0,0,1),with_edge_provenance=True)
        np.testing.assert_array_equal(r.original_edge,np.arange(len(edges)))
        r=core.bisect_mesh(V,F,(0,0,-1),(0,0,1),clear_inner=True,
                           clear_outer=True,with_edge_provenance=True)
        self.assertEqual(sorted(r.original_edge.tolist()),[i for i,(a,b) in enumerate(edges) if V[a,2]==V[b,2]==-1])
        w=core.bisect_mesh(V,[[4,0],[1,5],[7,6]],(0,0,0),(0,0,1),
                           with_edge_provenance=True)
        self.assertEqual(sorted(w.original_edge.tolist()),[0,0,1,1,2])
        r=core.bisect_mesh(V,F,(0,0,3),(0,0,1),edges=[edges[3]],
                           with_edge_provenance=True)
        self.assertEqual(int((r.original_edge>=0).sum()),1)

    def test_mixed_and_coincident_topology(self):
        v=np.vstack((V,V[[0,4]],[[3,0,-1],[3,0,1]]))
        edges=[(10,11),(8,9)]+boundary(F)
        r=core.bisect_mesh(v,F,(0,0,0),(0,0,1),edges=edges,
                           clear_inner=True,fill=True,with_edge_provenance=True)
        self.verify(r,v,edges)
        self.assertEqual(sorted(i for i in r.original_edge if i>=0),
                         sorted([0,1]+[i for i,(a,b) in enumerate(edges[2:],2)
                                        if max(V[a,2],V[b,2])>0]))

    def test_prepared_split_and_sequence(self):
        edges=boundary(F)[::-1]
        p=core.PreparedBisectMesh(V,F,edges=edges,with_edge_provenance=True)
        for positive,r in zip((True,False),p.split((0,0,0),(0,0,1),fill=True)):
            expected=core.bisect_mesh(V,F,(0,0,0),(0,0,1),edges=edges,
                                      clear_inner=positive,clear_outer=not positive,
                                      fill=True,with_edge_provenance=True)
            np.testing.assert_array_equal(r.original_edge,expected.original_edge)
            r.original_edge[:]=-99
        steps=core.between_plane_steps([((0,0,-.5),(0,0,1),1e-5),
                                        ((0,0,.5),(0,0,1),1e-5)])
        r=core.bisect_sequence(V,F,steps,edges=edges,fill=True,
                               with_edge_provenance=True)
        self.verify(r,V,edges)
        self.assertEqual(sorted(i for i in r.original_edge if i>=0),
                         sorted(i for i,(a,b) in enumerate(edges) if V[a,2]!=V[b,2]))
        self.assertIsNone(r.provenance)
        r=core.bisect_sequence(V,F,[((0,0,0),(0,0,1),1e-5,True,False),
                                     ((0,0,0),(1,0,0),1e-5,True,False)],
                               edges=edges,fill=True,with_provenance=True,
                               with_masks=True,with_edge_provenance=True)
        self.verify(r,V,edges)
        self.assertEqual(int((r.original_edge>=0).sum()),5)

    def test_empty_and_opt_in(self):
        r=core.bisect_mesh([],[],(0,0,0),(0,0,1),with_edge_provenance=True)
        self.assertEqual(r.original_edge.tolist(),[])
        with patch.object(core,'_finish_edge_origins',wraps=core._finish_edge_origins) as finish:
            r=core.bisect_mesh(V,F,(0,0,0),(0,0,1))
            self.assertIsNone(r.original_edge)
            self.assertIsNone(finish.call_args.args[1])


if __name__=='__main__':
    unittest.main()
