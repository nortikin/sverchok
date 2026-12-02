# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from unittest.mock import Mock, patch

import numpy as np

from sverchok.utils import pulga_equilibrium as eq
from sverchok.utils import pulga_physics_modular_core as core
from sverchok.tests.pulga_springs_core_tests import spring


def analytic_forces():
    return [spring([[0, 1]], [10.], [1.], fixed=True),
            core.SvWorldForceMk2([[0, 0, 0], [2, 0, 0]], [1.], False),
            core.SvPinForce([0], ['XYZ'], [], False),
            core.SvPinForce([1], ['YZ'], [], False)]


def methods():
    return ('NUMPY', 'AUTO', 'SCIPY') if eq.scipy is not None else ('NUMPY', 'AUTO')


class PulgaEquilibriumTests(unittest.TestCase):
    def test_nonlinear_net_methods_and_reaction_balance(self):
        n = 5
        vertices = np.array([(float(x), float(y), 0.) for y in range(n) for x in range(n)])
        edges = [(y*n+x, y*n+x+1) for y in range(n) for x in range(n-1)]
        edges += [(y*n+x, (y+1)*n+x) for y in range(n-1) for x in range(n)]
        results = []
        for method in methods():
            for jit in (False, True):
                forces = [spring(edges, [15.]),
                          core.SvWorldForceMk2([[0, 0, -1]], [.12], False),
                          core.SvPinForce([0, n-1, n*(n-1), n*n-1], ['XYZ'], [], False)]
                result = eq.solve_equilibrium(vertices, [1], [1], forces,
                                              tolerance=1e-7, method=method, use_numba=jit)
                self.assertTrue(result.converged, result.status)
                self.assertLessEqual(result.residual, 1e-7)
                # The remaining net free force is bounded by the sum of residual components.
                np.testing.assert_allclose(result.reactions.sum(0), [0, 0, n*n*.12], atol=n*n*1e-7)
                results.append(result.vertices)
        for result in results:
            # Position tolerance reflects the net's low transverse stiffness,
            # while every method must independently meet the force tolerance.
            np.testing.assert_allclose(result, results[0], atol=2e-6, rtol=0)

    def test_analytic_spring_reaction_and_common_convergence(self):
        results = []
        for method in methods():
            for jit in (False, True):
                result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1.], [1.],
                                              analytic_forces(), 1e-9, 200, method, jit)
                self.assertTrue(result.converged, result)
                self.assertEqual(result.status, 'Converged')
                self.assertLessEqual(result.residual, 1e-9)
                self.assertGreater(result.iterations, 0)
                np.testing.assert_allclose(result.vertices, [[0, 0, 0], [1.2, 0, 0]], atol=1e-10)
                np.testing.assert_allclose(result.reactions, [[-2, 0, 0], [0, 0, 0]], atol=1e-9)
                np.testing.assert_allclose(result.reactions.sum(0) + [2, 0, 0], 0, atol=1e-9)
                results.append(result.vertices)
        for vertices in results:
            np.testing.assert_allclose(vertices, results[0], atol=1e-10)

    def test_goals_only_constrain_selected_axes(self):
        for pins in ([0], [True, False], np.array([1, 0], dtype=np.int32)):
            forces = [spring([[0, 1]], [10.], [1.], fixed=True),
                      core.SvPinForce(pins, ['X'], [[.2, 9, 9]], True),
                      core.SvPinForce([0, 1], ['YZ'], [], False)]
            result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1], [1], forces)
            self.assertTrue(result.converged)
            np.testing.assert_allclose(result.vertices, [[.2, 0, 0], [1.2, 0, 0]], atol=1e-7)

    def test_energy_gradient_tangent_finite_differences(self):
        vertices = np.array([[.1, .2, -.1], [1.8, -.2, .4], [-.4, 1.1, .7]])
        first, second = np.array([0, 0, 1]), np.array([1, 2, 2])
        rest, stiffness = np.array([1., .9, 1.2]), np.array([2., 3., 4.])
        for evaluator in (eq._spring_values, eq._spring_values_numba):
            if evaluator is None:
                continue
            for limits in (np.full(3, np.inf), np.array([.1, .15, .2])):
                args = (first, second, rest, stiffness, limits)
                energy, gradient, blocks = evaluator(vertices, *args, True)
                self.assertTrue(np.isfinite(energy))
                # The chosen extensions are away from zero length and Clamp breakpoints.
                h = 1e-6
                for axis in range(3):
                    plus, minus = vertices.copy(), vertices.copy()
                    plus[0, axis] += h
                    minus[0, axis] -= h
                    ep, gp, _ = evaluator(plus, *args, False)
                    em, gm, _ = evaluator(minus, *args, False)
                    self.assertAlmostEqual((ep-em)/(2*h), gradient[:2, axis].sum(), delta=2e-8)
                    np.testing.assert_allclose((gp[:2]-gm[:2])/(2*h), blocks[:2, :, axis],
                                               rtol=2e-7, atol=2e-8)

    def test_empty_fixed_no_forces_and_degenerate_springs(self):
        for method in methods():
            empty = eq.solve_equilibrium([], [1], [1], [], method=method)
            self.assertEqual(empty.vertices.shape, (0, 3))
            self.assertTrue(empty.converged)
            self.assertEqual(empty.iterations, 0)
            fixed = eq.solve_equilibrium([[0, 0, 0]], [1], [1], [
                core.SvWorldForceMk2([[0, 0, -2]], [1], False),
                core.SvPinForce([0], ['XYZ'], [], False)], method=method)
            self.assertTrue(fixed.converged)
            np.testing.assert_allclose(fixed.reactions, [[0, 0, 2]])
            self.assertTrue(eq.solve_equilibrium([[0, 0, 0]], [1], [1], [], method=method).converged)
            unbalanced = eq.solve_equilibrium([[0, 0, 0]], [1], [1], [
                core.SvWorldForceMk2([[0, 0, -2]], [1], False)], method=method)
            self.assertFalse(unbalanced.converged)
            self.assertEqual(unbalanced.status, 'Unbalanced load with no active springs')
            self.assertEqual(unbalanced.residual, 2.)
            self.assertEqual(unbalanced.iterations, 0)
        for rest in ([0.], [1.]):
            forces = [spring([[0, 1]], [1], rest, fixed=True)]
            if rest[0]:
                with self.assertRaisesRegex(ValueError, 'coincident endpoints'):
                    eq.solve_equilibrium([[0, 0, 0]]*2, [1], [1], forces)
            else:
                self.assertTrue(eq.solve_equilibrium([[0, 0, 0]]*2, [1], [1], forces).converged)
        with self.assertRaisesRegex(ValueError, 'different vertices'):
            eq.solve_equilibrium([[0, 0, 0]], [1], [1], [spring([[0, 0]])])
        with self.assertRaisesRegex(ValueError, 'Unsupported equilibrium force'):
            eq.solve_equilibrium([[0, 0, 0]], [1], [1], [core.SvFitForceMk2([.1], [.1], [1.], 'Absolute')])

    def test_exhaustion_stalling_and_unsupported_loads(self):
        # A force exceeding the clamped spring's capacity cannot equilibrate.
        forces = analytic_forces()
        forces[0] = spring([[0, 1]], [1.], [1.], [.1], True)
        result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1], [1], forces,
                                      max_iterations=3, use_numba=False)
        self.assertFalse(result.converged)
        self.assertEqual(result.iterations, 3)
        self.assertEqual(result.status, 'Maximum iterations reached')
        self.assertGreater(result.residual, 1.)
        with patch.object(eq, '_lbfgs_direction', return_value=np.zeros(1)):
            result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1], [1], analytic_forces())
        self.assertFalse(result.converged)
        self.assertEqual(result.status, 'Line search stalled')
        self.assertEqual(result.iterations, 0)
        # A rigid translation remains unsupported despite nonzero spring stiffness.
        forces = analytic_forces()[:2]
        for method in methods():
            result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1], [1], forces,
                                          max_iterations=5, method=method)
            self.assertFalse(result.converged)
            self.assertGreater(result.residual, .5)

    def test_large_auto_never_prepares_sparse_tangent(self):
        vertices = np.zeros((eq._AUTO_NEWTON_MAX_FREE_DOFS // 3 + 2, 3))
        vertices[1, 0] = 1.
        forces = [spring([[0, 1]], [1.], [1.], [.1], True),
                  core.SvWorldForceMk2([[0, 0, -1]], [1.], False)]
        with patch.object(eq, '_SparseTangent', side_effect=AssertionError('Auto built a matrix')):
            result = eq.solve_equilibrium(vertices, [1], [1], forces,
                                          max_iterations=105, method='AUTO', use_numba=False)
        self.assertFalse(result.converged)
        self.assertEqual(result.iterations, 105)

    @unittest.skipIf(eq.scipy is None, 'SciPy unavailable')
    def test_singular_sparse_tangent_is_not_sent_to_superlu(self):
        tangent = eq._SparseTangent(2, np.arange(6), np.array([0]), np.array([1]))
        # Axial spring at rest: four transverse coordinates have empty columns.
        blocks = np.zeros((1, 3, 3))
        blocks[0, 0, 0] = 1.
        tangent.spsolve = Mock(side_effect=AssertionError('singular solve'))
        self.assertIsNone(tangent.direction(blocks, np.ones(6)))
        tangent.spsolve.assert_not_called()
        blocks[:] = np.nan
        self.assertIsNone(tangent.direction(blocks, np.ones(6)))

    @unittest.skipIf(eq.scipy is None, 'SciPy unavailable')
    def test_rank_warning_and_invalid_newton_steps_fall_back(self):
        tangent = eq._SparseTangent(2, np.array([3]), np.array([0]), np.array([1]))
        blocks = np.ones((1, 3, 3))
        def singular(*args):
            import warnings
            warnings.warn('singular', tangent.rank_warning)
        for solver in (singular, lambda *a: np.array([np.nan]), lambda *a: np.array([1.])):
            tangent.spsolve = solver
            self.assertIsNone(tangent.direction(blocks, np.ones(1)))

    def test_validation_and_missing_scipy(self):
        for tol in (0., -1., np.nan, np.inf):
            with self.assertRaises(ValueError):
                eq.solve_equilibrium([], [1], [1], [], tolerance=tol)
        with patch.object(eq, 'scipy', None):
            self.assertTrue(eq.solve_equilibrium([], [1], [1], [], method='AUTO').converged)
            with self.assertRaisesRegex(ValueError, 'Install SciPy'):
                eq.solve_equilibrium([], [1], [1], [], method='SCIPY')

    @unittest.skipIf(eq._spring_values_numba is None, 'Numba JIT unavailable')
    def test_energy_jit_failure_recovers_with_warning(self):
        broken = Mock()
        broken.compile.side_effect = core.numba.core.errors.TypingError('test compile error')
        with patch.object(eq, '_spring_values_numba', broken):
            with self.assertWarnsRegex(RuntimeWarning, 'using NumPy'):
                result = eq.solve_equilibrium([[0, 0, 0], [1, 0, 0]], [1], [1], analytic_forces())
        self.assertTrue(result.converged)
        broken.assert_not_called()
