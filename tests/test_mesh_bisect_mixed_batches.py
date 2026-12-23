# SPDX-License-Identifier: GPL-3.0-or-later
"""Mixed n-gon batch-classification regressions; Blender is not required.

Run: python3 tests/test_mesh_bisect_mixed_batches.py
"""
from __future__ import annotations

from pathlib import Path
import math
import sys
import unittest
from unittest import mock

import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
import mesh_bisect_numpy as core


def reference_flags(xyz, sides, polys, tolerance):
    """The per-face behavior before batching mixed n-gons."""
    positive = np.asarray([any(sides[i] > 0 for i in f) for f in polys], dtype=bool)
    negative = np.asarray([any(sides[i] < 0 for i in f) for f in polys], dtype=bool)
    concave_quad = np.asarray([
        core._is_concave(f, xyz, tolerance) if len(f) == 4 and
        positive[index] and negative[index] else False
        for index, f in enumerate(polys)
    ], dtype=bool)
    return positive, negative, concave_quad


def prisms(count=9, sides=8):
    """Independent closed prisms containing mixed quads and n-gons."""
    vertices, faces = [], []
    for i in range(count):
        x = i % 9
        y = i // 9
        cx = (x - 4) * 2.4
        cy = y * 2.4
        base = len(vertices)
        for z in (-0.75, 0.75):
            for k in range(sides):
                theta = 2.0 * math.pi * k / sides
                vertices.append((cx + math.cos(theta), cy + math.sin(theta), z))
        faces.append([base + i for i in range(sides - 1, -1, -1)])
        faces.append([base + sides + i for i in range(sides)])
        for k in range(sides):
            j = (k + 1) % sides
            faces.append([base + k, base + j, base + sides + j, base + sides + k])
    return np.asarray(vertices, dtype=np.float64), faces


class TestMixedBatchedBisect(unittest.TestCase):
    def test_batch_flags_match_original_reference(self):
        rng = np.random.default_rng(20261205)
        for tolerance in (1e-5, 1e-9, 0.01):
            coords, faces = [], []
            for i in range(750):
                count = (3, 4, 5, 8, 17)[i % 5]
                points = rng.normal(size=(count, 3))
                if i % 7 == 0:
                    points[:, 2] *= 1e-10
                if i % 13 == 0:
                    points[1] = points[0]  # coincident edge
                if i % 17 == 0:
                    points *= 1e-9  # degenerate polygon
                first = len(coords)
                coords.extend(points)
                faces.append(list(range(first, first + count)))
            xyz = np.asarray(coords, dtype=np.float64)
            signed = xyz[:, 2]
            sides = np.where(signed > tolerance, 1,
                             np.where(signed < -tolerance, -1, 0))
            expected = reference_flags(xyz, sides, faces, tolerance)
            actual = core._batch_face_flags_and_concavity(xyz, sides, faces, tolerance)
            for a, b in zip(actual, expected):
                np.testing.assert_array_equal(a, b)

    def test_complete_mesh_exact_equivalence_with_scalar_reference(self):
        xyz, faces = prisms(count=81, sides=8)
        point = (0.25, 0.15, 0.1)
        normal = (0.25, -0.3, 1.0)
        for inner, outer, fill in (
            (False, False, False),
            (True, False, False),
            (False, True, False),
            (True, False, True),
            (False, True, True),
            (True, True, False),
        ):
            with self.subTest(inner=inner, outer=outer, fill=fill):
                kwargs = dict(clear_inner=inner, clear_outer=outer,
                              fill=fill, threshold=1e-5)
                with mock.patch.object(core, '_batch_face_flags_and_concavity',
                                       side_effect=reference_flags):
                    expected = core.bisect_mesh(xyz, faces, point, normal, **kwargs)
                actual = core.bisect_mesh(xyz, faces, point, normal, **kwargs)
                np.testing.assert_array_equal(expected.vertices, actual.vertices)
                np.testing.assert_array_equal(expected.edges, actual.edges)
                self.assertEqual(expected.faces, actual.faces)

    def test_concave_quads_in_mixed_mesh(self):
        # The fast path must still ear-clip concave quads crossing the plane.
        coords, faces = [], []
        for k in range(40):
            base = len(coords)
            offset = 4.0 * k
            coords.extend([(-1, offset - 1, 0), (1, offset - 1, 0),
                           (-0.2, offset + 0.1, 0), (-1, offset + 1, 0)])
            faces.append([base, base + 1, base + 2, base + 3])
            base = len(coords)
            coords.extend([(-1, offset - 1, 2), (1, offset - 1, 2),
                           (1, offset, 2), (0.5, offset + 1, 2),
                           (-0.5, offset + 1, 2), (-1, offset, 2)])
            faces.append(list(range(base, base + 6)))
        xyz = np.asarray(coords, dtype=np.float64)
        for inner, outer in ((False, False), (True, False), (False, True)):
            with self.subTest(inner=inner, outer=outer):
                options = dict(clear_inner=inner, clear_outer=outer)
                with mock.patch.object(core, '_batch_face_flags_and_concavity',
                                       side_effect=reference_flags):
                    expected = core.bisect_mesh(xyz, faces, (0, 0, 0), (1, 0, 0),
                                                **options)
                actual = core.bisect_mesh(xyz, faces, (0, 0, 0), (1, 0, 0),
                                          **options)
                np.testing.assert_array_equal(expected.vertices, actual.vertices)
                np.testing.assert_array_equal(expected.edges, actual.edges)
                self.assertEqual(expected.faces, actual.faces)

    def test_mixed_invalid_indices_still_rejected(self):
        xyz, faces = prisms(count=9)
        for bad in (-1, len(xyz), len(xyz) + 10):
            sample = [f[:] for f in faces]
            sample[-1][-1] = bad
            with self.subTest(index=bad), self.assertRaises(ValueError):
                core.bisect_mesh(xyz, sample, (0, 0, 0), (0, 0, 1))

    def test_small_mesh_uses_unbatched_path(self):
        xyz, faces = prisms(count=2)
        with mock.patch.object(core, '_batch_face_flags_and_concavity',
                               side_effect=AssertionError('unexpected batch')):
            core.bisect_mesh(xyz, faces, (0, 0, 0), (0, 0, 1), clear_inner=True)


if __name__ == '__main__':
    unittest.main()
