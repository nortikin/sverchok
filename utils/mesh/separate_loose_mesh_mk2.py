# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

"""Connected mesh components with separate edge and polygon topology.

The Python backend does not require NumPy or Blender. All backends share
validation, component ordering and reconstruction, including original indices.
"""
from functools import lru_cache
from operator import index as integer_index
import warnings


def _rows(rows, count, minimum, maximum=None):
    """Keep row order and source indices, ignoring empty rows."""
    result = []
    for row_index, row in enumerate(rows):
        if not len(row):
            continue
        if len(row) < minimum or (maximum is not None and len(row) > maximum):
            raise ValueError('Invalid edge or polygon length')
        indices = list(map(integer_index, row))
        if min(indices) < 0 or max(indices) >= count:
            raise ValueError('Topology index outside vertex range')
        result.append((row_index, indices))
    return result


def _prepare_rows(rows, count, minimum, maximum, backend):
    """Use a dense integer matrix when possible; ragged rows stay Python."""
    if backend != 'PYTHON' and len(rows):
        import numpy as np
        try:
            dense = np.asarray(rows)
        except (ValueError, TypeError, OverflowError):
            dense = None
        if (dense is not None and dense.ndim == 2
                and dense.dtype.kind in 'iu' and dense.shape[1] >= minimum
                and (maximum is None or dense.shape[1] <= maximum)):
            if int(dense.min()) < 0 or int(dense.max()) >= count:
                raise ValueError('Topology index outside vertex range')
            return dense.astype(np.intp, copy=False)
    return _rows(rows, count, minimum, maximum)


def _iter_rows(rows):
    if isinstance(rows, list):
        return iter(rows)
    return enumerate(rows.tolist())


def _row_indices(rows):
    if isinstance(rows, list):
        return [i for i, _ in rows]
    return list(range(len(rows)))


def _native_row_indices(rows, np):
    if isinstance(rows, list):
        return np.fromiter((i for i, _ in rows), dtype=np.intp, count=len(rows))
    return np.arange(len(rows), dtype=np.intp)


def _topology_rows(rows):
    if isinstance(rows, list):
        return [row for _, row in rows]
    return rows.tolist()


def _row_starts(rows):
    if isinstance(rows, list):
        return ((i, row[0]) for i, row in rows)
    return enumerate(rows[:, 0].tolist())


def _dense_pairs(rows, np):
    if isinstance(rows, list):
        return np.asarray(list(_pairs(rows, ())), dtype=np.intp).reshape(-1, 2)
    if rows.shape[1] == 2:
        return rows
    pairs = np.empty((len(rows), rows.shape[1]-1, 2), dtype=np.intp)
    pairs[:, :, 0] = rows[:, :1]
    pairs[:, :, 1] = rows[:, 1:]
    return pairs.reshape(-1, 2)


def _pairs(edges, polygons):
    # A star connects every vertex of a face without a quadratic clique.
    for rows in (edges, polygons):
        for _, row in rows:
            root = row[0]
            for i in range(1, len(row)):
                yield root, row[i]


def _union_pairs(parent, pairs):
    """Union/find with path halving, shared by Python and Numba."""
    for a, b in pairs:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        while parent[b] != b:
            parent[b] = parent[parent[b]]
            b = parent[b]
        if a < b:
            parent[b] = a
        elif b < a:
            parent[a] = b
    # Parents always point to a lower index, so one ascending pass suffices.
    for i in range(len(parent)):
        parent[i] = parent[parent[i]]
    return parent


@lru_cache(maxsize=1)
def _numba_kernel():
    try:
        import numba
    except (ImportError, OSError):
        return None
    if numba.config.DISABLE_JIT:
        return None
    return numba.njit(_union_pairs)


AUTO_NUMBA_MIN_VERTICES = 250_000
AUTO_NUMBA_MIN_ROWS = 100_000


def _regular_integer_array(rows, minimum, maximum, np):
    return (not len(rows) or
            (isinstance(rows, np.ndarray) and rows.ndim == 2
             and rows.dtype.kind in 'iu' and rows.shape[1] >= minimum
             and (maximum is None or rows.shape[1] <= maximum)))


