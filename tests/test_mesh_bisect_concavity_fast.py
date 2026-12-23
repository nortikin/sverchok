# SPDX-License-Identifier: GPL-3.0-or-later
"""Check fast Bisect concavity against its original vectorized predicate.

Run: python3 tests/test_mesh_bisect_concavity_fast.py
No Blender or optional dependencies are required.
"""
from pathlib import Path
import sys
import unittest
import numpy as np

CORE = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(CORE))
from mesh_bisect_numpy import _is_concave


def reference_concavity(face, xyz, tolerance):
    """Reference expression from the original implementation."""
    if len(face) <= 3:
        return False
    p = xyz[face]
    vectors = np.roll(p, -1, axis=0) - p
    normal = np.cross(vectors, np.roll(vectors, -1, axis=0)).sum(axis=0)
    if np.linalg.norm(normal) < tolerance * tolerance:
        return False
    turn = np.cross(vectors, np.roll(vectors, -1, axis=0)) @ normal
    eps = max(float(np.dot(normal, normal)) * 1e-12, 1e-24)
    return bool(np.any(turn < -eps) and np.any(turn > eps))


class TestConcavityFast(unittest.TestCase):
    def test_explicit_quads(self):
        convex = np.asarray([(0., 0., 0.), (2., 0., 0.),
                             (2., 2., 0.), (0., 2., 0.)])
        concave = np.asarray([(0., 0., 0.), (2., 0., 0.),
                              (0.5, 0.5, 0.), (0., 2., 0.)])
        self.assertFalse(_is_concave(list(range(4)), convex, 1e-5))
        self.assertTrue(_is_concave(list(range(4)), concave, 1e-5))
        self.assertEqual(_is_concave(list(range(4)), concave[::-1], 1e-5),
                         reference_concavity(list(range(4)), concave[::-1], 1e-5))

    def test_random_polygons_and_large_ngons(self):
        rng = np.random.default_rng(20261205)
        checked = 0
        for size in (3, 4, 5, 6, 8, 12, 16, 17, 24, 48, 100):
            for _ in range(80):
                angles = np.sort(rng.uniform(0., 2. * np.pi, size))
                radius = rng.uniform(.25, 1.5, size)
                base = np.column_stack((radius * np.cos(angles),
                                        radius * np.sin(angles),
                                        np.zeros(size)))
                # Random rigid orientation, scaling and translation.
                a = rng.normal(size=(3, 3))
                q, _ = np.linalg.qr(a)
                scale = rng.choice([.2, 1., 30.])
                xyz = base @ q * scale + rng.normal(size=3)
                ids = list(range(size))
                self.assertEqual(_is_concave(ids, xyz, 1e-5),
                                 reference_concavity(ids, xyz, 1e-5),
                                 msg=f'Failed n-gon size {size}')
                checked += 1
        self.assertEqual(checked, 880)


if __name__ == '__main__':
    unittest.main()
