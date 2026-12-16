# SPDX-License-Identifier: GPL-3.0-or-later
"""Original Blender-backed Area implementation, for explicit legacy mode only.

The independent area kernel must never import this module.
"""
from mathutils import Vector
from mathutils.geometry import area_tri, tessellate_polygon


def areas_from_polygons_legacy(verts, polygons, sum_faces=False, *, output_numpy=False):
    """Preserve the historical Mathutils triangle, quad and ngon calculations."""
    areas = []
    append = areas.append
    for polygon in polygons:
        num = len(polygon)
        if num == 3:
            append(area_tri(verts[polygon[0]], verts[polygon[1]], verts[polygon[2]]))
        elif num == 4:
            area_1 = area_tri(verts[polygon[0]], verts[polygon[1]], verts[polygon[2]])
            area_2 = area_tri(verts[polygon[0]], verts[polygon[2]], verts[polygon[3]])
            append(area_1 + area_2)
        elif num > 4:
            ngon_area = 0.0
            subcoords = [Vector(verts[idx]) for idx in polygon]
            for tri in tessellate_polygon([subcoords]):
                ngon_area += area_tri(*[verts[polygon[i]] for i in tri])
            append(ngon_area)
        else:
            append(0)
    if sum_faces:
        areas = [sum(areas)]
    if output_numpy:
        import numpy as np
        return np.asarray(areas, dtype=np.float64)
    return areas
