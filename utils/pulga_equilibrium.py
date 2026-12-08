# SPDX-License-Identifier: GPL3

from copy import copy
from math import sqrt
from types import SimpleNamespace
from typing import NamedTuple
import warnings

import numpy as np

from sverchok.dependencies import numba, scipy
from sverchok.utils.pulga_physics_modular_core import (
    SvPinForce, SvSpringsForce, SvWorldForce, SvWorldForceMk2, numpy_fit_long_repeat,
    _compile_numba,
)


class EquilibriumResult(NamedTuple):
    vertices: np.ndarray
    reactions: np.ndarray
    residual: float
    converged: bool
    iterations: int
    status: str


def _spring_values(verts, first, second, rest, stiffness, limits, tangent):
    """Return energy, its gradient by edge, and axial tangent blocks."""
    delta = verts[first] - verts[second]
    length = np.sqrt(np.sum(delta * delta, axis=1))
    extension = length - rest
    limited = np.minimum(np.abs(extension), limits)
    tension = stiffness * np.copysign(limited, extension)
    direction = delta / np.where(length == 0, 1, length)[:, None]
    energy = np.sum(stiffness * limited * (np.abs(extension) - .5 * limited))
    if np.any((length == 0) & (tension != 0)):
        energy = np.inf
    blocks = None
    if tangent:
        axial = stiffness * (np.abs(extension) <= limits)
        diagonal = tension / np.where(length == 0, 1, length)
        diagonal[length == 0] = axial[length == 0]
        blocks = diagonal[:, None, None] * np.eye(3)
        blocks += (axial - diagonal)[:, None, None] * (
            direction[:, :, None] * direction[:, None, :])
    return energy, tension[:, None] * direction, blocks


def _spring_values_loop(verts, first, second, rest, stiffness, limits, tangent):
    count = len(first)
    gradient = np.empty((count, 3))
    blocks = np.empty((count if tangent else 0, 3, 3))
    direction = np.empty(3)
    energy = 0.
    for i in range(count):
        x = verts[first[i], 0] - verts[second[i], 0]
        y = verts[first[i], 1] - verts[second[i], 1]
        z = verts[first[i], 2] - verts[second[i], 2]
        length = sqrt(x*x + y*y + z*z)
        extension = length - rest[i]
        limited = min(abs(extension), limits[i])
        tension = stiffness[i] * (limited if extension >= 0 else -limited)
        energy += stiffness[i] * limited * (abs(extension) - .5 * limited)
        if length == 0 and tension != 0:
            energy = np.inf
        denominator = length if length else 1.
        direction[0], direction[1], direction[2] = x/denominator, y/denominator, z/denominator
        for axis in range(3):
            gradient[i, axis] = tension * direction[axis]
        if tangent:
            axial = stiffness[i] if abs(extension) <= limits[i] else 0.
            diagonal = tension / length if length else axial
            for axis in range(3):
                for other in range(3):
                    blocks[i, axis, other] = (
                        (axial - diagonal) * direction[axis] * direction[other]
                        + (diagonal if axis == other else 0.))
    return energy, gradient, blocks


_spring_values_numba = None
if numba is not None and not numba.config.DISABLE_JIT:
    _spring_values_numba = numba.njit(cache=True)(_spring_values_loop)


def _per_edge(value, count, label):
    values = np.asarray(value, dtype=float)
    if values.ndim != 1 or values.size not in (1, count) or not np.all(np.isfinite(values)):
        raise ValueError(f"{label} needs one finite value or one per spring")
    return np.broadcast_to(values, (count,)).copy()


