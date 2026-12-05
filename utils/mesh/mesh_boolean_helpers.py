# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender-independent support functions for the NumPy mesh Boolean engine.

Manifold validation, face classification, spatial welding and topology repair.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import product
from math import floor, sqrt, atan2, pi
import numpy as np

try:
    from .mesh_cut import _edges_from_faces, _edge_key
    from .mesh_cut_parts import _winding_inside
    from .mesh_intersections import _as_vertices, triangulate_faces
except ImportError:
    from mesh_cut import _edges_from_faces, _edge_key
    from mesh_cut_parts import _winding_inside
    from mesh_intersections import _as_vertices, triangulate_faces

try:
    from numba import njit as _njit
except ImportError:
    _njit = None


# The winding test is used once for nearly every output face.  A compiled
# scalar loop avoids thousands of small temporary NumPy arrays.  The pure
# NumPy implementation remains the fallback when Numba is unavailable.
if _njit is not None:
    @_njit(cache=False)
    def _winding_inside_fast(p, triangles, tolerance):
        total = 0.0
        for i in range(len(triangles)):
            ax = triangles[i, 0, 0] - p[0]
            ay = triangles[i, 0, 1] - p[1]
            az = triangles[i, 0, 2] - p[2]
            bx = triangles[i, 1, 0] - p[0]
            by = triangles[i, 1, 1] - p[1]
            bz = triangles[i, 1, 2] - p[2]
            cx = triangles[i, 2, 0] - p[0]
            cy = triangles[i, 2, 1] - p[1]
            cz = triangles[i, 2, 2] - p[2]
            la = sqrt(ax * ax + ay * ay + az * az)
            lb = sqrt(bx * bx + by * by + bz * bz)
            lc = sqrt(cx * cx + cy * cy + cz * cz)
            if la <= tolerance or lb <= tolerance or lc <= tolerance:
                raise ValueError('Piece sample touches cutter boundary; Inside/Outside is ambiguous')
            ab = ax * bx + ay * by + az * bz
            bc = bx * cx + by * cy + bz * cz
            ca = cx * ax + cy * ay + cz * az
            numerator = (ax * (by * cz - bz * cy)
                         + ay * (bz * cx - bx * cz)
                         + az * (bx * cy - by * cx))
            denominator = la * lb * lc + ab * lc + bc * la + ca * lb
            total += 2.0 * atan2(numerator, denominator)
        return abs(total / (4.0 * pi)) > 0.5
else:
    _winding_inside_fast = None


@dataclass
class BooleanResult:
    vertices: np.ndarray
    edges: np.ndarray
    faces: list[list[int]]
    face_sources: np.ndarray
    cut_edges_mask: np.ndarray
    acceleration: str
    numba_used: bool


def _closed_mesh(vertices, faces, name, tolerance):
    verts = _as_vertices(vertices, name + ' vertices')
    fs = [list(map(int, f)) for f in faces]
    if not fs:
        raise ValueError(f'{name} must contain faces (closed mesh required)')
    if any(len(f) < 3 for f in fs):
        raise ValueError(f'{name} has a face with fewer than three vertices')
    edge_occurrences = defaultdict(list)
    for f in fs:
        if len(set(f)) != len(f):
            raise ValueError(f'{name} contains duplicate vertices in a face')
        for a,b in zip(f, f[1:]+f[:1]):
            if min(a,b) < 0 or max(a,b) >= len(verts):
                raise ValueError(f'{name} contains out-of-range face indices')
            edge_occurrences[_edge_key(a,b)].append((a,b))
    for edge, use in edge_occurrences.items():
        if len(use) != 2 or use[0] != use[1][::-1]:
            raise ValueError(f'{name} must be a closed, consistently oriented 2-manifold mesh (bad edge {edge})')
    tri, _ = triangulate_faces(verts, fs, tolerance)
    xyz = verts[tri]
    volume = np.einsum('ij,ij->i', xyz[:,0], np.cross(xyz[:,1],xyz[:,2])).sum()/6
    scale = float(np.ptp(verts,axis=0).max()) if len(verts) else 0
    if abs(volume) <= max(scale**3*1e-14, tolerance**3):
        raise ValueError(f'{name} has zero or near-zero signed volume')
    if volume < 0:
        # Handle a fully inward-oriented input, without mutating the caller.
        fs = [f[::-1] for f in fs]
        tri, _ = triangulate_faces(verts, fs, tolerance)
    return verts, fs, verts[tri]


