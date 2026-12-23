# SPDX-License-Identifier: GPL-3.0-or-later
"""Approximate end-to-end multi-plane comparison in Blender.

Each plane cuts the original mesh independently. Both engines prepare the
input once per run; BMesh cuts a disposable copy for every plane, while
NumPy reuses its prepared mesh. Both include construction and list output
conversion; node-tree scheduling is excluded.
"""
import csv
from pathlib import Path
import statistics
import sys
import time
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_mesh_bisect_matrix as bm
from test_mesh_bisect_batch_fastpath import cube_grid
from test_mesh_bisect_fill_fast import prisms
from mesh_bisect_numpy import PreparedBisectMesh


def main():
    path = Path(sys.argv[sys.argv.index('--') + 1])
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for shape, (v,f) in [('quads_small',cube_grid(4)),
                         ('quads_large',cube_grid(32)),
                         ('mixed_ngons',prisms(128,(4,8)))]:
        v = np.asarray(v,dtype=float)
        for distribution in ('crossing','mixed','miss'):
            z = {'crossing':np.linspace(-.77,.77,8)+.013,
                 'mixed':np.linspace(-2.,2.,8)+.013,
                 'miss':np.linspace(2.,4.,8)}[distribution]
            for mode in ('both','positive','positive-fill'):
                options = bm._options(mode)
                ci,co,fill = options
                def run_bmesh():
                    source = bm._prepare_bmesh(v, f)
                    try:
                        for offset in z:
                            yield bm._bisect_prepared_bmesh(
                                source, options, 1e-5, (0, 0, float(offset)), (0, 0, 1))
                    finally:
                        source.free()
                def run_numpy():
                    prepared = PreparedBisectMesh(v,f)
                    for offset in z:
                        r = prepared.bisect((0,0,float(offset)),(0,0,1),
                                            clear_inner=ci,clear_outer=co,fill=fill)
                        yield r.vertices.tolist(),r.edges.tolist(),r.faces
                try:
                    statuses = [bm._verify(a,b,fill)
                                for a,b in zip(run_bmesh(),run_numpy())]
                    def timed(run):
                        start = time.perf_counter_ns()
                        for _ in run():
                            pass
                        return (time.perf_counter_ns()-start)/1e6
                    old,new = [],[]
                    for i in range(5):
                        if i%2:
                            new.append(timed(run_numpy));old.append(timed(run_bmesh))
                        else:
                            old.append(timed(run_bmesh));new.append(timed(run_numpy))
                    a,b = statistics.median(old),statistics.median(new)
                    rows.append(dict(shape=shape,distribution=distribution,mode=mode,
                                     bmesh_ms=a,numpy_ms=b,ratio=b/a,
                                     geometry_checks=';'.join(statuses),error=''))
                    print(f'{shape} {distribution} {mode}: BMesh={a:.3f}ms NumPy={b:.3f}ms N/B={b/a:.3f} checks={statuses}',flush=True)
                except Exception as exc:
                    rows.append(dict(shape=shape,distribution=distribution,mode=mode,
                                     bmesh_ms=None,numpy_ms=None,ratio=None,
                                     geometry_checks='ERROR',error=str(exc)))
                    print(f'{shape} {distribution} {mode}: ERROR {exc}',flush=True)
    with path.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0].keys())
        writer.writeheader();writer.writerows(rows)
    for group in ('crossing','mixed','miss'):
        ratios=[r['ratio'] for r in rows if r['distribution']==group and
                r['ratio'] is not None and
                all(x=='BASIC_OK' for x in r['geometry_checks'].split(';'))]
        if ratios:
            print(f'Multiplane {group}: median NumPy/BMesh {statistics.median(ratios):.3f}; faster {sum(x<1 for x in ratios)}/{len(ratios)} BASIC_OK groups')
        else:
            print(f'Multiplane {group}: no BASIC_OK groups')
    print(f'Multiplane benchmark errors: {sum(bool(r["error"]) for r in rows)}/{len(rows)}')
    if len(rows) != 27 or any(r['error'] or
                              r['geometry_checks'].split(';') != ['BASIC_OK']*8
                              for r in rows):
        raise AssertionError('Incomplete or mismatched multiplane benchmark')


if __name__ == '__main__':
    main()
