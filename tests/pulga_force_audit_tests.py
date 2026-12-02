# SPDX-License-Identifier: GPL-3.0-or-later
"""Regressions for force matching, backends and optional acceleration."""
import importlib
import os
import unittest
from unittest.mock import Mock, patch

import bpy
import numpy as np

from sverchok.utils import pulga_physics_modular_core as core
from sverchok.tests.pulga_springs_core_tests import system


class ForceAuditTests(unittest.TestCase):
    def test_attraction_per_particle_strength_matches_pair_sum(self):
        vertices = np.array([[0., 0., 0.], [2., 0., 0.], [0., 3., 0.], [2., 3., 1.]])
        strength = np.array([1., 2., 3., 4.])
        expected = np.zeros_like(vertices)
        for i in range(len(vertices)):
            for j in range(i+1, len(vertices)):
                delta = vertices[j] - vertices[i]
                force = delta / np.linalg.norm(delta)**3
                expected[i] += force * strength[j]
                expected[j] -= force * strength[i]
        for kd in (False, True) if core.scipy is not None else (False,):
            force = core.SvAttractionForce(strength, [2.], [10.], use_kdtree=kd)
            ps = system(vertices, [force])
            ps.relations_update()
            force.add(ps)
            np.testing.assert_allclose(ps.force_resultant, expected, rtol=2e-12, atol=2e-12)

    def test_attraction_cutoff_contact_and_coincident_backends(self):
        for distance in (0., 1.5, 2., 3., 4.):
            for density in ([1.], [2., 3.]):
                results = []
                for kd in (False, True) if core.scipy is not None else (False,):
                    force = core.SvAttractionForce([1.], [2.], [4.], True, kd)
                    ps = system([[0., 0., 0.], [distance, 0., 0.]], [force], density=density)
                    ps.relations_update()
                    force.add(ps)
                    self.assertTrue(np.isfinite(ps.force_resultant).all())
                    if distance < 2 or distance >= 4:
                        np.testing.assert_array_equal(ps.force_resultant, 0)
                    else:
                        self.assertGreater(ps.force_resultant[0, 0], 0)
                    results.append(ps.force_resultant.copy())
                for result in results[1:]:
                    np.testing.assert_allclose(result, results[0], atol=1e-12)

    def test_attraction_after_fit_uses_current_radii(self):
        backends = (False, True) if core.scipy is not None else (False,)
        for distance, radius in ((2.1, 1.2), (1.9, .8)):
            for fit_kd in backends:
                for attraction_kd in backends:
                    with self.subTest(distance=distance, fit_kd=fit_kd, attraction_kd=attraction_kd):
                        fit = core.SvFitForceMk2([.2], [.1], [3.], 'Absolute', fit_kd)
                        attraction = core.SvAttractionForce([1.], [2.], [10.], True, attraction_kd)
                        ps = system([[0., 0., 0.], [distance, 0., 0.]], [fit, attraction])
                        ps.relations_update()
                        fit.add(ps)
                        np.testing.assert_allclose(ps.rads, radius)
                        attraction.add(ps)
                        expected = 0. if distance < 2*radius else radius**6 / distance**2
                        np.testing.assert_allclose(ps.force_resultant,
                            [[expected, 0., 0.], [-expected, 0., 0.]], atol=2e-12, rtol=2e-12)

    def test_align_cutoff_uses_actual_distance_in_both_backends(self):
        backends = (False, True) if core.scipy is not None else (False,)
        for distance, cutoff in ((2., 2.), (30000., 20000.), (15000., 20000.),
                                 (.5, 1.), (0., 0.), (0., 1.)):
            for strength in ([1.], [1., 2.]):
                for decay in (0., 1.):
                    for kd in backends:
                        with self.subTest(distance=distance, cutoff=cutoff, strength=strength,
                                          decay=decay, kd=kd):
                            force = core.SvAlignForce(strength, [decay], [cutoff], kd)
                            velocity = np.array([[1., 2., 0.], [3., 4., 0.]])
                            ps = system([[0., 0., 0.], [distance, 0., 0.]], [force], velocity=velocity)
                            ps.relations_update()
                            force.add(ps)
                            expected = np.zeros((2, 3))
                            if distance < cutoff:
                                scale = np.broadcast_to(np.array(strength), (2,)) / (
                                    np.clip(distance, 1e-6, 1e4)**decay * 2)
                                expected = velocity[::-1] * scale[:, None]
                            np.testing.assert_allclose(ps.force_resultant, expected, atol=2e-12, rtol=2e-12)

    def test_plane_symmetry_fractional_decay_and_cutoff(self):
        for decay in (-.5, 0., .5, 1., 2.):
            force = core.SvAttractorsPlaneForce([[0., 0., 0.]], [[0., 0., 1.]],
                                               [1.], [3.], [decay])
            ps = system([[0., 0., z] for z in (-4., -2., 0., 2., 4.)], [force])
            force.add(ps)
            expected = 1. / np.clip(2.**decay, 1e-2, 1e4)
            np.testing.assert_allclose(ps.force_resultant[:, 2], [0., expected, 0., -expected, 0.])
            self.assertTrue(np.isfinite(ps.force_resultant).all())

    def test_sphere_translation_and_center_fallback(self):
        for cls, expected in ((core.SvBoundingSphereForce, 1.5),
                              (core.SvBoundingSphereSurfaceForce, 2.)):
            for center in (np.zeros(3), np.array([10., -4., 7.])):
                force = cls([center], [2.])
                ps = system([center + [3., 0., 0.]], [force], radii=[.5])
                force.add(ps)
                np.testing.assert_allclose(ps.verts, [center + [expected, 0., 0.]])
        center = np.array([10., -4., 7.])
        force = core.SvBoundingSphereSurfaceForce([center], [2.])
        ps = system([center], [force])
        force.add(ps)
        np.testing.assert_allclose(ps.verts, [center + [2., 0., 0.]])

    def test_drag_matching_size_changes_and_exponents(self):
        velocity = np.array([[1., 2., 3.], [0., 0., 0.], [-2., 1., .5], [1., -3., 2.]])
        for exponent in ([1.], [2.], [.5, 1., 2., 3.]):
            for dynamic in (False, True):
                for jit in (False, True):
                    drag = core.SvDragForce([.1, .2], exponent, use_numba=jit)
                    forces = ([core.SvFitForceMk2([0.], [.1], [3.], 'Absolute')]
                              if dynamic else []) + [drag]
                    ps = system(np.arange(12).reshape(4, 3)*10., forces,
                                velocity=velocity, radii=[1., 1.2, 1.4, 1.6])
                    if dynamic:
                        ps.rads *= 1.5
                    speed = np.linalg.norm(velocity, axis=1)
                    denominator = np.where(speed == 0, 1., speed)
                    powers = np.broadcast_to(np.asarray(exponent), (4,))
                    expected = -(velocity / denominator[:, None]) * (
                        denominator**powers * np.array([.1, .2, .2, .2]) * ps.rads**2)[:, None]
                    drag.add(ps)
                    np.testing.assert_allclose(ps.force_resultant, expected, rtol=2e-12, atol=2e-12)

    def test_point_attractors_numpy_numba_and_repeated_setup(self):
        rng = np.random.default_rng(16)
        vertices = np.vstack((rng.normal(size=(120, 3)), [0., 0., 0.]))
        for decay in ([0.], [.5, 1., -1.]):
            arrays = []
            for jit in (False, True):
                force = core.SvAttractorsForce([[0., 0., 0.], [1., 2., 0.], [-1., 1., 2.]],
                                             [1., -2.], [2., 4., 10.], decay, use_numba=jit)
                ps = system(vertices, [force])
                for _ in range(10):
                    force.add(ps)
                self.assertTrue(np.isfinite(ps.force_resultant).all())
                arrays.append(ps.force_resultant.copy())
                # The same force can be fitted to another object safely.
                ps = system(vertices[:2], [force])
                force.add(ps)
            np.testing.assert_allclose(*arrays, rtol=2e-12, atol=2e-12)

    def test_new_accelerated_routes_are_required_in_ci(self):
        expected = core.HAS_NUMBA_INTEGRATION
        self.assertEqual(core.HAS_NUMBA_DRAG, expected)
        self.assertEqual(core.HAS_NUMBA_ATTRACTORS, expected)
        if os.environ.get('PULGA_REQUIRE_NUMBA') == '1':
            self.assertTrue(expected)
            for force, kernel in ((core.SvDragForce([.1], [1.]), core._drag_numba),
                    (core.SvAttractorsForce([[0., 0., 0.]], [1.], [10.], [1.]), core._point_attractors_numba)):
                ps = system([[1., 0., 0.]], [force], velocity=[[1., 0., 0.]])
                force.add(ps)
                self.assertTrue(kernel.nopython_signatures)

    def test_accelerated_force_trajectories_with_fit_and_springs(self):
        vertices = np.column_stack((np.arange(8)*3., np.zeros(8), np.zeros(8)))
        states = []
        for jit in (False, True):
            forces = [core.SvFitForceMk2([.0001], [.2], [3.], 'Absolute'),
                      core.SvDragForce([.05, .1], [1.], use_numba=jit),
                      core.SvAttractorsForce([[10., 4., 1.]], [.001], [100.], [1.], use_numba=jit),
                      core.SvSpringsForce([[i, i+1] for i in range(7)], [.01], [0.], [0.], False, jit)]
            ps = system(vertices, forces, use_numba=jit, limit=[.01])
            for _ in range(300):
                ps.iterate()
            states.append((ps.verts.copy(), ps.vel.copy(), ps.rads.copy(), ps.mass.copy()))
        for first, second in zip(*states):
            np.testing.assert_allclose(first, second, rtol=2e-10, atol=2e-10)

    @unittest.skipUnless(core.HAS_NUMBA_INTEGRATION, 'Numba JIT unavailable')
    def test_new_kernels_compile_before_mutation_and_runtime_errors_propagate(self):
        for name, make in (('_drag_numba', lambda:core.SvDragForce([.1], [1.])),
                          ('_point_attractors_numba', lambda:core.SvAttractorsForce(
                              [[0., 0., 0.]], [1.], [10.], [1.]))):
            broken = Mock()
            broken.compile.side_effect = core.numba.core.errors.TypingError('test compile error')
            with patch.object(core, name, broken):
                force = make()
                ps = system([[1., 0., 0.]], [force], velocity=[[1., 0., 0.]])
                with self.assertWarnsRegex(RuntimeWarning, 'using NumPy'):
                    force.add(ps)
                first = ps.force_resultant.copy()
                force.add(ps)
                np.testing.assert_allclose(ps.force_resultant, 2*first)
                broken.assert_not_called()
                self.assertEqual(broken.compile.call_count, 1)
            force = make()
            ps = system([[1., 0., 0.]], [force])
            force._numba_ready = True
            with patch.object(core, name, side_effect=RuntimeError('runtime failure')):
                with self.assertRaisesRegex(RuntimeError, 'runtime failure'):
                    force.add(ps)

    def test_random_matching_global_state_and_independent_streams(self):
        np.random.seed(123)
        expected_global = np.random.random(6)
        np.random.seed(123)
        force = core.SvRandomForce([1., 2.], [.1, .2], [5])
        ps = system(np.zeros((4, 3)), [force])
        force.add(ps)
        self.assertEqual(ps.force_resultant.shape, (4, 3))
        np.testing.assert_array_equal(np.random.random(6), expected_global)
        results = []
        for extra in (False, True):
            force = core.SvRandomForce([1.], [.2], [5])
            forces = [force] + ([core.SvRandomForce([0.], [0.], [99])] if extra else [])
            ps = system(np.zeros((4, 3)), forces)
            force.add(ps)
            results.append(ps.force_resultant.copy())
        np.testing.assert_array_equal(*results)

    def test_random_single_force_keeps_seeded_sequence(self):
        rng = np.random.RandomState(5)
        expected = rng.random_sample((3, 3)) - .5
        force = core.SvRandomForce([1.], [.2], [5])
        ps = system(np.zeros((3, 3)), [force])
        for _ in range(3):
            expected = expected * .8 + (2*rng.random_sample((3, 3))-1)*.2
            ps.force_resultant.fill(0)
            force.add(ps)
            np.testing.assert_array_equal(ps.force_resultant, expected)

    def test_timed_pin_does_not_stop_velocity_before_activation(self):
        force = core.SvTimedForce(core.SvPinForce([0], ['XYZ'], [], False), 2, 4)
        ps = system([[0., 0., 0.]], [force], velocity=[[1., 0., 0.]])
        ps.iterate(); ps.iterate()
        np.testing.assert_array_equal(ps.verts, [[2., 0., 0.]])
        ps.iterate()
        np.testing.assert_array_equal(ps.vel, 0)
        np.testing.assert_array_equal(ps.verts, [[2., 0., 0.]])

    def test_pair_index_dtype_covers_particle_range(self):
        for count in (2, 32768, 32769, 100000):
            self.assertGreaterEqual(np.iinfo(core._pair_index_dtype(count)).max, count-1)
        np.testing.assert_array_equal(core.cross_indices3(3), [[0, 1], [0, 2], [1, 2]])


