# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone tests for experimental Bisect (NumPy).

    python3 tests/test_mesh_bisect_numpy.py

No Blender, SciPy or Numba required.
"""
from collections import Counter
from pathlib import Path
import sys
import unittest
import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
from mesh_bisect_numpy import bisect_mesh

V = np.asarray([(-1,-1,-1), (1,-1,-1), (1,1,-1), (-1,1,-1),
                (-1,-1,1), (1,-1,1), (1,1,1), (-1,1,1)], dtype=float)
F = [[0,3,2,1], [4,5,6,7], [0,1,5,4],
     [1,2,6,5], [2,3,7,6], [3,0,4,7]]


def area(v, faces):
    total = 0.
    for face in faces:
        p = v[face]
        total += np.linalg.norm(np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0)) / 2
    return total


def incidence(faces):
    return Counter(tuple(sorted((a, b)))
                   for f in faces for a, b in zip(f, f[1:] + f[:1]))


def volume(v, faces):
    """Signed volume of oriented surface faces (fan triangulation)."""
    return sum(np.dot(v[f[0]], np.cross(v[a], v[b])) / 6
               for f in faces for a, b in zip(f[1:-1], f[2:]))


def check(test, r):
    test.assertEqual(r.vertices.ndim, 2)
    test.assertEqual(r.vertices.shape[1], 3)
    test.assertEqual(r.edges.ndim, 2)
    test.assertEqual(r.edges.shape[1], 2)
    test.assertTrue(np.isfinite(r.vertices).all())
    test.assertEqual(len(set(map(tuple, r.edges))), len(r.edges))
    for f in r.faces:
        test.assertGreaterEqual(len(f), 3)
        test.assertEqual(len(set(f)), len(f))
        test.assertTrue(all(0 <= i < len(r.vertices) for i in f))
    used = set(map(tuple, r.edges))
    test.assertTrue(all(tuple(sorted((a,b))) in used
                        for f in r.faces for a,b in zip(f, f[1:]+f[:1])))


class TestMeshBisect(unittest.TestCase):
    def run_cube(self, **kw):
        return bisect_mesh(V, F, (0,0,0), (0,0,1), **kw)

    def test_split_both_sides_without_caps(self):
        r = self.run_cube()
        check(self, r)
        self.assertEqual((len(r.vertices), len(r.faces)), (12, 10))
        self.assertAlmostEqual(area(r.vertices, r.faces), 24)
        self.assertEqual(max(incidence(r.faces).values()), 2)

    def test_keep_positive(self):
        r = self.run_cube(clear_inner=True)
        check(self, r)
        self.assertEqual((len(r.vertices), len(r.faces)), (8, 5))
        self.assertTrue(np.all(r.vertices[:,2] >= -1e-10))
        self.assertEqual(sum(v == 1 for v in incidence(r.faces).values()), 4)

    def test_keep_negative(self):
        r = self.run_cube(clear_outer=True)
        check(self, r)
        self.assertEqual((len(r.vertices), len(r.faces)), (8, 5))
        self.assertTrue(np.all(r.vertices[:,2] <= 1e-10))

    def test_fill_positive_and_volume(self):
        r = self.run_cube(clear_inner=True, fill=True)
        check(self, r)
        self.assertEqual((len(r.vertices),len(r.faces)),(8,6))
        self.assertTrue(all(count == 2 for count in incidence(r.faces).values()))
        self.assertAlmostEqual(volume(r.vertices, r.faces), 4.)
        self.assertAlmostEqual(area(r.vertices, r.faces), 16.)

    def test_fill_negative_and_volume(self):
        r = self.run_cube(clear_outer=True, fill=True)
        check(self, r)
        self.assertTrue(all(count == 2 for count in incidence(r.faces).values()))
        self.assertAlmostEqual(volume(r.vertices, r.faces), 4.)

    def test_cut_only_both_clear(self):
        r = self.run_cube(clear_inner=True, clear_outer=True)
        check(self, r)
        self.assertEqual((len(r.vertices),len(r.edges),len(r.faces)),(4,4,0))
        self.assertAlmostEqual(r.vertices[:,2].max(),0)

    def test_off_plane_noop(self):
        for pno in [(0,0,1), (0,0,-1)]:
            r = bisect_mesh(V,F,(0,0,3),pno)
            self.assertTrue(np.array_equal(r.vertices,V))
            self.assertEqual(r.faces,F)
            self.assertEqual(len(r.edges),12)

    def test_off_plane_removed(self):
        r = bisect_mesh(V,F,(0,0,3),(0,0,1),clear_inner=True)
        self.assertEqual(len(r.vertices),0)
        self.assertEqual(len(r.faces),0)

    def test_off_plane_all_kept(self):
        r = bisect_mesh(V,F,(0,0,3),(0,0,1),clear_outer=True)
        self.assertEqual(r.faces,F)
        self.assertTrue(np.array_equal(r.vertices,V))

    def test_coplanar_face(self):
        v = np.asarray([(0,0,0),(1,0,0),(1,1,0),(0,1,0)],float)
        f = [[0,1,2,3]]
        for kw in [{}, {'clear_inner':True}, {'clear_outer':True}]:
            r = bisect_mesh(v,f,(0,0,0),(0,0,1),**kw)
            self.assertEqual(r.faces,f)

    def test_on_plane_vertex_cross(self):
        v = np.asarray([(-1,0,0),(0,1,0),(1,0,0)],float)
        r = bisect_mesh(v,[[0,1,2]],(0,0,0),(1,0,0))
        check(self,r)
        self.assertEqual(len(r.vertices),4)
        self.assertEqual(len(r.faces),2)

    def test_on_plane_existing_edge(self):
        v = np.asarray([(0,0,0),(0,1,0),(1,1,0),(1,0,0)],float)
        r = bisect_mesh(v,[[0,1,2,3]],(0,0,0),(1,0,0),clear_outer=True)
        check(self,r)
        self.assertEqual(len(r.faces),0)
        self.assertEqual(len(r.vertices),2)

    def test_tolerance_grazing(self):
        v = V.copy()
        v[:,2] += 1
        r = bisect_mesh(v,F,(0,0,0),(0,0,1),clear_inner=True,threshold=1e-5)
        self.assertEqual(len(r.vertices),8)
        self.assertEqual(len(r.faces),6)

    def test_edges_only_split(self):
        v = np.asarray([(-1,0,0),(1,0,0)],float)
        r = bisect_mesh(v,[[0,1]],(0,0,0),(1,0,0))
        self.assertEqual((len(r.vertices),len(r.edges),len(r.faces)),(3,2,0))
        self.assertEqual(sorted(len(e) for e in r.edges),[2,2])

    def test_edges_only_remove_side(self):
        v = np.asarray([(-1,0,0),(1,0,0)],float)
        r = bisect_mesh(v,[[0,1]],(0,0,0),(1,0,0),clear_inner=True)
        self.assertEqual((len(r.vertices),len(r.edges),len(r.faces)),(2,1,0))
        self.assertTrue(np.all(r.vertices[:,0] >= 0))

    def test_original_inputs_unchanged(self):
        v = V.copy()
        f = [x.copy() for x in F]
        normal = np.asarray((0., 0., 3.))
        bisect_mesh(v,f,(0,0,0),normal,clear_inner=True,fill=True)
        self.assertTrue(np.array_equal(v,V))
        self.assertEqual(f,F)
        self.assertTrue(np.array_equal(normal, (0.,0.,3.)))

    def test_concave_ngon(self):
        v = np.asarray([(0,0,0),(3,0,0),(3,1,0),
                        (1,1,0),(1,3,0),(0,3,0)],float)
        f = [[0,1,2,3,4,5]]
        r = bisect_mesh(v,f,(1.5,0,0),(1,0,0))
        check(self,r)
        self.assertAlmostEqual(area(r.vertices,r.faces),5.)
        pos = bisect_mesh(v,f,(1.5,0,0),(1,0,0),clear_inner=True)
        self.assertAlmostEqual(area(pos.vertices,pos.faces),1.5)
        neg = bisect_mesh(v,f,(1.5,0,0),(1,0,0),clear_outer=True)
        self.assertAlmostEqual(area(neg.vertices,neg.faces),3.5)

    def test_nested_capping_holes(self):
        inner = V * 0.4
        verts = np.vstack((V,inner))
        faces = F + [[i+8 for i in reversed(f)] for f in F]
        result = bisect_mesh(verts,faces,(0,0,0),(0,0,1),clear_inner=True,fill=True)
        self.assertEqual(set(incidence(result.faces).values()), {2})
        self.assertAlmostEqual(volume(result.vertices,result.faces), 4*(1-.4**3))

    def test_disconnected_caps(self):
        v = np.vstack((V + (-3,0,0), V + (3,0,0)))
        f = F + [[i+8 for i in face] for face in F]
        r = bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=True,fill=True)
        check(self,r)
        self.assertEqual(len(r.faces),12)
        self.assertAlmostEqual(volume(r.vertices,r.faces),8.)

    def test_sphere_closed_cap(self):
        # UV sphere, with a latitude ring on the cutting plane.
        longitude, rings = 16, 9
        vertices = [(0.,0.,1.)]
        for k in range(1,rings):
            theta = np.pi * k / rings
            for i in range(longitude):
                phi = 2*np.pi*i/longitude
                vertices.append((np.sin(theta)*np.cos(phi),
                                 np.sin(theta)*np.sin(phi), np.cos(theta)))
        vertices.append((0.,0.,-1.))
        south = len(vertices)-1
        faces = []
        for i in range(longitude):
            j = (i+1)%longitude
            faces.append([0,1+i,1+j])
            for k in range(1,rings-1):
                a = 1+(k-1)*longitude
                b = a+longitude
                faces.append([a+i,b+i,b+j,a+j])
            faces.append([south,1+(rings-2)*longitude+j,1+(rings-2)*longitude+i])
        r = bisect_mesh(vertices,faces,(0,0,0),(0,0,1),
                        clear_inner=True,fill=True)
        check(self,r)
        self.assertTrue(all(c==2 for c in incidence(r.faces).values()))
        self.assertTrue(np.all(r.vertices[:,2] >= -1e-10))

    def test_very_large_translated_coords(self):
        v = V + (100_000, -500_000, 1_000_000)
        r = bisect_mesh(v,F,(100_000,-500_000,1_000_000),(0,0,1),
                        clear_inner=True,fill=True)
        self.assertEqual(len(r.faces),6)
        self.assertAlmostEqual(volume(r.vertices - (100_000,-500_000,1_000_000),r.faces),4.)

    def test_empty(self):
        r = bisect_mesh([],[],(0,0,0),(0,0,1))
        check(self,r)
        self.assertFalse(len(r.faces))

    def test_validation(self):
        with self.assertRaisesRegex(ValueError,'normal'):
            bisect_mesh(V,F,(0,0,0),(0,0,0))
        with self.assertRaisesRegex(ValueError,'indices'):
            bisect_mesh(V,[[0,1,99]],(0,0,0),(0,0,1))
        with self.assertRaisesRegex(ValueError,'Threshold'):
            bisect_mesh(V,F,(0,0,0),(0,0,1),threshold=-1)


if __name__ == '__main__':
    unittest.main()
