# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual benchmark in Blender. Timings are observations, never CI assertions.

Enable Sverchok first. Set NUMBA_CACHE_DIR to a new temporary directory before
starting Blender to measure a cold first JIT call rather than cache loading.
"""
import json
import platform
import statistics
from time import perf_counter

import bpy
import numpy as np
from sverchok.dependencies import numba, scipy
from sverchok.utils.pulga_physics_modular_core import PulgaSystem, SvSpringsForce, SvPinForce, SvWorldForceMk2
from sverchok.utils.pulga_equilibrium import solve_equilibrium


def lattice(n):
    vertices = np.array([(8*x/(n-1)-4, 8*y/(n-1)-4, 0.) for y in range(n) for x in range(n)])
    edges = [(y*n+x, y*n+x+1) for y in range(n) for x in range(n-1)]
    edges += [(y*n+x, (y+1)*n+x) for y in range(n-1) for x in range(n)]
    pins = [0, n-1, n*(n-1), n*n-1]
    return vertices, edges, pins


def forces(edges, pins, jit, stiffness, load):
    return [SvSpringsForce(edges, [stiffness], [0.], [0.], False, jit),
            SvWorldForceMk2([[0., 0., -load]], [1.], False),
            SvPinForce(pins, ['XYZ'], [], False)]


def benchmark():
    print(json.dumps(dict(blender=bpy.app.version_string, python=platform.python_version(),
                          numpy=np.__version__, scipy=getattr(scipy, '__version__', None),
                          numba=getattr(numba, '__version__', None), platform=platform.platform(),
                          processor=platform.processor())))
    reference = {}
    for n in (16, 32):
        vertices, edges, pins = lattice(n)
        for jit in (False, True):
            if jit and (numba is None or numba.config.DISABLE_JIT):
                continue
            timings = []
            for run in range(6):
                start = perf_counter()
                ps = PulgaSystem((vertices, [200], [1.], [[0., 0., 0.]], [.02], [1.],
                                  forces(edges, pins, jit, .08, .001)), jit)
                ps.setup_forces()
                for _ in range(200):
                    ps.iterate()
                timings.append(perf_counter() - start)
                if not jit:
                    reference[n] = ps.verts.copy()
                else:
                    np.testing.assert_allclose(ps.verts, reference[n], atol=2e-11, rtol=2e-11)
            print(json.dumps(dict(kind='dynamic', vertices=n*n, springs=len(edges), iterations=200,
                                  jit=jit, first_s=timings[0], repeated_s=timings[1:],
                                  median_s=statistics.median(timings[1:]))))
    for n in (7, 15):
        vertices, edges, pins = lattice(n)
        reference_result = None
        for method in (('NUMPY', 'SCIPY', 'AUTO') if scipy is not None else ('NUMPY', 'AUTO')):
            for jit in (False, True):
                if jit and (numba is None or numba.config.DISABLE_JIT):
                    continue
                timings = []
                for run in range(4):
                    start = perf_counter()
                    result = solve_equilibrium(vertices, [1.], [1.], forces(edges, pins, jit, 15., .12),
                                               tolerance=1e-6, max_iterations=3000, method=method, use_numba=jit)
                    timings.append(perf_counter() - start)
                    assert result.converged, result.status
                if reference_result is None:
                    reference_result = result
                # Absolute force tolerance is identical; positions can differ by
                # accumulated condition-number effects on a shallow spring net.
                difference = float(np.max(np.abs(result.vertices-reference_result.vertices)))
                print(json.dumps(dict(kind='equilibrium', vertices=n*n, springs=len(edges), method=method,
                                      jit=jit, tolerance=1e-6, residual=result.residual,
                                      converged=result.converged, iterations=result.iterations,
                                      max_position_difference=difference, first_s=timings[0],
                                      repeated_s=timings[1:], median_s=statistics.median(timings[1:]))))


if __name__ == '__main__':
    benchmark()
