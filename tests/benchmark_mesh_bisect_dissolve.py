# SPDX-License-Identifier: GPL-3.0-or-later
"""Paired timing of convex merging versus planar disk dissolution."""
import csv
import importlib.util
import statistics
import sys
import time
import numpy as np
from test_mesh_bisect_numpy import CORE
import mesh_bisect_caps as caps
from mesh_planar_dissolve import dissolve_planar_faces


def timed(call):
    start=time.perf_counter_ns()
    result=call()
    return (time.perf_counter_ns()-start)/1e6,result


def main():
    spec=importlib.util.spec_from_file_location('caps_baseline',sys.argv[1])
    old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    rows=[]
    for n in (8,16,32,48,64,128,256):
        angle=np.arange(n)*2*np.pi/n
        outer=np.column_stack((np.cos(angle),np.sin(angle)))
        for ratio in (.4,.7):
            inner=outer*ratio
            xy=np.vstack((outer,inner))
            rings=[list(range(n)),list(range(n,2*n))]
            tri=caps.triangulate_region(rings[0],[rings[1]],xy)
            pairs=[('dissolve',lambda:old.merge_convex_caps(tri,xy),
                    lambda:dissolve_planar_faces(tri,xy)[0]),
                   ('cap',lambda:old.triangulate_nested_loops(rings,[outer,inner],False,merge_ngons=True),
                    lambda:caps.triangulate_nested_loops(rings,[outer,inner],False,merge_ngons=True))]
            for mode,a,b in pairs:
                prev,curr=[],[]
                for i in range(5):
                    if i%2:
                        dt,new=timed(b);curr.append(dt)
                        dt,old_faces=timed(a);prev.append(dt)
                    else:
                        dt,old_faces=timed(a);prev.append(dt)
                        dt,new=timed(b);curr.append(dt)
                assert len(new)==2,(n,ratio,mode,len(new))
                assert np.isclose(sum(caps.area2(xy[f]) for f in new),
                                  sum(caps.area2(xy[f]) for f in old_faces))
                p,c=statistics.median(prev),statistics.median(curr)
                rows.append(dict(n=n,hole_ratio=ratio,mode=mode,old_faces=len(old_faces),
                                 new_faces=len(new),old_ms=p,new_ms=c,ratio=c/p))
                print(f'{n} {ratio} {mode}: {len(old_faces)} -> {len(new)} faces; {p:.4f} -> {c:.4f} ms; {c/p:.3f}',flush=True)
    with open(sys.argv[2],'w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
    for mode in ('dissolve','cap'):
        ratios=[r['ratio'] for r in rows if r['mode']==mode]
        print(f'{mode}: median current/previous {statistics.median(ratios):.3f}; faster {sum(r<1 for r in ratios)}/{len(ratios)}')

if __name__=='__main__':
    main()
