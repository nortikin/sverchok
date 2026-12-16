# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone polygon area kernels; requires only NumPy.

Numba is optional and selected lazily for sufficiently large workloads. No Blender
or Sverchok imports are needed. Quads use the historical fixed diagonal 0-2.
"""
import warnings
from operator import index
from struct import Struct
import numpy as np

if __package__:
    from .area_ngon import triangle_area, ngon_area
else:
    from area_ngon import triangle_area, ngon_area

_FLOAT3 = Struct('=fff')
_pack_point = _FLOAT3.pack
_unpack_point = _FLOAT3.unpack

COLD_WORK = 5_000_000  # accumulated face count before attempting JIT
PARALLEL_MIN = 4096
_auto_work = 0
_dispatchers = None
_auto_disabled = False


def can_vectorize_areas(verts, polygons):
    """Cheap candidate check; ragged face lists are checked on conversion."""
    if isinstance(verts, np.ndarray):
        if verts.ndim != 2 or verts.shape[1] != 3 or verts.dtype.kind not in 'fiu':
            return False
        threshold = 8 if isinstance(polygons, np.ndarray) else 32
    else:
        # Conversion of a very large unused vertex pool can dominate.
        threshold = 64
        if not isinstance(verts, (list, tuple)) or len(verts) > 8 * len(polygons):
            return False
    if isinstance(polygons, np.ndarray):
        return (polygons.ndim == 2 and polygons.shape[1] in (3, 4)
                and polygons.dtype.kind in 'iu' and len(polygons) >= threshold)
    return (isinstance(polygons, (list, tuple)) and len(polygons) >= threshold
            and isinstance(polygons[0], (list, tuple, np.ndarray))
            and len(polygons[0]) in (3, 4))


def prepare_auto_dense(verts, polygons):
    """Avoid converting small meshes or very large unused vertex pools."""
    return prepare_dense(verts, polygons) if can_vectorize_areas(verts, polygons) else None


def prepare_dense(verts, polygons):
    """Return dense buffers, or None for unsupported geometry."""
    try:
        faces = np.asarray(polygons)
    except (ValueError, TypeError):
        return None
    if faces.ndim == 1 and faces.size == 0:
        faces = np.empty((0, 3), dtype=np.intp)
    if (faces.ndim != 2 or faces.shape[1] not in (3, 4)
            or faces.dtype.kind not in 'iu'):
        return None
    vertices = np.asarray(verts, dtype=np.float32)
    if vertices.ndim == 1 and vertices.size == 0:
        vertices = vertices.reshape(0, 3)
    if vertices.ndim != 2 or vertices.shape[1] != 3:
        return None
    return vertices, faces


def _cross_area(u, v):
    """Float32 cross product and norm, without generic np.cross dispatch."""
    x = u[:, 1]*v[:, 2] - u[:, 2]*v[:, 1]
    y = u[:, 2]*v[:, 0] - u[:, 0]*v[:, 2]
    z = u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]
    x *= x
    y *= y
    z *= z
    x += y
    x += z
    np.sqrt(x, out=x)
    x *= np.float32(0.5)
    return x.astype(np.float64)


def numpy_dense(vertices, faces):
    """Area array, bounded temporary memory; inputs are prepared buffers."""
    # NumPy may wrap uint64 indices to signed pointer-sized integers.
    if faces.size and faces.dtype.kind == 'u' and faces.dtype.itemsize >= np.dtype(np.intp).itemsize:
        if int(faces.max()) >= len(vertices):
            raise IndexError("face index out of bounds")
    result = np.empty(len(faces), dtype=np.float64)
    for start in range(0, len(faces), 65536):
        xyz = vertices[faces[start:start + 65536]]
        origin = xyz[:, 0]
        diagonal = xyz[:, 2] - origin
        areas = _cross_area(xyz[:, 1] - origin, diagonal)
        if faces.shape[1] == 4:
            areas += _cross_area(diagonal, xyz[:, 3] - origin)
        result[start:start + len(areas)] = areas
    return result


def group_areas(areas, groups):
    """Preserve zip truncation and the historical None-first group ordering."""
    grouped = {}
    for key, value in zip(groups, areas):
        grouped.setdefault(key, []).append(value)
    keys = sorted(grouped, key=lambda x: (x is not None, x))
    return [sum(grouped[key]) for key in keys], keys


def numba_available():
    """Import lazily; NumPy-only installations need not import Numba."""
    try:
        from numba import config
    except ImportError:
        return False
    return not config.DISABLE_JIT


def _load_dispatchers():
    global _dispatchers
    if not numba_available():
        raise RuntimeError("Numba JIT is unavailable")
    if _dispatchers is None:
        if __package__:
            from .area_numba import serial_areas, parallel_areas
        else:
            from area_numba import serial_areas, parallel_areas
        _dispatchers = serial_areas, parallel_areas
    return _dispatchers


def _validated_buffers(vertices, faces):
    # Numba uses unchecked native indexing. Check before narrowing unsigned data.
    if faces.size:
        if faces.dtype.kind == 'i' and int(faces.min()) < -len(vertices):
            raise IndexError("face index out of bounds")
        if int(faces.max()) >= len(vertices):
            raise IndexError("face index out of bounds")
    # Canonical readonly C-contiguous signatures, without changing input flags.
    vertices = np.ascontiguousarray(vertices, dtype=np.float32).view()
    faces = np.ascontiguousarray(faces, dtype=np.intp).view()
    vertices.setflags(write=False)
    faces.setflags(write=False)
    return vertices, faces


def numba_dense(vertices, faces, parallel=False):
    """Explicit Numba path; errors are visible to tests and benchmarks."""
    fns = _load_dispatchers()
    return fns[int(parallel)](*_validated_buffers(vertices, faces))


def auto_dense(vertices, faces):
    """Prefer NumPy on cold small workloads; amortize JIT across repeated calls.

    Do not import Numba on the small-mesh path. Use only a warmed specialization
    until enough work accumulates to justify compiling another one. Never change
    the application's global Numba thread settings.
    """
    global _auto_work, _auto_disabled
    n = len(faces)
    if n < 32 or _auto_disabled:
        return numpy_dense(vertices, faces)
    _auto_work = min(COLD_WORK, _auto_work + n)
    if _dispatchers is None and _auto_work < COLD_WORK:
        return numpy_dense(vertices, faces)
    try:
        if not numba_available():
            _auto_disabled = True
            return numpy_dense(vertices, faces)
        serial, parallel = _load_dispatchers()
        from numba import get_num_threads
        threads = get_num_threads()
        use_parallel = threads > 1 and n >= max(PARALLEL_MIN, threads * 1024)
        preferred = parallel if use_parallel else serial
        # A warm serial path is still useful if parallel has not been compiled.
        if preferred.signatures:
            fn = preferred
        elif _auto_work >= COLD_WORK:
            fn = preferred
            _auto_work = 0
        elif serial.signatures:
            fn = serial
        else:
            return numpy_dense(vertices, faces)
        return fn(*_validated_buffers(vertices, faces))
    except (IndexError, MemoryError):
        raise
    except Exception as exc:
        # Optional dependency or JIT infrastructure failures must not break Area.
        _auto_disabled = True
        warnings.warn("Area Numba acceleration disabled: " + str(exc), RuntimeWarning)
        return numpy_dense(vertices, faces)


def dense_areas(verts, polygons, backend='numpy', output_numpy=False):
    """Standalone public entry point; accepts dense lists or NumPy arrays.

    Irregular polygons/ngons are intentionally outside this kernel's contract.
    Forced Numba backends report unavailable JIT instead of silently changing
    the benchmark's algorithm. Auto amortizes optional JIT compilation.
    """
    data = prepare_dense(verts, polygons)
    if data is None:
        raise ValueError("dense triangle or quad geometry required")
    if backend == 'auto':
        result = auto_dense(*data)
    elif backend == 'numpy':
        result = numpy_dense(*data)
    elif backend in ('numba', 'numba_parallel'):
        result = numba_dense(*data, parallel=backend == 'numba_parallel')
    else:
        raise ValueError("unknown backend: " + backend)
    return result if output_numpy else result.tolist()


def _point(verts, i):
    # Python indexing retains negative-index semantics and raises on overflow.
    p = verts[index(i)]
    # Match the historical coordinate quantization without converting the
    # entire vertex pool for small/sparse or irregular meshes.
    return _unpack_point(_pack_point(*p))


def scalar_face_area(verts, face):
    size = len(face)
    if size < 3:
        return 0.0
    a = _point(verts, face[0])
    b = _point(verts, face[1])
    c = _point(verts, face[2])
    if size == 3:
        return triangle_area(a,b,c)
    if size == 4:
        return triangle_area(a,b,c) + triangle_area(a,c,_point(verts,face[3]))
    return ngon_area([a,b,c] + [_point(verts, i) for i in face[3:]])


def scalar_areas(verts, polygons):
    """Scalar baseline, lazily quantizing referenced vertices only once."""
    if len(polygons) < 8:
        return [scalar_face_area(verts, face) for face in polygons]
    cache = {}

    def point(i):
        key = index(i)
        p = cache.get(key)
        if p is None:
            p = _unpack_point(_pack_point(*verts[key]))
            cache[key] = p
        return p

    result = []
    for face in polygons:
        size = len(face)
        if size < 3:
            result.append(0.0)
            continue
        a, b, c = point(face[0]), point(face[1]), point(face[2])
        if size == 3:
            result.append(triangle_area(a, b, c))
        elif size == 4:
            result.append(triangle_area(a, b, c) +
                          triangle_area(a, c, point(face[3])))
        else:
            result.append(ngon_area([a, b, c] + [point(i) for i in face[3:]]))
    return result


def numpy_ngons(vertices, faces):
    """Batch simple planar ngons; retain scalar triangulation for warped faces."""
    if faces.size and faces.dtype.kind == 'u' and int(faces.max()) >= len(vertices):
        raise IndexError("face index out of bounds")
    result = np.empty(len(faces), dtype=np.float64)
    # Bound gathered coordinates and float64 intermediates by corner count.
    chunk = max(1, 65536 // faces.shape[1])
    for start in range(0, len(faces), chunk):
        block = faces[start:start + chunk]
        q = vertices[block].astype(np.float64)
        q -= q[:, :1].copy()
        normal = np.cross(q[:, :-1], q[:, 1:]).sum(axis=1)
        magnitude = np.linalg.norm(normal, axis=1)
        scale = np.linalg.norm(q, axis=2).max(axis=1)
        deviation = np.abs(np.einsum('fvi,fi->fv', q, normal)).max(axis=1)
        planar = (np.isfinite(q).all(axis=(1, 2))
                  & (magnitude > 1e-14 * scale * scale)
                  & (deviation <= 1e-7 * scale * magnitude))
        values = 0.5 * magnitude
        for i in np.flatnonzero(~planar):
            # The dense pool already contains quantized float32 coordinates.
            values[i] = ngon_area(vertices[block[i]].tolist())
        result[start:start + len(block)] = values
    return result


def _batch_buffers(vertices, faces, size):
    try:
        indices = np.asarray(faces)
    except (ValueError, TypeError):
        return None
    if (indices.ndim != 2 or indices.shape[1] != size
            or indices.dtype.kind not in 'iu'):
        return None
    return vertices, indices


def areas_from_polygons(verts, polygons, sum_faces=False, *, output_numpy=False):
    """Areas of simple polygons; optional float64 array output per object."""
    if not isinstance(polygons, (list, tuple, np.ndarray)):
        polygons = list(polygons)
    data = prepare_auto_dense(verts, polygons)
    if data is not None:
        areas = auto_dense(*data)
        if not output_numpy:
            areas = areas.tolist()
    elif len(polygons) < 64:
        areas = scalar_areas(verts, polygons)
    else:
        # Keep one shared float32 vertex pool for every eligible face arity.
        # Uniform ngon arrays do not need an intermediate Python face list.
        dense_vertices = None
        if isinstance(verts, np.ndarray) or len(verts) <= 8 * len(polygons):
            try:
                candidate = np.asarray(verts, dtype=np.float32)
            except (TypeError, ValueError, OverflowError):
                candidate = None
            if candidate is not None and candidate.ndim == 2 and candidate.shape[1] == 3:
                dense_vertices = candidate
        if (dense_vertices is not None and isinstance(polygons, np.ndarray)
                and polygons.ndim == 2 and polygons.shape[1] > 4
                and polygons.dtype.kind in 'iu'):
            areas = numpy_ngons(dense_vertices, polygons)
            if not output_numpy:
                areas = areas.tolist()
        else:
            areas = (np.zeros(len(polygons), dtype=np.float64) if output_numpy
                     else [0.0] * len(polygons))
            batches = {}
            for pos, face in enumerate(polygons):
                size = len(face)
                if size >= 3:
                    positions, faces = batches.setdefault(size, ([], []))
                    positions.append(pos)
                    faces.append(face)
            for size, (positions, faces) in batches.items():
                threshold = 64 if size > 4 or not isinstance(verts, np.ndarray) else 32
                buffers = (_batch_buffers(dense_vertices, faces, size)
                           if dense_vertices is not None and len(faces) >= threshold
                           else None)
                if buffers is None:
                    values = scalar_areas(verts, faces)
                elif size <= 4:
                    values = auto_dense(*buffers)
                else:
                    values = numpy_ngons(*buffers)
                if output_numpy:
                    areas[positions] = values
                else:
                    if isinstance(values, np.ndarray):
                        values = values.tolist()
                    for pos, value in zip(positions, values):
                        areas[pos] = value
    if output_numpy:
        areas = np.asarray(areas, dtype=np.float64)
        return np.array([areas.sum()], dtype=np.float64) if sum_faces else areas
    return [sum(areas)] if sum_faces else areas


def grouped_areas_from_polygons(verts, polygons, groups, sum_faces=False,
                                *, area_function=areas_from_polygons, output_numpy=False):
    """Preserve historical group truncation, ordering and non-summed IDs."""
    if not sum_faces:
        return area_function(verts, polygons, output_numpy=output_numpy), list(groups)
    selected = polygons[:len(groups)] if len(groups) < len(polygons) else polygons
    areas, keys = group_areas(area_function(verts, selected, output_numpy=output_numpy), groups)
    return (np.asarray(areas, dtype=np.float64) if output_numpy else areas), keys
