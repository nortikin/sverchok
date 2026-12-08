"""
in verts_in v
in polys_in s
in gem_verts v
in gem_polys s
in stone_diam s d=1.00 n=2
in min_gap s d=0.10 n=2
in target_gap s d=0.28 n=2
in max_gap s d=0.45 n=2
in border_margin s d=0.20 n=2
in fit_seam s d=1 n=2
in relax_iters s d=40 n=2
out out_verts v
out out_polys s
out mats_out m
"""

# by @Johanntelemann https://t.me/multiverse_3d

import bmesh
from collections import deque
from math import cos, sin, tau
from mathutils import Vector, Matrix, kdtree, bvhtree


def unwrap_num(val, default):
    while isinstance(val, (list, tuple)):
        if not val:
            return default
        val = val[0]
    return val if val is not None else default


def build_border_kd(bm):
    pts = []
    for e in bm.edges:
        if e.is_boundary:
            v1, v2 = e.verts[0].co, e.verts[1].co
            steps = max(2, int((v2 - v1).length / 0.03))
            pts.extend(v1.lerp(v2, s / steps) for s in range(steps + 1))
    if not pts:
        return None
    kd = kdtree.KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd


if verts_in and polys_in and verts_in[0] and polys_in[0]:
    verts = [Vector(v) for v in verts_in[0]]
    polys = polys_in[0]

    diam = max(0.05, float(unwrap_num(stone_diam, 1.00)))
    g_min = max(0.0, float(unwrap_num(min_gap, 0.10)))
    # Полный ручной контроль target_gap без скрытого потолка сверху!
    g_targ = max(g_min + 0.005, float(unwrap_num(target_gap, 0.28)))
    g_max = max(g_targ + 0.05, float(unwrap_num(max_gap, 0.45)))

    margin = max(0.0, float(unwrap_num(border_margin, 0.20)))
    do_fit = int(unwrap_num(fit_seam, 1)) > 0
    iters = max(0, min(200, int(unwrap_num(relax_iters, 40))))

    min_c = diam + g_min - 1e-4
    min_b = diam / 2.0 + margin

    bm = bmesh.new()
    for v in verts:
        bm.verts.new(v)
    bm.verts.ensure_lookup_table()
    for p in polys:
        try:
            bm.faces.new([bm.verts[i] for i in p])
        except ValueError:
            pass
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.normal_update()

    bvh = bvhtree.BVHTree.FromBMesh(bm)
    bkd = build_border_kd(bm)

    def proj(p):
        loc, n, _, _ = bvh.find_nearest(p)
        return (loc, n.normalized()) if loc else (None, None)

    def basis(p, n):
        if bkd:
            bp, _, _ = bkd.find(p)
            tb = bp - p - n * (bp - p).dot(n)
            if tb.length_squared > 1e-8:
                t2 = tb.normalized()
                return t2.cross(n).normalized(), t2
        ref = Vector((1, 0, 0)) if abs(n.x) < 0.9 else Vector((0, 1, 0))
        t1 = n.cross(ref).normalized()
        return t1, n.cross(t1).normalized()

    best_face_loc, best_face_norm, max_avail_b = None, None, -1.0
    start_pt, start_norm = None, None

    for f in bm.faces:
        loc, n = proj(f.calc_center_median())
        if not loc:
            continue
        if bkd:
            bp, _, bd = bkd.find(loc)
            if bd > max_avail_b:
                max_avail_b = bd
                best_face_loc, best_face_norm = loc, n
            if bd >= min_b:
                loc2, n2 = proj(bp + (loc - bp).normalized() * min_b)
                if loc2 and bkd.find(loc2)[2] >= min_b - 1e-3:
                    start_pt, start_norm = loc2, n2
                    break
        else:
            start_pt, start_norm = loc, n
            break

    if not start_pt and best_face_loc is not None and max_avail_b > 0.05:
        min_b = max_avail_b * 0.95
        start_pt, start_norm = best_face_loc, best_face_norm

    def generate_grid(cur_step):
        # Адаптивный допуск на кривизну поверхности: работает на любых больших шагах
        step_tol = max(0.04, cur_step * 0.12)

        def snap(cand, cp, cn):
            loc, n = proj(cand)
            if not loc:
                return None
            for _ in range(5):
                v = loc - cp
                d = v.length
                if d < 1e-6:
                    return None
                if abs(d - cur_step) < 0.005:
                    break
                loc, n = proj(cp + (v / d) * cur_step)
                if not loc:
                    return None
            if abs((loc - cp).length - cur_step) > step_tol or n.dot(cn) < 0.35:
                return None
            return loc, n

        def snap_to_border_limit(p):
            if not bkd:
                return p, None
            bp, _, bd = bkd.find(p)
            if bd < min_b - 1e-4:
                if bd < 1e-6:
                    return None
                p_corr, n_corr = proj(p + (p - bp).normalized() * (min_b - bd))
                if not p_corr or bkd.find(p_corr)[2] < min_b - 1e-3:
                    return None
                return p_corr, n_corr
            return p, None

        def valid(p, pts_list):
            min_d2 = min_c * min_c
            return all((p - q).length_squared >= min_d2 for q in pts_list)

        pts_l, norms_l = [start_pt], [start_norm]
        q = deque([0])
        angles = [k * tau / 6.0 for k in range(6)]

        while q:
            ci = q.popleft()
            cp, cn = pts_l[ci], norms_l[ci]
            t1, t2 = basis(cp, cn)
            for a in angles:
                res = snap(cp + (t1 * cos(a) + t2 * sin(a)) * cur_step, cp, cn)
                if not res:
                    continue
                cand_p, cand_n = res
                corr = snap_to_border_limit(cand_p)
                if not corr:
                    continue
                cand_p, n_new = corr
                if n_new is not None:
                    cand_n = n_new
                if abs((cand_p - cp).length - cur_step) <= step_tol * 1.5 and valid(cand_p, pts_l):
                    pts_l.append(cand_p)
                    norms_l.append(cand_n)
                    q.append(len(pts_l) - 1)
        return pts_l, norms_l

    pts, norms = [], []
    step = diam + g_targ

    if start_pt:
        pts, norms = generate_grid(step)

        if do_fit and len(pts) > 6:
            t1_0, _ = basis(pts[0], norms[0])
            seam_gaps = []
            for i in range(1, len(pts)):
                v = pts[i] - pts[0]
                d = v.length
                if step * 1.15 < d < step * 1.95 and abs(v.normalized().dot(t1_0)) > 0.85:
                    seam_gaps.append(d - step)
            if seam_gaps:
                rem = min(seam_gaps)
                ring_count = max(6, round(len(pts) / max(1, round((max_avail_b * 2.0) / (step * 0.866)))))
                fitted_step = step + (rem / ring_count)
                if diam + g_min <= fitted_step <= diam + g_max:
                    step = fitted_step
                    pts, norms = generate_grid(step)

        n_pts = len(pts)
        pull_radius = step * 1.25
        for it in range(iters):
            if n_pts < 2:
                break
            cool = 1.0 - 0.6 * (it / max(1, iters))
            kd = kdtree.KDTree(n_pts)
            for i, p in enumerate(pts):
                kd.insert(p, i)
            kd.balance()

            pairs = [(i1, i2) for i1 in range(n_pts) for _, i2, _ in kd.find_range(pts[i1], pull_radius) if i2 > i1]
            offs, cnts = [Vector() for _ in range(n_pts)], [0] * n_pts

            for i1, i2 in pairs:
                v = pts[i2] - pts[i1]
                d = v.length
                if d > 1e-6:
                    w = 0.45 if d < min_c else 0.25 * cool
                    c = (v / d) * (step - d) * w
                    offs[i1] -= c; offs[i2] += c
                    cnts[i1] += 1; cnts[i2] += 1

            for i in range(n_pts):
                if cnts[i]:
                    pts[i] += offs[i] / max(1.0, cnts[i] * 0.4)

            for _ in range(5):
                for i1, i2 in pairs:
                    v = pts[i2] - pts[i1]
                    d = v.length
                    if 1e-6 < d < min_c:
                        c = (v / d) * (min_c - d) * 0.5
                        pts[i1] -= c; pts[i2] += c

            for i in range(n_pts):
                loc, n = proj(pts[i])
                if loc:
                    if bkd:
                        bp, _, bd = bkd.find(loc)
                        if 1e-6 < bd < min_b:
                            loc, n = proj(loc + (loc - bp).normalized() * (min_b - bd))
                    pts[i], norms[i] = loc, n

    z = Vector((0, 0, 1))
    mats = [Matrix.LocRotScale(p, z.rotation_difference(n), Vector((diam, diam, diam))) for p, n in zip(pts, norms)]
    mats_out.extend(mats)

    if gem_verts and gem_polys and gem_verts[0] and gem_polys[0]:
        gv_raw = [Vector(v) for v in gem_verts[0]]
        gp_raw = gem_polys[0]
        xs = [v.x for v in gv_raw]
        ys = [v.y for v in gv_raw]
        cx, cy = (max(xs) + min(xs)) / 2.0, (max(ys) + min(ys)) / 2.0
        ext = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
        sc = diam / ext
        gv_norm = [Vector(((v.x - cx) * sc, (v.y - cy) * sc, v.z * sc)) for v in gv_raw]

        for p, n in zip(pts, norms):
            rot_m = z.rotation_difference(n).to_matrix().to_4x4()
            rot_m.translation = p
            out_verts.append([tuple(rot_m @ v) for v in gv_norm])
            out_polys.append(gp_raw)

    bm.free()
