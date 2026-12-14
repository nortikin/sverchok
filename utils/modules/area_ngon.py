# SPDX-License-Identifier: GPL-3.0-or-later
"""Area of simple polygons without Blender.

Planar polygons use the oriented area vector, including concave polygons.
Warped polygons prefer a standalone ScanFill-compatible sweep triangulation.
An alternate projection is used only if the sweep rejects the contour.
Self-intersecting polygons and holes are outside the contract.
"""
from math import hypot, isfinite, sqrt


def triangle_area(a, b, c):
    ax, ay, az = a
    bx, by, bz = b
    cx, cy, cz = c
    ux, uy, uz = bx-ax, by-ay, bz-az
    vx, vy, vz = cx-ax, cy-ay, cz-az
    x, y, z = uy*vz-uz*vy, uz*vx-ux*vz, ux*vy-uy*vx
    return 0.5 * sqrt(x*x+y*y+z*z)


def orient(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def ngon_area(points):
    # Remove consecutive equal points, including a repeated closing vertex.
    ring = []
    for p in points:
        if not ring or p != ring[-1]:
            ring.append(p)
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    if len(ring) < 3:
        return 0.0
    if not all(isfinite(x) for p in ring for x in p):
        raise ValueError("non-finite polygon coordinates")
    # Translate to the first point to avoid cancellation at large offsets.
    origin = ring[0]
    q = [(p[0]-origin[0], p[1]-origin[1], p[2]-origin[2]) for p in ring]
    nx = ny = nz = 0.0
    for a, b in zip(q, q[1:] + q[:1]):
        nx += a[1]*b[2] - a[2]*b[1]
        ny += a[2]*b[0] - a[0]*b[2]
        nz += a[0]*b[1] - a[1]*b[0]
    normal = (nx, ny, nz)
    magnitude = hypot(*normal)
    scale = max(hypot(*p) for p in q)
    if scale == 0:
        return 0.0
    eps = 1e-14 * scale * scale
    if magnitude <= eps:
        # Distinguish genuinely collinear polygons from a cancelling contour.
        far = max(q, key=lambda p: hypot(*p))
        if all(triangle_area(q[0], far, p) <= eps for p in q):
            return 0.0
        raise ValueError("polygon has no stable projected area")

    # Exact for simple planar polygons, convex or concave. The tolerance only
    # absorbs coordinate quantization from the historical float32 input.
    if all(abs(nx*x + ny*y + nz*z) <= 1e-7*scale*magnitude
           for x, y, z in q):
        return 0.5*magnitude

    # Use the historical sweep convention for ordinary warped contours.
    # Import locally to avoid a circular module import.
    if __package__:
        from .area_scanfill import sweep_area
    else:
        from area_scanfill import sweep_area
    try:
        return sweep_area(ring)
    except ValueError:
        # Degenerate projections are outside the restricted sweep's contract.
        # Retain a deterministic independent fallback where possible.
        pass

    axis = max(range(3), key=lambda i: abs(normal[i]))
    # Cyclic axis order makes the projected orientation match normal[axis].
    u, v = (axis+1)%3, (axis+2)%3
    xy = [(p[u], p[v]) for p in q]
    sign = 1 if normal[axis] > 0 else -1
    order = list(range(len(q)))
    # Convex projections can use a fan. Keep the 3D coordinates for area.
    if all(sign*orient(xy[order[i-1]], xy[i], xy[order[(i+1)%len(q)]]) >= -eps
           for i in order):
        return sum(triangle_area(q[0], q[i], q[i+1]) for i in range(1,len(q)-1))

    result = 0.0
    while len(order) > 3:
        for i, curr in enumerate(order):
            prev, nxt = order[i-1], order[(i+1)%len(order)]
            a, b, c = xy[prev], xy[curr], xy[nxt]
            if sign*orient(a,b,c) <= eps:
                continue
            # Points on the ear boundary also block it: avoid cutting through
            # another vertex or an edge of a concave contour.
            if any(sign*orient(a,b,xy[j]) >= -eps
                   and sign*orient(b,c,xy[j]) >= -eps
                   and sign*orient(c,a,xy[j]) >= -eps
                   for j in order if j not in (prev,curr,nxt)):
                continue
            result += triangle_area(q[prev], q[curr], q[nxt])
            del order[i]
            break
        else:
            raise ValueError("polygon cannot be triangulated in its dominant projection")
    return result + triangle_area(*(q[i] for i in order))
