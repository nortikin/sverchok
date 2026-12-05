# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone Mesh Boolean NumPy benchmark; no Blender needed.

Usage: python3 tests/benchmark_mesh_boolean.py --repeats 5
"""
from pathlib import Path
import argparse
import statistics
import sys
import time
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'utils'/'mesh'),str(ROOT/'tests')]
from mesh_boolean import mesh_boolean
from mesh_boolean_fixtures import box_grid, icosphere

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--no-numba',action='store_true')
    p.add_argument('--no-preserve',action='store_true')
    args=p.parse_args()
    if args.repeats<1:p.error('repeats must be >=1')
    inputs=[('Box x IcoSphere',box_grid(),icosphere()),
            ('IcoSphere x IcoSphere',icosphere(),(icosphere()[0]+[.6,0,0],icosphere()[1]))]
    for name,a,b in inputs:
        for op in ('DIFFERENCE','UNION','INTERSECT'):
            kw=dict(operation=op,use_numba=not args.no_numba,
                    preserve_polygons=not args.no_preserve)
            mesh_boolean(*a,*b,**kw)  # JIT warmup
            vals=[]
            for i in range(args.repeats):
                start=time.perf_counter()
                result=mesh_boolean(*a,*b,**kw)
                vals.append((time.perf_counter()-start)*1000)
            print(f'{name} {op}: {statistics.median(vals):.2f}ms median '
                  f'({len(result.vertices)} vertices, {len(result.faces)} faces)')
if __name__=='__main__':main()
