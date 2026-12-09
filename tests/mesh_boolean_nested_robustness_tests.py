# SPDX-License-Identifier: GPL-3.0-or-later
"""Near-coincident cumulative Boolean regression (without Blender).

A small box with 11 intersecting spheres mimics Sverchok's Populate Mesh ->
Matrix Apply -> List Join -> Accumulate Nested workflow. Several cutters
nearly coincide after prior Difference steps, so the baseline local PSLG
triangulator raises on a *valid* tiny triangular region.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'utils' / 'mesh'), str(ROOT / 'tests')]

import mesh_boolean as core
import mesh_boolean_fixtures as fixtures
from mesh_cut import _triangulate_pslg, _orient, _edge_key

CENTERS = np.asarray([
    (0.500, -0.461, -0.470), (0.500, 0.394, 0.095),
    (0.265, 0.500, 0.060), (-0.473, -0.302, -0.500),
    (-0.500, 0.310, -0.406), (-0.022, -0.281, -0.500),
    (0.500, -0.227, 0.041), (0.388, 0.500, 0.322),
    (0.500, -0.199, 0.322), (-0.010, 0.500, -0.367),
    (-0.384, -0.185, 0.500),
])


def nested_fixture(random_scaling):
    box_v, box_f = fixtures.box_grid(size=1.0, n=1)
    sphere_v, sphere_f = fixtures.icosphere(level=2, radius=0.22)
    rng = np.random.default_rng(0)
    vertices = [box_v]
    for center in CENTERS:
        scale = rng.uniform(-1.0, 1.0, size=3) if random_scaling else np.ones(3)
        vertices.append(sphere_v * scale + center)
    return vertices, [box_f] + [sphere_f] * len(CENTERS)


class NestedRobustnessTests(unittest.TestCase):
    def test_strict_pslg_retries_only_after_degenerate_insertion(self):
        pts = np.asarray([
            [0.278, 0.4320162612375116],
            [0.330823779138294, 0.4045445157984071],
            [0.3301695776668953, 0.4642588334143803],
            [0.2780271480744441, 0.43203303967024714],
            [0.2780727743986072, 0.4319784138932732],
        ])
        constraints = {(3, 4)}
        with self.assertRaisesRegex(ValueError, 'Degenerate triangle'):
            _triangulate_pslg(pts, constraints, 1e-6)
        triangles = core._triangulate_boolean_pslg(pts, constraints, 1e-6)
        self.assertEqual(len(triangles), 3)
        tri_edges = {_edge_key(a, b) for f in triangles
                     for a, b in zip(f, f[1:] + f[:1])}
        self.assertTrue(constraints.issubset(tri_edges))
        actual = sum(abs(_orient(*pts[f])) for f in triangles)
        expected = abs(_orient(*pts[:3]))
        self.assertAlmostEqual(actual, expected, places=10)
        self.assertTrue(all(abs(_orient(*pts[f])) > 0 for f in triangles))

    def test_same_fast_path_used_for_ordinary_pslg(self):
        pts = np.asarray([[0., 0.], [1., 0.], [0., 1.], [0.5, 0.0]])
        with mock.patch.object(core, '_triangulate_pslg', wraps=_triangulate_pslg) as tri:
            result = core._triangulate_boolean_pslg(pts, {(0, 3), (1, 3)}, 1e-6)
            self.assertTrue(result)
            self.assertEqual(tri.call_count, 1)

    def test_genuine_invalid_pslg_is_not_silently_accepted(self):
        with mock.patch.object(core, '_triangulate_pslg', side_effect=ValueError('Degenerate source triangle')) as tri:
            with self.assertRaisesRegex(ValueError, 'Degenerate source triangle'):
                core._triangulate_boolean_pslg(np.asarray([[0., 0.], [0., 0.], [0., 0.]]),
                                               set(), 1e-6)
            self.assertEqual(tri.call_count, 1)

    def test_nested_error_identifies_stage_and_operand(self):
        v, f = nested_fixture(random_scaling=False)
        with mock.patch.object(core, 'mesh_boolean', side_effect=ValueError('Synthetic geometry error')):
            with self.assertRaisesRegex(ValueError, r'step 1/11 \(input mesh 2/12\).*Synthetic geometry error'):
                core.accumulate_mesh_boolean(v, f, operation='DIFFERENCE')

    def test_eleven_surface_subtractions(self):
        v, f = nested_fixture(random_scaling=False)
        results = core.accumulate_mesh_boolean(v, f, operation='DIFFERENCE',
                                              only_final=False, use_numba=True)
        self.assertEqual(len(results), 11)
        self.assertEqual([len(x.faces) for x in results[:7]],
                         [73, 205, 302, 402, 527, 695, 930])
        self.assertEqual(len(results[-1].faces), 1382)
        for step, result in enumerate(results):
            with self.subTest(step=step):
                self.assertEqual(len(result.cut_edges_mask), len(result.edges))
                self.assertEqual(len(result.face_sources), len(result.faces))
                core._common._validate_result(result.vertices, result.faces, 1e-6)

    def test_nonuniform_scaled_cutters_and_fallback_without_numba(self):
        v, f = nested_fixture(random_scaling=True)
        for jit in (False, True):
            with self.subTest(numba=jit):
                results = core.accumulate_mesh_boolean(v, f, operation='DIFFERENCE',
                                                       only_final=True, use_numba=jit)
                self.assertEqual(len(results), 1)
                self.assertEqual(len(results[0].faces), 1879)
                core._common._validate_result(results[0].vertices, results[0].faces, 1e-6)


if __name__ == '__main__':
    unittest.main(verbosity=2)
