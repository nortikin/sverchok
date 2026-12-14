# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs both in Sverchok CI and standalone via the documented discovery pattern."""
import sys
import unittest
from unittest.mock import patch

import numpy as np
if 'bpy' in sys.modules:
    from sverchok.utils.modules import area_kernel as ak, area_scanfill as scanfill
else:
    import area_kernel as ak
    import area_scanfill as scanfill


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

    def test_mixed_dispatch(self):
        v = np.eye(3)
        f = [[0, 1, 2]] * 64
        self.assertIsNotNone(ak.prepare_auto_dense(v, f))
        self.assertIsNotNone(ak.prepare_auto_dense(v.tolist(), f))
        self.assertIsNotNone(ak.prepare_auto_dense(v.tolist(), f * 2))
        self.assertIsNone(ak.prepare_auto_dense(v, f[:31]))
        self.assertIsNone(ak.prepare_auto_dense(v, f + [[0, 1, 2, 0]]))
        np.testing.assert_allclose(ak.dense_areas(v, f, 'auto'), reference(v, f))

    def test_cold_and_warm_auto(self):
        v = np.eye(3, dtype=np.float32)
        f = np.tile([[0, 1, 2]], (4096, 1))
        expected = ak.numpy_dense(v, f)
        with patch.object(ak, '_dispatchers', None), patch.object(ak, '_auto_work', 0), \
                patch.object(ak, '_auto_disabled', False), patch.object(ak, 'COLD_WORK', 8192):
            with patch.object(ak, '_load_dispatchers', side_effect=AssertionError('cold import')):
                np.testing.assert_allclose(ak.auto_dense(v, f), expected)
            if ak.numba_available():
                with patch.object(ak, 'numba_available', return_value=True):
                    np.testing.assert_allclose(ak.auto_dense(v, f), expected)
                    self.assertIsNotNone(ak._dispatchers)
                    self.assertTrue(any(fn.signatures for fn in ak._dispatchers))
                    np.testing.assert_allclose(ak.auto_dense(v, f), expected)
            else:
                np.testing.assert_allclose(ak.auto_dense(v, f), expected)
                self.assertTrue(ak._auto_disabled)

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

    def test_planar_random_star_shoelace(self):
        rng = np.random.default_rng(71)
        for size in (5,8,32,100):
            angles = np.arange(size)*2*np.pi/size
            radius = rng.uniform(.25,1.0,size)
            xy = np.column_stack((radius*np.cos(angles),radius*np.sin(angles))).astype(np.float32)
            v = np.column_stack((xy,np.zeros(size)))
            expected = abs(float(np.sum(xy[:,0]*np.roll(xy[:,1],-1)-xy[:,1]*np.roll(xy[:,0],-1))))/2
            self.assertAlmostEqual(ak.areas_from_polygons(v,[list(range(size))])[0],expected,places=5)

    def test_warped_convex_sweep(self):
        v = [[0,0,0],[3,0,0],[4,2,1],[2,4,0],[0,2,2]]
        expected = sum(reference(v,scanfill.sweep_triangles(v)))
        self.assertAlmostEqual(ak.areas_from_polygons(v,[[0,1,2,3,4]])[0],expected)

    def test_warped_concave_sweep(self):
        v = [[0,0,0],[3,0,0],[3,3,0],[1,1,0.5],[0,3,0]]
        expected = sum(reference(v,scanfill.sweep_triangles(v)))
        self.assertAlmostEqual(ak.areas_from_polygons(v,[[0,1,2,3,4]])[0],expected)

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

    def test_mixed_batches_and_group_contract(self):
        v = [[0,0,0],[3,0,0],[3,3,0],[1,1,0],[0,3,0]]
        faces = [[0,1,2],[0,1,2,3],[0,1,2,3,4],[]]*130
        expected = ak.scalar_areas(v,faces)
        for verts in (v,np.asarray(v)):
            np.testing.assert_allclose(ak.areas_from_polygons(verts,faces),expected)
            ids = [2,None,1,2]*129
            result = ak.grouped_areas_from_polygons(verts,faces+[[99,99,99]],ids,True)
            self.assertEqual(result,ak.group_areas(expected,ids))
            self.assertEqual(ak.grouped_areas_from_polygons(verts,faces,[],False)[1],[])
            self.assertEqual(ak.grouped_areas_from_polygons(verts,faces,[],True),([],[]))


    def test_batched_ngons_match_scalar(self):
        v = np.array([[0,0,0],[3,0,0],[3,3,0],[1,1,0],[0,3,0],
                      [1,1,0.5],[1,0,0],[2,0,0],[3,0,0],[4,0,0]],
                     dtype=np.float32)
        f = np.tile([[0,1,2,3,4],[0,1,2,5,4],[0,6,7,8,9],
                     [4,3,2,1,0],[0,1,2,3,0]],(40,1))
        expected = ak.scalar_areas(v,f)
        for verts,faces in ((v,f),(v.tolist(),f.tolist()),(v,f.tolist())):
            with patch.object(ak,'numpy_ngons',wraps=ak.numpy_ngons) as batch:
                np.testing.assert_allclose(ak.areas_from_polygons(verts,faces),
                                           expected,rtol=1e-7,atol=1e-8)
                self.assertTrue(batch.called)
        mixed = f.tolist() + [[0,1,2],[0,1,2,3]]*100
        np.testing.assert_allclose(ak.areas_from_polygons(v,mixed),
                                   ak.scalar_areas(v,mixed),rtol=2e-6,atol=1e-7)

    def test_batched_ngon_bounds_and_nonfinite(self):
        v = np.eye(3,dtype=np.float32)
        for bad in (np.tile([[0,1,2,0,3]],(64,1)),
                    np.tile(np.array([[0,1,2,0,2**64-1]],dtype=np.uint64),(64,1))):
            with self.assertRaises(IndexError):
                ak.areas_from_polygons(v,bad)
        v[0,0] = np.nan
        with self.assertRaises(ValueError):
            ak.areas_from_polygons(v,np.tile([[0,1,2,0,1]],(64,1)))


    def test_warped_sweep_fallback(self):
        v = [[0,0,0],[3,0,0],[3,3,0],[1,1,0.5],[0,3,0]]
        expected = sum(reference(v,[[1,2,3],[0,1,3],[0,3,4]]))
        with patch.object(scanfill,'sweep_area',side_effect=ValueError('projection')):
            self.assertAlmostEqual(ak.areas_from_polygons(v,[[0,1,2,3,4]])[0],expected)


    def test_scalar_cache_is_local_and_lazy(self):
        v = [[0,0,0],[1,0,0],[0,1,0],None]
        f = [[0,1,2],[-4,1,2],[]]*8
        self.assertEqual(ak.scalar_areas(v,f),[.5,.5,0.]*8)
        v[1][0] = 2
        self.assertEqual(ak.scalar_areas(v,f),[1.,1.,0.]*8)
        with self.assertRaises(IndexError):
            ak.scalar_areas(v,[[0,1,9]]*8)

    def test_dense_manual_cross_parity(self):
        rng = np.random.default_rng(42)
        v = rng.normal(size=(500,3)).astype(np.float32)
        for size in (1,8,32,1024,65537):
            for sides in (3,4):
                f = rng.integers(0,len(v),size=(size,sides),dtype=np.intp)
                f[0] = 0
                q = v[f]
                def tri(a,b,c):
                    return (0.5*np.linalg.norm(np.cross(q[:,b]-q[:,a],
                               q[:,c]-q[:,a]),axis=1)).astype(np.float64)
                expected = tri(0,1,2)
                if sides == 4:
                    expected += tri(0,2,3)
                np.testing.assert_allclose(ak.numpy_dense(v,f),expected,
                                           rtol=2e-6,atol=1e-7)


    def test_warped_batch_reuses_quantized_vertices(self):
        v = np.array([[0,0,0],[3,0,0],[3,3,0],[1,1,.5],[0,3,0]],dtype=np.float32)
        f = np.tile([[0,1,2,3,4]],(128,1))
        expected = ak.scalar_areas(v,f)
        with patch.object(ak,'scalar_face_area',side_effect=AssertionError('redundant conversion')):
            np.testing.assert_allclose(ak.areas_from_polygons(v,f),expected,
                                       rtol=2e-6,atol=1e-7)


    def test_numpy_output_preserves_dense_buffer(self):
        v = np.eye(3, dtype=np.float32)
        f = np.tile([[0,1,2]], (128,1))
        expected = ak.numpy_dense(v,f)
        with patch.object(ak,'auto_dense',return_value=expected):
            self.assertIs(ak.areas_from_polygons(v,f,output_numpy=True),expected)
            self.assertIs(ak.grouped_areas_from_polygons(v,f,[0]*len(f),
                          output_numpy=True)[0],expected)
            self.assertEqual(ak.areas_from_polygons(v,f),expected.tolist())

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
