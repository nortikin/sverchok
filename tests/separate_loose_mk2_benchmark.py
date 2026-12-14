# SPDX-License-Identifier: GPL-3.0-or-later
"""Run inside Blender: compare complete kernel calls, including reconstruction."""
import gc
import random
import numpy as np
from statistics import median
from time import perf_counter
import addon_utils
addon_utils.enable('sverchok', default_set=True)
from sverchok.utils.mesh.separate_loose_mesh import separate_loose_mesh
from sverchok.utils.mesh.separate_loose_mesh_mk2 import separate_mesh, separate_mesh_selected, separate_mesh_with_analysis, resolve_backend


def grid(n):
    v = [(x, y, 0) for y in range(n) for x in range(n)]
    p = [[i, i+1, i+n+1, i+n] for y in range(n-1) for x in range(n-1)
         for i in [y*n+x]]
    return v, [], p


def islands(n):
    v, p = [], []
    for k in range(n):
        i = len(v)
        v.extend([(k*2, 0, 0), (k*2+1, 0, 0), (k*2+1, 1, 0), (k*2, 1, 0)])
        p.append([i, i+1, i+2, i+3])
    return v, [], p


def mixed(n):
    v, e, p = [], [], []
    for k in range(n):
        i = len(v)
        v.extend([(k, j, 0) for j in range(6)])
        p.append([i, i+1, i+2])
        e.extend([[i+2, i+3], [i+3, i+4]])
    return v, e, p


def shuffled(mesh):
    v, e, p = mesh
    order = list(range(len(v)))
    random.Random(127).shuffle(order)
    mapping = [0]*len(v)
    for i, old in enumerate(order):
        mapping[old] = i
    return [v[i] for i in order], [[mapping[i] for i in row] for row in e], [
        [mapping[i] for i in row] for row in p]


def normalized(result):
    return tuple([part.tolist() if isinstance(part, np.ndarray) else
                  [list(v) if isinstance(v, tuple) else v for v in part]
                  for part in output] for output in result)


def timed(call):
    # Avoid unrelated cyclic garbage collection pauses in short timings.
    gc.collect()
    enabled = gc.isenabled()
    gc.disable()
    try:
        t = perf_counter()
        result = call()
        cold = (perf_counter()-t)*1000
        times = []
        for _ in range(7):
            t = perf_counter()
            call()
            times.append((perf_counter()-t)*1000)
        return result, cold, median(times)
    finally:
        if enabled:
            gc.enable()


def arrays(mesh):
    v, e, p = mesh
    return np.asarray(v), np.asarray(e, dtype=np.intp).reshape(-1, 2), np.asarray(p, dtype=np.intp)


print('SEPARATE_LOOSE_BENCHMARK case backend vertices edges polygons parts first_ms median_ms', flush=True)
for name, (v, e, p) in [('grid-small', grid(16)), ('grid-large', grid(160)),
                         ('islands', islands(1500)), ('mixed-isolated', mixed(2000)),
                         ('grid-large-array', arrays(grid(160))),
                         ('mixed-array', arrays(mixed(2000))),
                         ('shuffled-array', arrays(shuffled(mixed(2000))))]:
    reference = separate_mesh(v, e, p)
    if name in ('grid-small', 'grid-large', 'islands'):
        old, first, warm = timed(lambda: separate_loose_mesh(v, p))
        print(f'SEPARATE_LOOSE_BENCHMARK {name} MK1 {len(v)} {len(e)} {len(p)} {len(old[0])} {first:.3f} {warm:.3f}', flush=True)
    for backend in ('PYTHON', 'NUMPY', 'NUMBA'):
        if resolve_backend(backend) != backend:
            raise RuntimeError('Benchmark backend not available: ' + backend)
        result, first, warm = timed(lambda: separate_mesh(v, e, p, backend=backend))
        assert result == reference
        print(f'SEPARATE_LOOSE_BENCHMARK {name} {backend} {len(v)} {len(e)} {len(p)} {len(result[0])} {first:.3f} {warm:.3f}', flush=True)
        for mode, mask in [('geometry', (True, True, True, False, False, False)),
                           ('vertex-index', (False, False, False, True, False, False)),
                           ('count', (False,)*6)]:
            selected, first, warm = timed(lambda: separate_mesh_selected(
                v, e, p, backend=backend, outputs=mask))
            assert selected == (tuple(x if want else [] for x, want in zip(reference, mask)),
                                len(reference[0]))
            print(f'SEPARATE_LOOSE_BENCHMARK {name} {backend}-{mode} {len(v)} {len(e)} {len(p)} {len(reference[0])} {first:.3f} {warm:.3f}', flush=True)
        native, first, warm = timed(lambda: separate_mesh(
            v, e, p, backend=backend, numpy_output=True))
        assert normalized(native) == normalized(reference)
        print(f'SEPARATE_LOOSE_BENCHMARK {name} {backend}-native {len(v)} {len(e)} {len(p)} {len(reference[0])} {first:.3f} {warm:.3f}', flush=True)


