# SPDX-License-Identifier: GPL-3.0-or-later
"""Optimized Mesh Boolean engine. Shared mesh cutters remain unchanged.

A single triangle-pair intersection graph drives the two mesh reconstructions.
The local cutter is intentionally adapted from mesh_cut.cut_mesh so that the
stable Cut by Mesh and Mesh Intersection implementations remain untouched.
"""
from __future__ import annotations

from dataclasses import replace
from collections import defaultdict
import numpy as np

try:
    from . import mesh_boolean_helpers as _common
    from .mesh_intersections import intersect_meshes, _as_vertices, triangulate_faces
    from .mesh_cut import (CutResult, HAS_NUMBA, HAS_SCIPY, _edges_from_faces,
        _edge_key, _clip_to_triangle, _on_edge, _planarize, _triangulate_pslg,
        _VertexStore, _orient, _restore_polygons, _simplify_interior_cut_vertices,
        _mark_existing_intersection_edges)
except ImportError:
    import mesh_boolean_helpers as _common
    from mesh_intersections import intersect_meshes, _as_vertices, triangulate_faces
    from mesh_cut import (CutResult, HAS_NUMBA, HAS_SCIPY, _edges_from_faces,
        _edge_key, _clip_to_triangle, _on_edge, _planarize, _triangulate_pslg,
        _VertexStore, _orient, _restore_polygons, _simplify_interior_cut_vertices,
        _mark_existing_intersection_edges)

try:
    from .mesh_boolean_reconstruction import (HAS_RECONSTRUCTION_NUMBA,
        planarize_jit, on_edge_jit)
except ImportError:
    from mesh_boolean_reconstruction import (HAS_RECONSTRUCTION_NUMBA,
        planarize_jit, on_edge_jit)

try:
    from .mesh_boolean_classification import face_selection_v2
    from .mesh_boolean_polygons import restore_polygons_v2
except ImportError:
    from mesh_boolean_classification import face_selection_v2
    from mesh_boolean_polygons import restore_polygons_v2

BooleanResult = _common.BooleanResult


# A sequential Boolean may create a valid but very small triangle when two
# cutter boundaries pass close to an existing vertex.  The shared constrained
# triangulator uses the mesh tolerance both for intersection tests and as a
# minimum insertion-area threshold.  Reuse its exact same algorithm with a
# more precise *local* threshold only if normal triangulation fails.  Do not
# adjust the tolerance of the intersection graph, vertex welding, face
# classification or final topology validation.
_PSLG_RETRY_ERRORS = frozenset((
    'Degenerate triangle during constrained triangulation',
    'Could not recover a cut segment; degenerate or near-coincident geometry',
    'Intersection vertex lies outside source triangle',
    'Exceeded edge recovery limit; cut geometry requires a smaller tolerance',
))


def _triangulate_boolean_pslg(points, constraints, tolerance):
    try:
        return _triangulate_pslg(points, constraints, tolerance)
    except ValueError as original:
        if str(original) not in _PSLG_RETRY_ERRORS:
            raise
        # No retry for genuinely collapsed source triangles or an area check
        # failure.  Retrying at smaller tolerances is deliberately restricted
        # to insertion/edge-recovery ambiguity in an otherwise valid PSLG.
        for factor in (0.1, 0.01, 0.001, 0.0001):
            smaller = tolerance * factor
            if smaller < 128 * np.finfo(np.float64).eps * max(
                    1.0, float(np.max(np.abs(points)))):
                break
            try:
                triangles = _triangulate_pslg(points, constraints, smaller)
            except ValueError:
                continue
            # Never silently drop a constrained cut edge. The general Boolean
            # validator additionally checks that the final solid is manifold.
            edges = {_edge_key(a, b) for face in triangles
                     for a, b in zip(face, face[1:] + face[:1])}
            if all(_edge_key(a, b) in edges for a, b in constraints):
                return triangles
        raise original


def _reverse_intersections(hit):
    """Change face provenance to B/A without recomputing triangle intersections."""
    return replace(
        hit,
        edge_face_pairs=hit.edge_face_pairs[:, ::-1].copy(),
        point_face_pairs=hit.point_face_pairs[:, ::-1].copy(),
        coplanar_face_pairs=hit.coplanar_face_pairs[:, ::-1].copy(),
        intersecting_triangle_pairs=hit.intersecting_triangle_pairs[:, ::-1].copy(),
        triangle_count_a=hit.triangle_count_b,
        triangle_count_b=hit.triangle_count_a,
    )


