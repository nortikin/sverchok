# SPDX-License-Identifier: GPL-3.0-or-later
"""NumPy-only triangulation of planar caps with holes.

Strictly disjoint simple contours are interpreted by even/odd nesting.
No new vertices are introduced. A visibility bridge converts each hole to
a weakly simple ring, then ear clipping and topology/area checks validate
the triangulation. Invalid/touching contours are rejected, not filled.
Loaded lazily for nested contours or explicit triangle caps.
"""
from collections import Counter
import numpy as np

try:
    from . import mesh_bisect_numpy as core
except ImportError:
    import mesh_bisect_numpy as core


EPS = 1e-12


def cross(a, b, c):
    # Scalar 2D predicates avoid allocating several two-element arrays per
    # orientation test. Preserve the subtraction/multiplication order.
    ax, ay = a
    bx, by = b
    cx, cy = c
    return float((bx-ax)*(cy-ay) - (by-ay)*(cx-ax))


def area2(poly):
    return float(np.sum(poly[:,0]*np.roll(poly[:,1],-1) -
                        poly[:,1]*np.roll(poly[:,0],-1)))


def on_segment(a,b,p):
    return (abs(cross(a,b,p)) <= EPS and
            min(a[0],b[0])-EPS <= p[0] <= max(a[0],b[0])+EPS and
            min(a[1],b[1])-EPS <= p[1] <= max(a[1],b[1])+EPS)


def intersects(a,b,c,d):
    for axis in (0, 1):
        if (max(a[axis],b[axis]) < min(c[axis],d[axis])-EPS or
                max(c[axis],d[axis]) < min(a[axis],b[axis])-EPS):
            return False
    ab_c,ab_d=cross(a,b,c),cross(a,b,d)
    cd_a,cd_b=cross(c,d,a),cross(c,d,b)
    if ((ab_c > EPS and ab_d < -EPS) or (ab_c < -EPS and ab_d > EPS)) and (
            (cd_a > EPS and cd_b < -EPS) or (cd_a < -EPS and cd_b > EPS)):
        return True
    return (on_segment(a,b,c) or on_segment(a,b,d) or
            on_segment(c,d,a) or on_segment(c,d,b))


def edge_pairs(ring):
    return zip(ring, ring[1:]+ring[:1])


def _edge_bounds(edges, xy):
    pairs = np.asarray(edges, dtype=np.intp).reshape(-1, 2)
    a, b = xy[pairs[:, 0]], xy[pairs[:, 1]]
    return np.minimum(a, b), np.maximum(a, b)


def _overlapping_edges(a, b, low, high):
    # The same EPS-expanded AABB predicate used by intersects().  Do not
    # run the more expensive orientation predicates on disjoint boxes.
    qlow, qhigh = np.minimum(a, b), np.maximum(a, b)
    return np.flatnonzero(
        (low[:, 0] <= qhigh[0] + EPS) & (high[:, 0] >= qlow[0] - EPS) &
        (low[:, 1] <= qhigh[1] + EPS) & (high[:, 1] >= qlow[1] - EPS))


