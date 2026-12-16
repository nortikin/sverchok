# SPDX-FileCopyrightText: 2001-2002 NaN Holding BV
# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-ring sweep triangulation, independent of Blender.

Algorithm adapted from Blender v4.5.10, blenlib/intern/scanfill.cc
(GPL-2.0-or-later) and its orthogonal projection convention:
https://github.com/blender/blender/blob/v4.5.10/source/blender/blenlib/intern/scanfill.cc
https://github.com/blender/blender/blob/v4.5.10/source/blender/blenlib/intern/math_vector.cc

This is a restricted adaptation for simple single contours with distinct
projected vertices, not a general port of Blender's scanfill library.
Used by the general area kernel for warped simple ngons; unsupported
projections raise ValueError for the caller's independent fallback.
"""
from math import hypot
import numpy as np


def projection(points):
    v = np.asarray(points, dtype=np.float32)
    if v.ndim != 2 or v.shape[1] != 3 or len(v) < 3 or not np.isfinite(v).all():
        raise ValueError("finite 3D contour required")
    # Newell normal and orthogonal basis with the historical normal sign.
    normal = np.cross(v, np.roll(v, -1, axis=0)).sum(axis=0, dtype=np.float32)
    length = np.linalg.norm(normal)
    if not length:
        raise ValueError("zero normal")
    x, y, z = -normal / length
    f = x*x + y*y
    if f > np.finfo(np.float32).eps:
        d = np.float32(1.0) / np.sqrt(f)
        a = np.array([y*d, -x*d, 0], dtype=np.float32)
        b = np.array([-z*a[1], z*a[0], x*a[1]-y*a[0]], dtype=np.float32)
    else:
        a = np.array([-1 if z < 0 else 1, 0, 0], dtype=np.float32)
        b = np.array([0, 1, 0], dtype=np.float32)
    return [(float(p[0]), float(p[1])) for p in v @ np.stack((a,b), axis=1)]


def sweep_triangles(points):
    """Return original corner indices. Raise on unsupported/invalid sweeps."""
    xy = projection(points)
    n = len(xy)
    if len(set(xy)) != n:
        raise ValueError("duplicate projected vertices")
    order = sorted(range(n), key=lambda i: (-xy[i][1], xy[i][0]))
    rank = {v: i for i,v in enumerate(order)}
    edges = [[] for _ in xy]  # (lower endpoint, original boundary)
    degree = [0]*n
    available = [False]*n
    triangles = []

    def slope(a,b):
        dx,dy = xy[b][0]-xy[a][0],xy[b][1]-xy[a][1]
        return -dx/dy if dy else 1e10*dx

    def add(a,b,boundary):
        if rank[a] > rank[b]:
            a,b=b,a
        for i,(other,_) in enumerate(edges[a]):
            if other == b:
                # The diagonal already bounds an adjacent triangle.
                edges[a].pop(i)
                degree[a]-=1
                degree[b]-=1
                return
        edges[a].append((b,boundary))
        edges[a].sort(key=lambda edge:slope(a,edge[0]))
        degree[a]+=1
        degree[b]+=1

    def remove(a,i):
        b,_=edges[a].pop(i)
        degree[a]-=1
        degree[b]-=1
        available[b]=False

    def side(a,b,c):
        ax,ay=xy[a]; bx,by=xy[b]; cx,cy=xy[c]
        return (bx-ax)*(ay-cy)+(ay-by)*(ax-cx) >= 0

    def cosine(a,b,c):
        ux,uy=xy[b][0]-xy[a][0],xy[b][1]-xy[a][1]
        vx,vy=xy[b][0]-xy[c][0],xy[b][1]-xy[c][1]
        return (ux*vx+uy*vy)/(hypot(ux,uy)*hypot(vx,vy))

    for i in range(n):
        add(i,(i+1)%n,True)
    for pos,a in enumerate(order):
        for i in range(len(edges[a])-1,-1,-1):
            b,_=edges[a][i]
            if degree[a] < 2 or degree[b] < 2:
                remove(a,i)
        for b,_ in edges[a]:
            available[b]=True
        while len(edges[a]) >= 2:
            if len(triangles)>=n-2:
                raise ValueError("too many sweep triangles")
            left,_=edges[a][0]
            right,right_boundary=edges[a][1]
            bottom=min(xy[left][1],xy[right][1])
            candidates=[]
            for c in order[pos+1:]:
                if available[c]:
                    continue
                if xy[c][1]<=bottom:
                    break
                if side(left,a,c) and side(a,right,c) and side(right,left,c):
                    candidates.append(c)
            if candidates:
                c=max(candidates,key=lambda i:cosine(a,left,i))
                edges[a].insert(1,(c,False))
                degree[a]+=1
                degree[c]+=1
                available[c]=True
            else:
                triangles.append((left,a,right))
                remove(a,0)
                if right_boundary:
                    remove(a,0)
                add(left,right,False)
            for i in range(len(edges[a])-1,-1,-1):
                b,_=edges[a][i]
                if degree[a]<2 or degree[b]<2:
                    remove(a,i)
        if edges[a]:
            remove(a,0)
    if len(triangles)!=n-2:
        raise ValueError("incomplete sweep triangulation")
    def cross(a,b,c):
        ax,ay=xy[a]; bx,by=xy[b]; cx,cy=xy[c]
        return (bx-ax)*(cy-ay)-(by-ay)*(cx-ax)
    expected=abs(sum(xy[i][0]*xy[(i+1)%n][1]-xy[i][1]*xy[(i+1)%n][0]
                     for i in range(n)))
    covered=sum(abs(cross(*tri)) for tri in triangles)
    if abs(covered-expected)>1e-5*max(covered,expected):
        raise ValueError("sweep does not cover projected contour")
    return triangles


def sweep_area(points):
    if __package__:
        from .area_ngon import triangle_area
    else:
        from area_ngon import triangle_area
    coords = np.asarray(points, dtype=np.float32)
    triangles = sweep_triangles(coords)
    v = coords.tolist()
    return sum(triangle_area(*(v[i] for i in tri)) for tri in triangles)
