# SPDX-License-Identifier: GPL-3.0-or-later
"""Vertex-preserving dissolve for validated planar polygon partitions.

A building block for coplanar face dissolution, independent of Bisect and
Blender. Inputs must be a non-overlapping planar partition with consistent
winding and conforming edges. This is not a full Limited Dissolve:
normal/angle classification, delimiters and interior-vertex removal are
outside its scope.
"""
from collections import defaultdict
import numpy as np


def dissolve_planar_faces(faces, xy, *, protected_edges=()):
    """Merge faces along eligible shared edges, permitting concave n-gons.

    Each region stays a topological disk: merge two disks only if their
    vertex sets intersect in precisely the endpoints of one shared edge.
    For a valid planar partition this also guarantees a simple boundary.
    A hole needs at least two regions; no repeated bridge vertex is used.
    All original vertices remain on output rings. Prefer removing long
    diagonals, leaving shorter seams when merging cannot continue.
    Returns (faces, source_face_groups), ordered by lowest source index.
    """
    rings = [list(map(int, f)) for f in faces]
    if not rings:
        return [], []
    xy = np.asarray(xy, dtype=np.float64)
    def edge(a,b):
        return (a,b) if a<b else (b,a)
    protected = {edge(a,b) for a,b in protected_edges}
    uses = defaultdict(list)
    vertices = [set(f) for f in rings]
    for i,f in enumerate(rings):
        if len(f)<3 or len(vertices[i])!=len(f):
            raise ValueError('Dissolve requires simple face rings')
        for a,b in zip(f,f[1:]+f[:1]):
            uses[edge(a,b)].append((i,a,b))
    # Do not cross inconsistent winding, boundaries or non-manifold edges.
    candidates = []
    for key,owners in uses.items():
        if key in protected or len(owners)!=2:
            continue
        (i,a,b),(j,c,d) = owners
        if a==d and b==c:
            candidates.append((key,i,j))
    if candidates:
        pairs = np.asarray([key for key,_,_ in candidates],dtype=np.intp)
        delta = xy[pairs[:,0]]-xy[pairs[:,1]]
        length2 = np.einsum('ij,ij->i',delta,delta)
        order = sorted(range(len(candidates)),
                       key=lambda k:(-float(length2[k]),candidates[k][0]))
    else:
        order = []
    parent = list(range(len(rings)))
    size = [1]*len(rings)

    def root(i):
        while parent[i]!=i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for k in order:
        (a,b),i,j = candidates[k]
        i,j = root(i),root(j)
        if i==j:
            continue
        # The intersection grows monotonically; a rejected merge cannot
        # become valid after another vertex-preserving union. Only two
        # shared endpoints also exclude a second protected/shared edge.
        if vertices[i].intersection(vertices[j]) != {a,b}:
            continue
        if size[i]<size[j]:
            i,j = j,i
        parent[j] = i
        size[i] += size[j]
        vertices[i].update(vertices[j])
        vertices[j].clear()

    groups = defaultdict(list)
    for i in range(len(rings)):
        groups[root(i)].append(i)
    boundaries = defaultdict(dict)
    for owners in uses.values():
        if len(owners)==2:
            (i,a,b),(j,c,d) = owners
            if root(i)==root(j) and a==d and b==c:
                continue
        for i,a,b in owners:
            boundary = boundaries[root(i)]
            if a in boundary:
                raise ValueError('Dissolve boundary is not a simple ring')
            boundary[a] = b
    output, sources = [], []
    for r, group in sorted(groups.items(),key=lambda item:item[1][0]):
        if len(group)==1:
            output.append(rings[group[0]])
        else:
            boundary = boundaries[r]
            start = min(boundary)
            ring = [start]
            next_vertex = boundary[start]
            while next_vertex!=start and len(ring)<len(boundary):
                ring.append(next_vertex)
                next_vertex = boundary[next_vertex]
            if next_vertex!=start or len(ring)!=len(boundary) or len(set(ring))!=len(ring):
                raise ValueError('Dissolve produced multiple or invalid boundaries')
            if set(ring)!=vertices[r]:
                raise ValueError('Dissolve unexpectedly removed vertices')
            output.append(ring)
        sources.append(group)
    return output,sources