def _prepare(vertices, radii, density, forces):
    reference = np.array(vertices, dtype=float, copy=True)
    if not reference.size:
        reference = np.empty((0, 3))
    if reference.ndim != 2 or reference.shape[1] != 3 or not np.isfinite(reference).all():
        raise ValueError("Expected finite XYZ vertices")
    n = len(reference)
    properties = [np.asarray(v, dtype=float) for v in (radii, density)]
    if any(v.ndim != 1 or not len(v) or np.any(~np.isfinite(v)) or np.any(v < 0)
           for v in properties):
        raise ValueError("Radius and density must be finite and non-negative")
    radii, density = numpy_fit_long_repeat(properties, n)
    load = np.zeros_like(reference)
    mass = density * radii**3
    fixed = np.zeros_like(reference, dtype=bool)
    positions = reference.copy()
    groups = []
    for force in forces:
        if isinstance(force, SvWorldForceMk2):
            load += force.load_for(n, mass)
        elif isinstance(force, SvWorldForce):
            # Reuse the legacy load law without changing a shared force object.
            legacy = copy(force)
            state = SimpleNamespace(v_len=n, size_change=False, mass=mass, force_resultant=load)
            legacy.setup(state)
            legacy.add(state)
        elif isinstance(force, SvPinForce):
            pins = np.asarray(force.pins)
            if pins.dtype == np.int32 and len(pins) == n:
                pins = pins == 1
            if pins.size == 0:
                continue
            if pins.ndim != 1 or pins.dtype.kind not in "biu":
                raise ValueError("Pins must be a list of indices or a boolean mask")
            pins = np.arange(n)[pins]
            axes = np.asarray(force.pin_type)
            selected = np.ix_(pins, axes)
            fixed[selected] = True
            if force.use_pins_goal:
                goals = np.broadcast_to(force.pins_goal_pos, (len(pins), 3))
                positions[selected] = goals[:, axes]
        elif isinstance(force, SvSpringsForce):
            edges = np.asarray(force.springs)
            if not edges.size:
                continue
            if edges.ndim != 2 or edges.shape[1] != 2 or edges.dtype.kind not in "iu":
                raise ValueError("Springs must be pairs of vertex indices")
            edges = np.arange(n)[edges]
            if np.any(edges[:, 0] == edges[:, 1]):
                raise ValueError("A spring must connect two different vertices")
            count = len(edges)
            if force.use_fix_len or force.fixed_len[0] > 0:
                rest = _per_edge(force.fixed_len, count, "Rest Length")
            else:
                rest = np.linalg.norm(reference[edges[:, 0]] - reference[edges[:, 1]], axis=1)
            stiffness = _per_edge(force.spring_k, count, "Stiffness")
            clamp = _per_edge(force.clamp, count, "Clamp")
            if np.any(rest < 0) or np.any(stiffness < 0) or np.any(clamp < 0):
                raise ValueError("Rest Length, Stiffness and Clamp must be non-negative")
            limits = rest * clamp if np.any(clamp > 0) else np.full(count, np.inf)
            groups.append((edges, rest, stiffness, limits))
        else:
            raise ValueError(f"Unsupported equilibrium force: {type(force).__name__}")
    if not np.isfinite(positions).all() or not np.isfinite(load).all():
        raise ValueError("Pin goals and loads must be finite")
    if not groups:
        groups.append((np.empty((0, 2), dtype=np.intp), *(np.empty(0) for _ in range(3))))
    edges, rest, stiffness, limits = map(np.concatenate, zip(*groups))
    return positions, fixed, load, (edges[:, 0].copy(), edges[:, 1].copy(), rest, stiffness, limits)


# Keep automatic sparse factorization to medium systems. Explicit Newton
# can still be selected for larger problems.
_AUTO_NEWTON_MAX_FREE_DOFS = 20_000


class _SparseTangent:
    def __init__(self, count, free, first, second):
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import MatrixRankWarning, spsolve
        self.coo_matrix, self.spsolve, self.rank_warning = coo_matrix, spsolve, MatrixRankWarning
        indices = np.full(count * 3, -1, dtype=np.intp)
        indices[free] = np.arange(len(free))
        a, b = (indices.reshape(count, 3)[endpoint] for endpoint in (first, second))
        shape = (len(first), 3, 3)
        rows = np.concatenate([np.broadcast_to(i[:, :, None], shape).ravel() for i in (a, b, a, b)])
        cols = np.concatenate([np.broadcast_to(i[:, None, :], shape).ravel() for i in (a, b, b, a)])
        self.keep = (rows >= 0) & (cols >= 0)
        self.rows, self.cols = rows[self.keep], cols[self.keep]
        self.size = len(free)

    def direction(self, blocks, gradient):
        if not np.isfinite(blocks).all() or not np.isfinite(gradient).all():
            return None
        data = np.concatenate((blocks.ravel(), blocks.ravel(), -blocks.ravel(), -blocks.ravel()))
        matrix = self.coo_matrix((data[self.keep], (self.rows, self.cols)),
                                 shape=(self.size, self.size)).tocsc()
        # A numerically empty column makes the tangent singular. Assembly
        # stores the zeros of each 3-by-3 block unless we remove them here.
        matrix.eliminate_zeros()
        if np.any(np.diff(matrix.indptr) == 0):
            return None
        with warnings.catch_warnings():
            warnings.simplefilter("error", self.rank_warning)
            try:
                step = self.spsolve(matrix, -gradient)
            except (self.rank_warning, RuntimeError):
                return None
        return step if np.isfinite(step).all() and np.dot(step, gradient) < 0 else None


def _lbfgs_direction(gradient, history, stiffness_scale):
    direction = gradient.copy()
    alphas = []
    for step, change, inverse in reversed(history):
        alpha = inverse * np.dot(step, direction)
        alphas.append(alpha)
        direction -= alpha * change
    scale = 1. / stiffness_scale
    if history:
        step, change, _ = history[-1]
        scale = np.dot(step, change) / np.dot(change, change)
    direction *= scale
    for (step, change, inverse), alpha in zip(history, reversed(alphas)):
        direction += (alpha - inverse * np.dot(change, direction)) * step
    return -direction