def resolve_backend(backend, vertices=None, edges=(), polygons=(),
                    connectivity='VERTEX'):
    """Report the effective backend, without making Numba mandatory."""
    if backend == 'PYTHON':
        return backend
    if backend == 'AUTO':
        if (vertices is not None and len(vertices) < 64
                and len(edges) + len(polygons) < 64
                and not any(hasattr(x, 'dtype') for x in (vertices, edges, polygons))):
            return 'PYTHON'
        # Only large, already dense vertex-connected meshes justify paying
        # for JIT startup. Shared-edge graph construction is still NumPy-bound.
        if (connectivity == 'VERTEX' and vertices is not None
                and len(vertices) >= AUTO_NUMBA_MIN_VERTICES
                and len(edges) + len(polygons) >= AUTO_NUMBA_MIN_ROWS):
            try:
                import numpy as np
            except ImportError:
                return 'PYTHON'
            if (_regular_integer_array(edges, 2, 2, np)
                    and _regular_integer_array(polygons, 3, None, np)
                    and _numba_kernel() is not None):
                return 'NUMBA'
        backend = 'NUMPY'
    if backend not in ('NUMPY', 'NUMBA'):
        raise ValueError('Unknown separate-loose backend: ' + str(backend))
    try:
        import numpy
    except ImportError:
        return 'PYTHON'
    if backend == 'NUMBA' and _numba_kernel() is None:
        return 'PYTHON'
    return backend


def _try_numba(dispatcher, *args):
    """Retry only compilation errors; never mask errors during execution.

    The caller owns scratch arrays and must recreate a mutable parent before
    retrying. Do not retain or modify any upstream geometry buffers.
    """
    from numba.core.errors import NumbaError
    try:
        return dispatcher(*args)
    except NumbaError as error:
        # Typing/lowering errors occur before the compiled function runs.
        # Other NumbaError subclasses are not necessarily compilation errors.
        from numba.core.errors import TypingError, LoweringError, UnsupportedError
        if not isinstance(error, (TypingError, LoweringError, UnsupportedError)):
            raise
        warnings.warn('Separate Loose Numba compilation failed; using NumPy: '
                      + str(error), RuntimeWarning, stacklevel=2)
        return None


def _numpy_labels(parent, pairs, np):
    """Vectorized monotone hooking with path compression.

    Repeated hooking is needed when several edges share a root. minimum.at
    handles duplicate indices, unlike ordinary advanced assignment.
    """
    if not len(pairs):
        return parent
    u, v = pairs.T
    while True:
        a, b = parent[u], parent[v]
        if np.array_equal(a, b):
            return parent
        np.minimum.at(parent, np.maximum(a, b), np.minimum(a, b))
        while True:
            compressed = parent[parent]
            if np.array_equal(compressed, parent):
                break
            parent = compressed


def _union_dense_rows(parent, edges, polygons):
    """Union directly from dense topology, without materializing face spokes."""
    for rows in (edges, polygons):
        for row in rows:
            a = row[0]
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            for j in range(1, len(row)):
                b = row[j]
                while parent[b] != b:
                    parent[b] = parent[parent[b]]
                    b = parent[b]
                if a < b:
                    parent[b] = a
                elif b < a:
                    parent[a] = b
                    a = b
    for i in range(len(parent)):
        parent[i] = parent[parent[i]]
    return parent


@lru_cache(maxsize=1)
def _numba_dense_kernel():
    import numba
    return numba.njit(_union_dense_rows)