def _cut_precomputed(vertices_a, faces_a, intersections, *,
                     tolerance=1e-6, acceleration='auto', preserve_polygons=True, use_numba=None):
    """Reconstruct A using precomputed intersection geometry."""
    if tolerance <= 0 or not np.isfinite(tolerance):
        raise ValueError('tolerance must be positive and finite')
    backend = ('scipy' if HAS_SCIPY else 'bvh') if acceleration == 'auto' else acceleration
    if backend not in ('scipy', 'bvh', 'brute'):
        raise ValueError('Unknown search backend')
    va = _as_vertices(vertices_a, 'vertices_a')
    base_faces = [list(map(int, face)) for face in faces_a]
    base_edges = _edges_from_faces(base_faces)
    # Point-only contacts do not cut a surface. Keep them available in the
    # separate Mesh Intersection node, but do not create triangle fans here.
    if not (len(intersections.edges) or len(intersections.coplanar_polygons)):
        return CutResult(va.copy(), base_edges, base_faces,
                         np.zeros(len(base_edges), dtype=bool),
                         np.zeros(len(va), dtype=bool),
                         np.arange(len(base_faces), dtype=np.int64),
                         intersections.vertices, intersections.edges,
                         backend, intersections.numba_used)

    triangles, origins = triangulate_faces(va, faces_a, tolerance)
    # Each mesh-A original polygon can yield several triangles.
    by_face = {}
    for i, oid in enumerate(origins):
        by_face.setdefault(int(oid), []).append(i)

    # Local A-triangle projections. New points are lifted onto the original
    # source triangle plane, guaranteeing no drift off mesh A.
    # Batch plane normals/projections for all source triangles. Avoid
    # a Python/NumPy call per triangle even for untouched polygons.
    tri_xyz = va[triangles]
    normal_arrays = np.cross(tri_xyz[:, 1] - tri_xyz[:, 0],
                             tri_xyz[:, 2] - tri_xyz[:, 0])
    if np.any(np.linalg.norm(normal_arrays, axis=1) < tolerance * tolerance * 1e-4):
        raise ValueError('Degenerate triangle in mesh A')
    drops = np.argmax(np.abs(normal_arrays), axis=1)
    axes = np.array(((1, 2), (0, 2), (0, 1)), dtype=np.int64)[drops]
    local = tri_xyz[np.arange(len(triangles))[:, None, None],
                    np.arange(3)[None, :, None], axes[:, None, :]]

    use_local_jit = HAS_RECONSTRUCTION_NUMBA and (use_numba is None or use_numba)
    on_edge = on_edge_jit if use_local_jit else _on_edge
    planarize = planarize_jit if use_local_jit else _planarize

    segments = [[] for _ in triangles]
    raw_segments = []
    for (i, j), (fa, _) in zip(intersections.edges, intersections.edge_face_pairs):
        raw_segments.append((intersections.vertices[int(i)], intersections.vertices[int(j)], int(fa)))
    for polygon, (fa, _) in zip(intersections.coplanar_polygons, intersections.coplanar_face_pairs):
        for k in range(len(polygon)):
            raw_segments.append((intersections.vertices[int(polygon[k])],
                                 intersections.vertices[int(polygon[(k + 1) % len(polygon)])], int(fa)))

    for p, q, original_face in raw_segments:
        for ti in by_face.get(original_face, []):
            u = np.asarray(p)[axes[ti]]
            v = np.asarray(q)[axes[ti]]
            clipped = _clip_to_triangle(u, v, local[ti], tolerance)
            if clipped is None:
                continue
            a, b = clipped
            if np.linalg.norm(b - a) > tolerance:
                segments[ti].append((a, b))
            # A segment clipped to a single point cannot create a local
            # cut; genuine edge crossings are propagated by shared[] below.

    # A common mesh edge can lie in triangles with different local plane
    # projections; share exact parametric edge cuts before rebuilding topology.
    shared = {}
    for ti, tri in enumerate(triangles):
        candidates = [p for seg in segments[ti] for p in seg]
        for j in range(3):
            i0, i1 = (int(tri[j]), int(tri[(j + 1) % 3]))
            key = _edge_key(i0, i1)
            a, b = local[ti][j], local[ti][(j + 1) % 3]
            for p in candidates:
                if on_edge(p, a, b, tolerance):
                    p3 = va[i0] + float(np.dot(p - a, b - a) / np.dot(b - a, b - a)) * (va[i1] - va[i0])
                    v0, v1 = va[key[0]], va[key[1]]
                    t = float(np.clip(np.dot(p3 - v0, v1 - v0) / np.dot(v1 - v0, v1 - v0), 0, 1))
                    if t > tolerance / np.linalg.norm(v1 - v0) and t < 1 - tolerance / np.linalg.norm(v1 - v0):
                        shared.setdefault(key, []).append(t)
    for key, params in shared.items():
        shared[key] = sorted(set(round(t, 12) for t in params))

    store = _VertexStore(va, tolerance)
    out_faces = []
    out_origin = []
    marked = set()
    modified_originals = set()
    for ti, tri in enumerate(triangles):
        # Skip the per-triangle PSLG allocator if no cut or shared-edge point
        # reaches this triangle. The source triangle is already valid.
        if not segments[ti] and not any(shared.get(_edge_key(int(tri[j]),
                          int(tri[(j + 1) % 3]))) for j in range(3)):
            out_faces.append(list(map(int, tri)))
            out_origin.append(int(origins[ti]))
            continue
        points_extra = []
        for j in range(3):
            i0, i1 = int(tri[j]), int(tri[(j + 1) % 3])
            for t in shared.get(_edge_key(i0, i1), []):
                key = _edge_key(i0, i1)
                p3 = va[key[0]] + t * (va[key[1]] - va[key[0]])
                points_extra.append(p3[axes[ti]])
        pts, constraints = planarize(local[ti], segments[ti], points_extra, tolerance)
        if len(pts) == 3:
            out_faces.append(list(map(int, tri)))
            out_origin.append(int(origins[ti]))
            continue
        modified_originals.add(int(origins[ti]))
        local_tris = _triangulate_boolean_pslg(pts, constraints, tolerance)
        n, dropped = normal_arrays[ti], int(drops[ti])
        xyz = np.empty((len(pts), 3), dtype=np.float64)
        xyz[:, axes[ti]] = pts
        xyz[:, dropped] = va[tri[0], dropped] - (
            (pts[:, 0] - va[tri[0], axes[ti][0]]) * n[axes[ti][0]] +
            (pts[:, 1] - va[tri[0], axes[ti][1]]) * n[axes[ti][1]]
        ) / n[dropped]
        ids = [int(tri[0]), int(tri[1]), int(tri[2])]
        ids.extend(store.intern(xyz[i]) for i in range(3, len(pts)))
        if _orient(*local[ti]) < 0:
            local_tris = [[a, c, b] for a, b, c in local_tris]
        for face in local_tris:
            out_faces.append([ids[k] for k in face])
            out_origin.append(int(origins[ti]))
        for a, b in constraints:
            marked.add(_edge_key(ids[a], ids[b]))

    verts = np.asarray(store.vertices, dtype=np.float64)
    if preserve_polygons:
        # Untouched original polygons need no triangulation/dissolve recovery.
        # Keep every triangle from a *modified* original polygon so that
        # recovery sees its full boundary (including shared-edge vertices).
        changed_faces, changed_origins = [], []
        for face, orig in zip(out_faces, out_origin):
            if orig in modified_originals:
                changed_faces.append(face)
                changed_origins.append(orig)
        if changed_faces:
            changed_faces, changed_origins = restore_polygons_v2(
                verts, changed_faces, changed_origins, marked, base_faces, tolerance)
        out_faces = changed_faces + [face for oid, face in enumerate(base_faces)
                                      if oid not in modified_originals]
        out_origin = list(changed_origins) + [oid for oid in range(len(base_faces))
                                               if oid not in modified_originals]
        verts, out_faces, marked = _simplify_interior_cut_vertices(
            verts, out_faces, out_origin, marked, len(va), base_faces, tolerance)

    _mark_existing_intersection_edges(verts, out_faces, out_origin,
                                      raw_segments, marked, tolerance)
    out_edges = _edges_from_faces(out_faces)
    used = {tuple(edge) for edge in out_edges}
    missing = marked - used
    if missing:
        raise ValueError(f'Missing {len(missing)} recovered cut edges from output topology')
    cut_mask = np.asarray([tuple(edge) in marked for edge in out_edges], dtype=bool)
    cut_vertices = np.zeros(len(verts), dtype=bool)
    for a, b in marked:
        cut_vertices[a] = True
        cut_vertices[b] = True
    # Identify inserted vertices even on A edges where constraints end.
    cut_vertices[len(va):] = True
    return CutResult(verts, out_edges, out_faces, cut_mask, cut_vertices,
                     np.asarray(out_origin, dtype=np.int64),
                     intersections.vertices.copy(), intersections.edges.copy(),
                     backend, intersections.numba_used)




