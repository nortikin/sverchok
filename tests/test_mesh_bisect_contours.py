# SPDX-License-Identifier: GPL-3.0-or-later
"""Ordered contours, branch coverage and local coordinates."""
import unittest
from collections import Counter
import numpy as np
from test_mesh_bisect_numpy import V,F
import mesh_bisect_numpy as core
from mesh_bisect_contours import ordered_paths,section_contours,contour_output_geometry


def path_edges(paths,closed):
    return Counter(core._edge(a,b) for path,c in zip(paths,closed)
                   for a,b in zip(path,path[1:]+path[:1] if c else path[1:]))


class TestContours(unittest.TestCase):
    def test_contour_local_topology(self):
        xyz=[[[0,0,0],[1,0,0],[0,1,0]],
             [[2,0,0],[3,0,0]],[[4,0,0]],
             [[5,0,0],[6,0,0],[6,1,0],[5,1,0]]]
        planar=[[list(v) for v in path] for path in xyz]
        closed=[True,False,False,True]
        separate=contour_output_geometry(xyz,planar,closed,fill=True)
        self.assertEqual(separate[:3],(xyz,planar,closed))
        self.assertEqual(separate[3],[[[0,1],[1,2],[2,0]],[[0,1]],[],
                                      [[0,1],[1,2],[2,3],[3,0]]])
        self.assertEqual(separate[4],[[[0,1,2]],[],[],[[0,1,2,3]]])
        self.assertEqual(contour_output_geometry(xyz,planar,closed)[4],
                         [[],[],[],[]])
        self.assertEqual(contour_output_geometry([],[],[],True),
                         ([],[],[],[],[]))

    def test_graph_coverage(self):
        edges=[(0,1),(1,2),(2,0),(2,3),(3,4),(2,5),
               (6,7),(7,8),(8,6),(9,9)]
        paths,closed=ordered_paths(edges,range(11))
        self.assertEqual(path_edges(paths,closed),
                         Counter(core._edge(a,b) for a,b in edges if a!=b))
        self.assertEqual(sum(closed),2)
        self.assertIn([9],paths)
        self.assertIn([10],paths)
        self.assertEqual((paths,closed),ordered_paths(
            [(b,a) for a,b in reversed(edges)],range(11)))

    def test_cube_modes(self):
        for ci,co,fill in ((False,False,False),(True,False,True),
                           (False,True,True),(True,True,False),(True,True,True)):
            r=core.bisect_mesh(V,F,(0,0,0),(0,0,1),clear_inner=ci,
                               clear_outer=co,fill=fill,cap_mode='TRIANGLES',
                               with_masks=True)
            xyz,uv,closed=section_contours(r,(0,0,0),(0,0,1))
            self.assertEqual(closed,[True])
            self.assertEqual(len(xyz[0]),4)
            self.assertEqual(len(uv[0]),4)
            self.assertEqual(len(r.edges[r.masks.cut_edges]),4)
            np.testing.assert_allclose(np.abs(np.asarray(uv[0])[:,:2]),1.)
            self.assertTrue(np.all(np.asarray(uv[0])[:,2]==0))

    def test_hollow_surface_and_local_frame(self):
        v=np.vstack((V,V*.4))
        f=F+[[i+8 for i in reversed(face)] for face in F]
        r=core.section_surface(v,f,(0,0,0),(0,0,1),with_masks=True)
        xyz,uv,closed=section_contours(r,(0,0,0),(0,0,1))
        self.assertEqual(closed,[True,True])
        self.assertEqual(sorted(map(len,xyz)),[4,4])
        self.assertEqual(sorted(round(float(np.max(np.abs(p))),2) for p in uv),[.4,1.])
        point=np.array([.1,.2,.3])
        normal=np.array([1.,2.,3.])
        normal/=np.linalg.norm(normal)
        r=core.bisect_mesh(V,F,point,normal,with_masks=True)
        xyz,uv,closed=section_contours(r,point,normal)
        axis=np.eye(3)[np.argmin(np.abs(normal))]
        u=np.cross(normal,axis);u/=np.linalg.norm(u)
        w=np.cross(normal,u)
        for p,q in zip(xyz,uv):
            q=np.asarray(q)
            self.assertEqual(q.shape[1],3)
            self.assertTrue(np.all(q[:,2]==0))
            np.testing.assert_allclose(p,point+q[:,0,None]*u+q[:,1,None]*w,atol=1e-10)

    def test_successive_contours_still_use_final_plane(self):
        r=core.bisect_sequence(V,F,[((0,0,0),(0,0,1),1e-5,True,False),
                                     ((0,0,0),(1,0,0),1e-5,True,False)],
                               fill=True,with_masks=True)
        self.assertEqual(int(r.masks.cut_vertices.sum()),6)
        xyz,uv,closed=section_contours(r,(0,0,0),(1,0,0))
        self.assertEqual(closed,[True])
        self.assertEqual(len(xyz[0]),4)
        self.assertTrue(np.all(np.asarray(xyz[0])[:,0]==0))

    def test_open_tangent_and_empty(self):
        r=core.bisect_mesh(V,[F[2]],(0,0,0),(0,0,1),with_masks=True)
        xyz,uv,closed=section_contours(r,(0,0,0),(0,0,1))
        self.assertEqual(closed,[False])
        self.assertEqual(len(xyz[0]),2)
        r=core.bisect_mesh([[0,0,0],[1,0,1]],[[0,1]],(0,0,0),(0,0,1),with_masks=True)
        xyz,uv,closed=section_contours(r,(0,0,0),(0,0,1))
        self.assertEqual(xyz,[[[0.,0.,0.]]])
        self.assertEqual(closed,[False])
        r=core.bisect_mesh(V,F,(0,0,3),(0,0,1),with_masks=True)
        self.assertEqual(section_contours(r,(0,0,3),(0,0,1)),([],[],[]))


if __name__=='__main__':
    unittest.main()
