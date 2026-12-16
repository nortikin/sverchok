# SPDX-License-Identifier: GPL-3.0-or-later
"""Integrated nested caps and geometric audit regressions."""
from collections import Counter
import unittest
import numpy as np
from test_mesh_bisect_batch_fastpath import cube_grid
from test_mesh_bisect_numpy import V,F,volume
import mesh_bisect_numpy as core
import mesh_bisect_caps as caps


def square(cx,cy,r):
    return np.array([[cx-r,cy-r],[cx+r,cy-r],[cx+r,cy+r],[cx-r,cy+r]],float)


def rings_from(polys):
    rings=[];start=0
    for p in polys:
        rings.append(list(range(start,start+len(p))))
        start+=len(p)
    return rings


def torus(n=32,m=16):
    verts=[]
    for i in range(n):
        u=2*np.pi*i/n
        for j in range(m):
            v=2*np.pi*(j+.5)/m
            verts.append(((3+np.cos(v))*np.cos(u),(3+np.cos(v))*np.sin(u),np.sin(v)))
    faces=[[i*m+j,((i+1)%n)*m+j,((i+1)%n)*m+(j+1)%m,i*m+(j+1)%m]
           for i in range(n) for j in range(m)]
    return np.asarray(verts),faces


class TestNestedCaps(unittest.TestCase):
    def assert_region(self,polys,expected):
        rings=rings_from(polys)
        xy=np.concatenate(polys,axis=0)
        boundary={core._edge(a,b) for r in rings for a,b in caps.edge_pairs(r)}
        for positive in (False,True):
            for merge in (False,True):
                faces=caps.triangulate_nested_loops(rings,polys,positive,merge_ngons=merge)
                counts=Counter(core._edge(a,b) for f in faces for a,b in caps.edge_pairs(f))
                self.assertEqual({e for e,n in counts.items() if n==1},boundary)
                self.assertTrue(all(n in (1,2) for n in counts.values()))
                areas=[caps.area2(xy[f])/2 for f in faces]
                self.assertTrue(all(a<0 if positive else a>0 for a in areas))
                self.assertAlmostEqual(abs(sum(areas)),expected,places=8)
                for face in faces:
                    caps.validate_contours([face],xy)

    def test_annulus(self):
        self.assert_region([square(0,0,3),square(0,0,1)],32.)

    def test_multiple_holes_and_island(self):
        self.assert_region([square(0,0,5),square(-2,0,1.5),
                            square(2,0,1),square(-2,0,.4)],87.64)

    def test_concave_outer_and_collinear_hole(self):
        outer=np.array([[-5,-4],[0,-4],[5,-4],[5,4],[1,4],[1,1],
                        [-1,1],[-1,4],[-5,4]],float)
        hole=np.array([[-4,-2],[-2,-2],[-2,-1],[-2,0],[-4,0]],float)
        self.assert_region([outer,hole],70.)

    def test_reject_touching_crossing(self):
        for p in (square(2,0,1),square(3,0,1)):
            polys=[square(0,0,3),p]
            with self.assertRaises(ValueError):
                caps.triangulate_nested_loops(rings_from(polys),polys,False)

    def test_hollow_cube_full_cut(self):
        v=np.vstack((V,V*.4))
        f=F+[[i+8 for i in reversed(r)] for r in F]
        for positive in (False,True):
            result=core.bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=positive,
                                    clear_outer=not positive,fill=True)
            counts=Counter(core._edge(a,b) for r in result.faces for a,b in caps.edge_pairs(r))
            self.assertEqual(set(counts.values()),{2})
            self.assertAlmostEqual(volume(result.vertices,result.faces),4*(1-.4**3))

    def test_torus_full_cut(self):
        v,f=torus()
        for positive in (False,True):
            kw=dict(clear_inner=positive,clear_outer=not positive)
            raw=core.bisect_mesh(v,f,(0,0,0),(0,0,1),**kw)
            result=core.bisect_mesh(v,f,(0,0,0),(0,0,1),fill=True,
                                    cap_mode='TRIANGLES',**kw)
            np.testing.assert_array_equal(raw.vertices,result.vertices)
            self.assertEqual(raw.faces,result.faces[:len(raw.faces)])
            counts=Counter(core._edge(a,b) for r in result.faces for a,b in caps.edge_pairs(r))
            self.assertEqual(set(counts.values()),{2})
            for t in result.faces[len(raw.faces):]:
                self.assertEqual(len(t),3)
                p=result.vertices[t]
                self.assertTrue(np.allclose(p[:,2],0))
                self.assertGreater(np.cross(p[1]-p[0],p[2]-p[0])[2] * (-1 if positive else 1),0)

    def test_prepared_nested_caps_and_independent_outputs(self):
        v,f=torus()
        prepared=core.PreparedBisectMesh(v,f)
        for z in (.1,-.1,.2):
            kw=dict(clear_inner=True,fill=True)
            args=((0,0,z),(0,0,1))
            expected=core.bisect_mesh(v,f,*args,**kw)
            result=prepared.bisect(*args,**kw)
            np.testing.assert_array_equal(result.vertices,expected.vertices)
            np.testing.assert_array_equal(result.edges,expected.edges)
            self.assertEqual(result.faces,expected.faces)
            result.faces[-1][0]=-1
            self.assertEqual(prepared.bisect(*args,**kw).faces,expected.faces)

    def test_nested_caps_reversed_order_and_winding(self):
        polys=[square(0,0,5),square(-2,0,1.5),square(2,0,1),
               square(-2,0,.4)]
        self.assert_region([p[::-1].copy() for p in polys[::-1]],87.64)

    def test_translated_and_scaled_hollow_cube(self):
        for scale, shift in ((1.,np.array([100000.,-200000.,300000.])),
                             (.01,np.array([2.,-3.,5.])),
                             (100.,np.array([-1000.,2000.,3000.]))):
            v=np.vstack((V,V*.4))*scale+shift
            f=F+[[i+8 for i in reversed(r)] for r in F]
            for positive in (False,True):
                r=core.bisect_mesh(v,f,shift,(0,0,1),clear_inner=positive,
                                  clear_outer=not positive,fill=True,
                                  threshold=1e-7*scale)
                counts=Counter(core._edge(a,b) for face in r.faces
                               for a,b in caps.edge_pairs(face))
                self.assertEqual(set(counts.values()),{2})
                self.assertAlmostEqual(volume((r.vertices-shift)/scale,r.faces),
                                       4*(1-.4**3),places=6)

    def test_vectorized_inside_matches_scalar(self):
        rng=np.random.default_rng(42)
        for n in (4,17,128):
            a=np.arange(n)*2*np.pi/n
            poly=np.column_stack((np.cos(a),np.sin(a)))
            p=np.vstack((rng.uniform(-1.5,1.5,size=(1000,2)),poly))
            ring=list(range(n))
            expected=[core._point_inside_2d(q,poly) for q in p]
            np.testing.assert_array_equal(caps.inside_many(p,ring,poly),expected)

    def test_offset_hollow_cube_analytic_volume(self):
        v=np.vstack((V,V*.4))
        f=F+[[i+8 for i in reversed(r)] for r in F]
        for z in (-.137,.137):
            for positive in (False,True):
                sign=1 if positive else -1
                r=core.bisect_mesh(v,f,(0,0,z),(0,0,1),
                                  clear_inner=positive,clear_outer=not positive,fill=True)
                expected=4*(1-sign*z)-.64*(.4-sign*z)
                self.assertAlmostEqual(volume(r.vertices,r.faces),expected,places=9)
                directed=Counter((a,b) for face in r.faces for a,b in caps.edge_pairs(face))
                self.assertTrue(all(n==1 and directed[b,a]==1 for (a,b),n in directed.items()))

    def test_cached_ear_order_matches_uncached_reference(self):
        def reference(ring,xy):
            remaining=list(ring)
            triangles=[]
            while len(remaining)>3:
                for i,b in enumerate(remaining):
                    a,c=remaining[i-1],remaining[(i+1)%len(remaining)]
                    if len({a,b,c})<3 or caps.cross(xy[a],xy[b],xy[c])<=caps.EPS:
                        continue
                    p=xy[np.asarray([v for v in remaining if v not in (a,b,c)],dtype=np.intp)]
                    def left(u,v):
                        d=xy[v]-xy[u];q=p-xy[u]
                        return d[0]*q[:,1]-d[1]*q[:,0]
                    if np.any((left(a,b)>=-caps.EPS)&(left(b,c)>=-caps.EPS)&
                              (left(c,a)>=-caps.EPS)):
                        continue
                    triangles.append([a,b,c])
                    remaining.pop(i)
                    break
                else:
                    raise ValueError('No valid ear')
            return triangles+[remaining]

        rng=np.random.default_rng(42)
        cases=[]
        for n in (4,8,17,64,128):
            a=np.arange(n)*2*np.pi/n
            circle=np.column_stack((np.cos(a),np.sin(a)))
            # Convex outer and hole, including rotated/unequal sampling.
            hole=circle*.35
            cases.append([circle,hole[::-1]])
            b=a+.17
            star=np.column_stack((np.cos(b),np.sin(b)))*(
                1.+.2*(np.arange(n)%2))[:,None]
            cases.append([star,hole[::-1]])
        cases.append([square(0,0,5),square(-2,0,1.5)[::-1],
                      square(2,0,1)[::-1]])
        for polys in cases:
            xy=np.concatenate(polys,axis=0)
            rings=rings_from(polys)
            # Exercise different head positions and repeated bridge IDs.
            for _ in range(3):
                rings=[list(np.roll(r,int(rng.integers(len(r))))) for r in rings]
                weak=caps.bridge_holes(rings[0],rings[1:],xy)
                self.assertEqual(reference(weak,xy),caps.earclip_weak_ring(weak,xy))

    def test_blocked_aabb_pairs_match_scalar(self):
        rng=np.random.default_rng(2026)
        for count in (8,64,600):
            xy=rng.uniform(-1,1,size=(count,2,2))
            low=xy.min(axis=1)
            high=xy.max(axis=1)
            expected={(i,j) for i in range(count) for j in range(i)
                      if not (np.any(high[i]<low[j]-caps.EPS) or
                              np.any(high[j]<low[i]-caps.EPS))}
            actual={(int(i),int(j)) for a,b in caps._candidate_pairs(low,high)
                    for i,j in zip(a,b)}
            self.assertEqual(expected,actual)

    def test_invalid_contours_rejected(self):
        # Bow tie with nonzero signed area, repeated backtracking edge,
        # and a hole touching the outer ring at a single point.
        bad=[np.array([[0,0],[4,4],[0,3],[3,0]],float),
             np.array([[0,0],[4,0],[2,0],[4,4],[0,4]],float)]
        for p in bad:
            with self.assertRaises(ValueError):
                caps.validate_contours([list(range(len(p)))],p)
        polys=[square(0,0,3),np.array([[3,0],[1,1],[1,-1]],float)]
        with self.assertRaises(ValueError):
            caps.triangulate_nested_loops(rings_from(polys),polys,False)

    def test_nonfinite_plane_rejected(self):
        v,f=cube_grid(2)
        prepared=core.PreparedBisectMesh(v,f)
        for value in (float('nan'),float('inf'),float('-inf')):
            with self.assertRaisesRegex(ValueError,'point must be finite'):
                core.bisect_mesh(v,f,(value,0,0),(0,0,1))
            with self.assertRaisesRegex(ValueError,'point must be finite'):
                prepared.bisect((value,0,0),(0,0,1))


if __name__=='__main__':
    unittest.main()
