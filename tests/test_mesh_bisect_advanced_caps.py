# SPDX-License-Identifier: GPL-3.0-or-later
"""Advanced cap types and isolated section surfaces."""
import unittest
from collections import Counter
import numpy as np
from test_mesh_bisect_numpy import V,F,area,volume,incidence
from test_mesh_bisect_batch_fastpath import cube_grid
from test_mesh_bisect_nested_caps import torus
import mesh_bisect_numpy as core


class TestAdvancedCaps(unittest.TestCase):
    def compare_caps(self,v,f,point=(0,0,0),normal=(0,0,1)):
        for positive in (False,True):
            kw=dict(fill=True,clear_inner=positive,clear_outer=not positive,
                    with_masks=True,with_provenance=True)
            a=core.bisect_mesh(v,f,point,normal,**kw)
            b=core.bisect_mesh(v,f,point,normal,cap_mode='TRIANGLES',**kw)
            np.testing.assert_array_equal(a.vertices,b.vertices)
            self.assertEqual([f for f,m in zip(a.faces,a.masks.cap_faces) if not m],
                             [f for f,m in zip(b.faces,b.masks.cap_faces) if not m])
            self.assertTrue(all(len(f)==3 for f,m in zip(b.faces,b.masks.cap_faces) if m))
            self.assertAlmostEqual(area(a.vertices,a.faces),area(b.vertices,b.faces))
            self.assertAlmostEqual(volume(a.vertices,a.faces),volume(b.vertices,b.faces))
            self.assertEqual(set(incidence(b.faces).values()),{2})
            self.assertEqual(set(incidence(a.faces).values()),{2})
            self.assertTrue(all(len(set(face))==len(face) for face in a.faces))
            directed=Counter((i,j) for f in b.faces for i,j in zip(f,f[1:]+f[:1]))
            self.assertTrue(all(n==1 and directed[j,i]==1 for (i,j),n in directed.items()))
            directed=Counter((i,j) for f in a.faces for i,j in zip(f,f[1:]+f[:1]))
            self.assertTrue(all(n==1 and directed[j,i]==1 for (i,j),n in directed.items()))
            self.assertEqual(a.edges[a.masks.cut_edges].tolist(),b.edges[b.masks.cut_edges].tolist())
            np.testing.assert_array_equal(a.provenance.vertex_sources,b.provenance.vertex_sources)
            np.testing.assert_array_equal(b.masks.cap_faces,b.provenance.original_face==-1)

    def test_cube_grid_hollow(self):
        self.compare_caps(V,F)
        v,f=cube_grid(4)
        # cube_grid intentionally has inward winding. The cap algorithm
        # produces outward caps, so use outward source faces for the strict
        # directed-edge check instead of weakening the assertion.
        self.assertAlmostEqual(volume(v,f),-8.)
        f=[face[::-1] for face in f]
        self.assertAlmostEqual(volume(v,f),8.)
        self.compare_caps(v,f,point=(0,0,.137))
        self.compare_caps(np.vstack((V,V*.4)),
                          F+[[i+8 for i in reversed(face)] for face in F])
        v,f=torus(16,8)
        self.compare_caps(v,f,point=(0,0,.137))
        kw=dict(clear_inner=True,clear_outer=True,fill=True,with_masks=True)
        ng=core.bisect_mesh(v,f,(0,0,.137),(0,0,1),**kw)
        tr=core.bisect_mesh(v,f,(0,0,.137),(0,0,1),cap_mode='TRIANGLES',**kw)
        self.assertTrue(any(len(face)>3 for face in ng.faces))
        self.assertLess(len(ng.faces),len(tr.faces))
        self.assertAlmostEqual(area(ng.vertices,ng.faces),area(tr.vertices,tr.faces))
        np.testing.assert_array_equal(ng.vertices,tr.vertices)
        self.assertEqual(ng.edges[ng.masks.cut_edges].tolist(),tr.edges[tr.masks.cut_edges].tolist())
        # Concave polygons can have centroids outside their own region.
        # Test the actual hole, oriented area and exact boundary instead.
        import mesh_bisect_caps as caps
        self.assertEqual(len(ng.faces),2)
        xy=ng.vertices[:,:2]
        self.assertFalse(any(caps.inside((0.,0.),face,xy) for face in ng.faces))
        self.assertEqual({e for e,n in incidence(ng.faces).items() if n==1},
                         {e for e,n in incidence(tr.faces).items() if n==1})
        for face in ng.faces:
            caps.validate_contours([face],xy)
            self.assertGreater(caps.area2(xy[face]),0.)

    def test_concave_cap(self):
        xy=np.array([(0,0),(3,0),(3,1),(1,1),(1,3),(0,3)],float)
        v=np.vstack((np.column_stack((xy,np.full(6,-1))),
                     np.column_stack((xy,np.full(6,1)))))
        f=[list(range(5,-1,-1)),list(range(6,12))]
        f.extend([[i,(i+1)%6,(i+1)%6+6,i+6] for i in range(6)])
        self.compare_caps(v,f)

    def test_section_surface_and_provenance(self):
        for cap_mode,count in (('NGONS',1),('TRIANGLES',2)):
            r=core.bisect_mesh(V,F,(0,0,.137),(0,0,1),clear_inner=True,
                               clear_outer=True,fill=True,cap_mode=cap_mode,
                               with_masks=True,with_provenance=True)
            legacy=core.section_surface(V,F,(0,0,.137),(0,0,1),
                                       cap_mode=cap_mode,with_masks=True,with_provenance=True)
            np.testing.assert_array_equal(legacy.vertices,r.vertices)
            self.assertEqual(legacy.faces,r.faces)
            self.assertEqual(legacy.masks.as_lists(),r.masks.as_lists())
            self.assertEqual(legacy.provenance.as_lists(),r.provenance.as_lists())
            self.assertEqual(len(r.vertices),4)
            self.assertEqual(len(r.faces),count)
            self.assertEqual(len(r.edges),4+int(count==2))
            self.assertTrue(r.masks.cap_faces.all())
            self.assertEqual(int(r.masks.cut_edges.sum()),4)
            self.assertTrue(r.masks.cut_vertices.all())
            self.assertTrue(r.masks.new_vertices.all())
            self.assertTrue(np.all(r.provenance.original_face==-1))
            self.assertTrue(np.all(r.masks.face_side==0))
            a,b=r.provenance.vertex_sources.T
            np.testing.assert_allclose(r.vertices,
                V[a]+r.provenance.vertex_factor[:,None]*(V[b]-V[a]),atol=1e-10)
            for f in r.faces:
                p=r.vertices[f]
                self.assertGreater(np.cross(p,np.roll(p,-1,axis=0)).sum(axis=0)[2],0)
            self.assertAlmostEqual(area(r.vertices,r.faces),4.)

    def test_hollow_section_and_empty(self):
        v=np.vstack((V,V*.4))
        f=F+[[i+8 for i in reversed(face)] for face in F]
        p=core.PreparedBisectMesh(v,f)
        for mode in ('NGONS','TRIANGLES'):
            r=p.section_surface((0,0,0),(0,0,1),cap_mode=mode,with_masks=True)
            self.assertAlmostEqual(area(r.vertices,r.faces),4-.64)
            if mode=='TRIANGLES':
                self.assertEqual(len(r.faces),8)
            else:
                self.assertEqual(len(r.faces),2)
                self.assertTrue(all(len(face)>3 for face in r.faces))
            self.assertEqual(int(r.masks.cut_edges.sum()),8)
            self.assertEqual(set(incidence(r.faces).values()),{1,2})
            r.vertices[:]=99
            self.assertFalse(np.any(p.section_surface((0,0,0),(0,0,1)).vertices==99))
        for v,f,point in ((V,F,(0,0,3)),(V,F,(0,0,1)),
                          (V,[[0,4]],(0,0,0)),(V,[F[2]],(0,0,0)),([],[],(0,0,0))):
            for mode in ('NGONS','TRIANGLES'):
                r=core.section_surface(v,f,point,(0,0,1),cap_mode=mode,
                                       with_masks=True,with_provenance=True)
                self.assertEqual(len(r.vertices),0)
                self.assertEqual(r.masks.as_lists(),([],[],[],[],[]))
                self.assertEqual(r.provenance.as_lists(),([],[],[],[]))

    def test_split_sequence_and_fill_disabled(self):
        p=core.PreparedBisectMesh(V,F)
        for r in p.split((0,0,0),(0,0,1),fill=True,cap_mode='TRIANGLES',with_masks=True):
            self.assertEqual(int(r.masks.cap_faces.sum()),2)
        steps=core.between_plane_steps([((0,0,-.5),(0,0,1),1e-5),
                                        ((0,0,.5),(0,0,1),1e-5)])
        r=core.bisect_sequence(V,F,steps,fill=True,cap_mode='TRIANGLES',with_masks=True)
        self.assertAlmostEqual(volume(r.vertices,r.faces),4.)
        self.assertEqual(int(r.masks.cap_faces.sum()),4)
        self.assertEqual(set(incidence(r.faces).values()),{2})
        a=p.bisect((0,0,0),(0,0,1),clear_inner=True)
        b=p.bisect((0,0,0),(0,0,1),clear_inner=True,cap_mode='TRIANGLES')
        np.testing.assert_array_equal(a.vertices,b.vertices)
        self.assertEqual(a.faces,b.faces)


if __name__ == '__main__':
    unittest.main()