def _labels(count, edges, polygons, backend):
    if backend == 'PYTHON':
        return _union_pairs(list(range(count)), _pairs(edges, polygons))
    import numpy as np
    # For dense topology Numba can read the original matrices directly.
    # Empty lists are the only ragged inputs that need no conversion.
    if (backend == 'NUMBA'
            and (not isinstance(edges, list) or not edges)
            and (not isinstance(polygons, list) or not polygons)):
        e = np.empty((0, 2), dtype=np.intp) if isinstance(edges, list) else np.ascontiguousarray(edges)
        p = np.empty((0, 3), dtype=np.intp) if isinstance(polygons, list) else np.ascontiguousarray(polygons)
        labels = _try_numba(_numba_dense_kernel(), np.arange(count, dtype=np.intp), e, p)
        if labels is not None:
            return labels
        backend = 'NUMPY'
    ep = _dense_pairs(edges, np)
    pp = _dense_pairs(polygons, np)
    pairs = np.concatenate((ep, pp)) if len(ep) and len(pp) else (ep if len(ep) else pp)
    parent = np.arange(count, dtype=np.intp)
    if backend == 'NUMBA':
        labels = _try_numba(_numba_kernel(), parent, pairs)
        if labels is not None:
            return labels
        parent = np.arange(count, dtype=np.intp)
    return _numpy_labels(parent, pairs, np)


def separate_mesh(vertices, edges=(), polygons=(), *, backend='PYTHON',
                  numpy_output=False, include_isolated=True, connectivity='VERTEX'):
    """Return all six aligned lists: V, E, P and their original indices.

    Explicit edges and polygon incidence jointly define connectivity.
    Isolated vertices become singleton parts. No implicit edges are emitted.
    Parts and their vertices are ordered by original vertex index; topology
    rows preserve input order, duplicates and winding. Inputs are not mutated.
    """
    result, _ = separate_mesh_selected(vertices, edges, polygons, backend=backend,
                                       numpy_output=numpy_output,
                                       include_isolated=include_isolated,
                                       connectivity=connectivity)
    return result


def _copy_vertex(vertex):
    # Independent coordinate rows; ndarray rows become normal lists.
    return vertex if isinstance(vertex, tuple) else list(vertex)


def _stable_group_linear(parts, offsets):
    """Stable counting sort for compact component IDs."""
    cursor = offsets[:-1].copy()
    order = parts.copy()
    for i, part in enumerate(parts):
        order[cursor[part]] = i
        cursor[part] += 1
    return order


@lru_cache(maxsize=1)
def _numba_group_kernel():
    import numba
    return numba.njit(_stable_group_linear)


def _group_order(parts, count, backend, np):
    sizes = np.bincount(parts, minlength=count)
    offsets = np.empty(count + 1, dtype=np.intp)
    offsets[0] = 0
    np.cumsum(sizes, out=offsets[1:])
    if len(parts) < 2 or np.all(parts[:-1] <= parts[1:]):
        order = np.arange(len(parts), dtype=np.intp)
    elif backend == 'NUMBA':
        order = _try_numba(_numba_group_kernel(), parts, offsets)
        if order is None:
            order = np.argsort(parts, kind='stable')
    else:
        order = np.argsort(parts, kind='stable')
    return order, offsets


def _split_copies(data, offsets, empty_width=None):
    """Independent buffers for every component, never views into the input."""
    bounds = offsets.tolist()
    if empty_width is None:
        return [data[a:b].copy() for a, b in zip(bounds, bounds[1:])]
    return [data[:0, :empty_width].copy() if a == b else data[a:b].copy()
            for a, b in zip(bounds, bounds[1:])]


