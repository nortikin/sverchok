# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender-independent planar mesh bisect (NumPy only).

Plane clipping preserves polygon faces (including n-gons) rather than
triangulating them. Intersections are shared by all faces incident to an edge.
Optional Fill caps closed loops after removing one or both sides. Nested
loops use even/odd containment; N-gons merges compatible cap triangles.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections import Counter, defaultdict
import numpy as np


@dataclass
class BisectMasks:
    """Masks aligned to the returned geometry, not the input indices."""
    cut_vertices: np.ndarray
    cut_edges: np.ndarray
    new_vertices: np.ndarray
    cap_faces: np.ndarray
    face_side: np.ndarray

    def as_lists(self):
        return tuple(a.tolist() for a in (
            self.cut_vertices, self.cut_edges, self.new_vertices,
            self.cap_faces, self.face_side))


@dataclass
class BisectProvenance:
    """Input indices and interpolation parameters, aligned to output elements."""
    original_vertex: np.ndarray
    vertex_sources: np.ndarray
    vertex_factor: np.ndarray
    original_face: np.ndarray

    def as_lists(self):
        return tuple(a.tolist() for a in (
            self.original_vertex, self.vertex_sources,
            self.vertex_factor, self.original_face))


@dataclass
class BisectResult:
    vertices: np.ndarray
    edges: np.ndarray
    faces: list[list[int]]
    masks: BisectMasks | None = None
    provenance: BisectProvenance | None = None
    # Generalized interpolation for successive cuts.
    lineage: list[dict[int, float]] | None = None
    # Contours still describe the final plane, even when the vertex mask
    # accumulates all surviving section vertices of successive cuts.
    last_cut_vertices: np.ndarray | None = None
    original_edge: np.ndarray | None = None

    def weighted_sources(self):
        """Return (indices, weights), one variable-length list per vertex."""
        rows = _source_rows(self.provenance) if self.lineage is None else self.lineage
        return ([list(row) for row in rows], [list(row.values()) for row in rows])


def _source_rows(provenance, previous=None):
    """Compose local edge interpolation with sparse original-vertex weights."""
    rows = []
    for (a,b),t in zip(provenance.vertex_sources.tolist(),
                        provenance.vertex_factor.tolist()):
        if a == b:
            rows.append({a:1.} if previous is None else previous[a])
            continue
        row = {}
        for index,scale in ((a,1.-t),(b,t)):
            source = {index:1.} if previous is None else previous[index]
            for i,w in source.items():
                weight = scale*w
                if weight:
                    row[i] = row.get(i,0.) + weight
        rows.append(row)
    return rows


def _attach_masks(result, sides, ids=None, cap_count=0, section_before_fill=None):
    """Use original vertex IDs and actual cap creation, never proximity matching."""
    if ids is None:
        ids = np.arange(len(result.vertices), dtype=np.int64)
    else:
        ids = np.asarray(ids, dtype=np.int64)
    new = ids >= len(sides)
    flags = np.zeros(len(ids), dtype=np.int8)
    flags[~new] = sides[ids[~new]]
    on_plane = flags == 0
    cut_edges = np.all(on_plane[result.edges], axis=1)
    if section_before_fill is not None:
        # A triangulated cap has internal edges on the plane. Only edges
        # already present before Fill are part of the section.
        for i in np.flatnonzero(cut_edges):
            a,b = ids[result.edges[i]]
            cut_edges[i] = _edge(int(a),int(b)) in section_before_fill
    cap_faces = np.zeros(len(result.faces), dtype=bool)
    if cap_count:
        cap_faces[-cap_count:] = True
    face_side = np.zeros(len(result.faces), dtype=np.int8)
    for i, face in enumerate(result.faces):
        if not cap_faces[i]:
            signs = flags[face]
            pos, neg = np.any(signs > 0), np.any(signs < 0)
            face_side[i] = int(pos) - int(neg)
    result.masks = BisectMasks(on_plane, cut_edges, new, cap_faces, face_side)
    return result


def _attach_provenance(result, signed, ids=None, cut_pairs=(), face_sources=None):
    if ids is None:
        ids = np.arange(len(result.vertices), dtype=np.int64)
    else:
        ids = np.asarray(ids, dtype=np.int64)
    new = ids >= len(signed)
    original = ids.copy()
    original[new] = -1
    sources = np.repeat(ids[:, None], 2, axis=1)
    factor = np.zeros(len(ids), dtype=np.float64)
    if np.any(new):
        pairs = np.asarray(cut_pairs, dtype=np.int64)[ids[new] - len(signed)]
        sources[new] = pairs
        a, b = pairs.T
        factor[new] = signed[a] / (signed[a] - signed[b])
    if face_sources is None:
        original_face = np.arange(len(result.faces), dtype=np.int64)
    else:
        original_face = np.full(len(result.faces), -1, dtype=np.int64)
        original_face[:len(face_sources)] = face_sources
    result.provenance = BisectProvenance(original, sources, factor, original_face)
    return result


def _attach_metadata(result, sides, signed, ids=None, cap_count=0,
                     section_before_fill=None, cut_pairs=(), face_sources=None,
                     *, with_masks=False, with_provenance=False):
    if with_masks:
        _attach_masks(result, sides, ids, cap_count, section_before_fill)
    if with_provenance:
        _attach_provenance(result, signed, ids, cut_pairs, face_sources)
    return result


def _empty(with_masks=False, with_provenance=False):
    result = BisectResult(np.empty((0, 3), dtype=np.float64),
                          np.empty((0, 2), dtype=np.int64), [])
    if with_masks or with_provenance:
        _attach_metadata(result, np.empty(0, dtype=np.int8), np.empty(0),
                         with_masks=with_masks, with_provenance=with_provenance)
    return result


def _edge(a, b):
    return (a, b) if a < b else (b, a)


def _valid_ring(ring):
    """Remove repeated consecutive vertices but preserve legitimate collinearity."""
    out = []
    for i in ring:
        i = int(i)
        if not out or out[-1] != i:
            out.append(i)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out if len(out) >= 3 and len(set(out)) >= 3 else []


def _point_inside_2d(p, polygon):
    inside = False
    x, y = p
    for a, b in zip(polygon, np.roll(polygon, -1, axis=0)):
        if (a[1] > y) != (b[1] > y):
            at_x = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < at_x:
                inside = not inside
    return inside


def _boundary_loops(faces, signed, threshold):
    """Extract ordered closed boundary rings lying on the cut plane."""
    # Only on-plane edges can become cap boundaries. Counting all face
    # edges is unnecessary; retain self-edges and incidence multiplicity
    # exactly as in the original implementation.
    eps = max(threshold * 2, 1e-12)
    on_plane = [abs(d) <= eps for d in signed]
    incidence = Counter()
    for face in faces:
        if not face:
            continue
        a = face[0]
        a_on = on_plane[a]
        for b in face[1:] + face[:1]:
            b_on = on_plane[b]
            if a_on and b_on:
                incidence[_edge(a, b)] += 1
            a, a_on = b, b_on
    segments = [e for e, count in incidence.items() if count == 1]
    if not segments:
        return []
    adjacency = defaultdict(list)
    for a, b in segments:
        adjacency[a].append(b)
        adjacency[b].append(a)
    # Open seams are not capped; they may belong to open source surfaces.
    links = {_edge(a, b) for a, b in segments}
    loops = []
    # Walk the initially sorted segments once. Repeated min(links) scans the
    # remaining set for every loop and becomes quadratic for many cut contours.
    for a, b in sorted(links):
        if (a, b) not in links:
            continue
        if len(adjacency[a]) != 2 or len(adjacency[b]) != 2:
            # Discard this open/non-manifold component; keep exploring others.
            pending = [a, b]
            visited = set()
            while pending:
                v = pending.pop()
                if v in visited:
                    continue
                visited.add(v)
                pending.extend(adjacency[v])
            for vertex in visited:
                for neighbor in adjacency[vertex]:
                    links.discard(_edge(vertex, neighbor))
            continue
        ring = [a]
        previous, current = a, b
        for _ in range(len(segments) + 1):
            ring.append(current)
            links.discard(_edge(previous, current))
            if current == a:
                break
            if len(adjacency[current]) != 2:
                ring = []
                break
            neighbor = adjacency[current]
            nxt = neighbor[0] if neighbor[1] == previous else neighbor[1]
            previous, current = current, nxt
        if len(ring) > 3 and ring[0] == ring[-1]:
            loops.append(ring[:-1])

    return loops