def _mesh_boolean_local(vertices_a, faces_a, vertices_b, faces_b, *,
                    operation='DIFFERENCE', tolerance=1e-6,
                    acceleration='auto', use_numba=None,
                    preserve_polygons=True):
    """Compute shared intersections and reconstruct both solid boundaries."""
    if not np.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('tolerance must be positive and finite')
    if operation not in ('UNION', 'DIFFERENCE', 'INTERSECT'):
        raise ValueError('operation must be UNION, DIFFERENCE, or INTERSECT')
    va, fa, tris_a = _common._closed_mesh(vertices_a, faces_a, 'Mesh A', tolerance)
    vb, fb, tris_b = _common._closed_mesh(vertices_b, faces_b, 'Mesh B', tolerance)
    extent=max(float(np.ptp(va,axis=0).max()),float(np.ptp(vb,axis=0).max()),1e-12)
    backend = ('scipy' if HAS_SCIPY else 'bvh') if acceleration == 'auto' else acceleration
    if backend not in ('scipy', 'bvh', 'brute'):
        raise ValueError('Unknown search backend')
    hits = intersect_meshes(va, fa, vb, fb,
                            tolerance=tolerance, acceleration=backend,
                            use_numba=HAS_NUMBA if use_numba is None else use_numba,
                            include_coplanar=True)
    ca = _cut_precomputed(va, fa, hits, tolerance=tolerance,
                          acceleration=backend, preserve_polygons=preserve_polygons,
                          use_numba=use_numba)
    cb = _cut_precomputed(vb, fb, _reverse_intersections(hits), tolerance=tolerance,
                          acceleration=backend, preserve_polygons=preserve_polygons,
                          use_numba=use_numba)
    picked_a=face_selection_v2(ca,tris_b,operation,0,tolerance,extent,use_numba)
    picked_b=face_selection_v2(cb,tris_a,operation,1,tolerance,extent,use_numba)
    verts,faces,sources=_common._assemble(ca,picked_a,cb,picked_b,tolerance)
    if len(faces):
        faces=_common._split_t_junctions(verts,faces,tolerance)
        _common._validate_result(verts,faces,tolerance)
        used=np.unique(np.fromiter((v for f in faces for v in f),dtype=np.int64))
        mapping=np.full(len(verts),-1,dtype=np.int64)
        mapping[used]=np.arange(len(used))
        verts=verts[used]
        faces=[[int(mapping[i]) for i in f] for f in faces]
    edges=_edges_from_faces(faces)
    pairs=defaultdict(set)
    for f,source in zip(faces,sources):
        for a,b in zip(f,f[1:]+f[:1]):
            pairs[_edge_key(a,b)].add(int(source))
    mask=np.asarray([len(pairs[tuple(e)])>1 for e in edges],dtype=bool)
    return BooleanResult(verts,edges,faces,sources,mask,
                         ca.acceleration,ca.numba_used or cb.numba_used)