def _native_topology(rows, part_of, local_of, count, want_t, want_i,
                     backend, np, is_edges):
    if not (want_t or want_i):
        return [], []
    if not len(rows):
        topology = [np.empty((0, 2 if is_edges else 0), dtype=np.intp)
                    for _ in range(count)] if want_t else []
        indices = [np.empty(0, dtype=np.intp)
                   for _ in range(count)] if want_i else []
        return topology, indices
    if not isinstance(rows, list):
        source_ids = np.arange(len(rows), dtype=np.intp)
        parts = part_of[rows[:, 0]]
        order, offsets = _group_order(parts, count, backend, np)
        indices = _split_copies(source_ids[order], offsets) if want_i else []
        topology = (_split_copies(local_of[rows[order]], offsets,
                                  empty_width=None if is_edges else 0)
                    if want_t else [])
        return topology, indices

    # Irregular rows stay ragged until each component's shape is known.
    starts = np.fromiter((row[0] for _, row in rows), dtype=np.intp, count=len(rows))
    order, offsets = _group_order(part_of[starts], count, backend, np)
    indices = (_split_copies(np.fromiter((i for i, _ in rows), dtype=np.intp,
                                        count=len(rows))[order], offsets)
               if want_i else [])
    topology = []
    if want_t:
        mapping = local_of.tolist()
        for a, b in zip(offsets[:-1], offsets[1:]):
            part_rows = [[mapping[v] for v in rows[i][1]] for i in order[a:b]]
            if not part_rows:
                part_rows = np.empty((0, 2 if is_edges else 0), dtype=np.intp)
            elif all(len(row) == len(part_rows[0]) for row in part_rows):
                part_rows = np.asarray(part_rows, dtype=np.intp)
            topology.append(part_rows)
    return topology, indices


def _native_single_topology(rows, np, is_edges):
    """Identity reindexing with a single independent output buffer."""
    if not isinstance(rows, list):
        return rows.copy()
    if not rows:
        return np.empty((0, 2 if is_edges else 0), dtype=np.intp)
    data = [row for _, row in rows]
    if all(len(row) == len(data[0]) for row in data):
        return np.asarray(data, dtype=np.intp)
    return data


def _used_roots(labels, edges, polygons):
    """A root is retained if any nonempty topology row belongs to it.

    This also retains a one-vertex component with a self-loop or a
    degenerate face, unlike filtering by component size.
    """
    if isinstance(labels, list):
        keep = [False] * len(labels)
        for rows in (edges, polygons):
            for _, start in _row_starts(rows):
                keep[labels[start]] = True
        return keep
    import numpy as np
    keep = np.zeros(len(labels), dtype=bool)
    for rows in (edges, polygons):
        if isinstance(rows, list):
            starts = np.fromiter((row[0] for _, row in rows),
                                 dtype=np.intp, count=len(rows))
        else:
            starts = rows[:, 0]
        keep[labels[starts]] = True
    return keep


def _native_result(vertices, edges, polygons, labels, outputs, backend, keep):
    import numpy as np
    want_v, want_e, want_p, want_vi, want_ei, want_pi = outputs
    labels = np.asarray(labels, dtype=np.intp)
    n = len(labels)
    root_mask = labels == np.arange(n, dtype=np.intp)
    if keep is not None:
        root_mask &= keep
    roots = np.flatnonzero(root_mask)
    count = len(roots)
    if not count or not any(outputs):
        return ([], [], [], [], [], []), count
    if count == 1 and not labels.any():
        return (
            [np.array(vertices, copy=True)] if want_v else [],
            [_native_single_topology(edges, np, True)] if want_e else [],
            [_native_single_topology(polygons, np, False)] if want_p else [],
            [np.arange(n, dtype=np.intp)] if want_vi else [],
            [_native_row_indices(edges, np)] if want_ei else [],
            [_native_row_indices(polygons, np)] if want_pi else [],
        ), 1
    # Map minimum original vertex IDs to consecutive component IDs.
    root_to_part = (np.empty(n, dtype=np.intp) if keep is None
                    else np.full(n, -1, dtype=np.intp))
    root_to_part[roots] = np.arange(count, dtype=np.intp)
    part_of = root_to_part[labels]
    vs, vi = [], []
    local_of = None
    if want_v or want_vi or want_e or want_p:
        if keep is None:
            order, offsets = _group_order(part_of, count, backend, np)
        else:
            active = np.flatnonzero(part_of >= 0)
            order, offsets = _group_order(part_of[active], count, backend, np)
            order = active[order]
        if want_v:
            vs = _split_copies(np.asarray(vertices)[order], offsets)
        if want_vi:
            vi = _split_copies(order, offsets)
        if want_e or want_p:
            local_of = np.empty(n, dtype=np.intp)
            local_of[order] = np.arange(len(order), dtype=np.intp) - np.repeat(
                offsets[:-1], np.diff(offsets))
    es, ei = _native_topology(edges, part_of, local_of, count, want_e, want_ei,
                              backend, np, True)
    ps, pi = _native_topology(polygons, part_of, local_of, count, want_p, want_pi,
                              backend, np, False)
    return (vs, es, ps, vi, ei, pi), count