def _candidate_pairs(low, high):
    """Yield overlapping edge boxes in bounded blocks, once per pair."""
    count = len(low)
    chunk = max(1, 65536 // max(1, count))
    all_ids = np.arange(count)
    # Match the scalar AABB rejection test: low minus EPS is used
    # consistently, rather than relying on reassociation at the boundary.
    lower = low - EPS
    for start in range(0, count, chunk):
        stop = min(start + chunk, count)
        ids = all_ids[start:stop]
        hits = ((all_ids[None, :] < ids[:, None]) &
                (high[start:stop, 0, None] >= lower[None, :, 0]) &
                (high[None, :, 0] >= lower[start:stop, 0, None]) &
                (high[start:stop, 1, None] >= lower[None, :, 1]) &
                (high[None, :, 1] >= lower[start:stop, 1, None]))
        i, j = np.nonzero(hits)
        yield i + start, j


def validate_contours(rings, xy):
    edges = []
    for ring in rings:
        if len(ring) < 3 or len(set(ring)) != len(ring) or abs(area2(xy[ring])) <= EPS:
            raise ValueError('Invalid or degenerate cap contour')
        edges.extend(edge_pairs(ring))
    if not edges:
        return edges
    pairs = np.asarray(edges, dtype=np.intp)
    a, b = xy[pairs[:, 0]], xy[pairs[:, 1]]
    if np.any(np.linalg.norm(a-b, axis=1) <= EPS):
        raise ValueError('Coincident cap contour vertices')
    low, high = np.minimum(a,b), np.maximum(a,b)
    for i, j in _candidate_pairs(low, high):
        for p, q in zip(i.tolist(), j.tolist()):
            a,b = edges[p]
            c,d = edges[q]
            shared = {a,b} & {c,d}
            if shared:
                if len(shared) != 1:
                    raise ValueError('Repeated cap contour edge')
                s = next(iter(shared))
                u = b if a == s else a
                v = d if c == s else c
                if on_segment(xy[s],xy[u],xy[v]) or on_segment(xy[s],xy[v],xy[u]):
                    raise ValueError('Overlapping cap contour edges')
            elif intersects(xy[a],xy[b],xy[c],xy[d]):
                raise ValueError('Intersecting or touching cap contours')
    return edges


def inside_many(points, ring, xy):
    """Bounded vectorized even/odd ray test, matching the scalar predicate."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    poly = xy[ring]
    a, b = poly, np.roll(poly, -1, axis=0)
    # Horizontal edges never cross a horizontal ray.
    active = a[:, 1] != b[:, 1]
    a, b = a[active], b[active]
    result = np.zeros(len(points), dtype=bool)
    if not len(a):
        return result
    delta = b - a
    chunk = max(1, 65536 // len(a))
    for start in range(0, len(points), chunk):
        p = points[start:start + chunk]
        y = p[:, 1, None]
        crosses = (a[:, 1] > y) != (b[:, 1] > y)
        at_x = a[:, 0] + (y - a[:, 1]) * delta[:, 0] / delta[:, 1]
        result[start:start + len(p)] = np.count_nonzero(
            crosses & (p[:, 0, None] < at_x), axis=1) % 2 == 1
    return result


def inside(p, ring, xy):
    return bool(inside_many([p], ring, xy)[0])


def visible(a, b, edges, xy, bounds=None):
    if bounds is None:
        bounds = _edge_bounds(edges, xy)
    low, high = bounds
    for j in _overlapping_edges(xy[a], xy[b], low, high).tolist():
        c, d = edges[j]
        shared = {a, b} & {c, d}
        if shared:
            if len(shared) != 1:
                return False
            s = next(iter(shared))
            p = b if a == s else a
            q = d if c == s else c
            if on_segment(xy[s], xy[p], xy[q]) or on_segment(xy[s], xy[q], xy[p]):
                return False
        elif intersects(xy[a], xy[b], xy[c], xy[d]):
            return False
    return True


def bridge_holes(outer,holes,xy):
    ring=outer[:]
    edges=[edge for boundary in [outer]+holes for edge in edge_pairs(boundary)]
    # Process rightmost holes first. Other holes and previously added
    # bridges remain visibility obstacles.
    holes=sorted(holes,key=lambda h:max(xy[i,0] for i in h),reverse=True)
    for hole in holes:
        bridge=None
        counts=Counter(ring)
        bounds = _edge_bounds(edges, xy)
        ring_xy = xy[ring]
        for hpos in sorted(range(len(hole)),key=lambda i:(-xy[hole[i],0],xy[hole[i],1])):
            h=hole[hpos]
            distances = np.sum((ring_xy - xy[h])**2, axis=1)
            candidates=sorted(range(len(ring)),key=lambda i:(
                counts[ring[i]]!=1,float(distances[i]),i))
            for opos in candidates:
                o=ring[opos]
                # Avoid attaching another bridge to an ambiguous duplicate
                # occurrence of an earlier bridge endpoint.
                if counts[o]!=1 or not visible(o,h,edges,xy,bounds):
                    continue
                mid=(xy[o]+xy[h])*.5
                if not inside(mid,outer,xy) or any(inside(mid,k,xy) for k in holes):
                    continue
                bridge=(opos,hpos,o,h)
                break
            if bridge is not None:
                break
        if bridge is None:
            raise ValueError('Cannot find a visible bridge for cap hole')
        opos,hpos,o,h=bridge
        cycle=hole[hpos:]+hole[:hpos]
        ring=ring[:opos+1]+cycle+[h,o]+ring[opos+1:]
        edges.append((o,h))
    return ring


def earclip_weak_ring(ring, xy):
    """Clip the first valid ear in the original ring order.

    Cache rejected ears by their reason: a nonconvex corner only needs
    rechecking if a neighbor changes, and a blocked ear only needs
    rechecking if its blocking point disappears or a neighbor changes.
    Positions, not vertex IDs, identify ring entries because bridges
    deliberately duplicate their endpoint IDs.
    """
    ids = list(ring)
    n = len(ids)
    if n < 3:
        raise ValueError('Degenerate cap ring')
    points = xy[ids]
    x, y = points[:, 0], points[:, 1]
    vertex_ids = np.asarray(ids, dtype=np.intp)
    prev = [(i-1) % n for i in range(n)]
    nxt = [(i+1) % n for i in range(n)]
    active = np.ones(n, dtype=bool)
    # None = unknown; -1 = degenerate/nonconvex; nonnegative = position
    # of a point that was inside or on the candidate triangle.
    blocked = [None] * n
    head = 0
    size = n
    triangles = []

    def blocker(a, b, c):
        ia, ib, ic = ids[a], ids[b], ids[c]
        if len({ia, ib, ic}) < 3 or cross(points[a], points[b], points[c]) <= EPS:
            return -1
        # The original algorithm excludes every occurrence of each of the
        # three corner IDs (including the repeated bridge endpoints).
        mask = active & (vertex_ids != ia) & (vertex_ids != ib) & (vertex_ids != ic)
        # Intersect the three half-plane predicates in exactly the same
        # arithmetic order as the original point-in-triangle test.
        for u, v in ((a,b), (b,c), (c,a)):
            dx, dy = x[v]-x[u], y[v]-y[u]
            mask &= dx*(y-y[u])-dy*(x-x[u]) >= -EPS
            if not np.any(mask):
                return None
        return int(np.argmax(mask))

    while size > 3:
        found = False
        b = head
        for _ in range(size):
            reason = blocked[b]
            if reason == -1 or (reason is not None and active[reason]):
                b = nxt[b]
                continue
            a, c = prev[b], nxt[b]
            reason = blocker(a, b, c)
            blocked[b] = reason
            if reason is not None:
                b = nxt[b]
                continue
            triangles.append([ids[a], ids[b], ids[c]])
            active[b] = False
            nxt[a], prev[c] = c, a
            blocked[a] = blocked[c] = None
            if b == head:
                head = c
            size -= 1
            found = True
            break
        if not found:
            raise ValueError('Cannot triangulate cap with holes; degenerate bridge or contour')

    remaining = [ids[head], ids[nxt[head]], ids[nxt[nxt[head]]]]
    if len(set(remaining)) != 3 or cross(*xy[remaining]) <= EPS:
        raise ValueError('Degenerate final cap triangle')
    triangles.append(remaining)
    return triangles


def triangulate_region(outer,holes,xy):
    outer=outer if area2(xy[outer])>0 else outer[::-1]
    holes=[h if area2(xy[h])<0 else h[::-1] for h in holes]
    triangles=earclip_weak_ring(bridge_holes(outer,holes,xy),xy)
    # Check every original boundary edge, every internal edge and total area.
    # An invalid result is never silently returned as a solid cap.
    expected={core._edge(a,b) for r in [outer]+holes for a,b in edge_pairs(r)}
    incidence=Counter(core._edge(a,b) for t in triangles for a,b in edge_pairs(t))
    if ({e for e,n in incidence.items() if n==1}!=expected or
            any(n not in (1,2) for n in incidence.values())):
        raise ValueError('Cap triangulation failed boundary incidence check')
    expected_area=area2(xy[outer])+sum(area2(xy[h]) for h in holes)
    points = xy[np.asarray(triangles, dtype=np.intp)]
    d, e = points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]
    areas = d[:, 0]*e[:, 1] - d[:, 1]*e[:, 0]
    actual_area = float(areas.sum())
    if (np.any(areas <= EPS) or expected_area <= EPS or
            not np.isclose(actual_area, expected_area, rtol=1e-9, atol=EPS)):
        raise ValueError('Cap triangulation failed area check')
    centers = points.mean(axis=1)
    if (not inside_many(centers, outer, xy).all() or
            any(inside_many(centers, h, xy).any() for h in holes)):
        raise ValueError('Cap triangle outside filled region')
    return triangles


def merge_convex_caps(triangles, xy):
    """Dissolve compatible internal edges of a validated triangulation.

    Merge only along a single shared edge, without sharing other vertices,
    and only into a convex polygon. This cannot bridge a hole or create a
    self-touching ring. Keep boundary vertices, including collinear ones.
    """
    faces = {i:list(t) for i,t in enumerate(triangles)}
    owners = {}
    def add(i, face):
        for a,b in edge_pairs(face):
            owners.setdefault(core._edge(a,b),set()).add(i)
    def remove(i, face):
        for a,b in edge_pairs(face):
            owners[core._edge(a,b)].remove(i)
    for i,face in faces.items():
        add(i,face)
    for key in sorted(owners):
        if len(owners[key]) != 2:
            continue
        i,j = sorted(owners[key])
        first,second = faces[i],faces[j]
        if len(set(first).intersection(second)) != 2:
            continue
        a,b = key
        k = first.index(a)
        if first[(k+1)%len(first)] != b:
            a,b = b,a
            k = first.index(a)
        l = second.index(b)
        if second[(l+1)%len(second)] != a:
            continue
        ring = first[k+1:]+first[:k+1]
        other = second[l+1:]+second[:l+1]
        ring += other[1:-1]
        if len(set(ring)) != len(ring):
            continue
        p = xy[ring]
        d = np.roll(p,-1,axis=0)-p
        nxt = np.roll(d,-1,axis=0)
        if np.any(d[:,0]*nxt[:,1]-d[:,1]*nxt[:,0] < -EPS):
            continue
        remove(i,first)
        remove(j,second)
        faces[i] = ring
        del faces[j]
        add(i,ring)
    return list(faces.values())


def triangulate_nested_loops(loops, projected, keep_positive, *, merge_ngons=False):
    """Return original vertex IDs, using even/odd containment depth."""
    ids=[v for ring in loops for v in ring]
    if len(ids)!=len(set(ids)):
        raise ValueError('Cap contours share vertices')
    xy=np.concatenate(projected,axis=0).astype(np.float64,copy=True)
    if not np.isfinite(xy).all():
        raise ValueError('Cap contour coordinates must be finite')
    xy-=xy[0].copy()
    scale=float(np.max(np.ptp(xy,axis=0)))
    if scale<=0 or not np.isfinite(scale):
        raise ValueError('Degenerate cap contour extent')
    xy/=scale
    rings=[]
    start=0
    for ring in loops:
        rings.append(list(range(start,start+len(ring))))
        start+=len(ring)
    validate_contours(rings,xy)
    areas=[abs(area2(xy[r])) for r in rings]
    parents=[]
    for i,r in enumerate(rings):
        enclosing=[j for j,s in enumerate(rings)
                   if areas[j]>areas[i] and inside(xy[r[0]],s,xy)]
        parents.append(min(enclosing,key=areas.__getitem__) if enclosing else None)
    depths=[]
    for parent in parents:
        depth=0
        while parent is not None:
            depth+=1
            parent=parents[parent]
        depths.append(depth)
    result=[]
    for i,outer in enumerate(rings):
        if depths[i]%2:
            continue
        holes=[rings[j] for j,p in enumerate(parents) if p==i]
        if holes:
            faces=triangulate_region(outer,holes,xy)
            if merge_ngons:
                faces=merge_convex_caps(faces,xy)
        else:
            faces=[outer if area2(xy[outer])>0 else outer[::-1]]
        for face in faces:
            if keep_positive:
                face=face[::-1]
            result.append([ids[v] for v in face])
    return result


def triangulate_cap_faces(faces, coords, normal):
    """Triangulate simple cap n-gons without changing boundary IDs/winding.

    Nested caps are already triangulated. Normalize each remaining polygon
    locally so far-away or differently sized caps do not affect its scale.
    """
    axis = np.eye(3)[np.argmin(np.abs(normal))]
    u = np.cross(normal, axis)
    u /= np.linalg.norm(u)
    v = np.cross(normal, u)
    result = []
    for face in faces:
        if len(face) == 3:
            result.append(face)
            continue
        p = coords[face] - coords[face[0]]
        xy = np.column_stack((p @ u, p @ v))
        scale = float(np.max(np.ptp(xy, axis=0)))
        if not np.isfinite(scale) or scale <= 0:
            raise ValueError('Degenerate cap contour extent')
        xy /= scale
        ring = list(range(len(face)))
        validate_contours([ring], xy)
        reverse = area2(xy) < 0
        for tri in triangulate_region(ring, [], xy):
            if reverse:
                tri = tri[::-1]
            result.append([face[i] for i in tri])
    return result
