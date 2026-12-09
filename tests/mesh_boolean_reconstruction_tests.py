# SPDX-License-Identifier: GPL-3.0-or-later
"""Numba planarizer and edge predicates: correctness regressions.

Run: python3 tests/mesh_boolean_reconstruction_tests.py -q
Does not import Blender and does not change shared mesh geometry kernels.
"""
from __future__ import annotations

from pathlib import Path
from unittest import TestCase, main, mock
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'utils'/'mesh'), str(ROOT/'tests')]
import mesh_boolean as engine
from mesh_cut import _planarize, _on_edge
from mesh_boolean_reconstruction import (HAS_RECONSTRUCTION_NUMBA,
    planarize_jit, on_edge_jit)
from mesh_boolean_fixtures import box_grid, icosphere
from mesh_boolean_numpy_tests import box, assert_closed


def same_mesh(test, a, b):
    np.testing.assert_array_equal(a.vertices, b.vertices)
    np.testing.assert_array_equal(a.edges, b.edges)
    test.assertEqual(a.faces, b.faces)
    np.testing.assert_array_equal(a.face_sources, b.face_sources)
    np.testing.assert_array_equal(a.cut_edges_mask, b.cut_edges_mask)
    test.assertEqual(a.acceleration, b.acceleration)
    test.assertEqual(a.numba_used, b.numba_used)
    assert_closed(test, b.vertices, b.faces)


class ReconstructionTests(TestCase):
    def setUp(self):
        if not HAS_RECONSTRUCTION_NUMBA:
            self.skipTest('Numba is not installed; using the unchanged fallback')

    def test_on_edge_matches_shared(self):
        rng = np.random.default_rng(20261202)
        for _ in range(500):
            a = rng.normal(size=2)
            b = a + rng.normal(size=2)
            p = rng.normal(size=2)
            for tol in (1e-6, 1e-3):
                self.assertEqual(_on_edge(p, a, b, tol), on_edge_jit(p, a, b, tol))
        a, b = np.array([0.,0.]), np.array([1.,0.])
        for x in (-1e-7, 0., .5, 1., 1.+1e-7):
            for y in (-1e-7, 0., 1e-7):
                p=np.array([x,y])
                self.assertEqual(_on_edge(p,a,b,1e-6),on_edge_jit(p,a,b,1e-6))

    def test_random_planar_constraints_exact_ids(self):
        rng=np.random.default_rng(811)
        tri=np.array([[0.,0.],[1.,0.],[.1,1.]])
        def point():
            u,v=rng.random(2)
            if u+v>1: u,v=1-u,1-v
            return tri[0]+u*(tri[1]-tri[0])+v*(tri[2]-tri[0])
        for _ in range(300):
            segments=[(point(),point()) for _ in range(int(rng.integers(0,8)))]
            extra=[point() for _ in range(int(rng.integers(0,8)))]
            p1,e1=_planarize(tri,segments,extra,1e-7)
            p2,e2=planarize_jit(tri,segments,extra,1e-7)
            np.testing.assert_allclose(p1,p2,rtol=0,atol=1e-12)
            self.assertEqual(e1,e2)

    def test_coplanar_and_shared_edge_cases(self):
        tri=np.array([[0.,0.],[1.,0.],[0.,1.]])
        constraints=[
            (np.array([.1,0.]),np.array([.8,0.])),
            (np.array([.5,0.]),np.array([.5,.4])),
            (np.array([.2,.2]),np.array([.7,.2])),
            (np.array([.2,.2]),np.array([.7,.2])),
        ]
        extra=[np.array([.5,0.]), np.array([.5,.2])]
        for number in range(5):
            old=_planarize(tri,constraints[:number],extra,1e-6)
            new=planarize_jit(tri,constraints[:number],extra,1e-6)
            np.testing.assert_allclose(old[0],new[0],rtol=0,atol=1e-12)
            self.assertEqual(old[1],new[1])

    def test_box_icosphere_three_operations_exact_output(self):
        a=box_grid(n=10)
        b=icosphere(level=3)
        for op in ('DIFFERENCE','UNION','INTERSECT'):
            with self.subTest(operation=op):
                params=dict(operation=op,use_numba=True,preserve_polygons=True)
                with mock.patch.object(engine,'HAS_RECONSTRUCTION_NUMBA',False):
                    baseline=engine.mesh_boolean(*a,*b,**params)
                optimized=engine.mesh_boolean(*a,*b,**params)
                same_mesh(self,baseline,optimized)

    def test_curved_meshes_and_no_preserve(self):
        a=icosphere(level=2)
        b0,bf=icosphere(level=2)
        b=(b0+np.array([.6,0.,0.]),bf)
        for preserve in (False,True):
            with self.subTest(preserve=preserve):
                params=dict(operation='UNION', use_numba=True,
                            preserve_polygons=preserve)
                with mock.patch.object(engine,'HAS_RECONSTRUCTION_NUMBA',False):
                    original=engine.mesh_boolean(*a,*b,**params)
                improved=engine.mesh_boolean(*a,*b,**params)
                same_mesh(self,original,improved)

    def test_earclip_avoids_degenerate_fan_triangles(self):
        # The report found 48 zero-area triangles in Blender's tessellation
        # of Difference. Check that the *mesh faces* are sound and that the
        # independent core triangulator does not produce zero-area triangles.
        from mesh_intersections import triangulate_faces
        a=box_grid(n=10)
        b=icosphere(level=3)
        r=engine.mesh_boolean(*a,*b,operation='DIFFERENCE',use_numba=True)
        tri,_=triangulate_faces(r.vertices,r.faces)
        xyz=r.vertices[tri]
        areas=.5*np.linalg.norm(np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=1)
        self.assertGreater(float(areas.min()),1e-10)
        # A naive triangle fan *can* be degenerate when n-gons have collinear
        # boundary vertices; this does not prove a degenerate polygon.
        fans=np.asarray([[f[0],f[i],f[i+1]] for f in r.faces
                         for i in range(1,len(f)-1)])
        xyz=r.vertices[fans]
        fan_areas=.5*np.linalg.norm(np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=1)
        self.assertGreater(int(np.count_nonzero(fan_areas<1e-12)),0)

    def test_disabled_numba_is_original_path(self):
        a,b=box(),box((.4,.4,.4))
        with mock.patch.object(engine,'planarize_jit',side_effect=AssertionError('unexpected JIT')):
            engine.mesh_boolean(*a,*b,use_numba=False)


if __name__ == '__main__':
    main(verbosity=2)
