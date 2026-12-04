# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional JIT for local Boolean face reconstruction.

These routines are intentionally *not* installed into mesh_cut.py.  Disabling
Numba (or running on a machine without it) uses the existing proven functions.
The fast path keeps the exact ordering of the original point interning and
stable sorted segment hits; this is important for deterministic face recovery.
"""
from __future__ import annotations

import math
import numpy as np

try:
    from numba import njit
except ImportError:
    njit = None

HAS_RECONSTRUCTION_NUMBA = njit is not None

if njit is not None:
    @njit(cache=True)
    def _cross_xy(ax, ay, bx, by):
        return ax * by - ay * bx

    @njit(cache=True)
    def _orient_xy(ax, ay, bx, by, px, py):
        return (bx - ax) * (py - ay) - (by - ay) * (px - ax)

    @njit(cache=True)
    def _on_edge_xy(px, py, ax, ay, bx, by, tol):
        vx, vy = bx - ax, by - ay
        lv2 = vx * vx + vy * vy
        if lv2 < tol * tol:
            return math.hypot(px - ax, py - ay) <= tol
        t = ((px - ax) * vx + (py - ay) * vy) / lv2
        length = math.sqrt(lv2)
        if t < -tol / length or t > 1.0 + tol / length:
            return False
        return abs(_orient_xy(ax, ay, bx, by, px, py)) <= tol * length

    @njit(cache=True)
    def on_edge_jit(p, a, b, tol):
        """Equivalent to mesh_cut._on_edge for 2D numeric points."""
        return _on_edge_xy(p[0], p[1], a[0], a[1], b[0], b[1], tol)

    @njit(cache=True)
    def _intern(points, count, x, y, tol):
        for i in range(count):
            if math.hypot(points[i, 0] - x, points[i, 1] - y) <= tol:
                return i, count
        points[count, 0], points[count, 1] = x, y
        return count, count + 1

    @njit(cache=True)
    def _clamp01(v):
        return max(0.0, min(1.0, v))

    @njit(cache=True)
    def _kernel(triangle, raw, extra, tol):
        """JIT version of mesh_cut._planarize; input segments already filtered."""
        n = len(raw)
        m = len(extra)
        # Every raw segment adds at most two endpoints; a collinear pair can
        # produce at most four distinct segment-hit positions.
        cap = 3 + 2 * n + m + 2 * n * (n - 1)
        points = np.empty((cap, 2), dtype=np.float64)
        points[:3] = triangle
        count = 3
        for i in range(n):
            _, count = _intern(points, count, raw[i, 0, 0], raw[i, 0, 1], tol)
            _, count = _intern(points, count, raw[i, 1, 0], raw[i, 1, 1], tol)
        for i in range(m):
            _, count = _intern(points, count, extra[i, 0], extra[i, 1], tol)

        hcap = 2 + 4 * max(0, n - 1) + cap
        h_t = np.empty((n, hcap), dtype=np.float64)
        h_ids = np.empty((n, hcap), dtype=np.int64)
        h_count = np.zeros(n, dtype=np.int64)

        for i in range(n):
            ax, ay = raw[i, 0, 0], raw[i, 0, 1]
            bx, by = raw[i, 1, 0], raw[i, 1, 1]
            k0, count = _intern(points, count, ax, ay, tol)
            k1, count = _intern(points, count, bx, by, tol)
            h_t[i, 0], h_ids[i, 0] = 0.0, k0
            h_t[i, 1], h_ids[i, 1] = 1.0, k1
            h_count[i] = 2

            vx, vy = bx - ax, by - ay
            lv = math.hypot(vx, vy)
            lv2 = vx * vx + vy * vy
            for j in range(i + 1, n):
                cx, cy = raw[j, 0, 0], raw[j, 0, 1]
                dx, dy = raw[j, 1, 0], raw[j, 1, 1]
                wx, wy = dx - cx, dy - cy
                lw = math.hypot(wx, wy)
                lw2 = wx * wx + wy * wy
                if min(lv, lw) < tol * 1e-4:
                    continue
                den = _cross_xy(vx, vy, wx, wy)
                eps = tol * max(lv, lw) * 1e-3 + 1e-14 * lv * lw
                if abs(den) > eps:
                    diffx, diffy = cx - ax, cy - ay
                    t = _cross_xy(diffx, diffy, wx, wy) / den
                    u = _cross_xy(diffx, diffy, vx, vy) / den
                    if -tol/lv <= t <= 1+tol/lv and -tol/lw <= u <= 1+tol/lw:
                        t, u = _clamp01(t), _clamp01(u)
                        px = 0.5 * ((ax + t * vx) + (cx + u * wx))
                        py = 0.5 * ((ay + t * vy) + (cy + u * wy))
                        k, count = _intern(points, count, px, py, tol)
                        hi = h_count[i]
                        h_t[i, hi], h_ids[i, hi] = t, k
                        h_count[i] += 1
                        hj = h_count[j]
                        h_t[j, hj], h_ids[j, hj] = u, k
                        h_count[j] += 1
                elif abs(_orient_xy(ax, ay, bx, by, cx, cy)) <= tol * lv:
                    # Coplanar overlap: the legacy code tests c,d against ab,
                    # then a,b against cd; preserve that order for interning.
                    for h in range(4):
                        if h == 0:
                            px, py = cx, cy
                        elif h == 1:
                            px, py = dx, dy
                        elif h == 2:
                            px, py = ax, ay
                        else:
                            px, py = bx, by
                        if h < 2:
                            inside = _on_edge_xy(px, py, ax, ay, bx, by, tol)
                        else:
                            inside = _on_edge_xy(px, py, cx, cy, dx, dy, tol)
                        if inside:
                            t = _clamp01(((px - ax) * vx + (py - ay) * vy) / lv2)
                            u = _clamp01(((px - cx) * wx + (py - cy) * wy) / lw2)
                            k, count = _intern(points, count, px, py, tol)
                            hi = h_count[i]
                            h_t[i, hi], h_ids[i, hi] = t, k
                            h_count[i] += 1
                            hj = h_count[j]
                            h_t[j, hj], h_ids[j, hj] = u, k
                            h_count[j] += 1

        # Additional points split every constraint they lie on.
        for i in range(n):
            ax, ay = raw[i, 0, 0], raw[i, 0, 1]
            bx, by = raw[i, 1, 0], raw[i, 1, 1]
            vx, vy = bx - ax, by - ay
            lv2 = vx * vx + vy * vy
            for k in range(count):
                px, py = points[k, 0], points[k, 1]
                if _on_edge_xy(px, py, ax, ay, bx, by, tol):
                    t = _clamp01(((px - ax) * vx + (py - ay) * vy) / lv2)
                    hi = h_count[i]
                    h_t[i, hi], h_ids[i, hi] = t, k
                    h_count[i] += 1

        # Stable insertion sort by t (Python's list.sort is also stable).
        out = np.empty((n * hcap, 2), dtype=np.int64)
        outcount = 0
        for i in range(n):
            for k in range(1, h_count[i]):
                tv, iv = h_t[i, k], h_ids[i, k]
                j = k - 1
                while j >= 0 and h_t[i, j] > tv:
                    h_t[i, j + 1] = h_t[i, j]
                    h_ids[i, j + 1] = h_ids[i, j]
                    j -= 1
                h_t[i, j + 1], h_ids[i, j + 1] = tv, iv
            for k in range(1, h_count[i]):
                ia, ib = h_ids[i, k-1], h_ids[i, k]
                if ia == ib:
                    continue
                if math.hypot(points[ia,0] - points[ib,0],
                              points[ia,1] - points[ib,1]) <= tol:
                    continue
                if ia > ib:
                    ia, ib = ib, ia
                out[outcount, 0], out[outcount, 1] = ia, ib
                outcount += 1
        return points[:count].copy(), out[:outcount].copy()


def planarize_jit(triangle, constraints, extra_points, tolerance):
    """Keep the input ordering of the shared planarizer; never mutate it."""
    if njit is None:
        raise RuntimeError('Numba is unavailable')
    raw = [(a, b) for a, b in constraints
           if float(np.linalg.norm(a - b)) > tolerance]
    segments = (np.asarray(raw, dtype=np.float64).reshape(-1, 2, 2)
                if raw else np.empty((0, 2, 2), dtype=np.float64))
    extra = (np.asarray(extra_points, dtype=np.float64).reshape(-1, 2)
             if len(extra_points) else np.empty((0, 2), dtype=np.float64))
    pts, edges = _kernel(np.asarray(triangle, dtype=np.float64),
                         segments, extra, float(tolerance))
    return pts, {tuple(map(int, e)) for e in edges}


if njit is None:
    def planarize_jit(triangle, constraints, extra_points, tolerance):
        raise RuntimeError('Numba is unavailable')

    def on_edge_jit(p, a, b, tol):
        raise RuntimeError('Numba is unavailable')


__all__ = ['HAS_RECONSTRUCTION_NUMBA', 'planarize_jit', 'on_edge_jit']
