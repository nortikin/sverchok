# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs both in Sverchok CI and standalone via the documented discovery pattern."""
import sys
from pathlib import Path
from runpy import run_path
import unittest
from unittest.mock import patch

import numpy as np
if 'bpy' in sys.modules:
    from sverchok.utils.modules import area_kernel as ak
else:
    import area_kernel as ak


def reference(vertices, faces):
    # Independent double-precision scalar cross product for ordinary inputs.
    from math import sqrt
    def tri(a, b, c):
        u = [float(b[i]) - float(a[i]) for i in range(3)]
        v = [float(c[i]) - float(a[i]) for i in range(3)]
        x, y, z = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2],
                   u[0]*v[1]-u[1]*v[0])
        return sqrt(x*x+y*y+z*z)/2
    result = []
    for f in faces:
        a, b, c = [vertices[i] for i in f[:3]]
        result.append(tri(a,b,c) + (tri(a,c,vertices[f[3]]) if len(f)==4 else 0))
    return result


class StandaloneAreaTests(unittest.TestCase):
    def backends(self):
        return ('numpy', 'numba', 'numba_parallel') if ak.numba_available() else ('numpy',)

    @unittest.skipIf('bpy' in sys.modules, 'Requires standalone Python')
    def test_import_independence(self):
        self.assertNotIn('bpy', sys.modules)
        self.assertNotIn('mathutils', sys.modules)
        self.assertNotIn('sverchok', sys.modules)

    def test_geometry_and_layouts(self):
        rng = np.random.default_rng(42)
        v = rng.normal(size=(200, 3)).astype(np.float32)
        v.setflags(write=False)
        for sides in (3, 4):
            f = rng.integers(0, len(v), size=(1000, sides), dtype=np.int32)
            f[0] = 0
            f[1, 0] = -1
            f.setflags(write=False)
            expected = reference(v, f)
            for backend in self.backends():
                for verts, faces in ((v, f), (v.tolist(), f),
                                     (v, f.tolist()), (v.tolist(), f.tolist()),
                                     (v[::-1], f[::2])):
                    want = expected if verts is v and faces is f else reference(verts, faces)
                    with self.subTest(backend=backend, sides=sides):
                        np.testing.assert_allclose(ak.dense_areas(verts, faces, backend),
                                                   want, rtol=2e-6, atol=2e-6)

    def test_fixed_diagonal_and_empty(self):
        v = [[0,0,0], [1,0,0], [1,1,1], [0,1,0]]
        for backend in self.backends():
            self.assertAlmostEqual(ak.dense_areas(v, [[0,1,2,3]], backend)[0], 2**0.5, places=6)
            self.assertEqual(ak.dense_areas([], [], backend), [])
            self.assertIsInstance(ak.dense_areas(v, [[0,1,2]], backend, True), np.ndarray)

    def test_bounds_and_unsupported(self):
        v = np.eye(3)
        for backend in self.backends():
            for invalid in ([[0,1,3]], [[-4,1,2]],
                            np.array([[0,1,2**64-1]], dtype=np.uint64)):
                with self.assertRaises(IndexError):
                    ak.dense_areas(v, invalid, backend)
        for f in ([[0,1,2], [0,1,2,0]], [[0,1,2,0,1]], [[0.,1.,2.]]):
            with self.assertRaises(ValueError):
                ak.dense_areas(v, f)

    def test_chunk_and_grouping(self):
        v = np.eye(3)
        f = np.tile([[0,1,2]], (65537,1))
        expected = reference(v, f[:1])[0]
        for backend in self.backends():
            np.testing.assert_allclose(ak.dense_areas(v, f, backend, True),
                                       expected, rtol=2e-6)
        self.assertEqual(ak.group_areas([1.,2.,3.,100.], [2,None,2]),
                         ([2.,4.], [None,2]))
        self.assertEqual(ak.group_areas([], [1]), ([], []))

    def test_auto_fallback_after_optional_failure(self):
        v = np.eye(3, dtype=np.float32)
        f = np.tile([[0, 1, 2]], (64, 1))
        with patch.object(ak, '_dispatchers', None), patch.object(ak, '_auto_work', 0), \
                patch.object(ak, '_auto_disabled', False), patch.object(ak, 'COLD_WORK', 64), \
                patch.object(ak, 'numba_available', return_value=True), \
                patch.object(ak, '_load_dispatchers', side_effect=RuntimeError('JIT failure')):
            with self.assertWarns(RuntimeWarning):
                np.testing.assert_allclose(ak.auto_dense(v, f), ak.numpy_dense(v, f))
            self.assertTrue(ak._auto_disabled)

    def test_no_numba(self):
        # pdoc imports utility modules directly, even with no Numba installed.
        with patch.dict(sys.modules, {'numba': None}):
            module = run_path(str(Path(ak.__file__).with_name('area_numba.py')))
            self.assertNotIn('serial_areas', module)
            self.assertNotIn('parallel_areas', module)
        with patch.object(ak, 'numba_available', return_value=False):
            self.assertEqual(ak.dense_areas(np.eye(3), [[0,1,2]], 'auto'),
                             ak.dense_areas(np.eye(3), [[0,1,2]], 'numpy'))
            with self.assertRaises(RuntimeError):
                ak.dense_areas(np.eye(3), [[0,1,2]], 'numba')


