# SPDX-License-Identifier: GPL-3.0-or-later
"""polygon recovery, with grouped NumPy geometry calculations.

The topology rules and deterministic face order match mesh_cut._restore_polygons.
This module deliberately does not alter the shared mesh-cut implementation.
"""
from __future__ import annotations

import numpy as np


def _edge_key(a, b):
    a, b = int(a), int(b)
    return (a, b) if a < b else (b, a)


def _areas(vertices, faces):
    """Signed-independent polygon fan areas, grouped by polygon vertex count.

    Evaluate each side count as a NumPy batch rather than allocating many
    small temporary arrays inside the source-polygon recovery loop.
    """
    area = np.zeros(len(faces), dtype=np.float64)
    buckets = {}
    for i, face in enumerate(faces):
        if len(face) >= 3:
            buckets.setdefault(len(face), []).append(i)
    for sides, indices in buckets.items():
        # Batch to avoid large transient allocations with huge uniform meshes.
        for start in range(0, len(indices), 4096):
            fi = indices[start:start + 4096]
            face_indices = np.asarray([faces[i] for i in fi], dtype=np.intp)
            xyz = vertices[face_indices]
            ab = xyz[:, 1:-1] - xyz[:, 0:1]
            ac = xyz[:, 2:] - xyz[:, 0:1]
            magnitudes = np.linalg.norm(np.cross(ab, ac), axis=2)
            area[fi] = .5 * magnitudes.sum(axis=1)
    return area


def _mergeable_sources(vertices, source_faces, origins, tolerance):
    """Match the original plane test, batching ordinary triangles and quads.

    Nearly zero first normals use the precise original fallback: the second
    ear may be the first nondegenerate one on a polygon with collinear points.
    """
    source_faces = [list(map(int, f)) for f in source_faces]
    result = {}
    batches = {3: [], 4: []}
    for oid in set(map(int, origins)):
        face = source_faces[oid]
        if len(face) in batches:
            batches[len(face)].append(oid)
        else:
            result[oid] = _mergeable_scalar(vertices, face, tolerance)
    for count, ids in batches.items():
        for start in range(0, len(ids), 4096):
            selected = ids[start:start + 4096]
            if not selected:
                continue
            coord = vertices[np.asarray([source_faces[i] for i in selected], dtype=np.intp)]
            normal = np.cross(coord[:, 1] - coord[:, 0], coord[:, 2] - coord[:, 0])
            length = np.linalg.norm(normal, axis=1)
            good = length > tolerance * tolerance
            if count == 4:
                # The original compares the maximum *unnormalized* plane residual.
                residual = np.abs(np.einsum('ni,ni->n', coord[:, 3] - coord[:, 0], normal))
                good &= residual <= tolerance * length * 2.0
            for i, oid in enumerate(selected):
                if length[i] <= tolerance * tolerance:
                    result[oid] = _mergeable_scalar(vertices, source_faces[oid], tolerance)
                else:
                    result[oid] = bool(good[i])
    return result


def _mergeable_scalar(vertices, face, tolerance):
    if len(face) < 3:
        return False
    xyz = vertices[face]
    normal = None
    for i in range(1, len(face) - 1):
        normal = np.cross(xyz[i] - xyz[0], xyz[i + 1] - xyz[0])
        if np.linalg.norm(normal) > tolerance * tolerance:
            break
    return not (normal is None or np.linalg.norm(normal) <= tolerance * tolerance or
                np.max(np.abs((xyz - xyz[0]) @ normal)) > tolerance * np.linalg.norm(normal) * 2)


def restore_polygons_v2(vertices, faces, origins, cut_edges, source_faces, tolerance):
    """Recover V2 original polygons without dissolving seams or modifying verts.

    Matches the shared restorer's behavior on holes, slits, degenerate source
    polygons, nonplanar sources and disconnected fans. Only V2 calls this.
    """
    count = len(faces)
    if count < 2:
        return faces, np.asarray(origins, dtype=np.int64)
    origin_ids = np.asarray(origins, dtype=np.int64)
    source_faces = [list(map(int, f)) for f in source_faces]
    can_merge = _mergeable_sources(vertices, source_faces, origin_ids, tolerance)

    # Cache directed half-edges for the boundary stage as well as the DSU;
    # the shared implementation builds and hashes them a second time.
    adjacency = {}
    face_edges = []
    for fi, face in enumerate(faces):
        directed = []
        for j in range(len(face)):
            a, b = int(face[j]), int(face[(j + 1) % len(face)])
            key = _edge_key(a, b)
            directed.append((key, (a, b)))
            adjacency.setdefault(key, []).append(fi)
        face_edges.append(directed)

    parent = list(range(count))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    for edge, incident in adjacency.items():
        if len(incident) != 2 or edge in cut_edges:
            continue
        a, b = incident
        oid = int(origin_ids[a])
        if oid == int(origin_ids[b]) and can_merge.get(oid, False):
            union(a, b)

    groups = {}
    for i in range(count):
        groups.setdefault(find(i), []).append(i)

    # Fan area for each input triangle/face is computed in NumPy batches;
    # sums by group preserve the original face iteration order.
    face_areas = _areas(vertices, faces)

    def boundary_polygon(indices):
        occurrences = {}
        for fi in indices:
            for key, directed in face_edges[fi]:
                occurrences.setdefault(key, []).append(directed)
        boundary = []
        for edge, directed in occurrences.items():
            if edge in cut_edges and len(directed) != 1:
                return None
            if len(directed) == 1:
                boundary.append(directed[0])
            elif len(directed) != 2 or directed[0] != directed[1][::-1]:
                return None
        if len(boundary) < 3:
            return None
        successor = {}
        incoming = set()
        for a, b in boundary:
            if a in successor or b in incoming:
                return None
            successor[a] = b
            incoming.add(b)
        if set(successor) != incoming:
            return None
        oid = int(origin_ids[indices[0]])
        start = next((int(v) for v in source_faces[oid] if int(v) in successor), boundary[0][0])
        polygon = []
        v = start
        for _ in boundary:
            if v in polygon:
                return None
            polygon.append(v)
            v = successor[v]
        if v != start or len(polygon) != len(successor):
            return None
        coords = vertices[polygon]
        total_area = np.cross(coords, np.roll(coords, -1, axis=0)).sum(axis=0)
        ng_area = .5 * np.linalg.norm(total_area)
        tri_area = 0.0
        for fi in indices:
            tri_area += float(face_areas[fi])
        if abs(ng_area - tri_area) > max(tolerance * 10 * max(1.0, np.sqrt(tri_area)), tri_area * 1e-7):
            return None
        return polygon

    recovered = {}
    for ids in groups.values():
        oid = int(origin_ids[ids[0]])
        if not can_merge.get(oid, False) or len(ids) < 2:
            continue
        polygon = boundary_polygon(ids)
        if polygon is not None:
            recovered[ids[0]] = (polygon, ids)
    suppressed = {i for poly, ids in recovered.values() for i in ids[1:]}
    out_faces, out_origins = [], []
    for i, face in enumerate(faces):
        if i in suppressed:
            continue
        out_faces.append(recovered[i][0] if i in recovered else face)
        out_origins.append(int(origin_ids[i]))
    return out_faces, np.asarray(out_origins, dtype=np.int64)


__all__ = ['restore_polygons_v2']