def separate_mesh_selected(vertices, edges=(), polygons=(), *, backend='PYTHON',
                           outputs=(True,)*6, numpy_output=False,
                           include_isolated=True, connectivity='VERTEX'):
    """Return (six outputs, part count); unrequested outputs are empty lists."""
    result, count, _ = separate_mesh_with_analysis(
        vertices, edges, polygons, backend=backend, outputs=outputs,
        numpy_output=numpy_output, include_isolated=include_isolated,
        connectivity=connectivity)
    return result, count


def _component_ids(labels, keep, numpy_output):
    """Compact IDs in exactly the same order as reconstructed parts."""
    if isinstance(labels, list):
        mapping = {}
        ids = []
        for root in labels:
            if keep is not None and not keep[root]:
                ids.append(-1)
            else:
                ids.append(mapping.setdefault(root, len(mapping)))
        if numpy_output:
            import numpy as np
            return np.asarray(ids, dtype=np.intp)
        return ids
    import numpy as np
    if len(labels) and not labels.any():
        value = 0 if keep is None or keep[0] else -1
        if numpy_output:
            return np.full(len(labels), value, dtype=np.intp)
        return [value]*len(labels)
    root_mask = labels == np.arange(len(labels), dtype=np.intp)
    if keep is not None:
        root_mask &= keep
    roots = np.flatnonzero(root_mask)
    mapping = np.full(len(labels), -1, dtype=np.intp)
    mapping[roots] = np.arange(len(roots), dtype=np.intp)
    ids = mapping[labels]
    return ids if numpy_output else ids.tolist()


def separate_mesh_with_analysis(vertices, edges=(), polygons=(), *, backend='PYTHON',
                                outputs=(True,)*6, numpy_output=False,
                                include_isolated=True, component_ids=False,
                                connectivity='VERTEX'):
    """Return (six outputs, count, vertex component IDs) in a single traversal.

    IDs are aligned to original vertices, with -1 for excluded vertices
    and -2 for vertices shared by several edge-connected parts.
    Unrequested IDs are None. Geometry is reconstructed only as requested.
    """
    if connectivity not in ('VERTEX', 'EDGE'):
        raise ValueError('Unknown connectivity mode: ' + str(connectivity))
    count = len(vertices)
    backend = resolve_backend(backend, vertices, edges, polygons, connectivity)
    if numpy_output:
        try:
            import numpy
        except ImportError:
            numpy_output = False
    edges = _prepare_rows(edges, count, 2, 2, backend)
    polygons = _prepare_rows(polygons, count, 3, None, backend)
    if connectivity == 'EDGE' and len(polygons):
        return _edge_connected_result(vertices, edges, polygons, outputs, backend,
                                      numpy_output, include_isolated, component_ids)
    if not len(edges) and not len(polygons):
        parts = count if include_isolated else 0
        if not parts or not any(outputs):
            ids = None
            if component_ids:
                if numpy_output:
                    import numpy as np
                    ids = (np.arange(count, dtype=np.intp) if include_isolated
                           else np.full(count, -1, dtype=np.intp))
                else:
                    ids = list(range(count)) if include_isolated else [-1]*count
            return ([], [], [], [], [], []), parts, ids
    labels = _labels(count, edges, polygons, backend)
    keep = None if include_isolated else _used_roots(labels, edges, polygons)
    ids = _component_ids(labels, keep, numpy_output) if component_ids else None
    if not any(outputs) and keep is not None:
        parts = sum(keep) if isinstance(keep, list) else keep.sum()
        return ([], [], [], [], [], []), int(parts), ids
    if not any(outputs):
        if isinstance(labels, list):
            parts = sum(i == root for i, root in enumerate(labels))
        else:
            import numpy as np
            parts = np.count_nonzero(labels == np.arange(count, dtype=np.intp))
        return ([], [], [], [], [], []), int(parts), ids
    if numpy_output:
        result, parts = _native_result(vertices, edges, polygons, labels, outputs, backend, keep)
    else:
        result, parts = _list_result(vertices, edges, polygons, labels, outputs, keep)
    return result, parts, ids


