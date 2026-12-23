# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare Sverchok's NumPy Bisect against BMesh in Blender.

Designed to run *directly* from Blender's Python Console (Shift+F4):

    import runpy
    bench = runpy.run_path('/path/to/sverchok/tests/benchmark_mesh_bisect_matrix.py')
    bench['run']()

A larger scaling test, up to ~100,000 quad faces:

    bench['run'](sizes=(40, 80, 128), shapes=('quads', 'triangles'),
                 modes=('positive',), runs=5)

You may also save this script under sverchok/tests/ and run it using
    blender -b --python tests/benchmark_mesh_bisect_matrix.py

Input geometry generation, geometric diagnostics, and CSV writes are outside
timings. The measured calls include mesh preparation, the BMesh work copy,
cutting and Python list output conversion, like the MK2 node. They do not
include node-tree evaluation.
No external packages other than NumPy/Blender; no changes to Sverchok.
"""
from __future__ import annotations

from collections import defaultdict, deque
import csv
import importlib
from itertools import product
import math
from pathlib import Path
import statistics
import sys
import time

import numpy as np

# Exactly the same plane and default tolerance as the original Bisect benchmark.
PLANE_POINT = (0.07, 0.02, 0.0)
PLANE_NORMAL = (0.3, 0.4, 1.0)
DEFAULT_MODES = ('both', 'positive', 'negative', 'positive-fill')
DEFAULT_SHAPES = ('quads', 'triangles', 'ngons', 'irregular')
COLUMNS = (
    'shape', 'size', 'input_vertices', 'input_faces', 'mode',
    'bmesh_ms', 'numpy_ms', 'numpy_over_bmesh',
    'bmesh_min_ms', 'numpy_min_ms',
    'bmesh_vertices', 'bmesh_edges', 'bmesh_faces',
    'numpy_vertices', 'numpy_edges', 'numpy_faces',
    'geometry_check', 'bmesh_error', 'numpy_error',
)


def _get_core(repo):
    if repo is not None:
        choices = [Path(repo).expanduser().resolve()]
    else:
        choices = [Path(__file__).resolve().parent.parent,
                   Path.cwd()]
    for root in choices:
        core = root / 'utils' / 'mesh' / 'mesh_bisect_numpy.py'
        if core.is_file():
            core_dir = str(core.parent)
            if core_dir not in sys.path:
                sys.path.insert(0, core_dir)
            # Reload the latest kernel and avoid an old module from another checkout.
            old_module = sys.modules.get('mesh_bisect_numpy')
            if old_module is not None and Path(old_module.__file__).resolve() != core.resolve():
                del sys.modules['mesh_bisect_numpy']
                old_module = None
            module = (importlib.reload(old_module) if old_module is not None
                      else importlib.import_module('mesh_bisect_numpy'))
            return root, module.bisect_mesh
    raise FileNotFoundError(
        'Cannot find utils/mesh/mesh_bisect_numpy.py. '
        "Call run(repo='/path/to/sverchok')."
    )


def _from_bmesh(bm):
    bm.verts.index_update()
    verts = np.asarray([tuple(v.co) for v in bm.verts], dtype=np.float64)
    faces = [[v.index for v in face.verts] for face in bm.faces]
    bm.free()
    return verts, faces


def _cube_quads(cuts):
    import bmesh
    bm = bmesh.new()
    try:
        bmesh.ops.create_cube(bm, size=2)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=int(cuts),
                                  use_grid_fill=True)
        return _from_bmesh(bm)
    except BaseException:
        bm.free()
        raise


def _ngon_prisms(cuts, sides=8):
    """Independent closed regular prisms: many real n-gons + side quads.

    Aim for roughly as many faces as a cube subdivided with the same cuts.
    Faces are non-overlapping and oriented consistently.
    """
    target = 6 * (int(cuts) + 1)**2
    count = max(1, round(math.sqrt(target / (sides + 2))))
    vertices = []
    faces = []
    for y in range(count):
        for x in range(count):
            cx = 2.4 * (x - (count - 1) / 2) / max(count, 1)
            cy = 2.4 * (y - (count - 1) / 2) / max(count, 1)
            radius = 0.40 * 2.4 / max(count, 1)
            base = len(vertices)
            for z in (-0.75, 0.75):
                for j in range(sides):
                    angle = 2 * math.pi * j / sides
                    vertices.append((cx + radius * math.cos(angle),
                                     cy + radius * math.sin(angle), z))
            faces.append([base + i for i in range(sides - 1, -1, -1)])
            faces.append([base + sides + i for i in range(sides)])
            for i in range(sides):
                j = (i + 1) % sides
                faces.append([base + i, base + j,
                              base + sides + j, base + sides + i])
    return np.asarray(vertices, dtype=np.float64), faces, count * count


def _geometry(shape, size):
    """Create geometry once, never during a timed operation."""
    if shape == 'ngons':
        return _ngon_prisms(size)
    vertices, faces = _cube_quads(size)
    if shape == 'triangles':
        tris = []
        for face in faces:
            if len(face) == 3:
                tris.append(face)
            else:
                for k in range(1, len(face) - 1):
                    tris.append([face[0], face[k], face[k + 1]])
        return vertices, tris, 0
    if shape == 'irregular':
        # Smooth non-planar perturbation of cube-grid vertices; deterministic.
        v = vertices.copy()
        v[:, 2] += 0.055 * np.sin(7 * v[:, 0] + 3 * v[:, 1]) * np.cos(4 * v[:, 1])
        v[:, 0] += 0.030 * np.sin(5 * v[:, 1] + 2 * v[:, 2])
        return v, faces, 0
    if shape == 'quads':
        return vertices, faces, 0
    raise ValueError(f'Unknown geometry: {shape!r}')


def _options(mode):
    return {
        'both': (False, False, False),
        'positive': (True, False, False),
        'negative': (False, True, False),
        'positive-fill': (True, False, True),
        'negative-fill': (False, True, True),
    }[mode]


def _prepare_bmesh(vertices, faces):
    """Build the immutable input, mirroring bmesh_from_pydata."""
    import bmesh
    source = bmesh.new()
    try:
        coordinates = vertices.tolist() if isinstance(vertices, np.ndarray) else vertices
        for co in coordinates:
            source.verts.new(co)
        source.verts.index_update()
        source.verts.ensure_lookup_table()
        for face in faces:
            source.faces.new(tuple(source.verts[int(i)] for i in face))
        source.faces.index_update()
        return source
    except BaseException:
        source.free()
        raise


def _bisect_prepared_bmesh(source, options, threshold, point, normal):
    """Clip a disposable copy using the same operation as the legacy helper."""
    import bmesh
    from mathutils import Vector
    inner, outer, fill = options
    work = source.copy()
    try:
        pp, pno = Vector(point), Vector(normal)
        work.normal_update()
        all_geometry = work.verts[:] + work.edges[:] + work.faces[:]
        res = bmesh.ops.bisect_plane(
            work, geom=all_geometry, dist=threshold,
            plane_co=pp, plane_no=pno, use_snap_center=False,
            clear_inner=inner, clear_outer=outer,
        )
        if fill:
            cut_edges = [e for e in res['geom_cut']
                         if isinstance(e, bmesh.types.BMEdge)]
            prepared = bmesh.ops.edgenet_prepare(work, edges=cut_edges)
            bmesh.ops.triangle_fill(
                work, edges=prepared['edges'], use_beauty=True,
                use_dissolve=True, normal=pno,
            )
        work.verts.index_update()
        work.edges.index_update()
        work.faces.index_update()
        vertices_out = [list(v.co) for v in work.verts]
        edges_out = [[v.index for v in e.verts] for e in work.edges]
        faces_out = [[v.index for v in f.verts] for f in work.faces]
        return vertices_out, edges_out, faces_out
    finally:
        work.free()


def _bmesh_bisect(vertices, faces, options, threshold):
    source = _prepare_bmesh(vertices, faces)
    try:
        return _bisect_prepared_bmesh(source, options, threshold, PLANE_POINT, PLANE_NORMAL)
    finally:
        source.free()


def _numpy_bisect(vertices, faces, options, threshold, bisect_mesh):
    inner, outer, fill = options
    result = bisect_mesh(
        vertices, faces, PLANE_POINT, PLANE_NORMAL,
        clear_inner=inner, clear_outer=outer, fill=fill, threshold=threshold,
    )
    # The nodes default to list output. Keep that conversion inside timing.
    return result.vertices.tolist(), result.edges.tolist(), result.faces


def _face_area_sum(vertices, faces):
    """Vectorize polygon areas by face degree, outside the timed section."""
    if not faces:
        return 0.0
    points = np.asarray(vertices, dtype=np.float64)
    groups = defaultdict(list)
    for face in faces:
        if len(face) >= 3:
            groups[len(face)].append(face)
    area = 0.0
    for count, group in groups.items():
        for begin in range(0, len(group), 4096):
            rows = np.asarray(group[begin:begin + 4096], dtype=np.int64)
            p = points[rows]
            normal = np.cross(p, np.roll(p, -1, axis=1)).sum(axis=1)
            area += float(np.linalg.norm(normal, axis=1).sum()) * 0.5
    return area


def _points_approx_equal(a, b, step=1e-4):
    """One-to-one coordinate matching by Euclidean distance, not rounding.

    Vertex order may differ between the algorithms, and Blender uses float32.
    The common case uses a vectorized lexicographic match. If near-identical
    coordinates change sort order, a spatial hash and augmenting paths find an
    actual one-to-one correspondence within ``step`` (no SciPy dependency).
    This verification is performed outside the timed benchmark.
    """
    a = np.asarray(a, dtype=np.float64).reshape(-1, 3)
    b = np.asarray(b, dtype=np.float64).reshape(-1, 3)
    if len(a) != len(b):
        return False
    if not len(a):
        return True
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        return False
    if np.any(np.abs(a.min(axis=0) - b.min(axis=0)) > step):
        return False
    if np.any(np.abs(a.max(axis=0) - b.max(axis=0)) > step):
        return False
    tol2 = step * step
    aa = a[np.lexsort((a[:, 2], a[:, 1], a[:, 0]))]
    bb = b[np.lexsort((b[:, 2], b[:, 1], b[:, 0]))]
    if np.all(np.einsum('ij,ij->i', aa - bb, aa - bb) <= tol2):
        return True

    # The sorted fast path can fail near nearly identical coordinates. Hash
    # into cubic cells of width=step and search the 27 neighboring cells.
    cell_b = np.floor(b / step).astype(np.int64)
    buckets = defaultdict(list)
    for j, cell in enumerate(cell_b):
        buckets[tuple(cell)].append(j)
    cells_a = np.floor(a / step).astype(np.int64)
    offsets = tuple(product((-1, 0, 1), repeat=3))
    candidate_cache = {}

    def candidates(i):
        if i not in candidate_cache:
            x, y, z = cells_a[i]
            possible = []
            for dx, dy, dz in offsets:
                for j in buckets.get((x + dx, y + dy, z + dz), ()):
                    delta = a[i] - b[j]
                    d2 = float(np.dot(delta, delta))
                    if d2 <= tol2:
                        possible.append((d2, j))
            candidate_cache[i] = [j for _, j in sorted(possible)]
        return candidate_cache[i]

    # Exact bipartite matching avoids false negatives from greedy assignment
    # when two nearby points both have multiple possible correspondences.
    right_owner = [-1] * len(b)
    left_target = [-1] * len(a)
    for start in range(len(a)):
        if left_target[start] >= 0:
            continue
        queue = deque([start])
        seen_left = {start}
        parent_right = {}
        found = -1
        while queue and found < 0:
            i = queue.popleft()
            for j in candidates(i):
                if j in parent_right:
                    continue
                parent_right[j] = i
                if right_owner[j] < 0:
                    found = j
                    break
                other = right_owner[j]
                if other not in seen_left:
                    seen_left.add(other)
                    queue.append(other)
        if found < 0:
            return False
        j = found
        while j >= 0:
            i = parent_right[j]
            prev = left_target[i]
            left_target[i] = j
            right_owner[j] = i
            j = prev
    return True


def _verify(b, n, fill):
    if b is None or n is None:
        return 'ERROR'
    va, ea, fa = b
    vb, eb, fb = n
    if not _points_approx_equal(va, vb):
        return 'VERTEX_DIFF'
    area_a = _face_area_sum(va, fa)
    area_b = _face_area_sum(vb, fb)
    if not math.isclose(area_a, area_b, rel_tol=2e-4, abs_tol=1e-4):
        return 'AREA_DIFF'
    if (len(va), len(ea), len(fa)) != (len(vb), len(eb), len(fb)):
        return 'TOPOLOGY_DIFF' if not fill else 'CAP_TOPOLOGY_DIFF'
    return 'BASIC_OK'


def _timed_once(func):
    start = time.perf_counter_ns()
    result = func()
    elapsed_ms = (time.perf_counter_ns() - start) / 1e6
    return elapsed_ms, result


def _fmt(value):
    return f'{value:8.3f}' if isinstance(value, float) else f'{"--":>8}'


def run(*, repo=None, sizes=(4, 20, 40), shapes=DEFAULT_SHAPES,
        modes=DEFAULT_MODES, runs=5, threshold=1e-5,
        csv_path=None, max_ngon_fill_prisms=4096):
    """Run a reproducible timing matrix inside Blender.

    sizes: BMesh cube subdivisions; e.g., size=128 ~100k quad faces.
    shapes: quads / triangles / ngons / irregular.
    modes: both / positive / negative / positive-fill / negative-fill.
    runs: measured repetitions for each engine after one warm-up per case.
    max_ngon_fill_prisms: limit for intentionally large many-cap cases.
    csv_path: defaults to ~/bisect_numpy_benchmark.csv; set False to disable.

    Returns a list of CSV row dictionaries for further inspection.
    """
    root, bisect_mesh = _get_core(repo)
    sizes = tuple(int(s) for s in sizes)
    shapes = tuple(shapes)
    modes = tuple(modes)
    if not sizes or any(s < 0 for s in sizes) or not shapes or not modes:
        raise ValueError('sizes must be nonempty and >=0; shapes/modes cannot be empty')
    if int(runs) < 1:
        raise ValueError('runs must be at least one')
    for mode in modes:
        _options(mode)
    for shape in shapes:
        if shape not in DEFAULT_SHAPES:
            raise ValueError(f'Unsupported shape: {shape}')

    if csv_path is None:
        csv_path = Path.home() / 'bisect_numpy_benchmark.csv'
    elif csv_path is not False:
        csv_path = Path(csv_path).expanduser()
    print('\nBisect BMesh vs NumPy | kernel + mesh construction + output conversion')
    print('Repo:', root)
    print('Sizes:', sizes, '| Shapes:', ', '.join(shapes), '| Modes:', ', '.join(modes))
    print(f'{runs} measured runs after warm-up; threshold={threshold:g}')
    print('Coordinate check uses one-to-one Euclidean matching (1e-4), outside timings; not a topology proof.')
    print('Status CAP_TOPOLOGY_DIFF can be expected: BMesh triangulates caps, NumPy preserves n-gons.')
    print('-' * 116)
    print(f'{"Shape":<11} {"Size":>5} {"Faces in":>9} {"Mode":<14} {"BMesh ms":>10} {"NumPy ms":>10} {"N/B":>7}  {"Geometry":<22}')
    print('-' * 116)

    rows = []
    writer = None
    stream = None
    if csv_path is not False:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        stream = csv_path.open('w', encoding='utf-8', newline='')
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        stream.flush()
    try:
        for size in sizes:
            for shape in shapes:
                try:
                    vertices, faces, n_prisms = _geometry(shape, size)
                except Exception as error:
                    print(f'{shape:<11} {size:5d} geometry generation failed: {error}')
                    continue
                for mode in modes:
                    if 'fill' in mode and shape == 'ngons' and n_prisms > max_ngon_fill_prisms:
                        skip = {key: None for key in COLUMNS}
                        skip.update(shape=shape, size=size, input_vertices=len(vertices),
                                    input_faces=len(faces), mode=mode,
                                    geometry_check='SKIP_MANY_CAP_LOOPS')
                        rows.append(skip)
                        if writer:
                            writer.writerow(skip)
                            stream.flush()
                        print(f'{shape:<11} {size:5d} {len(faces):9d} {mode:<14} {"--":>10} {"--":>10} {"--":>7}  SKIP (many cap loops)')
                        continue
                    options = _options(mode)
                    runners = {
                        'BMesh': lambda: _bmesh_bisect(vertices, faces, options, threshold),
                        'NumPy': lambda: _numpy_bisect(vertices, faces, options, threshold, bisect_mesh),
                    }
                    errors = {'BMesh': '', 'NumPy': ''}
                    results = {'BMesh': None, 'NumPy': None}
                    elapsed = {'BMesh': [], 'NumPy': []}
                    # Warm both, including first use of their internal data structures.
                    for name in ('BMesh', 'NumPy'):
                        try:
                            results[name] = runners[name]()
                        except Exception as exc:
                            errors[name] = f'{type(exc).__name__}: {exc}'
                    # Interleave and reverse order to reduce thermal/caching bias.
                    for i in range(int(runs)):
                        names = ('BMesh', 'NumPy') if i % 2 == 0 else ('NumPy', 'BMesh')
                        for name in names:
                            if errors[name]:
                                continue
                            try:
                                duration, results[name] = _timed_once(runners[name])
                                elapsed[name].append(duration)
                            except Exception as exc:
                                errors[name] = f'{type(exc).__name__}: {exc}'
                                elapsed[name] = []
                    bm = statistics.median(elapsed['BMesh']) if elapsed['BMesh'] else None
                    npms = statistics.median(elapsed['NumPy']) if elapsed['NumPy'] else None
                    ratio = npms / bm if bm and npms is not None else None
                    geometry_check = _verify(results['BMesh'], results['NumPy'], options[2]) if not any(errors.values()) else 'ERROR'
                    row = {
                        'shape': shape, 'size': size,
                        'input_vertices': len(vertices), 'input_faces': len(faces),
                        'mode': mode, 'bmesh_ms': bm, 'numpy_ms': npms,
                        'numpy_over_bmesh': ratio,
                        'bmesh_min_ms': min(elapsed['BMesh']) if elapsed['BMesh'] else None,
                        'numpy_min_ms': min(elapsed['NumPy']) if elapsed['NumPy'] else None,
                        'bmesh_vertices': len(results['BMesh'][0]) if results['BMesh'] else None,
                        'bmesh_edges': len(results['BMesh'][1]) if results['BMesh'] else None,
                        'bmesh_faces': len(results['BMesh'][2]) if results['BMesh'] else None,
                        'numpy_vertices': len(results['NumPy'][0]) if results['NumPy'] else None,
                        'numpy_edges': len(results['NumPy'][1]) if results['NumPy'] else None,
                        'numpy_faces': len(results['NumPy'][2]) if results['NumPy'] else None,
                        'geometry_check': geometry_check,
                        'bmesh_error': errors['BMesh'], 'numpy_error': errors['NumPy'],
                    }
                    rows.append(row)
                    if writer:
                        writer.writerow(row)
                        stream.flush()
                    ratio_text = f'{ratio:7.2f}' if ratio is not None else f'{"--":>7}'
                    print(f'{shape:<11} {size:5d} {len(faces):9d} {mode:<14} '
                          f'{_fmt(bm):>10} {_fmt(npms):>10} {ratio_text}  {geometry_check:<22}',
                          flush=True)
                    for name in ('BMesh', 'NumPy'):
                        if errors[name]:
                            print(f'  {name} ERROR: {errors[name]}', flush=True)
    finally:
        if stream is not None:
            stream.close()
    print('-' * 116)
    valid = [r for r in rows if isinstance(r['numpy_over_bmesh'], float) and r['geometry_check'] == 'BASIC_OK']
    if valid:
        print(f'BASIC_OK results: {len(valid)}/{len(rows)}; median N/B ratio in those cases: '
              f'{statistics.median(r["numpy_over_bmesh"] for r in valid):.2f}x')
    else:
        print('No cases passed the basic geometry check; inspect the CSV diagnostics.')
    if csv_path is not False:
        print('CSV saved to:', csv_path)
    return rows


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=str, default=None)
    parser.add_argument('--sizes', type=str, default='4,20,40')
    parser.add_argument('--shapes', type=str, default=','.join(DEFAULT_SHAPES))
    parser.add_argument('--modes', type=str, default=','.join(DEFAULT_MODES))
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--csv', type=str, default=None)
    parser.add_argument('--max-ngon-fill-prisms', type=int, default=4096)
    cli = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    args = parser.parse_args(cli)
    run(repo=args.repo,
        sizes=tuple(map(int, args.sizes.split(','))),
        shapes=tuple(args.shapes.split(',')),
        modes=tuple(args.modes.split(',')),
        runs=args.runs, csv_path=args.csv,
        max_ngon_fill_prisms=args.max_ngon_fill_prisms)


if __name__ == '__main__':
    main()
