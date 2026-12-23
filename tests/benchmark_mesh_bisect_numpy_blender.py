# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare MK2 NumPy and BMesh Bisect on identical geometry in Blender.

Example (from the Sverchok checkout):

  blender --background --factory-startup \
    --python tests/benchmark_mesh_bisect_numpy_blender.py -- --cuts 12 --runs 7

Neither method includes Sverchok's node-tree orchestration. Both include mesh
construction/output conversion, as performed by their respective nodes.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

import bmesh
import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'utils' / 'mesh'))
from mesh_bisect_numpy import bisect_mesh
sys.path.insert(0, str(REPO / 'tests'))
from benchmark_mesh_bisect_matrix import _bmesh_bisect


def cube_grid(cuts):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    bm.verts.index_update()
    verts = np.asarray([tuple(v.co) for v in bm.verts], dtype=np.float64)
    faces = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return verts, faces


def bmesh_legacy(verts, faces, inner, outer, fill, threshold):
    return _bmesh_bisect(verts, faces, (inner, outer, fill), threshold)


def numpy_bisect(verts, faces, inner, outer, fill, threshold):
    r = bisect_mesh(verts, faces, (0.07,0.02,0.0), (0.3,0.4,1.0),
                    clear_inner=inner, clear_outer=outer,
                    fill=fill, threshold=threshold)
    # Match the default (Python list) output in the actual nodes.
    return r.vertices.tolist(), r.edges.tolist(), r.faces


def main():
    cli = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument('--cuts', type=int, default=12)
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--fill', action='store_true')
    parser.add_argument('--keep', choices=('both', 'positive', 'negative'), default='positive')
    parser.add_argument('--threshold', type=float, default=1e-5)
    args = parser.parse_args(cli)
    if args.cuts < 0 or args.runs < 1:
        parser.error('cuts must be nonnegative and runs must be positive')
    verts, faces = cube_grid(args.cuts)
    inner = args.keep == 'positive'
    outer = args.keep == 'negative'
    runners = [('BMesh', bmesh_legacy), ('NumPy', numpy_bisect)]
    out = {}
    for name, run in runners:
        # Warm-up avoids conflating initial module import with kernel time.
        last = run(verts, faces, inner, outer, args.fill, args.threshold)
        durations = []
        for _ in range(args.runs):
            start = time.perf_counter()
            last = run(verts, faces, inner, outer, args.fill, args.threshold)
            durations.append((time.perf_counter() - start) * 1000)
        out[name] = statistics.median(durations)
        print(f'{name:>6}: {out[name]:9.3f} ms  '
              f'({len(last[0])} verts, {len(last[1])} edges, {len(last[2])} faces)')
    print(f'Input: {len(verts)} vertices, {len(faces)} faces; '
          f'{args.runs} measured runs after warm-up, '
          f'keep={args.keep}, fill={args.fill}')
    print(f'NumPy/BMesh median ratio: {out["NumPy"] / out["BMesh"]:.2f} '
          '(less than 1.00 is faster)')


if __name__ == '__main__':
    main()