def mesh_boolean(vertices_a, faces_a, vertices_b, faces_b, *,
                    operation='DIFFERENCE', tolerance=1e-6,
                    acceleration='auto', use_numba=None,
                    preserve_polygons=True):
    """Mesh Boolean with optional origin preconditioning for large offsets.

    Cross products and plane tests lose precision when a small closed solid is
    positioned far from (0,0,0).  Perform the Boolean near the numerical origin
    when the *combined* input bounds are much smaller than their offset.
    Preserve the normal path and output exactly for ordinary coordinates.
    """
    va = _as_vertices(vertices_a, 'Mesh A vertices')
    vb = _as_vertices(vertices_b, 'Mesh B vertices')
    kwargs = dict(operation=operation, tolerance=tolerance,
                  acceleration=acceleration, use_numba=use_numba,
                  preserve_polygons=preserve_polygons)
    if not len(va) or not len(vb):
        return _mesh_boolean_local(va, faces_a, vb, faces_b, **kwargs)

    lo = np.minimum(va.min(axis=0), vb.min(axis=0))
    hi = np.maximum(va.max(axis=0), vb.max(axis=0))
    origin = lo + (hi - lo) * 0.5
    span = float(np.max(hi - lo))
    if np.max(np.abs(origin)) < 10000.0 * max(span, 1.0):
        return _mesh_boolean_local(va, faces_a, vb, faces_b, **kwargs)

    result = _mesh_boolean_local(va - origin, faces_a,
                                    vb - origin, faces_b, **kwargs)
    return replace(result, vertices=result.vertices + origin)




