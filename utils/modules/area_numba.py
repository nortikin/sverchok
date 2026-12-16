# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional standalone Numba kernels, loaded lazily by the area kernel."""
import numpy as np
try:
    from numba import njit, prange
except ImportError:
    njit = None


# API documentation imports all utility modules, even without optional Numba.
if njit is not None:
    @njit(cache=True, inline='always')
    def triangle_area(v, a, b, c):
        ux = v[b, 0] - v[a, 0]
        uy = v[b, 1] - v[a, 1]
        uz = v[b, 2] - v[a, 2]
        vx = v[c, 0] - v[a, 0]
        vy = v[c, 1] - v[a, 1]
        vz = v[c, 2] - v[a, 2]
        x = uy * vz - uz * vy
        y = uz * vx - ux * vz
        z = ux * vy - uy * vx
        return np.float64(np.float32(0.5) * np.sqrt(x*x + y*y + z*z))


    @njit(cache=True, inline='always')
    def face_area(v, f, i):
        a, b, c = f[i, 0], f[i, 1], f[i, 2]
        result = triangle_area(v, a, b, c)
        if f.shape[1] == 4:
            result += triangle_area(v, a, c, f[i, 3])
        return result


    @njit(cache=True)
    def serial_areas(vertices, faces):
        result = np.empty(len(faces), dtype=np.float64)
        for i in range(len(faces)):
            result[i] = face_area(vertices, faces, i)
        return result


    @njit(cache=True, parallel=True)
    def parallel_areas(vertices, faces):
        result = np.empty(len(faces), dtype=np.float64)
        for i in prange(len(faces)):
            result[i] = face_area(vertices, faces, i)
        return result
