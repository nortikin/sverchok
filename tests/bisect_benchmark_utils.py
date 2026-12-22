# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared geometry fixtures and exact result checks for Bisect benchmarks."""
import numpy as np

from test_mesh_bisect_batch_fastpath import cube_grid
from test_mesh_bisect_fill_fast import prisms


def cases():
    for n in (1, 2, 4, 8, 21, 40):
        v, quads = cube_grid(n)
        triangles = [[a, b, c] for a, b, c, d in quads] + [
            [a, c, d] for a, b, c, d in quads]
        for kind, faces in (('quads', quads), ('triangles', triangles)):
            yield f'{kind}_{n}', v, faces
    for n in (1, 4, 16, 128, 1024):
        for width in (4, 8):
            v, f = prisms(n, (width,))
            yield f'prisms_{width}_{n}', np.asarray(v), f



def equal(a, b):
    np.testing.assert_array_equal(a.vertices, b.vertices)
    np.testing.assert_array_equal(a.edges, b.edges)
    assert a.faces == b.faces