class _NestedCapLoopsError(ValueError):
    """Internal signal that simple independent cap faces are insufficient."""


def _nested_cap_faces(loops, projected, low, high, keep_positive, cap_mode):
    try:
        _check_cap_nesting(projected, low, high)
    except _NestedCapLoopsError:
        # Keep the optional triangulation algorithm out of the hot path.
        try:
            from .mesh_bisect_caps import triangulate_nested_loops
        except ImportError:
            from mesh_bisect_caps import triangulate_nested_loops
        return triangulate_nested_loops(loops, projected, keep_positive,
                                        merge_ngons=cap_mode == 'NGONS')
    return None


def _cap_loops(faces, coords, signed, normal, threshold, keep_positive,
               cap_mode='NGONS'):
    """Cap closed cut-plane loops, preserving holes in nested contours."""
    loops = _boundary_loops(faces, signed, threshold)
    if not loops:
        return []
    # Use one plane basis for all loops to identify holes, including annuli.
    axis = np.eye(3)[np.argmin(np.abs(normal))]
    u = np.cross(normal, axis)
    u /= np.linalg.norm(u)
    v = np.cross(normal, u)
    projected = [np.column_stack((coords[ring] @ u, coords[ring] @ v)) for ring in loops]
    if len(loops) < 16:
        low = np.asarray([poly.min(axis=0) for poly in projected])
        high = np.asarray([poly.max(axis=0) for poly in projected])
        nested = _nested_cap_faces(loops, projected, low, high, keep_positive, cap_mode)
        if nested is not None:
            return nested
        desired = -normal if keep_positive else normal
        caps = []
        for ring in loops:
            poly = coords[ring]
            area = np.cross(poly, np.roll(poly, -1, axis=0)).sum(axis=0)
            caps.append(list(reversed(ring)) if np.dot(area, desired) < 0 else ring)
        return caps
    # Group equal-size loops to amortize the AABB and orientation work.
    # Projection retains the original per-ring arithmetic for the nesting
    # predicate, including points lying exactly on another ring's boundary.
    groups = defaultdict(list)
    for i, ring in enumerate(loops):
        groups[len(ring)].append(i)
    low = np.empty((len(loops), 2))
    high = np.empty_like(low)
    for width, indices in groups.items():
        chunk = max(1, 65536 // width)
        for start in range(0, len(indices), chunk):
            batch = indices[start:start + chunk]
            block = np.asarray([projected[i] for i in batch])
            low[batch] = block.min(axis=1)
            high[batch] = block.max(axis=1)
    nested = _nested_cap_faces(loops, projected, low, high, keep_positive, cap_mode)
    if nested is not None:
        return nested
    # Positive half-space needs its cap facing -normal, negative needs +normal.
    desired = -normal if keep_positive else normal
    caps = list(loops)
    for indices in groups.values():
        # Bounded batches avoid large temporaries for many large rings.
        width = len(loops[indices[0]])
        chunk = max(1, 65536 // width)
        for start in range(0, len(indices), chunk):
            batch = indices[start:start + chunk]
            poly = coords[np.asarray([loops[i] for i in batch])]
            area = np.cross(poly, np.roll(poly, -1, axis=1)).sum(axis=1)
            # Same per-ring dot arithmetic as before (near-zero areas can
            # otherwise flip winding because of rounding).
            for i, vector in zip(batch, area):
                if np.dot(vector, desired) < 0:
                    caps[i] = list(reversed(loops[i]))
    return caps


def _check_cap_nesting(projected, low, high):
    """Sweep AABBs along their sparsest axis, testing only active candidates."""
    # For a few contours the vectorized scan is cheaper than sorting.
    if len(projected) < 64 or not (np.isfinite(low).all() and np.isfinite(high).all()):
        for i, poly in enumerate(projected):
            x, y = poly[0]
            candidates = np.flatnonzero(
                (low[:, 0] <= x) & (x <= high[:, 0]) &
                (low[:, 1] <= y) & (y <= high[:, 1]))
            for j in candidates:
                if i != j and _point_inside_2d(poly[0], projected[j]):
                    raise _NestedCapLoopsError('Fill detected nested cut loops (holes)')
        return
    span = high.max(axis=0) - low.min(axis=0)
    coverage = (high - low).sum(axis=0) / np.maximum(span, 1e-300)
    axis = int(np.argmin(coverage))
    other = 1 - axis
    starts = low[:, axis].tolist()
    ends = high[:, axis].tolist()
    lows = low[:, other].tolist()
    highs = high[:, other].tolist()
    points = [poly[0].tolist() for poly in projected]
    count = len(points)
    by_start = sorted(range(count), key=starts.__getitem__)
    by_end = sorted(range(count), key=ends.__getitem__)
    order = sorted(range(count), key=lambda i: points[i][axis])
    active = set()
    first = last = 0
    for i in order:
        x, y = points[i][axis], points[i][other]
        while first < count and starts[by_start[first]] <= x:
            active.add(by_start[first])
            first += 1
        while last < count and ends[by_end[last]] < x:
            active.discard(by_end[last])
            last += 1
        for j in active:
            if i != j and lows[j] <= y <= highs[j]:
                if _point_inside_2d(projected[i][0], projected[j]):
                    raise _NestedCapLoopsError('Fill detected nested cut loops (holes)')


def _is_concave(face, xyz, tolerance):
    """Detect reflex corners in a planar polygon without tiny NumPy allocations."""
    if len(face) <= 3:
        return False
    # Small n-gons dominate mesh cuts. For large faces, NumPy amortizes
    # its per-call setup better than a Python scalar loop.
    if len(face) > 16:
        p = xyz[face]
        vectors = np.roll(p, -1, axis=0) - p
        turns = np.cross(vectors, np.roll(vectors, -1, axis=0))
        normal = turns.sum(axis=0)
        if np.linalg.norm(normal) < tolerance * tolerance:
            return False
        signed_turns = turns @ normal
        eps = max(float(np.dot(normal, normal)) * 1e-12, 1e-24)
        return bool(np.any(signed_turns < -eps) and
                    np.any(signed_turns > eps))
    p = [xyz[i] for i in face]
    vectors = [p[(i + 1) % len(p)] - p[i] for i in range(len(p))]
    nx = ny = nz = 0.0
    crosses = []
    for i in range(len(face)):
        ax, ay, az = vectors[i]
        bx, by, bz = vectors[(i + 1) % len(face)]
        cx = ay * bz - az * by
        cy = az * bx - ax * bz
        cz = ax * by - ay * bx
        crosses.append((cx, cy, cz))
        nx += cx
        ny += cy
        nz += cz
    norm2 = nx * nx + ny * ny + nz * nz
    if norm2 < tolerance ** 4:
        return False
    eps = max(norm2 * 1e-12, 1e-24)
    pos = neg = False
    for cx, cy, cz in crosses:
        turn = cx * nx + cy * ny + cz * nz
        if turn < -eps:
            neg = True
        if turn > eps:
            pos = True
        if pos and neg:
            return True
    return False


def _earclip_face(face, xyz, tolerance):
    """Reuse Sverchok's proven n-gon ear-clipper only on concave cut faces."""
    try:
        from .mesh_intersections import _earclip
    except ImportError:
        from mesh_intersections import _earclip
    return _earclip(np.asarray(face, dtype=np.int64), xyz[face],
                    max(tolerance, 1e-10))


def _face_pieces(face_index, face, xyz, tolerance, quad_concave_flags,
                 cache=None):
    """Reuse plane-independent decomposition of crossing concave faces."""
    if len(face) <= 3:
        return [face]
    if cache is not None:
        if cache.get('decomposition_tolerance') != tolerance:
            cache['decomposition_tolerance'] = tolerance
            cache['face_pieces'] = {}
        pieces = cache['face_pieces']
        if face_index in pieces:
            return pieces[face_index]
    concave = (bool(quad_concave_flags[face_index]) if
               quad_concave_flags is not None and len(face) == 4
               else _is_concave(face, xyz, tolerance))
    result = _earclip_face(face, xyz, tolerance) if concave else [face]
    if cache is not None:
        pieces[face_index] = result
    return result


def _quad_concavity(xyz, quads, tolerance):
    """Batched scalar-equivalent reflex-corner test for crossing quads."""
    q = xyz[quads]
    # Same signed-turn definition as _is_concave, but batched for
    # the cut quads in a mixed mesh of polygons and n-gons.
    vectors = np.roll(q, -1, axis=1) - q
    turns = np.cross(vectors, np.roll(vectors, -1, axis=1))
    normals = turns.sum(axis=1)
    norm2 = np.sum(normals * normals, axis=1)
    signed_turns = np.sum(turns * normals[:, None, :], axis=2)
    eps = np.maximum(norm2 * 1e-12, 1e-24)
    decisions = ((norm2 >= tolerance**4) &
                 np.any(signed_turns < -eps[:, None], axis=1) &
                 np.any(signed_turns > eps[:, None], axis=1))
    # Near-zero turns and nearly degenerate normals may lie on a
    # floating-point decision boundary. Retain the scalar predicate.
    margin = np.maximum(eps * 16.0, norm2 * 1e-14)
    uncertain = (np.any(np.abs(signed_turns) <= margin[:, None], axis=1) |
                 (norm2 <= tolerance**4 * 16.0))
    for k in np.flatnonzero(uncertain):
        decisions[k] = _is_concave(quads[k], xyz, tolerance)
    return decisions


def _polygon_groups(polys):
    """Build dense index blocks once per polygon degree."""
    lengths = np.fromiter((len(f) for f in polys), dtype=np.int64,
                          count=len(polys))
    groups = []
    for size in np.unique(lengths):
        indices = np.flatnonzero(lengths == size)
        array = np.asarray([polys[int(j)] for j in indices], dtype=np.intp)
        groups.append((size, indices, array))
    return groups


def _cached_quad_concavity(xyz, quads, indices, count, tolerance, cache):
    """Reuse plane-independent concavity; invalidate when tolerance changes."""
    if cache is None:
        return _quad_concavity(xyz, quads, tolerance)
    if cache.get('tolerance') != tolerance:
        cache['tolerance'] = tolerance
        cache['known'] = np.zeros(count, dtype=np.bool_)
        cache['concave'] = np.zeros(count, dtype=np.bool_)
    known = cache['known']
    values = cache['concave']
    missing = ~known[indices]
    if np.any(missing):
        new_indices = indices[missing]
        values[new_indices] = _quad_concavity(xyz, quads[missing], tolerance)
        known[new_indices] = True
    return values[indices]


def _cached_polygon_groups(polys, cache):
    if cache is None:
        return _polygon_groups(polys)
    if 'groups' not in cache:
        cache['groups'] = _polygon_groups(polys)
    return cache['groups']


def _dense_face_flags(sides, array):
    """Classify a dense block of equal-degree polygons."""
    flags = sides[array]
    return np.any(flags > 0, axis=1), np.any(flags < 0, axis=1)


def _batch_face_flags_and_concavity(xyz, sides, polys, tolerance, *,
                                    cache=None):
    """Classify uniform-size groups within mixed face meshes without Python per-face probes.

    Return positive/negative and a quad concavity mask. Non-quad n-gons keep
    the original concavity predicate. This is only profitable for sizable meshes.
    """
    count = len(polys)
    groups = _cached_polygon_groups(polys, cache)
    positive = np.empty(count, dtype=np.bool_)
    negative = np.empty(count, dtype=np.bool_)
    quad_concave = np.zeros(count, dtype=np.bool_)
    for size, indices, array in groups:
        positive[indices], negative[indices] = _dense_face_flags(sides, array)
        if size == 4:
            # Only faces crossing the plane need concavity checks. The rest
            # are copied or dropped without clipping.
            crosses = positive[indices] & negative[indices]
            if not np.any(crosses):
                continue
            crossing_indices = indices[crosses]
            quad_concave[crossing_indices] = _cached_quad_concavity(
                xyz, array[crosses], crossing_indices, count, tolerance, cache)
    return positive, negative, quad_concave


def _face_edges(faces, vertex_count, *, array=None, keep_self=False):
    """Return lexicographically sorted unique undirected edges and flat corners.

    Dense face arrays avoid flattening in Python. Ragged rings use one flat
    buffer and reset successors at ring boundaries. Packed integer keys avoid
    the more costly two-column unique/sort operation.
    """
    if array is not None:
        corners = array.ravel()
        successor = np.roll(array, -1, axis=1).ravel()
    else:
        lengths = np.fromiter((len(f) for f in faces), dtype=np.intp,
                              count=len(faces))
        ends = np.cumsum(lengths)
        corners = np.fromiter((i for f in faces for i in f), dtype=np.int64,
                              count=int(ends[-1]) if len(ends) else 0)
        successor = np.roll(corners, -1)
        if len(ends):
            successor[ends - 1] = corners[ends - lengths]
    lo = np.minimum(corners, successor)
    hi = np.maximum(corners, successor)
    if not keep_self:
        valid = lo != hi
        lo, hi = lo[valid], hi[valid]
    if vertex_count <= 3037000499:
        keys = np.unique(lo * vertex_count + hi)
        edges = np.column_stack((keys // vertex_count, keys % vertex_count))
    else:
        edges = np.unique(np.column_stack((lo, hi)), axis=0)
    return edges, corners


def _remap_face_indices(faces, corners, mapping):
    """Remap output rings with a monotonic old-to-new vertex lookup."""
    # Native Python list lookup avoids per-corner NumPy scalar wrappers.
    lookup = mapping.tolist()
    return [[lookup[i] for i in face] for face in faces]


def _intersection_coordinates(xyz, signed, point, normal, pairs):
    """Evaluate intersections in first-encounter order, after clipping.

    Keep the scalar arithmetic for tiny batches. Larger batches use bounded
    chunks so temporary arrays do not grow with the full mesh size.
    """
    count = len(pairs)
    if not count:
        return xyz.copy()
    result = np.empty((len(xyz) + count, 3), dtype=np.float64)
    result[:len(xyz)] = xyz
    if count < 32:
        for i, (a, b) in enumerate(pairs, len(xyz)):
            s0, s1 = signed[a], signed[b]
            t = float(s0 / (s0 - s1))
            p = xyz[a] + t * (xyz[b] - xyz[a])
            result[i] = p - np.dot(p - point, normal) * normal
    else:
        for start in range(0, count, 65536):
            batch = np.asarray(pairs[start:start + 65536], dtype=np.intp)
            a, b = batch.T
            s0, s1 = signed[a], signed[b]
            t = s0 / (s0 - s1)
            pa = xyz[a]
            p = pa + t[:, None] * (xyz[b] - pa)
            # Avoid a BLAS thread launch for a three-component dot product.
            distance = np.einsum('ij,j->i', p - point, normal)
            result[len(xyz) + start:len(xyz) + start + len(batch)] = \
                p - distance[:, None] * normal
    return result


def _batch_clip_faces(polys, dense, sides, positive, negative, concave,
                      vertex_count, clear_inner, clear_outer):
    """Clip strict convex triangles/quads, preserving encounter and face order.

    If any crossing ring needs the general path, leave the entire mesh to it:
    interleaving scalar and batched cuts must not change shared vertex IDs.
    Mixed meshes with uniform crossing rings (e.g. capped prisms) are eligible.
    """
    if positive is None or (clear_inner and clear_outer):
        return None
    crossing = positive & negative
    indices = np.flatnonzero(crossing)
    if len(indices) < 384 or vertex_count > 3037000499:
        return None
    if dense is not None:
        if dense.shape[1] not in (3, 4):
            return None
        rings = dense[indices]
    else:
        selected = [polys[i] for i in indices.tolist()]
        width = len(selected[0])
        if width not in (3, 4) or any(len(f) != width for f in selected):
            return None
        rings = np.asarray(selected, dtype=np.int64)
    width = rings.shape[1]
    if width == 4 and (concave is None or np.any(concave[indices])):
        return None
    flags = sides[rings]
    if np.any(flags == 0):
        return None
    ordered = np.sort(rings, axis=1)
    if np.any(ordered[:, 1:] == ordered[:, :-1]):
        return None
    inside = flags > 0
    next_inside = np.roll(inside, -1, axis=1)
    crossings = inside != next_inside
    successors = np.roll(rings, -1, axis=1)
    a, b = rings[crossings], successors[crossings]
    keys = np.minimum(a, b) * vertex_count + np.maximum(a, b)
    _, first, inverse = np.unique(keys, return_index=True, return_inverse=True)
    order = np.argsort(first)
    first = first[order]
    remap = np.empty(len(order), dtype=np.int64)
    remap[order] = np.arange(len(order)) + vertex_count
    pairs = np.column_stack((a[first], b[first])).tolist()
    slots = np.empty((len(rings), 2 * width), dtype=np.int64)
    slots[:, ::2] = rings
    slots[:, 1::2] = -1
    slots[:, 1::2][crossings] = remap[inverse]
    masks = inside @ (1 << np.arange(width, dtype=np.int64))
    clipped = [None] * len(rings)
    for mask in np.unique(masks):
        local = np.flatnonzero(masks == mask)
        flags_row = [(int(mask) >> j) & 1 for j in range(width)]
        def columns(positive_side):
            result = []
            for j in range(width):
                if bool(flags_row[j]) == positive_side:
                    result.append(2*j)
                if flags_row[j] != flags_row[(j+1) % width]:
                    result.append(2*j+1)
            return result
        pos = slots[np.ix_(local, columns(True))].tolist() if not clear_outer else None
        neg = slots[np.ix_(local, columns(False))].tolist() if not clear_inner else None
        for k, i in enumerate(local.tolist()):
            clipped[i] = ([pos[k], neg[k]] if pos is not None and neg is not None
                          else [pos[k]] if pos is not None else [neg[k]])
    by_face = dict(zip(indices.tolist(), clipped))
    kept = crossing | ((~negative) if not clear_outer else False) | ((~positive) if not clear_inner else False)
    # Coplanar faces are kept regardless of the retained half-space.
    faces = []
    for i in np.flatnonzero(kept).tolist():
        result = by_face.get(i)
        if result is None:
            faces.append(polys[i])
        else:
            faces.extend(result)
    return faces, pairs


def _plane_parameters(plane_point, plane_normal, threshold):
    point = np.asarray(plane_point, dtype=np.float64).reshape(3)
    if not np.isfinite(point).all():
        raise ValueError('Bisect plane point must be finite')
    normal = np.asarray(plane_normal, dtype=np.float64).reshape(3).copy()
    magnitude = float(np.linalg.norm(normal))
    if magnitude <= 1e-15 or not np.isfinite(magnitude):
        raise ValueError('Bisect plane normal must be nonzero')
    normal /= magnitude
    threshold = float(threshold)
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError('Threshold must be nonnegative and finite')

    return point, normal, threshold


def _loose_edges(polys, dense, explicit_edges, explicit_array, vertex_count):
    """Filter polygon boundary edges, preserving explicit encounter order.

    Packed keys avoid allocating a Python tuple/set entry for every corner
    of large uniform face meshes. The scalar path remains for small or
    mixed-degree inputs. Self edges are treated exactly like the scalar path.
    """
    if dense is not None and len(polys) >= 128 and vertex_count <= 3037000499:
        a = dense.ravel()
        b = np.roll(dense,-1,axis=1).ravel()
        boundary = np.unique(np.minimum(a,b)*vertex_count+np.maximum(a,b))
        e = (explicit_array if explicit_array is not None else
             np.asarray(explicit_edges,dtype=np.int64))
        a,b = e.T
        keys = np.minimum(a,b)*vertex_count+np.maximum(a,b)
        # Explicit sort-based membership avoids a table whose size depends
        # on vertex_count squared. The mask retains the input order.
        loose = ~np.isin(keys,boundary,kind='sort')
        return [explicit_edges[i] for i in np.flatnonzero(loose).tolist()]
    boundary = {_edge(a,b) for face in polys
                for a,b in zip(face,face[1:]+face[:1])}
    return [edge for edge in explicit_edges if _edge(*edge) not in boundary]


def _prepare_topology(xyz, edge_pol, *, edges=None, edge_origins=None):
    # Regular triangles/quads support batch validation and classification;
    # mixed n-gons and one-shot iterators use the general Python path.
    geometries_array = None
    if edge_pol is not None:
        try:
            candidate = np.asarray(edge_pol, dtype=np.int64)
        except (TypeError, ValueError):
            candidate = None
        if candidate is not None and candidate.ndim == 2 and candidate.shape[1] >= 2:
            geometries_array = candidate
    if geometries_array is not None:
        geometries = geometries_array.tolist()
        is_faces = geometries_array.shape[1] > 2
        if (geometries_array.size and
                (geometries_array.min() < 0 or geometries_array.max() >= len(xyz))):
            raise ValueError('Invalid edge/face indices')
    else:
        geometries = [list(map(int, row)) for row in edge_pol] if edge_pol is not None else []
        is_faces = bool(geometries and len(geometries[0]) > 2)
        max_index = len(xyz)
        if is_faces:
            for row in geometries:
                if len(row) < 3 or min(row) < 0 or max(row) >= max_index:
                    raise ValueError('Invalid edge/face indices')
        else:
            for row in geometries:
                if len(row) != 2 or min(row) < 0 or max(row) >= max_index:
                    raise ValueError('Invalid edge/face indices')
    polys = geometries if is_faces else []
    wire_edges = [] if is_faces else geometries
    source_edges = wire_edges

    if edges is not None:
        # In the split-input API edge_pol denotes polygons. Explicit edges
        # can repeat polygon boundary edges; clip those through the polygon
        # path only, retaining the truly loose edges in encounter order.
        if wire_edges:
            raise ValueError('Polygons input requires faces with at least three indices')
        explicit_array, extra_faces, explicit_edges, _ = _prepare_topology(xyz, edges)
        if extra_faces:
            raise ValueError('Edges input requires pairs of indices')
        source_edges = explicit_edges
        if explicit_edges and polys:
            wire_edges = _loose_edges(polys, geometries_array, explicit_edges,
                                      explicit_array, len(xyz))
        else:
            wire_edges = explicit_edges

    if edge_origins is not None:
        # Keep the actual input row order, including duplicates. If there
        # are no explicit edges, define implicit indices by sorted pairs.
        if not source_edges:
            source_edges = sorted({_edge(a,b) for face in polys
                                   for a,b in zip(face,face[1:]+face[:1])
                                   if a != b})
        for i,(a,b) in enumerate(source_edges):
            edge_origins.setdefault(_edge(a,b),i)
    return geometries_array, polys, wire_edges, is_faces


def _validated_vertices(vertices):
    xyz = np.asarray(vertices, dtype=np.float64)
    if xyz.size and (xyz.ndim != 2 or xyz.shape[1] != 3 or
                     not np.isfinite(xyz).all()):
        raise ValueError('Vertices must be finite Nx3 coordinates')
    return xyz


class _SplitWork:
    """Transient, private plane data shared by exactly two half-space cuts."""

    def __init__(self, xyz, point, normal, threshold):
        self.signed = (xyz - point) @ normal
        self.sides = np.where(self.signed > threshold, 1,
                              np.where(self.signed < -threshold, -1, 0))
        self.face_flags = None
        self.batch_ready = False
        self.batch_halves = None
        self.pairs = None
        self.coords = None

    def clip_faces(self, polys, dense, positive, negative, concave,
                   vertex_count, clear_inner):
        """One vectorized clipping pass, preserving each half's face order."""
        if not self.batch_ready:
            combined = _batch_clip_faces(
                polys, dense, self.sides, positive, negative, concave,
                vertex_count, False, False)
            if combined is not None:
                faces, pairs = combined
                crossing = positive & negative
                # Both-sides clipping emits one face for untouched rings,
                # and positive then negative for each strict crossing ring.
                first = np.arange(len(polys)) + np.cumsum(crossing) - crossing
                pos_ids = first[positive | ~negative]
                neg_ids = (first + crossing)[negative | ~positive]
                self.batch_halves = (
                    ([faces[i] for i in pos_ids.tolist()], pairs),
                    ([faces[i] for i in neg_ids.tolist()], pairs))
            self.batch_ready = True
        if self.batch_halves is None:
            return None
        faces, pairs = self.batch_halves[0 if clear_inner else 1]
        # Each half may append loose-edge intersections and cap faces.
        return faces, pairs.copy()

    def intersection_coordinates(self, xyz, point, normal, pairs):
        # Preserve the exact encounter order of each ordinary half-space
        # operation. Reuse coordinates only when that order is identical.
        if self.pairs != pairs:
            self.coords = _intersection_coordinates(
                xyz, self.signed, point, normal, pairs)
            self.pairs = pairs.copy()
        return self.coords


def _finish_edge_origins(result, edge_origins, with_provenance):
    """Match surviving edges by vertex ancestry, not coordinate proximity.

    Each endpoint is either an original vertex or an interpolation on a
    single input edge. Both endpoints must belong to the same input edge.
    The input dictionary retains the original explicit edge row indices.
    """
    if edge_origins is None:
        return result
    if len(result.edges):
        sources = result.provenance.vertex_sources.tolist()
        def origin(a,b):
            x,y = sources[a]
            u,v = sources[b]
            lo,hi = min(x,y,u,v),max(x,y,u,v)
            if ((x != lo and x != hi) or (y != lo and y != hi) or
                    (u != lo and u != hi) or (v != lo and v != hi)):
                return -1
            return edge_origins.get((lo,hi),-1)
        result.original_edge = np.fromiter(
            (origin(a,b) for a,b in result.edges.tolist()),
            dtype=np.int64,count=len(result.edges))
    else:
        result.original_edge = np.empty(0,dtype=np.int64)
    if not with_provenance:
        result.provenance = None
    return result


class PreparedBisectMesh:
    """Snapshot of one mesh for independent cuts with multiple planes.

    Input coordinates and topology are copied once. Each result owns its
    vertices, edges and polygon lists. Cache unchanged edge topology,
    polygon-degree groups and plane-independent face decomposition (at the
    last tolerance), never clipped results.
    """

    def __init__(self, vertices, edge_pol, *, edges=None,
                 with_edge_provenance=False):
        self._xyz = _validated_vertices(vertices).copy()
        self._edge_origins = {} if with_edge_provenance else None
        self._edge_cache = {}
        self._classification_cache = {}
        if self._xyz.size:
            dense, polys, wires, is_faces = _prepare_topology(
                self._xyz, edge_pol, edges=edges, edge_origins=self._edge_origins)
            self._topology = (None if dense is None else dense.copy(),
                              polys, wires, is_faces)
        else:
            self._topology = None

    def bisect(self, plane_point, plane_normal, *, clear_inner=False,
               clear_outer=False, fill=False, threshold=1e-5, with_masks=False,
               with_provenance=False, cap_mode='NGONS'):
        if self._topology is None:
            return _finish_edge_origins(_empty(with_masks, with_provenance),
                                        self._edge_origins, with_provenance)
        point, normal, threshold = _plane_parameters(
            plane_point, plane_normal, threshold)
        result = _bisect_prepared(
            self._xyz, *self._topology, point, normal, threshold,
            clear_inner, clear_outer, fill, unchanged_cache=self._edge_cache,
            classification_cache=self._classification_cache, with_masks=with_masks,
            with_provenance=with_provenance or self._edge_origins is not None,
            cap_mode=cap_mode)
        # Some unchanged source polygons are borrowed internally; do not
        # expose them through mutable Sverchok socket output.
        result.faces = [face.copy() for face in result.faces]
        return _finish_edge_origins(result,self._edge_origins,with_provenance)

    def split(self, plane_point, plane_normal, *, fill=False, threshold=1e-5,
              with_masks=False, with_provenance=False, cap_mode='NGONS'):
        """Return (positive, negative), each with independent output storage.

        Share plane classification, eligible vectorized clipping and
        intersection coordinates, retaining the ordinary half-space order.
        Work is
        scoped to this call, never cached across different cuts.
        """
        if self._topology is None:
            return tuple(_finish_edge_origins(_empty(with_masks, with_provenance),
                                              self._edge_origins, with_provenance)
                         for _ in range(2))
        point, normal, threshold = _plane_parameters(
            plane_point, plane_normal, threshold)
        work = _SplitWork(self._xyz, point, normal, threshold)
        results = []
        for inner, outer in ((True,False),(False,True)):
            result = _bisect_prepared(
                self._xyz, *self._topology, point, normal, threshold,
                inner, outer, fill, unchanged_cache=self._edge_cache,
                classification_cache=self._classification_cache,
                with_masks=with_masks,
                with_provenance=with_provenance or self._edge_origins is not None,
                split_work=work, cap_mode=cap_mode)
            result.faces = [face.copy() for face in result.faces]
            results.append(_finish_edge_origins(result,self._edge_origins,with_provenance))
        positive, negative = results
        if np.shares_memory(positive.vertices, negative.vertices):
            negative.vertices = negative.vertices.copy()
        return positive, negative

    def section_surface(self, plane_point, plane_normal, *, threshold=1e-5,
                        with_masks=False, with_provenance=False, cap_mode='NGONS'):
        """Return the generated section surface, oriented along the normal.

        Extract only new cap faces of the negative half-space, not any
        original coplanar faces or loose wires. Open seams yield no faces.
        """
        return self.bisect(plane_point, plane_normal, clear_inner=True,
                           clear_outer=True, fill=True, threshold=threshold,
                           with_masks=with_masks, with_provenance=with_provenance,
                           cap_mode=cap_mode)


def _section_surface_from_cap(cap, coords, sides, signed, cut_pairs,
                              section_before_fill, with_masks, with_provenance):
    """Export just generated cap faces, using the original expanded IDs.

    The negative half-space uses a monotonic remapping of retained IDs.
    Building the same cap directly preserves the previous section ordering
    while avoiding the discarded half's edges, remapping and metadata.
    """
    if not cap:
        return _empty(with_masks, with_provenance)
    edges, corners = _face_edges(cap, len(coords))
    ids = np.unique(corners)
    mapping = np.full(len(coords), -1, dtype=np.int64)
    mapping[ids] = np.arange(len(ids))
    result = BisectResult(coords[ids], mapping[edges],
                          _remap_face_indices(cap, corners, mapping))
    return (_attach_metadata(result, sides, signed, ids, len(cap),
                             section_before_fill, cut_pairs, [],
                             with_masks=with_masks,
                             with_provenance=with_provenance)
            if with_masks or with_provenance else result)



def section_surface(vertices, edge_pol, plane_point, plane_normal, *,
                    threshold=1e-5, with_masks=False, with_provenance=False,
                    edges=None, cap_mode='NGONS', with_edge_provenance=False):
    return PreparedBisectMesh(vertices, edge_pol, edges=edges,
                              with_edge_provenance=with_edge_provenance).section_surface(
        plane_point, plane_normal, threshold=threshold, with_masks=with_masks,
        with_provenance=with_provenance, cap_mode=cap_mode)


def split_mesh(vertices, edge_pol, plane_point, plane_normal, *,
               fill=False, threshold=1e-5, with_masks=False,
               with_provenance=False, edges=None, cap_mode='NGONS',
               with_edge_provenance=False):
    """Split a mesh into independently indexed positive and negative pieces."""
    return PreparedBisectMesh(vertices, edge_pol, edges=edges,
                              with_edge_provenance=with_edge_provenance).split(
        plane_point, plane_normal, fill=fill, threshold=threshold,
        with_masks=with_masks, with_provenance=with_provenance, cap_mode=cap_mode)


def bisect_mesh(vertices, edge_pol, plane_point, plane_normal, *,
                clear_inner=False, clear_outer=False, fill=False, threshold=1e-5,
                with_masks=False, with_provenance=False, edges=None,
                cap_mode='NGONS', with_edge_provenance=False):
    """Cut a surface mesh with an infinite plane; return vertices/edges/faces.

    ``edge_pol`` accepts either edges (pairs) or faces (3+ indices), like
    Sverchok's existing Bisect node. When the separate ``edges`` keyword
    is supplied, ``edge_pol`` contains polygons only. Polygon boundary edges
    are inferred; explicit loose edges are preserved and cut with them.
    ``clear_inner`` removes signed-negative
    geometry; ``clear_outer`` removes signed-positive geometry. With both
    enabled only the section remains; Fill adds the generated cap surface
    instead of the unfilled section edges. With ``with_masks=True``,
    return aligned section, new-vertex, cap and face-side metadata.
    With ``with_provenance=True``, return source indices and interpolation
    factors. With ``with_edge_provenance=True``, return original edge row
    indices (first occurrence for duplicates), or -1 for generated edges.
    Without explicit edges, polygon boundary pairs sorted lexicographically
    define the original edge indices. In a partial explicit edge list, an
    unlisted polygon edge has index -1. Metadata never changes geometry.
    With Fill enabled, cap_mode='TRIANGLES' triangulates only the new caps;
    'NGONS' merges compatible cap triangles into simple polygons when holes
    prevent representing a filled region with one polygon.
    """
    xyz = np.asarray(vertices, dtype=np.float64)
    edge_origins = {} if with_edge_provenance else None
    if xyz.size == 0:
        return _finish_edge_origins(_empty(with_masks, with_provenance),
                                    edge_origins,with_provenance)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        raise ValueError('Vertices must be finite Nx3 coordinates')
    point, normal, threshold = _plane_parameters(
        plane_point, plane_normal, threshold)
    result = _bisect_prepared(
        xyz, *_prepare_topology(xyz, edge_pol, edges=edges, edge_origins=edge_origins),
        point, normal, threshold, clear_inner, clear_outer, fill,
        with_masks=with_masks, with_provenance=with_provenance or with_edge_provenance,
        cap_mode=cap_mode)
    return _finish_edge_origins(result,edge_origins,with_provenance)


def between_plane_steps(planes, *, invert=False):
    """Normalize and order two parallel planes.

    Default steps are successive cuts retaining the slab. With invert=True,
    the steps are two independent cuts retaining the exterior half-spaces.
    Apply both inverted steps to the original mesh, not successively.
    """
    planes = list(planes)
    if len(planes) != 2:
        raise ValueError('Between Planes requires exactly two planes per mesh')
    p0,n0,t0 = _plane_parameters(*planes[0])
    p1,n1,t1 = _plane_parameters(*planes[1])
    if np.linalg.norm(np.cross(n0,n1)) > 1e-7:
        raise ValueError('Between Planes requires parallel plane normals')
    distance = float((p1-p0) @ n0)
    if abs(distance) <= 1e-12:
        raise ValueError('Between Planes requires distinct planes')
    lower, upper = ((p0,t0),(p1,t1)) if distance > 0 else ((p1,t1),(p0,t0))
    if invert:
        if abs(distance) <= lower[1]+upper[1]:
            raise ValueError('Inverted Between Planes requires non-overlapping threshold bands')
        return [(lower[0],n0,lower[1],False,True),
                (upper[0],n0,upper[1],True,False)]
    return [(lower[0],n0,lower[1],True,False),
            (upper[0],n0,upper[1],False,True)]


def bisect_sequence(vertices, edge_pol, steps, *, edges=None, fill=False,
                    with_masks=False, with_provenance=False, cap_mode='NGONS',
                    with_edge_provenance=False):
    """Return only the final mesh after successive half-space cuts.

    Steps are (point, normal, threshold, clear_inner, clear_outer).
    Vertex, edge and face origins refer to the first input mesh. Cut vertex, new
    vertex and cap masks are cumulative; cut edges and face side describe
    the last plane. Multi-source weights use sparse original-vertex rows.
    """
    steps = list(steps)
    if not steps:
        raise ValueError('Sequential requires at least one plane')
    if len(steps) == 1:
        point,normal,threshold,inner,outer = steps[0]
        return bisect_mesh(vertices,edge_pol,point,normal,edges=edges,
                           fill=fill,threshold=threshold,clear_inner=inner,
                           clear_outer=outer,with_masks=with_masks,
                           with_provenance=with_provenance, cap_mode=cap_mode,
                           with_edge_provenance=with_edge_provenance)
    track_origins = with_masks or with_provenance
    original_vertex = original_face = lineage = None
    previous_cut_vertices = None
    original_edge = None
    for point,normal,threshold,inner,outer in steps:
        result = bisect_mesh(vertices,edge_pol,point,normal,edges=edges,
                             fill=fill,threshold=threshold,clear_inner=inner,
                             clear_outer=outer,
                             with_masks=with_masks,
                             with_provenance=track_origins, cap_mode=cap_mode,
                             with_edge_provenance=with_edge_provenance)
        if with_edge_provenance:
            current_edge = result.original_edge
            if original_edge is not None:
                kept = current_edge >= 0
                current_edge[kept] = original_edge[current_edge[kept]]
            original_edge = current_edge
        if track_origins:
            local = result.provenance
            if with_masks:
                current = result.masks.cut_vertices
                cumulative = current.copy()
                if previous_cut_vertices is not None:
                    kept = local.original_vertex >= 0
                    cumulative[kept] |= previous_cut_vertices[local.original_vertex[kept]]
                previous_cut_vertices = cumulative
                result.last_cut_vertices = current
                result.masks.cut_vertices = cumulative
            if original_vertex is None:
                original_vertex = local.original_vertex.copy()
                original_face = local.original_face.copy()
            else:
                ov = local.original_vertex.copy()
                of = local.original_face.copy()
                kept = ov >= 0
                ov[kept] = original_vertex[ov[kept]]
                kept = of >= 0
                of[kept] = original_face[of[kept]]
                original_vertex,original_face = ov,of
            if with_provenance:
                lineage = _source_rows(local,lineage)
        vertices,edge_pol,edges = result.vertices,result.faces,result.edges
    if with_masks:
        result.masks.new_vertices = original_vertex == -1
        result.masks.cap_faces = original_face == -1
    if with_provenance:
        # Pair interpolation is not representable for more than two sources.
        # The node rejects pair sockets in that case, rather than emit these
        # internal sentinel values. weighted_sources remains lossless.
        pairs = np.full((len(vertices),2),-1,dtype=np.int64)
        factors = np.full(len(vertices),np.nan,dtype=np.float64)
        for i,row in enumerate(lineage):
            if len(row) == 1:
                pairs[i] = next(iter(row))
                factors[i] = 0.
            elif len(row) == 2:
                pairs[i] = list(row)
                factors[i] = list(row.values())[1]
        result.provenance = BisectProvenance(
            original_vertex,pairs,factors,original_face)
        result.lineage = lineage
    else:
        result.provenance = None
    return result


def _bisect_prepared(xyz, geometries_array, polys, wire_edges, is_faces,
                     point, normal, threshold, clear_inner, clear_outer, fill,
                     *, unchanged_cache=None, classification_cache=None,
                     with_masks=False, with_provenance=False, split_work=None,
                     cap_mode='NGONS'):
    section_surface = fill and clear_inner and clear_outer
    if section_surface:
        # Clip the negative side to identify the exact same new cap faces,
        # but export only those faces (not the intermediate half-mesh).
        clear_inner, clear_outer = False, True
    if split_work is None:
        signed = (xyz - point) @ normal
        sides = np.where(signed > threshold, 1, np.where(signed < -threshold, -1, 0))
    else:
        signed, sides = split_work.signed, split_work.sides
    # A bisect that leaves all mesh geometry unchanged is by far the common
    # fast path when slicing objects with a list of matrices.
    keep_both = not clear_inner and not clear_outer
    unchanged = keep_both and not (1 in sides and -1 in sides)
    if clear_inner != clear_outer:
        # A plane entirely outside the retained half-space needs neither
        # clipping nor topology reconstruction. Keep the existing behavior
        # for on-plane vertices and for caps within the wider Fill tolerance.
        low, high = sides.min(), sides.max()
        if (clear_inner and high < 0) or (clear_outer and low > 0):
            return _empty(with_masks, with_provenance)
        all_kept = low >= 0 if clear_inner else high <= 0
        if all_kept and (not fill or np.min(np.abs(signed)) >
                         max(threshold * 2, 1e-12)):
            unchanged = True
    if unchanged:
        if section_surface:
            # There is no newly generated cap on an unchanged half.
            return _empty(with_masks, with_provenance)
        # Keep-both intentionally preserves face self-edges, whereas
        # single-side output omits them. Cache these variants separately.
        if unchanged_cache is not None and keep_both in unchanged_cache:
            result = BisectResult(xyz.copy(), unchanged_cache[keep_both].copy(), polys)
            return (_attach_metadata(result, sides, signed, with_masks=with_masks,
                                     with_provenance=with_provenance)
                    if with_masks or with_provenance else result)
        if is_faces and len(polys) >= 128:
            mesh_edges, _ = _face_edges(polys, len(xyz),
                                        array=geometries_array, keep_self=keep_both)
            if wire_edges:
                wires = np.sort(np.asarray(wire_edges, dtype=np.int64), axis=1)
                mesh_edges = np.unique(np.concatenate((mesh_edges, wires)), axis=0)
        else:
            mesh_edges = set(_edge(a, b) for face in polys
                             for a, b in zip(face, face[1:] + face[:1])
                             if keep_both or a != b)
            mesh_edges.update(_edge(*edge) for edge in wire_edges)
            mesh_edges = np.asarray(sorted(mesh_edges), dtype=np.int64).reshape(-1, 2)
        if unchanged_cache is not None:
            unchanged_cache[keep_both] = mesh_edges.copy()
        result = BisectResult(xyz.copy(), mesh_edges, polys)
        return (_attach_metadata(result, sides, signed, with_masks=with_masks,
                                     with_provenance=with_provenance)
                    if with_masks or with_provenance else result)

    # Classify all equally sized faces in one NumPy operation. Delayed until
    # after the unchanged-mesh fast path to avoid unnecessary allocations.
    if split_work is not None and split_work.face_flags is not None:
        positive_flags, negative_flags, quad_concave_flags = split_work.face_flags
    else:
        quad_concave_flags = None
        if is_faces and geometries_array is not None and len(polys) >= 32:
            positive_flags, negative_flags = _dense_face_flags(sides, geometries_array)
            if geometries_array.shape[1] == 4 and len(polys) >= 64:
                crossing = positive_flags & negative_flags
                quad_concave_flags = np.zeros(len(polys), dtype=np.bool_)
                if np.any(crossing):
                    quad_concave_flags[crossing] = _cached_quad_concavity(
                        xyz, geometries_array[crossing], np.flatnonzero(crossing),
                        len(polys), threshold, classification_cache)
        elif is_faces and len(polys) >= 64:
            if classification_cache is None:
                positive_flags, negative_flags, quad_concave_flags = \
                    _batch_face_flags_and_concavity(xyz, sides, polys, threshold)
            else:
                positive_flags, negative_flags, quad_concave_flags = \
                    _batch_face_flags_and_concavity(
                        xyz, sides, polys, threshold, cache=classification_cache)
        else:
            positive_flags = negative_flags = None
        if split_work is not None:
            split_work.face_flags = (positive_flags, negative_flags, quad_concave_flags)

    n = len(xyz)
    cut_pairs = []
    # Only the section and cap algorithms read the expanded distances.
    need_distances = (clear_inner and clear_outer) or (fill and clear_inner != clear_outer)
    signed_list = signed.tolist() if need_distances else None
    cut_cache = {}
    # Python-native side flags avoid thousands of NumPy scalar wrappers inside
    # the edge and polygon loops. The batched paths above still use arrays.
    side_values = sides.tolist()

    def cross(a, b):
        # Every incident polygon and loose edge must use one crossing vertex.
        if side_values[a] == 0:
            return a
        if side_values[b] == 0:
            return b
        key = _edge(a, b)
        if key in cut_cache:
            return cut_cache[key]
        # Allocate the index now; geometry is computed in a batch below.
        idx = n + len(cut_pairs)
        cut_pairs.append((a, b))
        if signed_list is not None:
            signed_list.append(0.)
        cut_cache[key] = idx
        return idx

    def clip(face, positive):
        # For a crossing quad with strictly off-plane, distinct vertex IDs,
        # there can be no consecutive duplicates to remove. Concave quads
        # are triangulated by the caller before clipping.
        if len(face) == 4:
            a, b, c, d = face
            sa, sb, sc, sd = (side_values[a], side_values[b],
                              side_values[c], side_values[d])
            if (sa and sb and sc and sd and
                    a != b and a != c and a != d and
                    b != c and b != d and c != d):
                if positive:
                    ia, ib, ic, id_ = sa > 0, sb > 0, sc > 0, sd > 0
                else:
                    ia, ib, ic, id_ = sa < 0, sb < 0, sc < 0, sd < 0
                output = []
                if ia:
                    output.append(a)
                if ia != ib:
                    output.append(cross(a, b))
                if ib:
                    output.append(b)
                if ib != ic:
                    output.append(cross(b, c))
                if ic:
                    output.append(c)
                if ic != id_:
                    output.append(cross(c, d))
                if id_:
                    output.append(d)
                if id_ != ia:
                    output.append(cross(d, a))
                return output
        output = []
        for a, b in zip(face, face[1:] + face[:1]):
            ia = side_values[a] >= 0 if positive else side_values[a] <= 0
            ib = side_values[b] >= 0 if positive else side_values[b] <= 0
            if ia:
                output.append(a)
            if ia != ib:
                # Splitting from (or to) an on-plane vertex needs no new point.
                output.append(cross(a, b))
        return _valid_ring(output)

    faces = []
    face_sources = [] if with_provenance else None
    section_edges = set()
    section_only = clear_inner and clear_outer
    section_has_on_plane = section_only and (0 in sides)
    if split_work is None:
        batch = _batch_clip_faces(polys, geometries_array, sides, positive_flags,
                                  negative_flags, quad_concave_flags, n,
                                  clear_inner, clear_outer)
    else:
        batch = split_work.clip_faces(polys, geometries_array, positive_flags,
                                      negative_flags, quad_concave_flags, n,
                                      clear_inner)
    if batch is not None:
        faces, cut_pairs = batch
        if with_provenance:
            # Batched clipping retains source-face encounter order. Strict
            # crossing rings yield one face per retained side; coplanar
            # faces occur once, even when both sides are retained.
            crossing = positive_flags & negative_flags
            if keep_both:
                counts = 1 + crossing.astype(np.int64)
            elif clear_inner:
                counts = (positive_flags | ~negative_flags).astype(np.int64)
            else:
                counts = (negative_flags | ~positive_flags).astype(np.int64)
            face_sources = np.repeat(np.arange(len(polys)), counts).tolist()
        if signed_list is not None:
            signed_list.extend([0.] * len(cut_pairs))
    else:
        for face_index, source_face in enumerate(polys):
            if with_provenance:
                before = len(faces)
            if positive_flags is not None:
                has_pos = positive_flags[face_index]
                has_neg = negative_flags[face_index]
            else:
                has_pos = has_neg = False
                for i in source_face:
                    s = side_values[i]
                    if s > 0:
                        has_pos = True
                    elif s < 0:
                        has_neg = True
                    if has_pos and has_neg:
                        break
            if section_only:
                # A concave face may meet the plane in several disjoint
                # intervals. Clip its ear triangles rather than introduce
                # a fictitious edge across the gap.
                if has_pos and has_neg:
                    pieces = _face_pieces(face_index, source_face, xyz, threshold,
                                          quad_concave_flags, classification_cache)
                    for piece in pieces:
                        clipped = clip(piece, True)
                        for a, b in zip(clipped, clipped[1:] + clipped[:1]):
                            if (a != b and abs(signed_list[a]) <= threshold
                                    and abs(signed_list[b]) <= threshold):
                                section_edges.add(_edge(a, b))
                        if section_has_on_plane:
                            # Clipping may discard a two-vertex ring. Keep
                            # existing on-plane edges even in that case.
                            section_edges.update(
                                _edge(a, b) for a, b in zip(piece, piece[1:] + piece[:1])
                                if a != b and side_values[a] == side_values[b] == 0)
                elif not has_pos and not has_neg:
                    section_edges.update(_edge(a, b) for a, b in
                                         zip(source_face, source_face[1:] + source_face[:1]))
                elif section_has_on_plane:
                    section_edges.update(
                        _edge(a, b) for a, b in zip(source_face, source_face[1:] + source_face[:1])
                        if a != b and side_values[a] == side_values[b] == 0)
                continue
            if not has_pos and not has_neg:
                faces.append(source_face)
            elif has_pos and not has_neg:
                if not clear_outer:
                    faces.append(source_face)
            elif has_neg and not has_pos:
                if not clear_inner:
                    faces.append(source_face)
            else:
                # A concave polygon can intersect the half-plane in disconnected
                # pieces; Sutherland-Hodgman would otherwise bridge the gaps.
                pieces = _face_pieces(face_index, source_face, xyz, threshold,
                                      quad_concave_flags, classification_cache)
                for face in pieces:
                    if not clear_outer:
                        pos = clip(face, True)
                        if pos:
                            faces.append(pos)
                    if not clear_inner:
                        neg = clip(face, False)
                        if neg:
                            faces.append(neg)
            if with_provenance:
                face_sources.extend([face_index] * (len(faces) - before))

    edges_set = set()
    wire_cut_points = set()
    batch_topology = len(faces) >= 128
    if not batch_topology:
        edges_set.update(_edge(a, b) for face in faces
                         for a, b in zip(face, face[1:] + face[:1]) if a != b)
    edges_set.update(section_edges)
    for a, b in wire_edges:
        ia, ib = side_values[a], side_values[b]
        if ia * ib < 0:
            k = cross(a, b)
            if clear_inner and clear_outer:
                wire_cut_points.add(k)
                continue
            if not clear_outer:
                edges_set.add(_edge(k, a if ia > 0 else b))
            if not clear_inner:
                edges_set.add(_edge(k, a if ia < 0 else b))
        elif (not clear_inner or (ia >= 0 and ib >= 0)) and \
             (not clear_outer or (ia <= 0 and ib <= 0)):
            edges_set.add(_edge(a, b))

    if split_work is None:
        coords = _intersection_coordinates(xyz, signed, point, normal, cut_pairs)
    else:
        coords = split_work.intersection_coordinates(xyz, point, normal, cut_pairs)

    cap_count = 0
    section_before_fill = None
    if fill and not (clear_inner and clear_outer) and (clear_inner != clear_outer):
        cap = _cap_loops(faces, coords, signed_list, normal,
                         threshold, keep_positive=clear_inner, cap_mode=cap_mode)
        if cap_mode == 'TRIANGLES' and cap:
            try:
                from .mesh_bisect_caps import triangulate_cap_faces
            except ImportError:
                from mesh_bisect_caps import triangulate_cap_faces
            cap = triangulate_cap_faces(cap, coords, normal)
        elif cap_mode not in ('NGONS','TRIANGLES'):
            raise ValueError('Unknown cap mode: ' + str(cap_mode))
        if with_masks and cap:
            cap_count = len(cap)
            # Classify using the same tolerance as the clipping operation.
            # Fill itself can consider a slightly wider tolerance.
            section_before_fill = set(edges_set)
            if batch_topology:
                section_before_fill.update(
                    _edge(a,b) for face in faces
                    for a,b in zip(face,face[1:]+face[:1])
                    if abs(signed_list[a]) <= threshold and
                    abs(signed_list[b]) <= threshold)
        if section_surface:
            return _section_surface_from_cap(
                cap, coords, sides, signed, cut_pairs, section_before_fill,
                with_masks, with_provenance)
        for ring in cap:
            faces.append(ring)
            if not batch_topology:
                edges_set.update(_edge(a, b) for a, b in zip(ring, ring[1:] + ring[:1]))

    if batch_topology:
        # Merge explicit wire edges into the polygon edge set before remapping.
        # Pure face meshes retain the original fast path and sorted indices.
        mesh_edges, corners = _face_edges(faces, len(coords))
        if edges_set:
            extra = np.asarray(sorted(edges_set), dtype=np.int64).reshape(-1, 2)
            mesh_edges = np.unique(np.concatenate((mesh_edges, extra)), axis=0)
        retained = np.ones(len(coords), dtype=np.bool_)
        retained[n:] = False
        if clear_inner:
            retained[:n] = sides >= 0
        elif clear_outer:
            retained[:n] = sides <= 0
        retained[corners] = True
        if edges_set:
            retained[mesh_edges.ravel()] = True
        ids = np.flatnonzero(retained)
        coordinates = coords
        if len(ids) == len(coords):
            result = BisectResult(coordinates, mesh_edges, faces)
            return (_attach_metadata(result, sides, signed, None, cap_count,
                                     section_before_fill, cut_pairs, face_sources,
                                     with_masks=with_masks,
                                     with_provenance=with_provenance)
                    if with_masks or with_provenance else result)
        mapping = (np.cumsum(retained, dtype=np.int64) - 1)
        result = BisectResult(coordinates[ids], mapping[mesh_edges],
                              _remap_face_indices(faces, corners, mapping))
        return (_attach_metadata(result, sides, signed, ids, cap_count,
                                 section_before_fill, cut_pairs, face_sources,
                                 with_masks=with_masks,
                                 with_provenance=with_provenance)
                if with_masks or with_provenance else result)

    if clear_inner and clear_outer:
        # Retain section edges and on-plane vertices, including isolated ones.
        retain = {i for i in range(n) if side_values[i] == 0}
        retain.update(wire_cut_points)
    elif clear_inner:
        retain = {i for i in range(n) if side_values[i] >= 0}
    elif clear_outer:
        retain = {i for i in range(n) if side_values[i] <= 0}
    else:
        retain = set(range(n))
    retain.update(i for face in faces for i in face)
    retain.update(i for edge in edges_set for i in edge)
    if not retain:
        return _empty(with_masks, with_provenance)
    sorted_edges = sorted(edges_set)
    if len(retain) == len(coords):
        result = BisectResult(coords,
                              np.asarray(sorted_edges, dtype=np.int64).reshape(-1, 2),
                              faces)
        return (_attach_metadata(result, sides, signed, None, cap_count,
                                     section_before_fill, cut_pairs, face_sources,
                                     with_masks=with_masks,
                                     with_provenance=with_provenance)
                if with_masks or with_provenance else result)
    ids = sorted(retain)
    mapping = {old: new for new, old in enumerate(ids)}
    # The mapping is monotonic and edges are already sorted and canonical.
    result = BisectResult(
        coords[ids],
        np.asarray([(mapping[a], mapping[b]) for a, b in sorted_edges],
                   dtype=np.int64).reshape(-1, 2),
        [[mapping[i] for i in face] for face in faces],
    )
    return (_attach_metadata(result, sides, signed, ids, cap_count,
                                 section_before_fill, cut_pairs, face_sources,
                                 with_masks=with_masks,
                                 with_provenance=with_provenance)
            if with_masks or with_provenance else result)