def _list_result(vertices, edges, polygons, labels, outputs, keep):
    want_v, want_e, want_p, want_vi, want_ei, want_pi = outputs
    count = len(labels)
    # Convert coordinate arrays in bulk, only when requested. The resulting
    # rows already belong to this call and do not alias upstream buffers.
    copied_vertices = None
    if want_v and hasattr(vertices, 'tolist'):
        copied_vertices = vertices.tolist()

    # In the frequent single-component case the vertex mapping is identity.
    # Validation has already made independent topology rows.
    single = (labels.count(0) == count if isinstance(labels, list)
              else not labels.any())
    if single:
        return (
            [copied_vertices if copied_vertices is not None else
             [_copy_vertex(v) for v in vertices]] if want_v else [],
            [_topology_rows(edges)] if want_e else [],
            [_topology_rows(polygons)] if want_p else [],
            [list(range(count))] if want_vi else [],
            [_row_indices(edges)] if want_ei else [],
            [_row_indices(polygons)] if want_pi else [],
        ), 1

    # Convert NumPy scalars once; Python indexing of ndarray scalars is
    # relatively expensive during reconstruction.
    if not isinstance(labels, list):
        labels = labels.tolist()
    part_by_root = {}
    need_local = want_e or want_p
    need_parts = need_local or want_ei or want_pi
    part_of = [0] * count if need_parts else None
    local_of = [0] * count if need_local else None
    sizes = [] if need_local else None
    vs, es, ps, vi, ei, pi = [], [], [], [], [], []
    selected = tuple(out for out, want in zip((vs, es, ps, vi, ei, pi), outputs)
                     if want)
    for i, root in enumerate(labels):
        if keep is not None and not keep[root]:
            continue
        part = part_by_root.get(root)
        if part is None:
            part = len(part_by_root)
            part_by_root[root] = part
            for out in selected:
                out.append([])
            if need_local:
                sizes.append(0)
        if need_parts:
            part_of[i] = part
        if need_local:
            local_of[i] = sizes[part]
            sizes[part] += 1
        if want_vi:
            vi[part].append(i)
        if want_v:
            vs[part].append(copied_vertices[i] if copied_vertices is not None
                            else _copy_vertex(vertices[i]))
    for rows, topology, indices, want_t, want_i in (
            (edges, es, ei, want_e, want_ei),
            (polygons, ps, pi, want_p, want_pi)):
        if not (want_t or want_i):
            continue
        if want_t:
            for original_index, row in _iter_rows(rows):
                part = part_of[row[0]]
                topology[part].append([local_of[i] for i in row])
                if want_i:
                    indices[part].append(original_index)
        else:
            for original_index, start in _row_starts(rows):
                indices[part_of[start]].append(original_index)
    return (vs, es, ps, vi, ei, pi), len(part_by_root)


def _boundary_key(a, b):
    return (a, b) if a < b else (b, a)


def _element_links(faces, wires):
    """Build a graph of faces and explicit edges, not of vertices.

    Face boundaries are undirected. A wire matching a face boundary belongs
    to that face component; other wires connect to each other at endpoints.
    A wire touching a face at a point cannot merge distinct surfaces.
    """
    boundaries = {}
    for i, (_, row) in enumerate(faces):
        a = row[-1]
        for b in row:
            if a != b:
                owner = boundaries.setdefault(_boundary_key(a, b), i)
                if owner != i:
                    yield owner, i
            a = b
    free_endpoints = {}
    for i, (_, (a, b)) in enumerate(wires, len(faces)):
        owner = boundaries.get(_boundary_key(a, b))
        if owner is not None:
            yield owner, i
        else:
            for v in (a, b):
                owner = free_endpoints.setdefault(v, i)
                if owner != i:
                    yield owner, i


