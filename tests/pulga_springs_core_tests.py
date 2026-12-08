# SPDX-License-Identifier: GPL-3.0-or-later
"""Dynamic Pulga regressions; discovered by the regular Sverchok test runner."""
import os
import unittest
from unittest.mock import Mock, patch

import numpy as np

from sverchok.utils import pulga_physics_modular_core as core


def system(vertices, forces=(), use_numba=False, radii=(1.,), density=(1.,),
           velocity=((0., 0., 0.),), limit=(0.,)):
    ps = core.PulgaSystem((np.asarray(vertices, dtype=float), [1], radii,
                           velocity, limit, density, list(forces)), use_numba)
    ps.setup_forces()
    return ps


def spring(edges, stiffness=(.08,), length=(0.,), clamp=(0.,), fixed=False, jit=False):
    return core.SvSpringsForce(edges, stiffness, length, clamp, fixed, jit)


class PulgaSpringsCoreTests(unittest.TestCase):
    def test_ci_accelerated_route_is_required_when_requested(self):
        if os.environ.get('PULGA_REQUIRE_NUMBA') == '1':
            self.assertTrue(core.HAS_NUMBA_INTEGRATION)
            self.assertIsNotNone(core._accumulate_spring_forces_numba)
            ps = system([[0., 0., 0.], [1., 0., 0.]],
                        [spring([[0, 1]], jit=True)], True)
            ps.iterate()
            self.assertTrue(core._integrate_particles_numba.signatures)
            self.assertTrue(core._accumulate_spring_forces_numba.signatures)

    @unittest.skipUnless(core.HAS_NUMBA_INTEGRATION, 'Numba JIT unavailable')
    def test_numpy_numba_repeated_endpoints_many_steps(self):
        vertices = [[0., 0., 0.], [1., .2, .1], [2., -.1, .3], [1., 1., 0.]]
        edges = [[0, 1], [0, 2], [1, 2], [1, 3], [2, 3], [0, 1]]
        for fixed, stiffness, length, clamp, limit in (
                (False, [.08], [0.], [0.], [0.]),
                (True, [.03, .04, .05, .06, .07, .08], [.5, .6, .7, .8, .9, 1.], [.5], [.1]),
                (False, [.08], [0.], [0., .1, .2, .3, .4, .5], [.04, .05, .06, .07])):
            with self.subTest(fixed=fixed, clamp=clamp, limit=limit):
                states = []
                for jit in (False, True):
                    forces = [spring(edges, stiffness, length, clamp, fixed, jit),
                              core.SvWorldForceMk2([[0, 0, -1]], [.001], False),
                              core.SvPinForce([0], ['XYZ'], [], False)]
                    ps = system(vertices, forces, jit, density=[1., 2., 1., 3.], limit=limit)
                    # Small stable stiffness: 250 steps exercise accumulation without chaos.
                    for _ in range(250):
                        ps.iterate()
                    states.append(ps)
                # IEEE float64 roundoff only, no fastmath or parallel reductions.
                np.testing.assert_allclose(states[0].verts, states[1].verts, rtol=2e-12, atol=2e-12)
                np.testing.assert_allclose(states[0].vel, states[1].vel, rtol=2e-12, atol=2e-12)

    def test_spring_scatter_matches_hand_calculation(self):
        for jit in (False, True):
            ps = system([[0., 0., 0.], [2., 0., 0.], [0., 3., 0.]],
                        [spring([[0, 1], [0, 2], [0, 1]], [2.], [1.], [0.], True, jit)])
            ps.forces[0].add(ps)
            np.testing.assert_allclose(ps.force_resultant, [[4, 4, 0], [-4, 0, 0], [0, -4, 0]])

    def test_symmetric_grid_stays_symmetric(self):
        n = 7
        vertices = [[float(x-3), float(y-3), 0.] for y in range(n) for x in range(n)]
        edges = [[y*n+x, y*n+x+1] for y in range(n) for x in range(n-1)]
        edges += [[y*n+x, (y+1)*n+x] for y in range(n-1) for x in range(n)]
        results = []
        for jit in (False, True):
            forces = [spring(edges, [.08], jit=jit),
                      core.SvWorldForceMk2([[0, 0, -1]], [.003], False),
                      core.SvPinForce([0, n-1, n*(n-1), n*n-1], ['XYZ'], [], False)]
            ps = system(vertices, forces, jit, limit=[.03])
            for _ in range(180):
                ps.iterate()
            grid = ps.verts.reshape(n, n, 3)
            for reflected, sign in ((grid[:, ::-1], [-1, 1, 1]),
                                    (grid[::-1], [1, -1, 1])):
                np.testing.assert_allclose(grid, reflected * sign, atol=2e-12, rtol=2e-12)
            results.append(ps.verts)
        np.testing.assert_allclose(*results, atol=2e-12, rtol=2e-12)

    def test_pins_indices_masks_axes_and_goals(self):
        for pins in ([0, 2], [True, False, True], np.array([1, 0, 1], dtype=np.int32)):
            for axes in ('XYZ', 'XZ', 'Y'):
                with self.subTest(pins=pins, axes=axes):
                    force = core.SvPinForce(pins, [axes], [[4., 5., 6.]], True)
                    ps = system(np.zeros((3, 3)), [force], velocity=[[1., 2., 3.]])
                    ps.force_resultant[:] = [7., 8., 9.]
                    force.add(ps)
                    selected = [i for i, a in enumerate('XYZ') if a in axes]
                    np.testing.assert_array_equal(ps.force_resultant[np.ix_([0, 2], selected)], 0)
                    np.testing.assert_array_equal(ps.vel[np.ix_([0, 2], selected)], 0)
                    np.testing.assert_array_equal(ps.params['Pins Reactions'][np.ix_([0, 2], selected)],
                                                  -np.array([7., 8., 9.])[selected][None, :].repeat(2, 0))
                    # Dynamic legacy semantics move the whole goal position before integration.
                    np.testing.assert_array_equal(ps.verts[[0, 2]], [[4., 5., 6.]] * 2)
        ps = system([[0., 0., 0.]], [core.SvPinForce([], ['XYZ'], [], False)])
        ps.iterate()
        with self.assertRaises(IndexError):
            system(np.zeros((3, 3)), [core.SvPinForce([True], ['XYZ'], [], False)])

    def test_speed_limits_and_independent_system_state(self):
        for jit in (False, True):
            a = system(np.zeros((2, 3)), use_numba=jit, velocity=[[3., 4., 0.]], limit=[1., 2.])
            b = system(np.zeros((3, 3)), use_numba=jit, limit=[.5])
            a.iterate()
            b.iterate()
            np.testing.assert_allclose(np.linalg.norm(a.vel, axis=1), [1., 2.])
            self.assertIsNot(a.params, b.params)

    def test_accumulated_state_mass_and_recorded_snapshots(self):
        for jit in (False, True):
            fit = core.SvFitForceMk2([.1], [.1], [3.], 'Absolute')
            ps = system([[0., 0., 0.]], [fit], jit, density=[2.])
            ps.hard_update_list(([[2., 0., 0.]], [2.], [[.1, 0., 0.]], []))
            np.testing.assert_allclose(ps.mass, [16.])
            ps.iterate()
            np.testing.assert_allclose(ps.mass, [2.*2.1**3])
            out = core.prepare_output_data(ps, True)
            saved = [v.copy() for v in out]
            ps.iterate()
            for before, after in zip(saved, out):
                np.testing.assert_array_equal(before, after)

    def test_empty_springs(self):
        for jit in (False, True):
            ps = system([[0., 0., 0.]], [spring([], jit=jit)], jit)
            ps.iterate()
            np.testing.assert_array_equal(ps.verts, 0)

    @unittest.skipUnless(core.HAS_NUMBA_INTEGRATION, 'Numba JIT unavailable')
    def test_compilation_failure_recovers_before_mutation(self):
        for name in ('_accumulate_spring_forces_numba', '_integrate_particles_numba'):
            broken = Mock()
            broken.compile.side_effect = core.numba.core.errors.TypingError('regression failure')
            with patch.object(core, name, broken):
                ps = system([[0., 0., 0.], [2., 0., 0.]],
                            [spring([[0, 1]], [.1], [1.], fixed=True, jit=True)], True)
                with self.assertWarnsRegex(RuntimeWarning, 'using NumPy'):
                    ps.iterate()
                np.testing.assert_allclose(ps.verts, [[.1, 0., 0.], [1.9, 0., 0.]])
                ps.iterate()
                broken.assert_not_called()
                self.assertEqual(broken.compile.call_count, 1)

    @unittest.skipUnless(core.HAS_NUMBA_INTEGRATION, 'Numba JIT unavailable')
    def test_runtime_failure_is_not_silently_retried(self):
        ps = system([[0., 0., 0.]], use_numba=True)
        ps._numba_ready = True
        with patch.object(core, '_integrate_particles_numba', side_effect=RuntimeError('runtime failure')):
            with self.assertRaisesRegex(RuntimeError, 'runtime failure'):
                ps.iterate()