def _passthrough_boolean(vertices, faces, source, acceleration):
    """A stage with one empty operand does not need a Boolean operation.

    Provenance is stage-local: 0 means the accumulated left operand and
    1 means the new right operand. There is no intersection seam in this case.
    """
    verts = np.asarray(vertices, dtype=np.float64)
    if verts.size == 0:
        verts = np.empty((0, 3), dtype=np.float64)
    else:
        verts = _as_vertices(verts, 'Nested Boolean vertices').copy()
    fs = [list(map(int, f)) for f in faces]
    if not fs:
        verts = np.empty((0, 3), dtype=np.float64)
    edges = _edges_from_faces(fs)
    return BooleanResult(verts, edges, fs,
                         np.full(len(fs), source, dtype=np.int64),
                         np.zeros(len(edges), dtype=np.bool_),
                         acceleration, False)


def accumulate_mesh_boolean(vertices_nested, faces_nested, *,
                            only_final=True, operation='DIFFERENCE',
                            tolerance=1e-6, acceleration='auto',
                            use_numba=None, preserve_polygons=True):
    """Fold Boolean results left-to-right over Sverchok's nested meshes.

    Two or more paired mesh inputs are expected. Returns a list of results:
    the last result only, or all intermediate results in execution order.
    Empty intermediate intersections are handled without attempting to
    validate an empty solid as if it were a nonempty manifold mesh.
    """
    if operation not in ('UNION', 'DIFFERENCE', 'INTERSECT'):
        raise ValueError('operation must be UNION, DIFFERENCE, or INTERSECT')
    if len(vertices_nested) != len(faces_nested):
        raise ValueError('Nested vertex and face object counts differ')
    if len(vertices_nested) < 2:
        return []
    options = dict(operation=operation, tolerance=tolerance,
                   acceleration=acceleration, use_numba=use_numba,
                   preserve_polygons=preserve_polygons)
    result = None
    results = []
    for i in range(1, len(vertices_nested)):
        if result is None:
            left_v, left_f = vertices_nested[0], faces_nested[0]
        else:
            left_v, left_f = result.vertices, result.faces
        right_v, right_f = vertices_nested[i], faces_nested[i]
        left_empty, right_empty = len(left_f) == 0, len(right_f) == 0
        if left_empty or right_empty:
            if operation == 'UNION':
                result = (_passthrough_boolean(right_v, right_f, 1, acceleration)
                          if left_empty else
                          _passthrough_boolean(left_v, left_f, 0, acceleration))
            elif operation == 'DIFFERENCE':
                result = (_passthrough_boolean([], [], 0, acceleration)
                          if left_empty else
                          _passthrough_boolean(left_v, left_f, 0, acceleration))
            else:
                result = _passthrough_boolean([], [], 0, acceleration)
        else:
            try:
                result = mesh_boolean(left_v, left_f, right_v, right_f, **options)
            except ValueError as exc:
                raise ValueError(
                    f'Accumulate Nested {operation} failed at step {i}/{len(vertices_nested)-1} '
                    f'(input mesh {i+1}/{len(vertices_nested)}): {exc}'
                ) from exc
        if not only_final:
            results.append(result)
    if only_final:
        results.append(result)
    return results


__all__ = ['mesh_boolean', 'accumulate_mesh_boolean', 'BooleanResult']