class GeneralPolygonTests(unittest.TestCase):
    def test_planar_concave_and_rotated(self):
        v = np.array([[0,0,0],[3,0,0],[3,3,0],[1,1,0],[0,3,0]],dtype=float)
        # Independent shoelace formula: area = 6.
        for points in (v, v[:,[2,0,1]], v+np.array([100,200,300])):
            for f in ([0,1,2,3,4], [4,3,2,1,0], [0,1,2,3,4,0]):
                self.assertAlmostEqual(ak.areas_from_polygons(points,[f])[0],6.0)
        self.assertAlmostEqual(ak.areas_from_polygons(v.tolist(),[[0,1,2,3,4]],True)[0],6.0)

    def test_degenerate_and_invalid(self):
        v = [[0,0,0],[1,0,0],[2,0,0],[3,0,0],[4,0,0]]
        self.assertEqual(ak.areas_from_polygons(v,[[],[0],[0,1],[0,1,2,3,4]]),[0.]*4)
        with self.assertRaises(IndexError):
            ak.areas_from_polygons(v,[[0,1,9]])
        with self.assertRaises(TypeError):
            ak.areas_from_polygons(v,[[0.,1.,2.]])
        with self.assertRaises(IndexError):
            ak.areas_from_polygons(v,[np.array([0,1,2**64-1],dtype=np.uint64)])
        self.assertEqual(ak.areas_from_polygons(v,[]),[])
        self.assertEqual(ak.areas_from_polygons(v,[],True),[0])
        points = np.eye(3, dtype=np.float32)
        for bad in (np.tile([[0,1,2,0,3]],(64,1)),
                    np.tile(np.array([[0,1,2,0,2**64-1]],dtype=np.uint64),(64,1))):
            with self.assertRaises(IndexError):
                ak.areas_from_polygons(points,bad)
        points[0,0] = np.nan
        with self.assertRaises(ValueError):
            ak.areas_from_polygons(points,np.tile([[0,1,2,0,1]],(64,1)))

    def test_mixed_batches_and_group_contract(self):
        v = [[0,0,0],[3,0,0],[3,3,0],[1,1,0],[0,3,0]]
        faces = [[0,1,2],[0,1,2,3],[0,1,2,3,4],[]]*130
        expected = [4.5, 4.5, 6.0, 0.0]*130
        for verts in (v,np.asarray(v)):
            np.testing.assert_allclose(ak.areas_from_polygons(verts,faces),expected)
            ids = [2,None,1,2]*129
            result = ak.grouped_areas_from_polygons(verts,faces+[[99,99,99]],ids,True)
            self.assertEqual(result,ak.group_areas(expected,ids))
            self.assertEqual(ak.grouped_areas_from_polygons(verts,faces,[],False)[1],[])
            self.assertEqual(ak.grouped_areas_from_polygons(verts,faces,[],True),([],[]))
        # Uniform ngon arrays must agree with the scalar result, including warped faces.
        points = np.array(v + [[1,1,0.5]], dtype=np.float32)
        ngons = np.tile([[0,1,2,3,4],[0,1,2,5,4]],(64,1))
        expected_ngons = ak.scalar_areas(points,ngons)
        np.testing.assert_allclose(ak.areas_from_polygons(points,ngons),
                                   expected_ngons,rtol=2e-6,atol=1e-7)


    def test_numpy_output_all_topologies_and_grouping(self):
        v = np.array([[0,0,0],[3,0,0],[3,3,0],[1,1,.5],[0,3,0]],dtype=np.float32)
        tri = np.tile([[0,1,2]],(128,1))
        ngon = np.tile([[0,1,2,3,4]],(128,1))
        mixed = [[0,1,2],[0,1,2,3],[0,1,2,3,4],[]]*64
        for verts in (v,v.tolist()):
            for f in (tri,ngon,mixed,[[0,1,2]],[]):
                for summed in (False,True):
                    expected = ak.areas_from_polygons(verts,f,summed)
                    actual = ak.areas_from_polygons(verts,f,summed,output_numpy=True)
                    self.assertIsInstance(actual,np.ndarray)
                    self.assertEqual(actual.dtype,np.dtype(np.float64))
                    self.assertEqual(actual.ndim,1)
                    np.testing.assert_allclose(actual,expected,rtol=2e-6,atol=1e-7)
                ids = [2,None,1,2]*(len(f)//4)
                for summed in (False,True):
                    expected,keys = ak.grouped_areas_from_polygons(verts,f,ids,summed)
                    actual,outkeys = ak.grouped_areas_from_polygons(
                        verts,f,ids,summed,output_numpy=True)
                    self.assertIsInstance(actual,np.ndarray)
                    self.assertEqual(actual.dtype,np.dtype(np.float64))
                    self.assertEqual(outkeys,keys)
                    np.testing.assert_allclose(actual,expected,rtol=2e-6,atol=1e-7)
