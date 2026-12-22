# SPDX-License-Identifier: GPL-3.0-or-later
"""Paired timings for Split, including preparation and list conversion."""
import csv
import statistics
import sys
import time

from bisect_benchmark_utils import cases, equal
from mesh_bisect_numpy import PreparedBisectMesh


def independent(v,f,p,n,fill):
    mesh=PreparedBisectMesh(v,f)
    return (mesh.bisect(p,n,clear_inner=True,fill=fill),
            mesh.bisect(p,n,clear_outer=True,fill=fill))


def split(v,f,p,n,fill):
    return PreparedBisectMesh(v,f).split(p,n,fill=fill)


def timed(fn,loops):
    start=time.perf_counter_ns()
    for _ in range(loops):
        for r in fn():
            r.vertices.tolist(),r.edges.tolist(),r.faces
    return (time.perf_counter_ns()-start)/loops/1e6


def main():
    rows=[]
    for shape,v,f in cases():
        for label,z,fill in (('cross',.13,False),('fill',.13,True),('miss',10.,True)):
            p,n=(0,0,z),(0,0,1) if shape.startswith('prisms') or label=='miss' else (.3,.4,1.)
            a=lambda: independent(v,f,p,n,fill)
            b=lambda: split(v,f,p,n,fill)
            for x,y in zip(a(),b()):
                equal(x,y)
            loops=10 if len(f)<64 else 2 if len(f)<512 else 1
            calls=[a,b]
            timings=[[] for _ in calls]
            for i in range(6):
                for j in range(len(calls)):
                    k=(i+j)%len(calls)
                    timings[k].append(timed(calls[k],loops))
            medians=[statistics.median(times) for times in timings]
            t0,t1=medians[:2]
            row=dict(shape=shape,mode=label,independent_ms=t0,split_ms=t1,ratio=t1/t0)
            rows.append(row)
            print(f'{shape} {label}: {t0:.3f} {t1:.3f} {t1/t0:.3f}',flush=True)
    with open(sys.argv[1],'w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)
    print(f'Split exact geometry: {len(rows)}/{len(rows)} groups')
    for label in ('cross','fill','miss'):
        ratios=[r['ratio'] for r in rows if r['mode']==label]
        print(f'Split {label}: median split/independent {statistics.median(ratios):.3f}; faster {sum(r<1 for r in ratios)}/{len(ratios)}')


if __name__=='__main__':
    main()
