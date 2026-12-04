"""
in verts v d=[] n=0
in edges s d=[] n=0
in faces s d=[] n=0
in mode s d='2D' n=0
in scale s d=1000.0 n=0
in height s d=1000.0 n=0
in line_thickness s d=0.1 n=0
in line_color s d=(0,0,0,1) n=0
in hatch_name s d='Hatch-1' n=0
in material_name s d='Material-1' n=0
in variant_param s d='iGrid' n=0
in output_text_name s d='GDL_out' n=0
enum = 2D 3D
out text_out s
out info_out s
# GDL 2D/3D generator (Sverchok script node)
# Vertices: [[(x,y,z), ...], ...]  — parallel iteration by object
"""

import bpy
import math
from mathutils import Vector


# =====================================================================
# UI
# =====================================================================

def ui(self, context, layout):
    layout.prop(self, 'custom_enum', expand=True)


# =====================================================================
# HELPERS
# =====================================================================

def _fmt(v):
    s = f"{v:.6f}".rstrip('0').rstrip('.')
    return s if s not in ("", "-0") else "0"


def _color_gdl(c):
    if not c or len(c) < 3:
        return "0, 0, 0"
    return f"{_fmt(c[0])}, {_fmt(c[1])}, {_fmt(c[2])}"


def _scale_coord(v, scale):
    if not v:
        return (0.0, 0.0, 0.0)
    x = v[0] * scale
    y = v[1] * scale
    z = (v[2] * scale) if len(v) >= 3 else 0.0
    return (x, y, z)


def _polygon_edges_set(obj_faces):
    s = set()
    for f in obj_faces:
        n = len(f)
        if n < 2:
            continue
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            s.add((min(a, b), max(a, b)))
    return s


def _wire_edges(obj_edges, obj_faces):
    poly = _polygon_edges_set(obj_faces)
    out = []
    for e in obj_edges:
        if len(e) < 2:
            continue
        a, b = e[0], e[1]
        if (min(a, b), max(a, b)) not in poly:
            out.append((a, b))
    return out


def _build_chains(wire_edges):
    if not wire_edges:
        return []
    adj = {}
    for a, b in wire_edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)

    def key(a, b):
        return (min(a, b), max(a, b))

    visited = set()
    chains = []
    starts = [v for v, nb in adj.items() if len(nb) == 1] + list(adj.keys())

    for start in starts:
        if start not in adj:
            continue
        while True:
            nxt = next((nb for nb in adj[start] if key(start, nb) not in visited), None)
            if nxt is None:
                break
            chain = [start]
            cur = start
            while True:
                chain.append(cur)
                nb_list = [x for x in adj[cur] if key(cur, x) not in visited]
                if not nb_list:
                    break
                nxt2 = nb_list[0]
                visited.add(key(cur, nxt2))
                cur = nxt2
                if cur == chain[0]:
                    chain.append(cur)
                    break
            if len(chain) >= 2:
                chains.append(chain)
            if all(key(start, nb) in visited for nb in adj[start]):
                break
    return chains


def _iterate_objects(verts, edges, faces):
    n = max(len(verts or []), len(edges or []), len(faces or []))
    out = []
    for i in range(n):
        ov = verts[i] if verts and i < len(verts) else []
        oe = edges[i] if edges and i < len(edges) else []
        of = faces[i] if faces and i < len(faces) else []
        out.append((ov, oe, of))
    return out


# =====================================================================
# 2D GENERATOR
# =====================================================================

def _gen_2d(objects, scale, line_thickness, line_color, hatch_name, variant_param):
    out = ["! ============================================================",
           "! GDL 2D script — сгенерировано Sverchok (GDL 2D/3D Generator)",
           "! ============================================================", ""]

    multi = len(objects) > 1
    if multi:
        out.append(f"! Создайте Integer-параметр: {variant_param} (значения 1..{len(objects)})")
        out.append(f"! В 2D-скрипте: IF {variant_param} = N THEN ... ENDIF")
    out.append(f"! Штриховка для полигонов: {hatch_name}")
    out.append(f"! Толщина линий: {_fmt(line_thickness)}  Цвет (RGB 0..1): {_color_gdl(line_color)}")
    out.append("")
    out.append("PEN 1")
    out.append(f"LINE_PROPERTIES 1, {_fmt(line_thickness)}, {_color_gdl(line_color)}")
    out.append("")

    for mi, (obj_verts, obj_edges, obj_faces) in enumerate(objects, start=1):
        coords = [_scale_coord(v, scale) for v in obj_verts]
        out.append(
            f"! ===== Object {mi} "
            f"(verts={len(obj_verts)}, edges={len(obj_edges)}, faces={len(obj_faces)}) ====="
        )
        indent = ""
        if multi:
            out.append(f"IF {variant_param} = {mi} THEN")
            indent = "    "

        for f in obj_faces:
            if len(f) < 3:
                continue
            out.append(f"{indent}FILL {hatch_name}")
            seq = list(f) + [f[0]]
            out.append(f"{indent}POLY2 {len(seq)}")
            for vi in seq:
                if 0 <= vi < len(coords):
                    x, y, _ = coords[vi]
                    out.append(f"{indent}    {_fmt(x)}, {_fmt(y)}")
            out.append(f"{indent}ENDPOLY")
            out.append(f"{indent}FILL 0")

        wire = _wire_edges(obj_edges, obj_faces)
        if wire:
            out.append(f"{indent}PEN 1")
            out.append(f"{indent}LINE_PROPERTIES 1, {_fmt(line_thickness)}, {_color_gdl(line_color)}")
            chains = _build_chains(wire)
            for chain in chains:
                out.append(f"{indent}POLY2 {len(chain)}")
                for vi in chain:
                    if 0 <= vi < len(coords):
                        x, y, _ = coords[vi]
                        out.append(f"{indent}    {_fmt(x)}, {_fmt(y)}")
                out.append(f"{indent}ENDPOLY")

        if multi:
            out.append(f"ENDIF   ! variant {mi}")
        out.append("")

    return "\n".join(out)


