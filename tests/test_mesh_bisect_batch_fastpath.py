# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise batched validation/classification and its general fallback.

    python3 tests/test_mesh_bisect_batch_fastpath.py

No Blender, SciPy or Numba required. The generator-based input forces the
non-batched path without duplicating the geometric algorithm in the tests.
"""
from pathlib import Path
import sys
import unittest
import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
from mesh_bisect_numpy import bisect_mesh


def cube_grid(n):
    vertices, indices, faces = [], {}, []

    def index(co):
        key = tuple(co)
        if key not in indices:
            indices[key] = len(vertices)
            vertices.append(key)
        return indices[key]

    grid = np.linspace(-1., 1., n + 1)
    for axis, level, reverse in ((0, -1, 0), (0, 1, 1),
                                 (1, -1, 1), (1, 1, 0),
                                 (2, -1, 0), (2, 1, 1)):
        a, b = [i for i in range(3) if i != axis]
        for i in range(n):
            for j in range(n):
                face = []
                for ia, ib in ((i, j), (i + 1, j),
                               (i + 1, j + 1), (i, j + 1)):
                    co = [0., 0., 0.]
                    co[axis] = float(level)
                    co[a], co[b] = float(grid[ia]), float(grid[ib])
                    face.append(index(co))
                faces.append(face if not reverse else face[::-1])
    return np.asarray(vertices, dtype=np.float64), faces


def equal_result(test, a, b):
    test.assertTrue(np.array_equal(a.vertices, b.vertices))
    test.assertTrue(np.array_equal(a.edges, b.edges))
    test.assertEqual(a.faces, b.faces)


class TestBatchedBisect(unittest.TestCase):
    def compare_to_fallback(self, verts, polygons, plane_point, plane_normal, **options):
        regular = bisect_mesh(verts, polygons, plane_point, plane_normal, **options)
        fallback = bisect_mesh(verts, (row[:] for row in polygons),
                               plane_point, plane_normal, **options)
        ndarrays = bisect_mesh(verts, np.asarray(polygons, dtype=np.int64),
                               plane_point, plane_normal, **options)
        equal_result(self, regular, fallback)
        equal_result(self, regular, ndarrays)
        return regular

    def test_six_plane_modes_and_fill(self):
        verts, quads = cube_grid(6)
        for inner, outer in ((False, False), (True, False),
                             (False, True), (True, True)):
            for fill in (False, True):
                with self.subTest(inner=inner, outer=outer, fill=fill):
                    self.compare_to_fallback(
                        verts, quads, (0.07, 0.02, 0.), (0.3, 0.4, 1.),
                        clear_inner=inner, clear_outer=outer, fill=fill)

    def test_benchmark_geometry_counts_and_parity(self):
        verts, quads = cube_grid(21)
        self.assertEqual((len(verts), len(quads)), (2648, 2646))
        result = self.compare_to_fallback(
            verts, quads, (0.07, 0.02, 0.), (0.3, 0.4, 1.),
            clear_inner=True)
        self.assertEqual((len(result.vertices), len(result.edges),
                          len(result.faces)), (1413, 2767, 1355))

    def test_random_cut_planes(self):
        verts, quads = cube_grid(5)
        rng = np.random.default_rng(20261205)
        for i in range(20):
            point = rng.uniform(-0.7, 0.7, size=3)
            normal = rng.normal(size=3)
            result = self.compare_to_fallback(
                verts, quads, point, normal, clear_inner=bool(i % 2),
                clear_outer=bool((i // 2) % 2))
            self.assertTrue(np.isfinite(result.vertices).all())

    def test_wire_edges_and_on_plane_vertices(self):
        v = np.asarray([(-1, 0, 0), (0, 1, 0), (1, 0, 0),
                        (0, -1, 0)], dtype=np.float64)
        e = [[0, 1], [1, 2], [2, 3], [3, 0]]
        for inner, outer in ((False, False), (True, False),
                             (False, True), (True, True)):
            self.compare_to_fallback(v, e, (0., 0., 0.), (1., 0., 0.),
                                     clear_inner=inner, clear_outer=outer)

    def test_irregular_faces_use_general_path(self):
        v = np.asarray([(0., 0., 0.), (3., 0., 0.), (3., 1., 0.),
                        (1., 1., 0.), (1., 3., 0.), (0., 3., 0.),
                        (4., 0., 0.), (4., 1., 0.)])
        mixed = [[0, 1, 2, 3, 4, 5], [1, 6, 7, 2]]
        for inner, outer in ((False, False), (True, False),
                             (False, True)):
            a = bisect_mesh(v, mixed, (1.5, 0, 0), (1, 0, 0),
                            clear_inner=inner, clear_outer=outer)
            b = bisect_mesh(v, (f[:] for f in mixed), (1.5, 0, 0),
                            (1, 0, 0), clear_inner=inner, clear_outer=outer)
            equal_result(self, a, b)

    def test_invalid_regular_indices_and_mixed_rows(self):
        v, faces = cube_grid(2)
        for geometry in ([[0, 1, -1, 3]], [[0, 1, len(v), 3]],
                         [[0, 1, 2], [0, 1]], [[0, 1], [0, 1, 2]]):
            with self.subTest(geometry=geometry):
                with self.assertRaisesRegex(ValueError, 'indices'):
                    bisect_mesh(v, geometry, (0, 0, 0), (0, 0, 1))


if __name__ == '__main__':
    unittest.main()