def _point_on_surface(p, triangles, tolerance, tri_mins=None, tri_maxs=None):
    """True if point is on at least one triangle of a closed boundary mesh.

    AABB rejection before 3-D point-to-plane and barycentric checks; handles
    coplanar coincident regions independently of input face tessellation.
    """
    if not len(triangles):
        return False
    pad = tolerance * 2.5
    mins = triangles.min(axis=1) if tri_mins is None else tri_mins
    maxs = triangles.max(axis=1) if tri_maxs is None else tri_maxs
    mask = np.all(p >= mins - pad, axis=1) & np.all(p <= maxs + pad, axis=1)
    t = triangles[mask]
    if not len(t):
        return False
    a = t[:,0]; ab=t[:,1]-a; ac=t[:,2]-a; ap=p-a
    n = np.cross(ab,ac)
    sq = np.einsum('ij,ij->i',n,n)
    valid = sq > tolerance**4
    dist = np.einsum('ij,ij->i', ap, n)
    valid &= dist**2 <= pad**2 * sq
    if not np.any(valid):
        return False
    ab,ac,ap = ab[valid],ac[valid],ap[valid]
    ab2=np.einsum('ij,ij->i',ab,ab)
    ac2=np.einsum('ij,ij->i',ac,ac)
    abac=np.einsum('ij,ij->i',ab,ac)
    apab=np.einsum('ij,ij->i',ap,ab)
    apac=np.einsum('ij,ij->i',ap,ac)
    denom = ab2*ac2-abac*abac
    ok = denom > tolerance**4
    u = np.zeros(len(ab))
    v = np.zeros(len(ab))
    u[ok] = (apab[ok]*ac2[ok]-apac[ok]*abac[ok])/denom[ok]
    v[ok] = (apac[ok]*ab2[ok]-apab[ok]*abac[ok])/denom[ok]
    return bool(np.any(ok & (u >= -1e-7) & (v >= -1e-7) & (u+v <= 1+1e-7)))


def _boolean(a,b,op):
    if op == 'UNION': return a or b
    if op == 'INTERSECT': return a and b
    if op == 'DIFFERENCE': return a and not b
    raise ValueError('Unsupported Boolean operation: ' + str(op))


def _face_normal(vertices, face):
    xyz=vertices[face]
    n = np.cross(xyz, np.roll(xyz,-1,axis=0)).sum(axis=0)
    length = np.linalg.norm(n)
    if length == 0:
        return None
    return n/length


