# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic ordered polylines from the retained cut-edge graph."""
from collections import defaultdict
import numpy as np

try:
    from .mesh_bisect_numpy import _plane_parameters, _edge
except ImportError:
    from mesh_bisect_numpy import _plane_parameters, _edge


def ordered_paths(edges, vertices=()):
    """Return (index paths, closed flags) without repeating the closing vertex.

    Branches are split into maximal paths between non-degree-two vertices.
    Pure cycles are walked from their smallest vertex, with the smaller
    neighbor first. Isolated selected vertices become singleton open paths.
    Every non-degenerate edge is emitted exactly once.
    """
    links = {_edge(int(a),int(b)) for a,b in edges if a != b}
    adjacency = defaultdict(list)
    for a,b in sorted(links):
        adjacency[a].append(b)
        adjacency[b].append(a)
    for neighbors in adjacency.values():
        neighbors.sort()
    paths, closed = [], []

    def walk(start, neighbor):
        path = [start]
        previous,current = start,neighbor
        while True:
            links.remove(_edge(previous,current))
            if current == start:
                paths.append(path)
                closed.append(True)
                return
            path.append(current)
            neighbors = adjacency[current]
            if len(neighbors) != 2:
                break
            nxt = neighbors[1] if neighbors[0] == previous else neighbors[0]
            if _edge(current,nxt) not in links:
                break
            previous,current = current,nxt
        paths.append(path)
        closed.append(False)

    for start in sorted(adjacency):
        if len(adjacency[start]) != 2:
            for neighbor in adjacency[start]:
                if _edge(start,neighbor) in links:
                    walk(start,neighbor)
    # Remaining edges form degree-two cycles. Sort once, not once per ring.
    for a,b in sorted(links):
        if (a,b) in links:
            walk(a,b)
    for vertex in sorted(set(map(int,vertices))-adjacency.keys()):
        paths.append([vertex])
        closed.append(False)
    return paths,closed


def section_contours(result, point, normal, threshold=1e-5):
    """Return 3D paths, local 2D paths and matching closed flags.

    The result must have masks. The 2D frame has the cut point as origin
    and a deterministic right-handed orthonormal basis derived from the
    normal, independent of matrix scale and in-plane rotation.
    """
    if result.masks is None:
        raise ValueError('Section contours require cut masks')
    point,normal,_ = _plane_parameters(point,normal,threshold)
    paths,closed = ordered_paths(
        result.edges[result.masks.cut_edges],
        np.flatnonzero(result.masks.cut_vertices if result.last_cut_vertices is None
                       else result.last_cut_vertices))
    axis = np.eye(3)[np.argmin(np.abs(normal))]
    u = np.cross(normal,axis)
    u /= np.linalg.norm(u)
    v = np.cross(normal,u)
    xyz = [result.vertices[path] for path in paths]
    planar = [np.column_stack(((p-point)@u,(p-point)@v,np.zeros(len(p)))).tolist()
              for p in xyz]
    return [p.tolist() for p in xyz],planar,closed


def contour_output_geometry(xyz, planar, closed, fill=False):
    """Build matching local topology for each independent contour.

    Each closed path defines one independent polygon when fill is enabled.
    These polygons describe the contours themselves, not the hole-aware cap
    faces of the bisected mesh. Open paths and singletons have no polygons.
    """
    edges, polygons = [], []
    for path, is_closed in zip(xyz, closed):
        count = len(path)
        path_edges = [[i, i+1] for i in range(count-1)]
        if is_closed and count > 2:
            path_edges.append([count-1, 0])
        path_polygons = [list(range(count))] if (
            fill and is_closed and count >= 3) else []
        edges.append(path_edges)
        polygons.append(path_polygons)
    return xyz, planar, closed, edges, polygons
