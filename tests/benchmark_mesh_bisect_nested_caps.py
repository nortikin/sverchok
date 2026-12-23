# SPDX-License-Identifier: GPL-3.0-or-later
"""Nested cap benchmark in real Blender. Compare geometry, not face counts.

Timing includes construction and list output, as in the main Bisect matrix.
Validate manifold edge incidence, signed volume magnitude, cap area and
vertex correspondence separately. BMesh may use different triangulation.
"""
from collections import Counter, defaultdict, deque
import csv
from pathlib import Path
import statistics
import sys
import time

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
import benchmark_mesh_bisect_matrix as bm
from test_mesh_bisect_nested_caps import torus
from test_mesh_bisect_numpy import V,F,volume
from mesh_bisect_numpy import bisect_mesh


def geometry():
    yield 'hollow_cube',np.vstack((V,V*.4)),F+[[i+8 for i in reversed(r)] for r in F]
    for n in (16,32,64,128):
        v,f=torus(n, max(8,n//2))
        yield f'torus_{n}',v,f


def oriented_volume(v, faces):
    """Repair face winding only for measurement, never for output.

    Compare signed and consistently oriented volumes independently. A cap
    normal mismatch must not be mistaken for a different cut region.
    """
    uses = defaultdict(list)
    for i, face in enumerate(faces):
        for a,b in zip(face,face[1:]+face[:1]):
            uses[tuple(sorted((a,b)))].append((i,a<b))
    adjacent = [[] for _ in faces]
    for pair in uses.values():
        if len(pair)!=2:
            return None
        (i,di),(j,dj)=pair
        adjacent[i].append((j,di==dj))
        adjacent[j].append((i,di==dj))
    flip={}
    for i in range(len(faces)):
        if i in flip:
            continue
        flip[i]=False
        pending=deque([i])
        while pending:
            j=pending.popleft()
            for k,change in adjacent[j]:
                wanted=flip[j]^change
                if k in flip:
                    if flip[k]!=wanted:
                        return None
                else:
                    flip[k]=wanted
                    pending.append(k)
    # Do not sum absolute component volumes: a cavity may be a separate
    # negatively oriented shell. For these cut fixtures the cap connects
    # inner and outer shells into a single component.
    corrected=[f[::-1] if flip[i] else f for i,f in enumerate(faces)]
    return abs(volume(v,corrected))


def diagnostics(result,z):
    v,e,f=result
    v=np.asarray(v,dtype=float)
    incidence=Counter(tuple(sorted((a,b))) for face in f
                      for a,b in zip(face,face[1:]+face[:1]))
    cap=[face for face in f if np.all(np.abs(v[face,2]-z)<1e-5)]
    directed=Counter((a,b) for face in f for a,b in zip(face,face[1:]+face[:1]))
    return dict(closed=bool(incidence) and set(incidence.values())=={2},
                area=bm._face_area_sum(v,f),
                cap_area=bm._face_area_sum(v,cap),
                volume=abs(volume(v,f)),
                consistent_volume=oriented_volume(v,f),
                winding_ok=all(n==1 and directed[b,a]==1 for (a,b),n in directed.items()),
                cap_faces=len(cap))


def main():
    path=Path(sys.argv[sys.argv.index('--')+1])
    path.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    for shape,v,f in geometry():
        for z in (0.,.137):
            bm.PLANE_POINT=(0,0,z)
            bm.PLANE_NORMAL=(0,0,1)
            for mode in ('positive-fill','negative-fill'):
                options=bm._options(mode)
                def legacy():
                    return bm._bmesh_bisect(v,f,options,1e-5)
                def current():
                    return bm._numpy_bisect(v,f,options,1e-5,bisect_mesh)
                # The two engines need not produce the same triangles.
                a=legacy(); b=current()
                da,db=diagnostics(a,z),diagnostics(b,z)
                same_points=bm._points_approx_equal(a[0],b[0])
                same_area=np.isclose(da['area'],db['area'],rtol=2e-4,atol=1e-4)
                same_cap=np.isclose(da['cap_area'],db['cap_area'],rtol=2e-4,atol=1e-4)
                same_volume=np.isclose(da['volume'],db['volume'],rtol=2e-4,atol=1e-4)
                same_consistent_volume=(da['consistent_volume'] is not None and
                                        db['consistent_volume'] is not None and
                                        np.isclose(da['consistent_volume'],db['consistent_volume'],
                                                   rtol=2e-4,atol=1e-4))
                valid=bool(same_points and same_area and same_cap and same_consistent_volume
                           and da['closed'] and db['closed'])
                if not db['closed'] or not db['winding_ok']:
                    raise AssertionError(f'NumPy invalid nested cap: {shape}, {z}, {mode}')
                times=[[],[]]
                funcs=[legacy,current]
                for i in range(3):
                    for j in (0,1) if i%2==0 else (1,0):
                        start=time.perf_counter_ns()
                        funcs[j]()
                        times[j].append((time.perf_counter_ns()-start)/1e6)
                a_ms,b_ms=map(statistics.median,times)
                row=dict(shape=shape,vertices=len(v),faces=len(f),plane_z=z,mode=mode,
                         bmesh_ms=a_ms,numpy_ms=b_ms,ratio=b_ms/a_ms,
                         points_match=bool(same_points),area_match=bool(same_area),
                         cap_area_match=bool(same_cap),volume_match=bool(same_volume),
                         consistent_volume_match=bool(same_consistent_volume),
                         bmesh_winding_ok=da['winding_ok'],numpy_winding_ok=db['winding_ok'],
                         bmesh_volume=da['volume'],numpy_volume=db['volume'],
                         bmesh_consistent_volume=da['consistent_volume'],
                         numpy_consistent_volume=db['consistent_volume'],
                         bmesh_closed=da['closed'],numpy_closed=db['closed'],
                         bmesh_cap_faces=da['cap_faces'],numpy_cap_faces=db['cap_faces'],
                         geometry_match=valid)
                rows.append(row)
                print(f'{shape} {z} {mode}: BMesh={a_ms:.3f}ms NumPy={b_ms:.3f}ms N/B={b_ms/a_ms:.3f} match={valid} '
                      f'points={same_points} area={same_area} cap={same_cap} '
                      f'raw_volume={same_volume} oriented_volume={same_consistent_volume} '
                      f'winding_B/N={da["winding_ok"]}/{db["winding_ok"]}',flush=True)
                # Flush partial diagnostics if a subsequent larger case fails.
                with path.open('w',newline='') as stream:
                    writer=csv.DictWriter(stream,fieldnames=row.keys())
                    writer.writeheader();writer.writerows(rows)
    valid=[r for r in rows if r['geometry_match']]
    print(f'Nested caps: {len(valid)}/{len(rows)} geometry matches')
    if valid:
        ratios=[r['ratio'] for r in valid]
        print(f'Nested caps median NumPy/BMesh {statistics.median(ratios):.3f}; faster {sum(x<1 for x in ratios)}/{len(ratios)}')
    # These fixtures are disjoint simple contours with known parity.
    # Raw BMesh winding is reported separately from oriented geometry.
    if len(rows) != 20 or len(valid) != 20:
        raise AssertionError('Nested-cap benchmark geometry mismatch')


if __name__=='__main__':
    main()
