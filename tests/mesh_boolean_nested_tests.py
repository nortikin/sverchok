# SPDX-License-Identifier: GPL-3.0-or-later
"""Sequential Mesh Boolean NumPy tests, independent of Blender."""
from __future__ import annotations
from pathlib import Path
from unittest import mock
import sys
import unittest
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'utils'/'mesh'),str(ROOT/'tests')]
import mesh_boolean as core
from mesh_boolean_numpy_tests import box, assert_closed, volume


def same(a,b):
    np.testing.assert_array_equal(a.vertices,b.vertices)
    np.testing.assert_array_equal(a.edges,b.edges)
    np.testing.assert_array_equal(a.face_sources,b.face_sources)
    np.testing.assert_array_equal(a.cut_edges_mask,b.cut_edges_mask)
    assert a.faces==b.faces

class NestedBooleanTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.c=box(),box((.4,.3,.2)),box((-.4,.3,.2))
        self.v=[self.a[0],self.b[0],self.c[0]]
        self.f=[self.a[1],self.b[1],self.c[1]]

    def test_public_solver_produces_valid_meshes(self):
        for op in ('UNION','DIFFERENCE','INTERSECT'):
            out=core.mesh_boolean(*self.a,*self.b,operation=op,use_numba=False)
            assert_closed(self,out.vertices,out.faces)
            self.assertEqual(len(out.edges),len(out.cut_edges_mask))

    def test_left_fold_three_operations_and_stage_metadata(self):
        for op in ('UNION','DIFFERENCE','INTERSECT'):
            for jit in (False,True):
                with self.subTest(operation=op,jit=jit):
                    opts=dict(operation=op,use_numba=jit)
                    first=core.mesh_boolean(*self.a,*self.b,**opts)
                    final=core.mesh_boolean(first.vertices,first.faces,*self.c,**opts)
                    intermediate=core.accumulate_mesh_boolean(self.v,self.f,
                                                               only_final=False,**opts)
                    self.assertEqual(len(intermediate),2)
                    same(intermediate[0],first)
                    same(intermediate[1],final)
                    one=core.accumulate_mesh_boolean(self.v,self.f,
                                                     only_final=True,**opts)
                    self.assertEqual(len(one),1)
                    same(one[0],final)
                    assert_closed(self,final.vertices,final.faces)

    def test_two_objects_and_unequal_lengths(self):
        for op in ('UNION','DIFFERENCE','INTERSECT'):
            last=core.accumulate_mesh_boolean(self.v[:2],self.f[:2],
                                              operation=op,use_numba=False)
            self.assertEqual(len(last),1)
            self.assertEqual(len(core.accumulate_mesh_boolean(self.v[:2],self.f[:2],
                                          only_final=False,operation=op,use_numba=False)),1)
        self.assertEqual(core.accumulate_mesh_boolean(self.v[:1],self.f[:1]),[])
        self.assertEqual(core.accumulate_mesh_boolean([],[]),[])
        with self.assertRaisesRegex(ValueError,'counts differ'):
            core.accumulate_mesh_boolean(self.v,self.f[:2])
        with self.assertRaisesRegex(ValueError,'operation'):
            core.accumulate_mesh_boolean(self.v,self.f,operation='BAD')

    def test_empty_accumulator_then_union_recovers(self):
        left=box((-6,0,0));right=box((6,0,0));last=box()
        vertices=[left[0],right[0],last[0]]
        faces=[left[1],right[1],last[1]]
        intermediate=core.accumulate_mesh_boolean(vertices,faces,
                                  operation='INTERSECT',only_final=False,use_numba=False)
        self.assertEqual([len(x.faces) for x in intermediate],[0,0])
        # An empty *input* can also arise from a different upstream Boolean.
        union=core.accumulate_mesh_boolean([left[0],[],last[0]],
                           [left[1],[],last[1]],operation='UNION',
                           only_final=False,use_numba=False)
        self.assertEqual(len(union),2)
        np.testing.assert_array_equal(union[0].face_sources,np.zeros(6,dtype=np.int64))
        self.assertFalse(union[0].cut_edges_mask.any())
        self.assertAlmostEqual(volume(union[1].vertices,union[1].faces),16,places=5)
        first_empty=core.accumulate_mesh_boolean([[],last[0]],[[],last[1]],
                                 operation='UNION',use_numba=False)[0]
        np.testing.assert_array_equal(first_empty.face_sources,
                                      np.ones(6,dtype=np.int64))
        self.assertEqual(len(first_empty.cut_edges_mask),len(first_empty.edges))
        empty_a=core.accumulate_mesh_boolean([[],last[0]],[[],last[1]],
                                operation='DIFFERENCE',use_numba=False)[0]
        self.assertEqual(empty_a.faces,[])

    def test_four_objects_stage_count_and_call_count(self):
        v=self.v+[box((.1,-.5,.1))[0]]
        f=self.f+[box((.1,-.5,.1))[1]]
        with mock.patch.object(core,'mesh_boolean',wraps=core.mesh_boolean) as solver:
            res=core.accumulate_mesh_boolean(v,f,operation='UNION',only_final=True,use_numba=False)
            self.assertEqual(len(res),1)
            self.assertEqual(solver.call_count,3)

    def test_preserve_polygons_numpy_and_no_numba(self):
        for preserve in (True,False):
            r=core.accumulate_mesh_boolean(self.v,self.f,operation='UNION',
                     preserve_polygons=preserve,use_numba=False)
            self.assertEqual(len(r),1)
            self.assertIsInstance(r[0].vertices,np.ndarray)
            self.assertIsInstance(r[0].edges,np.ndarray)

if __name__=='__main__':unittest.main(verbosity=2)
