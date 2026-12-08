# SPDX-License-Identifier: GPL-3.0-or-later
"""Batched boundary and winding classification for closed mesh Booleans.

This module intentionally leaves the shared cutting/intersection kernels
untouched. Numba is optional; the established scalar classifier remains the fallback.
"""
from __future__ import annotations

import numpy as np

try:
    from . import mesh_boolean_helpers as _common
except ImportError:
    import mesh_boolean_helpers as _common

try:
    from numba import njit
except ImportError:
    njit = None

HAS_CLASSIFICATION_NUMBA = njit is not None and _common._winding_inside_fast is not None


if HAS_CLASSIFICATION_NUMBA:
    @njit(cache=True)
    def _surface_mask_kernel(points, origins, ab, ac, normals, mins, maxs,
                             normal_sq, ab_sq, ac_sq, ab_ac, determinants,
                             tolerance):
        """Numba equivalent of the point-on-triangle surface predicate, batched.

        Precomputed triangle geometry is reused across every face sample.
        No fastmath: predicate thresholds must match the original classifier.
        """
        flags = np.zeros(len(points), dtype=np.bool_)
        pad = tolerance * 2.5
        pad2 = pad * pad
        tol4 = tolerance ** 4
        for k in range(len(points)):
            x, y, z = points[k, 0], points[k, 1], points[k, 2]
            for i in range(len(origins)):
                if (x < mins[i, 0] - pad or x > maxs[i, 0] + pad or
                    y < mins[i, 1] - pad or y > maxs[i, 1] + pad or
                    z < mins[i, 2] - pad or z > maxs[i, 2] + pad):
                    continue
                if normal_sq[i] <= tol4:
                    continue
                px = x - origins[i, 0]
                py = y - origins[i, 1]
                pz = z - origins[i, 2]
                distance = px * normals[i, 0] + py * normals[i, 1] + pz * normals[i, 2]
                if distance * distance > pad2 * normal_sq[i]:
                    continue
                det = determinants[i]
                if det <= tol4:
                    continue
                ap_ab = px * ab[i, 0] + py * ab[i, 1] + pz * ab[i, 2]
                ap_ac = px * ac[i, 0] + py * ac[i, 1] + pz * ac[i, 2]
                u = (ap_ab * ac_sq[i] - ap_ac * ab_ac[i]) / det
                v = (ap_ac * ab_sq[i] - ap_ab * ab_ac[i]) / det
                if u >= -1e-7 and v >= -1e-7 and u + v <= 1.0 + 1e-7:
                    flags[k] = True
                    break
        return flags

    @njit(cache=True)
    def _winding_mask_kernel(points, triangles, tolerance):
        flags = np.empty(len(points), dtype=np.bool_)
        for i in range(len(points)):
            flags[i] = _common._winding_inside_fast(points[i], triangles, tolerance)
        return flags
else:
    _surface_mask_kernel = None
    _winding_mask_kernel = None


def surface_mask(points, triangles, tolerance):
    """Evaluate the scalar on-surface predicate for multiple points in one call.

    This is also callable by standalone regressions. Use the scalar implementation
    when acceleration is unavailable.
    """
    points = np.ascontiguousarray(points, dtype=np.float64).reshape(-1, 3)
    tris = np.ascontiguousarray(triangles, dtype=np.float64).reshape(-1, 3, 3)
    if len(points) == 0:
        return np.empty(0, dtype=np.bool_)
    if not len(tris):
        return np.zeros(len(points), dtype=np.bool_)
    if not HAS_CLASSIFICATION_NUMBA:
        mi = tris.min(axis=1)
        ma = tris.max(axis=1)
        return np.array([_common._point_on_surface(p, tris, tolerance, mi, ma)
                         for p in points], dtype=np.bool_)
    origins = tris[:, 0]
    ab = tris[:, 1] - origins
    ac = tris[:, 2] - origins
    normal = np.cross(ab, ac)
    nsq = np.einsum('ij,ij->i', normal, normal)
    absq = np.einsum('ij,ij->i', ab, ab)
    acsq = np.einsum('ij,ij->i', ac, ac)
    abac = np.einsum('ij,ij->i', ab, ac)
    det = absq * acsq - abac * abac
    return _surface_mask_kernel(points, origins, ab, ac, normal,
                                tris.min(axis=1), tris.max(axis=1),
                                nsq, absq, acsq, abac, det, tolerance)


def face_selection_v2(cut, other_tris, operation, source, tolerance, extent,
                      use_numba=None):
    """Return the same face selection as the scalar fallback, batching repeated boundary queries.

    Coincident-face orientation/side probes and A-wins-ties are unchanged.
    Disabling Numba uses the established scalar classifier for exact fallback.
    """
    if not HAS_CLASSIFICATION_NUMBA or use_numba is False:
        return _common._face_selection(cut, other_tris, operation, source,
                                   tolerance, extent, use_numba)

    triangles = np.ascontiguousarray(other_tris, dtype=np.float64)
    tri_mins = triangles.min(axis=1)
    tri_maxs = triangles.max(axis=1)
    global_min = tri_mins.min(axis=0) - tolerance * 3
    global_max = tri_maxs.max(axis=0) + tolerance * 3
    centers = _common._face_samples(cut.vertices, cut.faces, tolerance)
    if len(centers) == 0:
        return []
    near = np.all((centers >= global_min) & (centers <= global_max), axis=1)
    on = np.zeros(len(centers), dtype=np.bool_)
    if np.any(near):
        # Precompute all triangle geometry once, not once for every output face.
        on[near] = surface_mask(centers[near], triangles, tolerance)

    # Build all winding queries before calling the Numba kernel. Skip samples
    # outside the other solid's AABB and coincident B patches (A wins ties).
    probe = max(tolerance * 12, extent * 1e-7)
    positions = []
    query_ids = []
    for i, face in enumerate(cut.faces):
        if not near[i]:
            continue
        if on[i]:
            if source == 1:
                continue
            normal = _common._face_normal(cut.vertices, face)
            if normal is None:
                raise ValueError('Degenerate output face after surface cutting')
            positions.extend((centers[i] + probe * normal,
                              centers[i] - probe * normal))
            query_ids.extend(((i, 1), (i, 2)))
        else:
            positions.append(centers[i])
            query_ids.append((i, 0))

    inside = np.zeros(len(centers), dtype=np.bool_)
    positive = np.zeros(len(centers), dtype=np.bool_)
    negative = np.zeros(len(centers), dtype=np.bool_)
    if positions:
        decisions = _winding_mask_kernel(np.ascontiguousarray(positions, dtype=np.float64),
                                          triangles, tolerance)
        for (i, kind), decision in zip(query_ids, decisions):
            if kind == 0:
                inside[i] = decision
            elif kind == 1:
                positive[i] = decision
            else:
                negative[i] = decision

    selected = []
    for i, face in enumerate(cut.faces):
        if on[i]:
            if source == 1:
                continue
            pos = _common._boolean(False, bool(positive[i]), operation)
            neg = _common._boolean(True, bool(negative[i]), operation)
            if pos == neg:
                continue
            reverse = bool(pos and not neg)
        else:
            within = bool(inside[i])
            if source == 0:
                keep = (not within) if operation in ('UNION', 'DIFFERENCE') else within
                reverse = False
            else:
                keep = (not within) if operation == 'UNION' else within
                reverse = operation == 'DIFFERENCE'
            if not keep:
                continue
        selected.append((face[::-1] if reverse else face, source))
    return selected


__all__ = ['HAS_CLASSIFICATION_NUMBA', 'surface_mask', 'face_selection_v2']