def _element_labels(faces, wires, backend):
    count = len(faces) + len(wires)
    links = _element_links(faces, wires)
    if backend == 'PYTHON':
        return _union_pairs(list(range(count)), links)
    import numpy as np
    pairs = np.fromiter((i for pair in links for i in pair), dtype=np.intp).reshape(-1, 2)
    parent = np.arange(count, dtype=np.intp)
    if backend == 'NUMBA':
        labels = _try_numba(_numba_kernel(), parent, pairs)
        if labels is not None:
            return labels.tolist()
        parent = np.arange(count, dtype=np.intp)
    return _numpy_labels(parent, pairs, np).tolist()


def _dense_element_labels(polygons, edges, backend, np):
    """Match undirected boundary edges in bulk, preserving face/wire rules.

    Within a sorted boundary group the first owner is a face whenever
    one exists. Link adjacent owners only in these groups. Unmatched
    explicit edges are connected separately by their endpoint incidence.
    No packed integer key is used, avoiding overflow with large indices.
    """
    nf, width = polygons.shape
    ne = len(edges)
    a = polygons.ravel()
    b = np.roll(polygons, -1, axis=1).ravel()
    valid = a != b
    owners = np.repeat(np.arange(nf, dtype=np.intp), width)[valid]
    a, b = a[valid], b[valid]
    if ne:
        a = np.concatenate((a, edges[:, 0]))
        b = np.concatenate((b, edges[:, 1]))
        owners = np.concatenate((owners, np.arange(nf, nf+ne, dtype=np.intp)))
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    # Face records precede wire records and both already follow their owner
    # order; lexsort is stable, so an extra owner key is unnecessary.
    order = np.lexsort((hi, lo))
    lo, hi, owners = lo[order], hi[order], owners[order]
    same = (lo[1:] == lo[:-1]) & (hi[1:] == hi[:-1])
    if ne:
        # The first owner per group determines whether it is a boundary
        # of a face. Explicit edges with no face owner are free wires.
        starts = np.empty(len(owners), dtype=bool)
        starts[0] = True
        starts[1:] = ~same
        first = np.maximum.accumulate(np.where(
            starts, np.arange(len(owners), dtype=np.intp), 0))
        on_face = owners[first] < nf
        free = owners[(owners >= nf) & ~on_face] - nf
        same &= on_face[1:]
    else:
        free = np.empty(0, dtype=np.intp)
    pairs = np.column_stack((owners[:-1][same], owners[1:][same]))
    if len(free):
        endpoints = edges[free].ravel()
        wire_owners = np.repeat(free + nf, 2)
        order = np.argsort(endpoints, kind='stable')
        endpoints, wire_owners = endpoints[order], wire_owners[order]
        same = endpoints[1:] == endpoints[:-1]
        wire_pairs = np.column_stack((wire_owners[:-1][same], wire_owners[1:][same]))
        pairs = np.concatenate((pairs, wire_pairs))
    parent = np.arange(nf + ne, dtype=np.intp)
    if backend == 'NUMBA':
        labels = _try_numba(_numba_kernel(), parent, pairs)
        if labels is not None:
            return labels
        parent = np.arange(nf + ne, dtype=np.intp)
    return _numpy_labels(parent, pairs, np)


