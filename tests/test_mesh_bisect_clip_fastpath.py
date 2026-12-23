# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for the Python-side flag and convex-quad clipping fast path.

Run: python3 tests/test_mesh_bisect_clip_fastpath.py
No Blender, SciPy, or Numba required.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import math
import sys
import unittest

import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
from mesh_bisect_numpy import bisect_mesh


def expected_clip_quad(coords, z, positive):
    """Independent Sutherland-Hodgman reference for the z=0 half-space."""
    result = []
    for i in range(4):
        j = (i + 1) % 4
        inside_i = z[i] >= 0 if positive else z[i] <= 0
        inside_j = z[j] >= 0 if positive else z[j] <= 0
        if inside_i:
            result.append(coords[i])
        if inside_i != inside_j:
            if z[i] == 0:
                result.append(coords[i])
            elif z[j] == 0:
                result.append(coords[j])
            else:
                t = z[i] / (z[i] - z[j])
                point = coords[i] + t * (coords[j] - coords[i])
                point = point.copy()
                point[2] = 0.0
                result.append(point)
    cleaned = []
    for point in result:
        if not cleaned or not np.array_equal(cleaned[-1], point):
            cleaned.append(point)
    if len(cleaned) > 1 and np.array_equal(cleaned[0], cleaned[-1]):
        cleaned.pop()
    return np.asarray(cleaned, dtype=np.float64)


def regular_prisms(count, sides=8):
    vertices, faces = [], []
    columns = int(math.ceil(math.sqrt(count)))
    for k in range(count):
        x, y = k % columns, k // columns
        base = len(vertices)
        for z in (-0.75, 0.75):
            for i in range(sides):
                angle = 2 * math.pi * i / sides
                vertices.append((2.5 * x + math.cos(angle),
                                 2.5 * y + math.sin(angle), z))
        faces.append(list(range(base + sides - 1, base - 1, -1)))
        faces.append(list(range(base + sides, base + 2 * sides)))
        for i in range(sides):
            j = (i + 1) % sides
            faces.append([base + i, base + j, base + sides + j,
                          base + sides + i])
    return np.asarray(vertices, dtype=np.float64), faces


class TestQuadClippingFastPath(unittest.TestCase):
    def test_all_strict_quad_sign_patterns_against_independent_clip(self):
        xy = np.asarray([(-1., -1.), (1., -1.), (1., 1.), (-1., 1.)])
        for mask in range(1, 15):
            z = np.asarray([0.75 if (mask >> i) & 1 else -0.5
                            for i in range(4)], dtype=np.float64)
            coords = np.column_stack((xy, z))
            for clear_inner, clear_outer in ((True, False),
                                             (False, True),
                                             (False, False)):
                with self.subTest(mask=mask, inner=clear_inner,
                                  outer=clear_outer):
                    result = bisect_mesh(coords, [[0, 1, 2, 3]],
                                         (0, 0, 0), (0, 0, 1),
                                         clear_inner=clear_inner,
                                         clear_outer=clear_outer)
                    expected = []
                    if not clear_outer:
                        expected.append(expected_clip_quad(coords, z, True))
                    if not clear_inner:
                        expected.append(expected_clip_quad(coords, z, False))
                    self.assertEqual(len(result.faces), len(expected))
                    for face, polygon in zip(result.faces, expected):
                        np.testing.assert_allclose(result.vertices[face], polygon,
                                                   atol=1e-12, rtol=0)

    def test_on_plane_corners_and_near_threshold(self):
        xy = np.asarray([(-1., -1.), (1., -1.), (1., 1.), (-1., 1.)])
        for z in ((-1, 0, 1, 0), (-1, 0, 1, 1),
                  (-1, 1e-7, 1, 1e-7), (0, 0, 1, -1)):
            coords = np.column_stack((xy, np.asarray(z, dtype=float)))
            for inner, outer in ((True, False), (False, True),
                                 (False, False), (True, True)):
                with self.subTest(z=z, inner=inner, outer=outer):
                    r = bisect_mesh(coords, [[0, 1, 2, 3]], (0, 0, 0),
                                    (0, 0, 1), clear_inner=inner,
                                    clear_outer=outer)
                    self.assertTrue(np.isfinite(r.vertices).all())
                    self.assertEqual(len(r.edges), len(set(map(tuple, r.edges))))
                    for face in r.faces:
                        self.assertGreaterEqual(len(set(face)), 3)

    def test_large_mixed_ngon_mesh_caps_and_connectivity(self):
        coords, faces = regular_prisms(256)
        for fill in (False, True):
            with self.subTest(fill=fill):
                result = bisect_mesh(coords, faces, (0, 0, 0),
                                     (0, 0, 1), clear_inner=True,
                                     fill=fill)
                self.assertEqual(len(result.vertices), 256 * 16)
                self.assertEqual(len(result.faces), 256 * (9 if not fill else 10))
                self.assertTrue(np.isfinite(result.vertices).all())
                edges = set(map(tuple, result.edges))
                self.assertEqual(len(result.edges), len(edges))
                incidence = Counter()
                for face in result.faces:
                    for i, a in enumerate(face):
                        b = face[(i+1) % len(face)]
                        self.assertIn(tuple(sorted((a,b))), edges)
                        incidence[tuple(sorted((a,b)))] += 1
                self.assertTrue(all(v <= 2 for v in incidence.values()))
                if fill:
                    self.assertTrue(all(v == 2 for v in incidence.values()))

    def test_repeated_quad_vertex_ids_use_general_cleanup(self):
        coords = np.asarray([(-1, -1, -1), (-1, 1, -1),
                             (1, 1, 1), (1, -1, 1)], dtype=float)
        for face in ([0, 1, 2, 2], [0, 1, 1, 2], [0, 1, 2, 0]):
            with self.subTest(face=face):
                for inner, outer in ((True, False), (False, True),
                                     (False, False)):
                    r = bisect_mesh(coords, [face], (0, 0, 0), (1, 0, 0),
                                    clear_inner=inner, clear_outer=outer)
                    for polygon in r.faces:
                        self.assertEqual(len(polygon), len(set(polygon)))

    def test_loose_edges_are_not_lost(self):
        coords = np.asarray([(-1, 0, 0), (1, 0, 0),
                             (0, -1, 0), (0, 1, 0)], dtype=float)
        r = bisect_mesh(coords, [[0, 1], [2, 3]],
                        (0, 0, 0), (1, 0, 0), clear_inner=True)
        self.assertEqual(len(r.edges), 2)
        self.assertEqual(len(r.faces), 0)


if __name__ == '__main__':
    unittest.main()