def _face_samples(vertices, faces, tolerance):
    """Find one interior sample per face, avoiding repeated ear clipping.

    Triangles and convex quads are batched with NumPy. Concave quads and
    n-gons use the existing general triangulator. For each face the sample
    comes from the largest nondegenerate triangle of its triangulation.
    """
    count = len(faces)
    centers = np.empty((count, 3), dtype=np.float64)
    by_arity = {3: [], 4: []}
    complex_ids = []
    for i, face in enumerate(faces):
        n = len(face)
        if n in by_arity:
            by_arity[n].append(i)
        else:
            complex_ids.append(i)

    triangle_ids = by_arity[3]
    if triangle_ids:
        indices = np.asarray([faces[i] for i in triangle_ids], dtype=np.int64)
        xyz = vertices[indices]
        cross = np.cross(xyz[:, 1]-xyz[:, 0], xyz[:, 2]-xyz[:, 0])
        if np.any(np.einsum('ij,ij->i', cross, cross) == 0):
            raise ValueError('Degenerate output face after surface cutting')
        centers[triangle_ids] = xyz.mean(axis=1)

    quad_ids = by_arity[4]
    if quad_ids:
        indices = np.asarray([faces[i] for i in quad_ids], dtype=np.int64)
        xyz = vertices[indices]
        # The existing triangulator chooses diagonal (0, 2) for an
        # all-quad batch and ear 0 for quads among other face sizes.
        if len(quad_ids) == count:
            first = xyz[:, (0, 1, 2)]
            second = xyz[:, (0, 2, 3)]
        else:
            first = xyz[:, (3, 0, 1)]
            second = xyz[:, (1, 2, 3)]
        c1 = np.cross(first[:, 1]-first[:, 0], first[:, 2]-first[:, 0])
        c2 = np.cross(second[:, 1]-second[:, 0], second[:, 2]-second[:, 0])
        a1 = np.einsum('ij,ij->i', c1, c1)
        a2 = np.einsum('ij,ij->i', c2, c2)
        centers[quad_ids] = np.where((a1 >= a2)[:, None],
                                     first.mean(axis=1), second.mean(axis=1))

        # Convexity check in the dominant plane. Only unusual quads need
        # the general ear-clip triangulator (which handles concavity).
        nvec = np.cross(xyz, np.roll(xyz, -1, axis=1)).sum(axis=1)
        if np.any(np.einsum('ij,ij->i', nvec, nvec) == 0):
            raise ValueError('Degenerate output face after surface cutting')
        drop = np.argmax(np.abs(nvec), axis=1)
        cols = np.arange(len(quad_ids))[:, None]
        rows = np.arange(4)[None, :]
        u = xyz[cols, rows, ((drop + 1) % 3)[:, None]]
        v = xyz[cols, rows, ((drop + 2) % 3)[:, None]]
        du = np.roll(u, -1, axis=1) - u
        dv = np.roll(v, -1, axis=1) - v
        turns = du * np.roll(dv, -1, axis=1) - dv * np.roll(du, -1, axis=1)
        signed = turns.sum(axis=1)
        convex = np.all(turns * signed[:, None] > 1e-14, axis=1)
        for k in np.flatnonzero(~convex):
            face_id = quad_ids[int(k)]
            tri, _ = triangulate_faces(vertices, [faces[face_id]], tolerance)
            coords = vertices[tri]
            cross = np.cross(coords[:, 1]-coords[:, 0],
                             coords[:, 2]-coords[:, 0])
            areas = np.einsum('ij,ij->i', cross, cross)
            centers[face_id] = coords[int(np.argmax(areas))].mean(axis=0)

    if complex_ids:
        if any(_face_normal(vertices, faces[i]) is None for i in complex_ids):
            raise ValueError('Degenerate output face after surface cutting')
        triangles, origins = triangulate_faces(
            vertices, [faces[i] for i in complex_ids], tolerance)
        coords = vertices[triangles]
        cross = np.cross(coords[:, 1]-coords[:, 0],
                         coords[:, 2]-coords[:, 0])
        areas = np.einsum('ij,ij->i', cross, cross)
        best_area = np.full(len(complex_ids), -1.0)
        best_index = np.full(len(complex_ids), -1, dtype=np.int64)
        for k, (original, area) in enumerate(zip(origins, areas)):
            original = int(original)
            if area > best_area[original]:
                best_index[original] = k
                best_area[original] = area
        for k, face_id in enumerate(complex_ids):
            centers[face_id] = coords[best_index[k]].mean(axis=0)
    return centers