def _edge_connected_result(vertices, edges, polygons, outputs, backend,
                           numpy_output, include_isolated, component_ids):
    want_v, want_e, want_p, want_vi, want_ei, want_pi = outputs
    # Dense regular topology can resolve connectivity without creating
    # millions of Python tuples, including for analysis-only requests.
    dense = (backend != 'PYTHON' and not isinstance(polygons, list)
             and (not isinstance(edges, list) or not edges))
    if dense:
        import numpy as np
        e = np.empty((0, 2), dtype=np.intp) if isinstance(edges, list) else edges
        labels = _dense_element_labels(polygons, e, backend, np)
        count = np.count_nonzero(labels == np.arange(len(labels), dtype=np.intp))
        if not any(outputs) and not component_ids:
            if include_isolated:
                used = np.zeros(len(vertices), dtype=bool)
                used[polygons.ravel()] = True
                used[e.ravel()] = True
                count += len(vertices) - np.count_nonzero(used)
            return ([],)*6, int(count), None
        if count == 1:
            used = np.zeros(len(vertices), dtype=bool)
            used[polygons.ravel()] = True
            used[e.ravel()] = True
            if used.all():
                # With a single component and all vertices used, the
                # local indices are identical to the input indices.
                vertex_labels = np.zeros(len(vertices), dtype=np.intp)
                ids = _component_ids(vertex_labels, None, numpy_output) if component_ids else None
                if numpy_output:
                    data, count = _native_result(vertices, edges, polygons,
                                                 vertex_labels, outputs, backend, None)
                elif any(outputs):
                    data, count = _list_result(vertices, edges, polygons,
                                               vertex_labels, outputs, None)
                else:
                    data, count = ([],)*6, 1
                return data, count, ids
        labels = labels.tolist()
    faces = list(_iter_rows(polygons))
    wires = list(_iter_rows(edges))
    if not dense:
        labels = _element_labels(faces, wires, backend)
    used = bytearray(len(vertices))
    if not any(outputs) and not component_ids:
        count = sum(i == root for i, root in enumerate(labels))
        if include_isolated:
            for rows in (faces, wires):
                for _, row in rows:
                    for v in row:
                        used[v] = 1
            count += used.count(0)
        return ([],)*6, count, None

    # A vertex may occur in multiple components, so a global vertex-to-part
    # mapping is insufficient. Every topology row belongs to exactly one.
    groups = {}
    for i, (source_index, row) in enumerate(faces + wires):
        root = labels[i]
        group = groups.get(root)
        if group is None:
            group = (set(), [], [])
            groups[root] = group
        group[0].update(row)
        for v in row:
            used[v] = 1
        if i < len(faces):
            if want_p or want_pi:
                group[2].append((source_index, row))
        elif want_e or want_ei:
            group[1].append((source_index, row))

    # Order by minimum original vertex, breaking ties by first original
    # polygon, then edge index (faces precede wires). Isolated points have
    # unique vertex IDs and therefore need no special tie handling.
    parts = [(sorted(group[0]), root, group[1], group[2])
             for root, group in groups.items()]
    if include_isolated:
        parts.extend(([i], len(labels) + i, [], [])
                     for i, flag in enumerate(used) if not flag)
    parts.sort(key=lambda part: (part[0][0], part[1]))
    ids = [-1]*len(vertices) if component_ids else None
    result = tuple([] for _ in outputs)
    if numpy_output:
        import numpy as np
        coords = np.asarray(vertices) if want_v else None
    for part, (vi, _, es, ps) in enumerate(parts):
        if ids is not None:
            for v in vi:
                ids[v] = part if ids[v] == -1 else -2
        if want_v:
            if numpy_output:
                result[0].append(coords[vi])
            else:
                result[0].append([_copy_vertex(vertices[v]) for v in vi])
        if want_vi:
            result[3].append(np.asarray(vi, dtype=np.intp) if numpy_output else vi)
        mapping = {v: i for i, v in enumerate(vi)} if want_e or want_p else None
        for rows, t, ix, want_t, want_i, is_edges in (
                (es, 1, 4, want_e, want_ei, True),
                (ps, 2, 5, want_p, want_pi, False)):
            if want_t:
                data = [[mapping[v] for v in row] for _, row in rows]
                if numpy_output:
                    if not data:
                        data = np.empty((0, 2 if is_edges else 0), dtype=np.intp)
                    elif all(len(row) == len(data[0]) for row in data):
                        data = np.asarray(data, dtype=np.intp)
                result[t].append(data)
            if want_i:
                data = [i for i, _ in rows]
                result[ix].append(np.asarray(data, dtype=np.intp) if numpy_output else data)
    if ids is not None and numpy_output:
        ids = np.asarray(ids, dtype=np.intp)
    return result, len(parts), ids