def solve_equilibrium(vertices, radii, density, forces, tolerance=1e-6,
                      max_iterations=2000, method="NUMPY", use_numba=True):
    """Find equilibrium with an absolute force tolerance on free components."""
    if not np.isfinite(tolerance) or tolerance <= 0 or max_iterations < 1:
        raise ValueError("Tolerance and maximum iterations must be positive")
    if method not in ("AUTO", "NUMPY", "SCIPY"):
        raise ValueError(f"Unknown equilibrium method: {method}")
    if method == "SCIPY" and scipy is None:
        raise ValueError("Install SciPy or use the NumPy method")

    positions, fixed, load, springs = _prepare(vertices, radii, density, forces)
    first, second, _, stiffness, _ = springs
    free = np.flatnonzero(~fixed.ravel())
    tangent = _SparseTangent(len(positions), free, first, second) if method == "SCIPY" and free.size else None
    spring_values = _spring_values
    if use_numba and _spring_values_numba is not None:
        if _compile_numba(_spring_values_numba, (positions, *springs, False)):
            spring_values = _spring_values_numba

    def evaluate(trial, with_tangent=False):
        spring_energy, gradient_edges, blocks = spring_values(trial, *springs, with_tangent)
        gradient = -load.copy()
        for axis in range(3):
            values = gradient_edges[:, axis]
            gradient[:, axis] += (
                np.bincount(first, weights=values, minlength=len(trial))
                - np.bincount(second, weights=values, minlength=len(trial)))
        return spring_energy - np.sum(load * trial), gradient, blocks

    energy, gradient, blocks = evaluate(positions, tangent is not None)
    if not np.isfinite(energy):
        raise ValueError("Non-finite spring energy or a loaded spring with coincident endpoints")
    history = []
    stiffness_scale = max(float(np.max(stiffness, initial=0.)), np.finfo(float).tiny)
    status = "Maximum iterations reached"
    if not np.any(stiffness > 0) and np.any(np.abs(load.ravel()[free]) > tolerance):
        status = "Unbalanced load with no active springs"
        max_iterations = 0
    # Auto compares the residual at two checkpoints 50 steps apart.
    auto_window = 50
    auto = (method == "AUTO" and scipy is not None
            and 0 < free.size <= _AUTO_NEWTON_MAX_FREE_DOFS)
    first_checkpoint = np.inf
    newton_best = np.inf
    newton_stalls = 0
    for iteration in range(max_iterations + 1):
        gradient_free = gradient.ravel()[free]
        residual = float(np.max(np.abs(gradient_free), initial=0.))
        if not np.isfinite(residual):
            status = "Non-finite residual"
            break
        if residual <= tolerance:
            status = "Converged"
            break
        if iteration == max_iterations:
            break

        if auto and iteration == auto_window:
            first_checkpoint = residual
        elif auto and iteration == 2 * auto_window:
            if residual > 8 * tolerance and residual * 4 > first_checkpoint:
                tangent = _SparseTangent(len(positions), free, first, second)
                _, _, blocks = spring_values(positions, *springs, True)
                newton_best = residual
        elif auto and tangent is not None:
            if residual < 0.5 * newton_best:
                newton_best = residual
                newton_stalls = 0
            else:
                newton_stalls += 1
                if newton_stalls == 3:
                    tangent = None

        direction = tangent.direction(blocks, gradient_free) if tangent is not None else None
        accepted = False
        for use_newton in (True, False):
            if use_newton:
                if direction is None:
                    continue
            else:
                if auto:
                    tangent = None
                direction = _lbfgs_direction(gradient_free, history, stiffness_scale)
            slope = np.dot(gradient_free, direction)
            if not np.isfinite(slope) or slope >= 0:
                continue
            step_size = 1.
            for _ in range(36):
                trial = positions.copy()
                trial.ravel()[free] += step_size * direction
                next_energy, next_gradient, _ = evaluate(trial)
                if np.isfinite(next_energy) and next_energy <= energy + 1e-4 * step_size * slope:
                    accepted = True
                    break
                step_size *= .5
            if accepted:
                break
        if not accepted:
            status = "Line search stalled"
            break
        step = step_size * direction
        change = next_gradient.ravel()[free] - gradient_free
        curvature = np.dot(step, change)
        if np.isfinite(curvature) and curvature > np.finfo(float).tiny:
            history.append((step, change, 1. / curvature))
            if len(history) > 10:
                history.pop(0)
        positions, energy, gradient = trial, next_energy, next_gradient
        if tangent is not None:
            _, _, blocks = spring_values(positions, *springs, True)

    reactions = np.where(fixed, gradient, 0.)[np.any(fixed, axis=1)]
    return EquilibriumResult(positions, reactions, residual, status == "Converged", iteration, status)
