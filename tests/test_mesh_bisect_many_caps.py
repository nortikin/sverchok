# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for the optimized Bisect (NumPy) Fill loop handling.

Run: python3 tests/test_mesh_bisect_many_caps.py
No Blender, SciPy, or Numba required.
"""
from collections import Counter
from pathlib import Path
import sys
import unittest
import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
from mesh_bisect_numpy import _cap_loops, bisect_mesh


CUBE = np.array([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                 (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], float)
FACES = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4],
         [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]


def cubes(count):
    vertices, faces = [], []
    for i in range(count):
        base = len(vertices)
        vertices.extend(CUBE + (3 * i, 0, 0))
        faces.extend([[base + j for j in f] for f in FACES])
    return np.asarray(vertices), faces


def edge_incidence(faces):
    return Counter(tuple(sorted((a, b)))
                   for f in faces for a, b in zip(f, f[1:] + f[:1]))


class ManyCaps(unittest.TestCase):
    def test_many_independent_caps_are_closed(self):
        v, f = cubes(80)
        r = bisect_mesh(v, f, (0, 0, 0), (0, 0, 1),
                        clear_inner=True, fill=True)
        self.assertEqual(len(r.faces), 80 * 6)
        self.assertTrue(all(k == 2 for k in edge_incidence(r.faces).values()))
        self.assertTrue(np.all(r.vertices[:, 2] >= -1e-10))

    def test_disconnected_caps_same_order(self):
        v, f = cubes(4)
        r1 = bisect_mesh(v, f, (0, 0, 0), (0, 0, 1),
                         clear_outer=True, fill=True)
        r2 = bisect_mesh(v, f, (0, 0, 0), (0, 0, 1),
                         clear_outer=True, fill=True)
        self.assertEqual(r1.faces, r2.faces)
        np.testing.assert_array_equal(r1.edges, r2.edges)
        np.testing.assert_array_equal(r1.vertices, r2.vertices)

    def test_256_prism_fill_end_to_end(self):
        # Many separate octagonal prism sections: the former O(n^2) case.
        sides, grid = 8, 16
        vertices, faces = [], []
        for iy in range(grid):
            for ix in range(grid):
                cx, cy = ix * 0.1, iy * 0.1
                base = len(vertices)
                for z in (-0.75, 0.75):
                    for j in range(sides):
                        angle = j * 2 * np.pi / sides
                        vertices.append((cx + .04 * np.cos(angle),
                                         cy + .04 * np.sin(angle), z))
                faces.append([base + i for i in range(sides - 1, -1, -1)])
                faces.append([base + sides + i for i in range(sides)])
                for j in range(sides):
                    k = (j + 1) % sides
                    faces.append([base + j, base + k, base + sides + k,
                                  base + sides + j])
        r = bisect_mesh(vertices, faces, (0, 0, 0), (0, 0, 1),
                        clear_inner=True, fill=True)
        self.assertEqual(len(r.faces), grid * grid * (sides + 2))
        self.assertTrue(all(k == 2 for k in edge_incidence(r.faces).values()))
        self.assertTrue(np.all(np.isfinite(r.vertices)))

    def test_nested_loops_preserve_hole(self):
        v, f = cubes(1)
        inner = v * .4
        vertices = np.vstack((v, inner))
        faces = f + [[i + 8 for i in reversed(face)] for face in f]
        for positive in (False, True):
            r = bisect_mesh(vertices, faces, (0, 0, 0), (0, 0, 1),
                            clear_inner=positive, clear_outer=not positive, fill=True,
                            cap_mode='TRIANGLES')
            self.assertEqual(set(edge_incidence(r.faces).values()), {2})
            cap = [r.vertices[face] for face in r.faces
                   if np.all(np.abs(r.vertices[face, 2]) < 1e-10)]
            self.assertEqual(len(cap), 8)
            self.assertTrue(all(len(p) == 3 for p in cap))
            area = sum(np.linalg.norm(np.cross(p[1]-p[0], p[2]-p[0]))*.5
                       for p in cap)
            self.assertAlmostEqual(area, 4*(1-.4**2))

    def test_open_seam_is_not_capped(self):
        # A clipped open quad has one cut edge, not a closed cap boundary.
        vertices = np.asarray([[-1,-1,-1], [1,-1,1],
                               [1,1,1], [-1,1,-1]], dtype=float)
        no_fill = bisect_mesh(vertices, [[0,1,2,3]], (0,0,0), (0,0,1),
                              clear_inner=True, fill=False)
        with_fill = bisect_mesh(vertices, [[0,1,2,3]], (0,0,0), (0,0,1),
                                clear_inner=True, fill=True)
        self.assertEqual(no_fill.faces, with_fill.faces)
        np.testing.assert_array_equal(no_fill.edges, with_fill.edges)

    def test_nonmanifold_cut_graph_is_skipped(self):
        # Two on-plane triangles sharing a vertex form a degree-four node.
        v = np.asarray([[0,0,0], [1,0,0], [0,1,0],
                        [-1,0,0], [0,-1,0]], dtype=float)
        caps = _cap_loops([[0,1,2], [0,3,4]], v, [0] * 5,
                          np.array((0.,0.,1.)), 1e-5, True)
        self.assertEqual(caps, [])

    def test_fill_when_both_sides_retained_unchanged(self):
        v, f = cubes(2)
        a = bisect_mesh(v, f, (0, 0, 0), (0, 0, 1), fill=False)
        b = bisect_mesh(v, f, (0, 0, 0), (0, 0, 1), fill=True)
        np.testing.assert_array_equal(a.vertices, b.vertices)
        np.testing.assert_array_equal(a.edges, b.edges)
        self.assertEqual(a.faces, b.faces)


if __name__ == '__main__':
    unittest.main()