def _face_selection(cut, other_tris, operation, source, tolerance, extent, use_numba=None):
    """Return selected (face, source), with orientation set by resulting solid.

    Off-boundary faces use one winding test. Coplanar faces use sided probes to
    decide if they form part of the Boolean surface; B coplanar faces are
    deliberately omitted to avoid duplicate overlapping surface patches.
    """
    selected=[]
    if _winding_inside_fast is not None and use_numba is not False:
        triangles = np.ascontiguousarray(other_tris, dtype=np.float64)
        inside_test = lambda point: _winding_inside_fast(point, triangles, tolerance)
    else:
        inside_test = lambda point: _winding_inside(point, other_tris, tolerance)
    probe=max(tolerance*12, extent*1e-7)
    tri_mins = other_tris.min(axis=1)
    tri_maxs = other_tris.max(axis=1)
    other_bbox_min=tri_mins.min(axis=0)
    other_bbox_max=tri_maxs.max(axis=0)
    # The arithmetic mean of vertices is NOT necessarily inside a concave
    # polygon. Sample a positive-area constituent triangle instead.
    sample_points = _face_samples(cut.vertices, cut.faces, tolerance)
    for face_id, face in enumerate(cut.faces):
        center=sample_points[face_id]
        near = bool(np.all(center >= other_bbox_min-tolerance*3) and np.all(center <= other_bbox_max+tolerance*3))
        coincident = near and _point_on_surface(center, other_tris, tolerance, tri_mins, tri_maxs)
        if coincident and source==1:
            # A wins ties for coincident surfaces. A is cut to follow B rims.
            continue
        if coincident:
            n = _face_normal(cut.vertices,face)
            if n is None:
                raise ValueError('Degenerate output face after surface cutting')
            pos_inside=inside_test(center+probe*n)
            neg_inside=inside_test(center-probe*n)
            if source==0:
                pos=_boolean(False,pos_inside,operation)
                neg=_boolean(True,neg_inside,operation)
            else:
                pos=_boolean(pos_inside,False,operation)
                neg=_boolean(neg_inside,True,operation)
            if pos == neg:
                continue
            reverse=bool(pos and not neg)
        else:
            inside = near and inside_test(center)
            if source==0:
                keep = (not inside) if operation in ('UNION','DIFFERENCE') else inside
                reverse=False
            else:
                keep = (not inside) if operation=='UNION' else inside
                reverse=(operation=='DIFFERENCE')
            if not keep:
                continue
        selected.append((face[::-1] if reverse else face, source))
    return selected


class _Weld:
    def __init__(self,tolerance):
        self.tol=tolerance
        self.xyz=[]
        self.buckets=defaultdict(list)
        self.neighbors=list(product((-1,0,1),repeat=3))
    def _key(self,p):
        return tuple(int(floor(float(x)/self.tol)) for x in p)
    def add(self,p):
        p=np.asarray(p,dtype=np.float64)
        cell=self._key(p)
        for dx,dy,dz in self.neighbors:
            for i in self.buckets.get((cell[0]+dx,cell[1]+dy,cell[2]+dz),()):
                d = self.xyz[i]-p
                if d@d <= self.tol*self.tol:
                    return i
        i=len(self.xyz)
        self.xyz.append(p.copy())
        self.buckets[cell].append(i)
        return i


def _assemble(cut_a, selected_a, cut_b, selected_b, tolerance):
    store = _Weld(tolerance)
    faces=[]; sources=[]
    for cut, selected in ((cut_a,selected_a),(cut_b,selected_b)):
        index_cache={}
        for f,source in selected:
            indices=[]
            for idx in f:
                idx=int(idx)
                if idx not in index_cache:
                    index_cache[idx]=store.add(cut.vertices[idx])
                indices.append(index_cache[idx])
            if len(set(indices)) < 3:
                raise ValueError('Collapsed Boolean face after welding')
            faces.append(indices)
            sources.append(source)
    if not faces:
        return (np.empty((0,3),dtype=np.float64), [], np.empty((0,),dtype=np.int64))
    verts=np.asarray(store.xyz,dtype=np.float64)
    return verts, faces, np.asarray(sources,dtype=np.int64)


