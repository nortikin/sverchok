# SPDX-License-Identifier: GPL-3.0-or-later
"""Paired end-to-end multi-plane benchmark, including preparation and lists."""
import csv
import statistics
import sys
import time
import numpy as np
from test_mesh_bisect_batch_fastpath import cube_grid
from test_mesh_bisect_fill_fast import prisms
from bisect_benchmark_utils import equal
from mesh_bisect_numpy import bisect_mesh, PreparedBisectMesh


def main():
    rows = []
    for shape, (v, f) in [('quads_small', cube_grid(2)), ('quads_large', cube_grid(40)),
                           ('mixed_ngons', prisms(256, (4, 8)))]:
        for count in (8, 32):
            for distribution in ('crossing', 'mixed', 'miss'):
                z = {'crossing': np.linspace(-.8,.8,count),
                     'mixed': np.linspace(-2.,2.,count),
                     'miss': np.linspace(2.,4.,count)}[distribution]
                planes = [((0,0,float(a)), (0,0,1)) for a in z]
                for mode, kw in [('both', {}), ('positive', {'clear_inner': True}),
                                 ('fill', {'clear_inner': True, 'fill': True})]:
                    def independent():
                        for p, n in planes:
                            yield bisect_mesh(v, f, p, n, **kw)
                    def reusable():
                        prepared = PreparedBisectMesh(v, f)
                        for p, n in planes:
                            yield prepared.bisect(p, n, **kw)
                    for a,b in zip(independent(), reusable()):
                        equal(a,b)
                    def timed(run):
                        start = time.perf_counter_ns()
                        for r in run():
                            r.vertices.tolist(), r.edges.tolist(), r.faces
                        return (time.perf_counter_ns()-start)/1e6
                    runners = {'independent': independent, 'prepared': reusable}
                    times = {key: [] for key in runners}
                    names = list(runners)
                    for i in range(6):
                        order = names[i % len(names):] + names[:i % len(names)]
                        for name in order:
                            times[name].append(timed(runners[name]))
                    a = statistics.median(times['independent'])
                    b = statistics.median(times['prepared'])
                    rows.append(dict(shape=shape, planes=count, distribution=distribution,
                                     mode=mode, independent_ms=a, prepared_ms=b, ratio=b/a))
                    print(f'{shape:16s} {count:2d} {distribution:8s} {mode:8s} {a:9.3f} {b:9.3f} {b/a:.3f}',flush=True)
    with open(sys.argv[1],'w',newline='') as f:
        writer=csv.DictWriter(f, fieldnames=rows[0].keys()); writer.writeheader(); writer.writerows(rows)
    print(f'Prepared comparison groups: {len(rows)}; exact geometry checks passed')
    for group in ('crossing','mixed','miss'):
        ratios=[r['ratio'] for r in rows if r['distribution']==group]
        print(f'{group}: median prepared/independent {statistics.median(ratios):.3f}; faster {sum(x<1 for x in ratios)}/{len(ratios)}')


if __name__ == '__main__':
    main()