# =====================================================================
# 3D GENERATOR  (с IF по варианту, как в 2D)
# =====================================================================

def _gen_3d(objects, scale, height, line_thickness, line_color,
            hatch_name, material_name, variant_param):
    out = ["! ============================================================",
           "! GDL 3D script — сгенерировано Sverchok (GDL 2D/3D Generator)",
           "! ============================================================", ""]

    multi = len(objects) > 1
    if multi:
        out.append(f"! Создайте Integer-параметр: {variant_param} (значения 1..{len(objects)})")
        out.append(f"! В 3D-скрипте: IF {variant_param} = N THEN ... ENDIF")
    out.append(f"! Высота выдавливания: {_fmt(height)}")
    out.append(f"! Штриховка верхней грани: {hatch_name}")
    out.append(f"! Материал: {material_name}")
    out.append(f"! Толщина/цвет рёбер: {_fmt(line_thickness)}, {_color_gdl(line_color)}")
    out.append("")
    out.append("PEN 1")
    out.append(f"LINE_PROPERTIES 1, {_fmt(line_thickness)}, {_color_gdl(line_color)}")
    out.append("")

    for mi, (obj_verts, obj_edges, obj_faces) in enumerate(objects, start=1):
        coords = [_scale_coord(v, scale) for v in obj_verts]
        out.append(
            f"! ===== Object {mi} "
            f"(verts={len(obj_verts)}, edges={len(obj_edges)}, faces={len(obj_faces)}) ====="
        )

        indent = ""
        if multi:
            out.append(f"IF {variant_param} = {mi} THEN")
            indent = "    "

        # --- полигоны → PRISM_ (вертикальная призма)
        for f in obj_faces:
            if len(f) < 3:
                continue
            seq = list(f) + [f[0]]
            out.append(f"{indent}MATERIAL {material_name}")
            flags = ", ".join(["1"] * 14)
            out.append(f"{indent}PRISM_ {len(seq)}, {_fmt(height)}, {flags}")
            for vi in seq:
                if 0 <= vi < len(coords):
                    x, y, _ = coords[vi]
                    out.append(f"{indent}    {_fmt(x)}, {_fmt(y)}, 0")
            out.append(f"{indent}    ! конец PRISM_")

        # --- wire-рёбра → попарные LINE3 (рёбра как линии)
        wire = _wire_edges(obj_edges, obj_faces)
        if wire:
            out.append(f"{indent}PEN 1")
            out.append(f"{indent}LINE_PROPERTIES 1, {_fmt(line_thickness)}, {_color_gdl(line_color)}")
            for a, b in wire:
                if 0 <= a < len(coords) and 0 <= b < len(coords):
                    ax, ay, _ = coords[a]
                    bx, by, _ = coords[b]
                    out.append(
                        f"{indent}LINE3 {_fmt(ax)}, {_fmt(ay)}, 0, "
                        f"{_fmt(bx)}, {_fmt(by)}, 0"
                    )

        if multi:
            out.append(f"ENDIF   ! variant {mi}")
        out.append("")

    return "\n".join(out)


# =====================================================================
# MAIN
# =====================================================================

if verts:
    objects_list = _iterate_objects(verts, edges, faces)

    if not objects_list:
        text_out = "! Нет данных"
        info_out = "no objects"
    else:
        mode_sel = self.custom_enum if hasattr(self, 'custom_enum') else mode
        if mode_sel not in ('2D', '3D'):
            mode_sel = mode if mode in ('2D', '3D') else '2D'

        scale_val = float(scale) if scale else 1000.0
        height_val = float(height) if height else 1000.0
        lt = float(line_thickness) if line_thickness else 0.1
        lc = line_color if line_color else (0, 0, 0, 1)
        hatch = hatch_name or 'Hatch-1'
        mat = material_name or 'Material-1'
        varp = variant_param or 'iGrid'
        txt_name = output_text_name or 'GDL_out'

        if mode_sel == '2D':
            text_out = _gen_2d(objects_list, scale_val, lt, lc, hatch, varp)
        else:
            text_out = _gen_3d(objects_list, scale_val, height_val, lt, lc,
                               hatch, mat, varp)

        txt = bpy.data.texts.get(txt_name) or bpy.data.texts.new(txt_name)
        txt.clear()
        txt.write(text_out)

        info_out = (
            f"mode={mode_sel} | objects={len(objects_list)} | "
            f"chars={len(text_out)} | text='{txt_name}'"
        )
else:
    text_out = ""
    info_out = "no input"