def _split_t_junctions(verts, faces, tolerance):
    """Subdivide boundary edges when the two cutting passes introduced different seam points."""
    all_edges={_edge_key(f[i],f[(i+1)%len(f)]) for f in faces for i in range(len(f))}
    # Only split edges near existing vertices; cKDTree avoids quadratic search.
    try:
        from scipy.spatial import cKDTree
        tree = cKDTree(verts)
    except ImportError:
        tree=None
    split={}
    for a,b in all_edges:
        p,q=verts[a],verts[b]
        d=q-p
        norm2=float(d@d)
        if norm2<=tolerance*tolerance:
            raise ValueError('Degenerate Boolean edge after welding')
        if tree is not None:
            cand=tree.query_ball_point((p+q)*.5, np.sqrt(norm2)*.5+tolerance)
            if len(cand)<=2: continue
            xyz=verts[cand]
        else:
            cand=np.flatnonzero(np.linalg.norm(verts-(p+q)*.5,axis=1)<=np.sqrt(norm2)*.5+tolerance)
            xyz=verts[cand]
        t=((xyz-p)@d)/norm2
        inside=(t>tolerance/np.sqrt(norm2)) & (t<1-tolerance/np.sqrt(norm2))
        if not inside.any():continue
        idx=np.asarray(cand,dtype=int)[inside]; ts=t[inside]
        dist=np.linalg.norm(verts[idx]-(p+ts[:,None]*d),axis=1)
        idx=idx[dist<=tolerance]
        ts=ts[dist<=tolerance]
        if len(idx):
            split[a,b] = tuple(int(idx[i]) for i in np.argsort(ts))
    if not split:
        return faces
    result=[]
    for f in faces:
        expanded=[]
        for a,b in zip(f,f[1:]+f[:1]):
            expanded.append(a)
            key=_edge_key(a,b)
            if key in split:
                seq=split[key]
                expanded.extend(seq if a==key[0] else seq[::-1])
        result.append(expanded)
    return result


def _validate_result(vertices, faces, tolerance):
    """Reject edge and vertex non-manifold results before returning them."""
    if not faces:
        return
    occurrences=defaultdict(list)
    around_vertex=defaultdict(list)
    for face_id, face in enumerate(faces):
        if len(set(face))<3 or len(set(face))!=len(face):
            raise ValueError('Boolean output contains collapsed or repeated vertices')
        for a in face:
            around_vertex[int(a)].append(face_id)
        for a,b in zip(face,face[1:]+face[:1]):
            occurrences[_edge_key(a,b)].append((a,b,face_id))
    bad = [(edge, len(us)) for edge,us in occurrences.items()
           if len(us)!=2 or us[0][:2]!=us[1][1::-1]]
    if bad:
        raise ValueError(f'Boolean output not watertight/oriented: {len(bad)} bad edges (first: {bad[0]}).'
                         ' Try different geometry or tolerance; no invalid solid returned.')

    # Two closed shells can touch at only one vertex. Their edges are paired,
    # but the common vertex has disjoint fans (a non-manifold result).
    # Check fan connectivity individually per vertex. Keep the shared
    # incident-face pairs from edges, not global face component unions.
    local_adjacency=defaultdict(lambda: defaultdict(list))
    for (a,b), users in occurrences.items():
        first,second=users[0][2],users[1][2]
        local_adjacency[a][first].append(second)
        local_adjacency[a][second].append(first)
        local_adjacency[b][first].append(second)
        local_adjacency[b][second].append(first)
    for v, incident in around_vertex.items():
        visited=set()
        stack=[incident[0]]
        while stack:
            fid=stack.pop()
            if fid in visited:
                continue
            visited.add(fid)
            stack.extend(local_adjacency[v].get(fid,()))
        if len(visited)!=len(set(incident)):
            raise ValueError('Boolean output has a non-manifold vertex fan at vertex '
                             f'{v}; contacting shells may only share a point/edge')



__all__ = ["BooleanResult"]
