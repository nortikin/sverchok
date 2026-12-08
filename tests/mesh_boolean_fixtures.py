# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic mesh fixtures for Boolean regression tests and benchmarks."""
import numpy as np

def box_grid(size=1.6, n=10):
    radius=size/2
    normals=[(1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)]
    vertices, faces, seen=[],[],{}
    for normal in normals:
        vnormal=np.asarray(normal,float)
        axis=np.array([0,1,0] if abs(normal[0]) else [1,0,0],float)
        other=np.cross(vnormal,axis)
        index=[]
        for row in range(n+1):
            column=[]
            for col in range(n+1):
                point=radius*vnormal+(2*col/n-1)*radius*axis+(2*row/n-1)*radius*other
                key=tuple(np.round(point,10))
                if key not in seen:
                    seen[key]=len(vertices)
                    vertices.append(point)
                column.append(seen[key])
            index.append(column)
        for row in range(n):
            for col in range(n):
                faces.append([index[row][col],index[row][col+1],
                              index[row+1][col+1],index[row+1][col]])
    return np.asarray(vertices,dtype=float),faces


def icosphere(level=3,radius=1.0):
    t=(1.0+5.0**.5)/2
    v=np.asarray([(-1,t,0),(1,t,0),(-1,-t,0),(1,-t,0),
                  (0,-1,t),(0,1,t),(0,-1,-t),(0,1,-t),
                  (t,0,-1),(t,0,1),(-t,0,-1),(-t,0,1)],float)
    v = [p/np.linalg.norm(p)*radius for p in v]
    faces=[(0,11,5),(0,5,1),(0,1,7),(0,7,10),(0,10,11),
           (1,5,9),(5,11,4),(11,10,2),(10,7,6),(7,1,8),
           (3,9,4),(3,4,2),(3,2,6),(3,6,8),(3,8,9),
           (4,9,5),(2,4,11),(6,2,10),(8,6,7),(9,8,1)]
    for _ in range(level):
        cache={}
        def middle(a,b):
            key=tuple(sorted((a,b)))
            if key not in cache:
                p=(v[a]+v[b])*.5
                cache[key]=len(v)
                v.append(p/np.linalg.norm(p)*radius)
            return cache[key]
        new=[]
        for a,b,c in faces:
            ab,bc,ca=middle(a,b),middle(b,c),middle(c,a)
            new.extend(((a,ab,ca),(b,bc,ab),(c,ca,bc),(ab,bc,ca)))
        faces=new
    return np.asarray(v,dtype=float),[list(f) for f in faces]