# Scale tests focus on connectivity and geometry output without the
# quadratic MK1 path. Avoid holding several million Python coordinate rows.
for side in (512, 1024):
    n = side * side
    # Generate a dense regular grid directly as arrays.
    ids = np.arange(n, dtype=np.intp).reshape(side, side)
    p = np.stack((ids[:-1, :-1], ids[:-1, 1:], ids[1:, 1:],
                  ids[1:, :-1]), axis=-1).reshape(-1, 4)
    v = np.zeros((n, 3), dtype=np.float64)
    e = np.empty((0, 2), dtype=np.intp)
    print(f'SEPARATE_LOOSE_AUTO grid-{side}-array {resolve_backend("AUTO", v, e, p)}', flush=True)
    for backend in ('NUMPY', 'NUMBA', 'AUTO'):
        for mode, mask in [('count', (False,)*6),
                           ('native-geometry', (True, True, True, False, False, False))]:
            result, first, warm = timed(lambda: separate_mesh_selected(
                v, e, p, backend=backend, outputs=mask, numpy_output=True))
            data, count = result
            assert count == 1
            if mask[0]:
                assert data[0][0].shape == v.shape
                assert data[1][0].shape == (0, 2)
                assert np.array_equal(data[2][0], p)
                assert not np.shares_memory(data[0][0], v)
                assert not np.shares_memory(data[2][0], p)
            print(f'SEPARATE_LOOSE_BENCHMARK grid-{side}-array {backend}-{mode} {n} 0 {len(p)} {count} {first:.3f} {warm:.3f}', flush=True)
        data, first, warm = timed(lambda: separate_mesh_with_analysis(
            v, e, p, backend=backend, outputs=(False,)*6,
            numpy_output=True, component_ids=True))
        assert data[1] == 1 and data[2].shape == (n,) and not data[2].any()
        print(f'SEPARATE_LOOSE_BENCHMARK grid-{side}-array {backend}-component-id {n} 0 {len(p)} 1 {first:.3f} {warm:.3f}', flush=True)


# Shared-edge connectivity is a different graph from vertex connectivity.
# Use a regular grid and a fan of triangles which meet only at vertex zero.
for name, (v, e, p) in [
        ('edge-grid', arrays(grid(160))),
        ('edge-point-contact', (np.zeros((6001, 3)), np.empty((0, 2), dtype=np.intp),
                               np.array([[0, 2*i+1, 2*i+2] for i in range(3000)], dtype=np.intp)))]:
    expected = 1 if name == 'edge-grid' else 3000
    for backend in ('PYTHON', 'NUMPY', 'NUMBA'):
        for mode, mask, ids in [('count', (False,)*6, False),
                                ('component-id', (False,)*6, True),
                                ('native', (True,)*6, True)]:
            data, first, warm = timed(lambda: separate_mesh_with_analysis(
                v, e, p, backend=backend, outputs=mask, numpy_output=True,
                connectivity='EDGE', component_ids=ids))
            assert data[1] == expected
            if ids:
                assert data[2][0] == (0 if expected == 1 else -2)
            print(f'SEPARATE_LOOSE_BENCHMARK {name} {backend}-{mode} {len(v)} {len(e)} {len(p)} {expected} {first:.3f} {warm:.3f}', flush=True)