class ForceAuditNodeTests(unittest.TestCase):
    def test_kdtree_selection_needs_only_scipy(self):
        tree = bpy.data.node_groups.new('Force backend audit', 'SverchCustomTreeType')
        tree.sv_process = False
        try:
            for name, node_id in (('collision','SvPulgaCollisionForceNode'),
                    ('attraction','SvPulgaAttractionForceNode'), ('align','SvPulgaAlignForceNode'),
                    ('fit','SvPulgaFitForceNodeMk2')):
                module = importlib.import_module('sverchok.nodes.pulga_physics.pulga_'+name+'_force')
                node = tree.nodes.new(node_id)
                sink = tree.nodes.new('SvPulgaPhysicsSolverNode')
                tree.links.new(node.outputs[0], sink.inputs['Forces'])
                node.process()
                self.assertEqual(node.outputs[0].sv_get()[0][0].use_kdtree, module.scipy is not None)
                with patch.object(module, 'scipy', None):
                    node.process()
                    self.assertFalse(node.outputs[0].sv_get()[0][0].use_kdtree)
                tree.nodes.clear()
        finally:
            bpy.data.node_groups.remove(tree)

    def test_n_panel_acceleration_controls(self):
        tree = bpy.data.node_groups.new('Force acceleration controls', 'SverchCustomTreeType')
        tree.sv_process = False
        try:
            for node_id in ('SvPulgaDragForceNode', 'SvPulgaAttractorsForceNodeMk2'):
                node = tree.nodes.new(node_id)
                sink = tree.nodes.new('SvPulgaPhysicsSolverNode')
                tree.links.new(node.outputs[0], sink.inputs['Forces'])
                self.assertTrue(node.use_numba)
                if node_id == 'SvPulgaAttractorsForceNodeMk2':
                    source = tree.nodes.new('SvPlaneNodeMk3')
                    tree.links.new(source.outputs['Vertices'], node.inputs['Location'])
                    node.inputs['Location'].sv_set([[[0., 0., 0.]]])
                for enabled in (False, True):
                    node.use_numba = enabled
                    node.process()
                    self.assertEqual(node.outputs[0].sv_get()[0][0].use_numba, enabled)
                tree.nodes.clear()
        finally:
            bpy.data.node_groups.remove(tree)
