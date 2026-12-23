# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for on-plane incidence and batched cap reconstruction."""
from collections import Counter
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'utils' / 'mesh'))
import mesh_bisect_numpy as core


def prisms(count, sides):
    vertices, faces = [], []
    for i in range(count):
        width = sides[i % len(sides)]
        base = len(vertices)
        vertices.extend((4*i+np.cos(2*np.pi*j/width), np.sin(2*np.pi*j/width), z)
                        for z in (-1.,1.) for j in range(width))
        faces.extend([list(range(base+width-1,base-1,-1)),
                      list(range(base+width,base+2*width))])
        for j in range(width):
            k = (j+1) % width
            faces.append([base+j,base+k,base+width+k,base+width+j])
    return vertices, faces


def square(x, y, r):
    return np.array([[x-r,y-r],[x+r,y-r],[x+r,y+r],[x-r,y+r]])


def nesting_reference(polys):
    return any(core._point_inside_2d(p[0], q) for i,p in enumerate(polys)
               for j,q in enumerate(polys) if i != j)


class TestFillFast(unittest.TestCase):
    def test_many_caps_mixed_sizes_and_both_windings(self):
        for count in (1, 15, 16, 63, 64, 128):
            v, f = prisms(count, (3,4,8))
            for positive in (True, False):
                kw = dict(clear_inner=positive, clear_outer=not positive)
                normal = np.array([0.01, 0.02, 1.0])
                # Avoid shifting the intersection outside the distant prisms.
                normal[0] = 0.
                raw = core.bisect_mesh(v,f,(0,0,0),normal,**kw)
                out = core.bisect_mesh(v,f,(0,0,0),normal,fill=True,**kw)
                np.testing.assert_array_equal(out.vertices,raw.vertices)
                np.testing.assert_array_equal(out.edges,raw.edges)
                self.assertEqual(out.faces[:len(raw.faces)],raw.faces)
                caps = out.faces[len(raw.faces):]
                self.assertEqual(len(caps),count)
                self.assertEqual([len(c) for c in caps], [ (3,4,8)[i%3] for i in range(count)])
                incidence = Counter(core._edge(a,b) for face in out.faces
                                    for a,b in zip(face,face[1:]+face[:1]))
                self.assertEqual(set(incidence.values()),{2})
                for cap in caps:
                    p = out.vertices[cap]
                    np.testing.assert_allclose(p @ normal,0,atol=1e-12)
                    area = np.cross(p,np.roll(p,-1,axis=0)).sum(axis=0)
                    self.assertGreater(np.dot(area,-normal if positive else normal),0)

    def test_sweep_against_reference(self):
        rng = np.random.default_rng(42)
        for axis in (0,1):
            for n in (63,64,100):
                polys = [square(4*i, float(rng.uniform(-.2,.2)), 1.)[:,::1 if axis==0 else -1]
                         for i in range(n)]
                for nested in (False,True):
                    p = polys.copy()
                    if nested:
                        p[-1] = p[3].mean(axis=0) + (p[3] - p[3].mean(axis=0))*.2
                    low = np.array([q.min(axis=0) for q in p]); high = np.array([q.max(axis=0) for q in p])
                    self.assertEqual(nesting_reference(p), nested)
                    if nested:
                        with self.assertRaisesRegex(ValueError,'nested cut loops'):
                            core._check_cap_nesting(p,low,high)
                    else:
                        core._check_cap_nesting(p,low,high)

    def test_nested_caps_in_full_mesh(self):
        v, f = prisms(70,(4,))
        # Move the final prism inside the first, without sharing vertices.
        for i in range(len(v)-8,len(v)):
            x,y,z = v[i]; v[i] = ((x-4*69)*.25,y*.25,z)
        result = core.bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=True,fill=True)
        incidence = Counter(core._edge(a,b) for face in result.faces
                            for a,b in zip(face,face[1:]+face[:1]))
        self.assertEqual(set(incidence.values()), {2})

    def test_open_seam_and_incidence(self):
        v, f = prisms(2,(4,))
        del f[2]  # remove one side of first prism
        raw = core.bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=True)
        out = core.bisect_mesh(v,f,(0,0,0),(0,0,1),clear_inner=True,fill=True)
        self.assertEqual(out.faces[:-1],raw.faces)
        self.assertEqual(len(out.faces[-1]),4)
        self.assertTrue(np.all(out.vertices[out.faces[-1],0]>2))
        # An on-plane shared edge is not a boundary, even with repeated incidence.
        coords = np.array([[0,0,0],[1,0,0],[0,1,1],[0,-1,1]],float)
        self.assertEqual(core._cap_loops([[0,1,2],[1,0,3]],coords,coords[:,2],
                                         np.array([0,0,1.]),1e-5,True),[])


if __name__ == '__main__':
    unittest.main()
