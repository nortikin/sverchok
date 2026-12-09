# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for Mesh Boolean-only batched face sampling.

Execute directly with Python; Blender is not required.
"""
from pathlib import Path
import sys
import unittest
import numpy as np

MESH = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
sys.path.insert(0, str(MESH))
from mesh_boolean_helpers import _face_samples
from mesh_boolean import mesh_boolean
from mesh_intersections import triangulate_faces


def expected_centers(v, faces):
    tri, orig = triangulate_faces(v, faces, 1e-6)
    expected = {}
    for t, face_id in zip(tri, orig):
        coords = v[t]
        area = float(np.linalg.norm(np.cross(coords[1]-coords[0],
                                             coords[2]-coords[0])))
        if int(face_id) not in expected or area > expected[int(face_id)][0]:
            expected[int(face_id)] = (area, coords.mean(axis=0))
    return np.array([expected[i][1] for i in range(len(faces))])


class FastFaceSamplingTests(unittest.TestCase):
    def setUp(self):
        self.v = np.asarray([
            (0.,0.,0.), (2.,0.,0.), (0.,2.,0.),                  # tri
            (3.,0.,0.), (5.,0.,0.), (5.,2.,0.), (3.,2.,0.),   # quad
            (6.,0.,0.), (8.,0.,0.), (6.4,0.4,0.), (6.,2.,0.),# concave quad
            (9.,0.,0.), (11.,0.,0.), (11.,2.,0.), (10.,0.8,0.), (9.,2.,0.),
            (12.,0.,0.), (13.,0.,0.), (13.,1.,0.), (12.,1.,0.),
        ],dtype=float)
        self.tri = [0,1,2]
        self.quad = [3,4,5,6]
        self.concave_quad = [7,8,9,10]
        self.ngon = [11,12,13,14,15]
        self.other_quad = [16,17,18,19]

    def compare(self, faces):
        np.testing.assert_allclose(_face_samples(self.v, faces, 1e-6),
                                   expected_centers(self.v, faces),
                                   atol=1e-12, rtol=0)

    def test_triangles_only(self):
        self.compare([self.tri])

    def test_mixed_triangles_quads_and_concave_ngons(self):
        self.compare([self.tri,self.quad,self.concave_quad,self.ngon])

    def test_all_quads_fast_path_with_concave(self):
        self.compare([self.quad,self.concave_quad,self.other_quad])

    def test_mixed_quads_and_ngons(self):
        self.compare([self.quad,self.other_quad,self.ngon])

    def test_reject_zero_area_face(self):
        v = np.asarray([(0.,0.,0.), (1.,0.,0.), (2.,0.,0.)])
        with self.assertRaises(ValueError):
            _face_samples(v, [[0,1,2]], 1e-6)


if __name__ == '__main__':
    unittest.main()