class PulgaMk2ForceTests(unittest.TestCase):
    def test_vectors_matching_integer_fractional_strength_and_mass(self):
        for proportional in (False, True):
            force = core.SvWorldForceMk2([[1, 2, 3], [2, 4, 6]], [.5, .25, .1], proportional)
            ps = system(np.zeros((4, 3)), [force], density=[1., 2., 3., 4.])
            force.add(ps)
            expected = np.array([[.5, 1., 1.5], [.5, 1., 1.5], [.2, .4, .6], [.2, .4, .6]])
            if proportional:
                expected *= ps.mass[:, None]
            np.testing.assert_allclose(ps.force_resultant, expected)
            np.testing.assert_allclose(force.load_for(4, ps.mass), expected)

    def test_fields_repeat_strength_and_use_current_mass(self):
        class Field:
            def evaluate_grid(self, xs, ys, zs):
                return np.ones_like(xs), np.full_like(ys, 2.), np.full_like(zs, 3.)
        for proportional in (False, True):
            force = core.SvFieldForceMk2(Field(), [.5, .25], proportional)
            ps = system(np.zeros((3, 3)), [force], density=[1., 2., 3.])
            ps.mass *= 2
            force.add(ps)
            expected = np.array([[1., 2., 3.]]) * np.array([.5, .25, .25])[:, None]
            if proportional:
                expected *= ps.mass[:, None]
            np.testing.assert_allclose(ps.force_resultant, expected)

    def test_fit_updates_mass_before_vector_force(self):
        for kd in (False, True):
            if kd and core.scipy is None:
                continue
            for proportional in (False, True):
                fit = core.SvFitForceMk2([10], [.1], [3.], 'Percent', kd)
                load = core.SvWorldForceMk2([[1, 0, 0]], [.5], proportional)
                ps = system([[0., 0., 0.], [10., 0., 0.]], [fit, load], density=[1., 2.])
                ps.iterate()
                np.testing.assert_allclose(ps.rads, [1.1, 1.1])
                np.testing.assert_allclose(ps.mass, np.array([1., 2.]) * 1.1**3)
                expected = [.5, .5] if proportional else .5 / ps.mass
                np.testing.assert_allclose(ps.vel[:, 0], expected)

    def test_fit_updates_mass_before_attraction_for_both_algorithms(self):
        algorithms = (False, True) if core.scipy is not None else (False,)
        for fit_kd in algorithms:
            for attraction_kd in algorithms:
                for jit in (False, True):
                    with self.subTest(fit_kd=fit_kd, attraction_kd=attraction_kd, jit=jit):
                        fit = core.SvFitForceMk2([.1, .2], [.1], [3.], 'Absolute', fit_kd)
                        attraction = core.SvAttractionForce([1.], [2.], [100.], False,
                                                           attraction_kd)
                        ps = system([[0., 0., 0.], [10., 0., 0.]], [fit, attraction], jit,
                                    radii=[1., 1.5], density=[1., 2.])
                        for step in (1, 2):
                            mass = np.array([1., 2.]) * (np.array([1., 1.5])
                                                        + step * np.array([.1, .2]))**3
                            distance = ps.verts[1, 0] - ps.verts[0, 0]
                            # F = m0*m1/d**2; each acceleration divides by its own mass.
                            expected = ps.vel[:, 0] + np.array([mass[1], -mass[0]]) / distance**2
                            ps.iterate()
                            np.testing.assert_allclose(ps.mass, mass)
                            np.testing.assert_allclose(ps.vel[:, 0], expected, rtol=1e-12)

    def test_legacy_laws_remain_available(self):
        fit = core.SvFitForce([.1], [.1], [3.], 'Absolute')
        ps = system([[0., 0., 0.]], [fit])
        ps.iterate()
        np.testing.assert_allclose(ps.rads, [1.1])
        np.testing.assert_allclose(ps.mass, [1.])
        with self.assertRaises(TypeError):
            core.SvWorldForce([[1, 0, 0]], [.5], False)
        class Field:
            def evaluate_grid(self, xs, ys, zs):
                return np.ones_like(xs), np.zeros_like(xs), np.zeros_like(xs)
        # Preserve the old, inverted field mass switch; MK2 deliberately fixes it.
        force = core.SvFieldForce(Field(), [1.], False)
        ps = system([[0., 0., 0.]], [force], density=[2.])
        force.add(ps)
        np.testing.assert_allclose(ps.force_resultant, [[2., 0., 0.]])

    def test_fit_collision_updates_mass_and_large_particle_indices(self):
        # Inject the already-computed contact relation to test large indices
        # without allocating the quadratic brute-force pair table.
        count = 32770
        fit = core.SvFitForceMk2([.1], [.1], [2.], 'Absolute', True)
        vertices = np.zeros((count, 3))
        vertices[:, 0] = 10 * np.arange(count)
        vertices[-1] = vertices[-2]
        ps = system(vertices, [fit])
        ps.relations.kd_indexes = np.array([[count-2, count-1]])
        ps.relations.kd_mask = np.array([True])
        fit.add(ps)
        np.testing.assert_allclose(ps.rads[:-2], 1.1)
        np.testing.assert_allclose(ps.rads[-2:], .9)
        np.testing.assert_allclose(ps.mass, ps.rads**3)
