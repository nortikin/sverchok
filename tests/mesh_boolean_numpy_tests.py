# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone regression tests for Mesh Boolean (NumPy).

Run from the Sverchok root:
    python3 tests/mesh_boolean_numpy_tests.py

NumPy only; SciPy / Numba optional. Blender is not required.
"""
from __future__ import annotations

import sys
import unittest
from collections import defaultdict
from pathlib import Path

import numpy as np

# Installed location: <sverchok>/tests/mesh_boolean_numpy_tests.py
KERNEL = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'
# Fallback for running this file next to a standalone module during development.
if not (KERNEL / 'mesh_boolean.py').exists():
    KERNEL = Path(__file__).resolve().parent
sys.path.insert(0, str(KERNEL))

from mesh_boolean import mesh_boolean
from mesh_intersections import triangulate_faces


def box(shift=(0,0,0), size=2):
    s=float(size)*.5
    verts=np.asarray([
        (-s,-s,-s),(s,-s,-s),(s,s,-s),(-s,s,-s),
        (-s,-s,s),(s,-s,s),(s,s,s),(-s,s,s),
    ],dtype=float)+np.asarray(shift,dtype=float)
    faces=[[0,3,2,1],[4,5,6,7],[0,1,5,4],
           [3,7,6,2],[0,4,7,3],[1,2,6,5]]
    return verts,faces


def octahedron(shift=(0,0,0),size=1):
    v=np.asarray([(0,0,1),(1,0,0),(0,1,0),(-1,0,0),(0,-1,0),(0,0,-1)],float)
    v=v*size+np.asarray(shift,float)
    f=[[0,1,2],[0,2,3],[0,3,4],[0,4,1],
       [5,2,1],[5,3,2],[5,4,3],[5,1,4]]
    return v,f


def volume(v,faces):
    if not len(faces):
        return 0.0
    tris,_=triangulate_faces(v,faces)
    p=v[tris]
    return float(np.einsum('ij,ij->i',p[:,0],np.cross(p[:,1],p[:,2])).sum()/6)


def assert_closed(test,v,faces):
    edges=defaultdict(list)
    for face in faces:
        test.assertGreaterEqual(len(face),3)
        test.assertEqual(len(face),len(set(face)))
        for a,b in zip(face,face[1:]+face[:1]):
            edges[tuple(sorted((a,b)))].append((a,b))
    for edge,us in edges.items():
        test.assertEqual(len(us),2,'open or nonmanifold edge '+str(edge))
        test.assertEqual(us[0],us[1][::-1],'edge winding '+str(edge))


class MeshBooleanTests(unittest.TestCase):
    def compute(self,A,B,op,**kwargs):
        va,fa=A;vb,fb=B
        out=mesh_boolean(va,fa,vb,fb,operation=op,use_numba=False,**kwargs)
        self.assertEqual(out.vertices.shape[1],3)
        self.assertEqual(out.edges.shape[1],2)
        self.assertEqual(len(out.faces),len(out.face_sources))
        self.assertEqual(len(out.edges),len(out.cut_edges_mask))
        self.assertTrue(np.all(np.isin(out.face_sources,[0,1])))
        assert_closed(self,out.vertices,out.faces)
        return out

    def test_partially_overlapping_boxes_volume_union(self):
        a,b=box(),box((.5,.6,.7))
        out=self.compute(a,b,'UNION')
        self.assertAlmostEqual(volume(out.vertices,out.faces),13.27,6)
        self.assertGreater(int(out.cut_edges_mask.sum()),0)
        self.assertEqual(set(out.face_sources.tolist()),{0,1})

    def test_partially_overlapping_boxes_volume_intersect(self):
        a,b=box(),box((.5,.6,.7))
        out=self.compute(a,b,'INTERSECT')
        self.assertAlmostEqual(volume(out.vertices,out.faces),2.73,6)

    def test_partially_overlapping_boxes_volume_difference(self):
        a,b=box(),box((.5,.6,.7))
        out=self.compute(a,b,'DIFFERENCE')
        self.assertAlmostEqual(volume(out.vertices,out.faces),5.27,6)

    def test_coplanar_boxes_share_yz_coordinates(self):
        a,b=box(),box((.5,0,0))
        for op,target in (('UNION',10),('INTERSECT',6),('DIFFERENCE',2)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),target,6)

    def test_coplanar_boxes_share_x_or_z(self):
        a,b=box(),box((.5,.5,0))
        for op,target in (('UNION',11.5),('INTERSECT',4.5),('DIFFERENCE',3.5)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),target,6)

    def test_disjoint(self):
        a,b=box(),box((4,0,0))
        for op,vol in (('UNION',16),('INTERSECT',0),('DIFFERENCE',8)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),vol,6)

    def test_a_inside_b(self):
        a,b=box(),box(size=4)
        for op,vol in (('UNION',64),('INTERSECT',8),('DIFFERENCE',0)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),vol,6)

    def test_b_inside_a_cavity(self):
        a,b=box(size=4),box()
        for op,vol in (('UNION',64),('INTERSECT',8),('DIFFERENCE',56)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),vol,6)
        self.assertEqual(set(out.face_sources.tolist()),{0,1})

    def test_identical_boxes(self):
        a=box()
        for op,vol in (('UNION',8),('INTERSECT',8),('DIFFERENCE',0)):
            with self.subTest(op=op):
                out=self.compute(a,a,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),vol,6)

    def test_touching_box_faces(self):
        a,b=box(),box((2,0,0))
        for op,vol in (('UNION',16),('INTERSECT',0),('DIFFERENCE',8)):
            with self.subTest(op=op):
                out=self.compute(a,b,op)
                self.assertAlmostEqual(volume(out.vertices,out.faces),vol,6)

    def test_reversed_input_normals(self):
        a,b=box(),box((.5,.6,.7))
        b_reversed=(b[0], [f[::-1] for f in b[1]])
        before=b[0].copy()
        for op in ('UNION','INTERSECT','DIFFERENCE'):
            with self.subTest(op=op):
                correct=self.compute(a,b,op)
                other=self.compute(a,b_reversed,op)
                self.assertAlmostEqual(volume(correct.vertices,correct.faces),
                                       volume(other.vertices,other.faces),6)
        np.testing.assert_array_equal(b[0],before)

    def test_octahedron_cutting_cube(self):
        a,b=box(),octahedron((.2,.3,.4),1.31)
        result={op:self.compute(a,b,op) for op in ('UNION','DIFFERENCE','INTERSECT')}
        vols={op:volume(r.vertices,r.faces) for op,r in result.items()}
        self.assertAlmostEqual(vols['UNION']+vols['INTERSECT'],8+volume(*b),5)
        self.assertAlmostEqual(vols['DIFFERENCE']+vols['INTERSECT'],8,5)

    def test_tangent_nonmanifold_rejected_instead_of_silent_bad_output(self):
        # Exactly tangent to the cube's upper edge: the Boolean difference
        # can produce separate face fans sharing a single point. Do not
        # publish that result as a watertight manifold solid.
        a,b=box(),octahedron((.2,.3,.4),1.3)
        with self.assertRaisesRegex(ValueError,'non-manifold vertex fan'):
            mesh_boolean(*a,*b,operation='DIFFERENCE',use_numba=False)

    def test_preserve_polygons_toggle(self):
        a,b=box(),box((.5,.6,.7))
        for op in ('UNION','INTERSECT','DIFFERENCE'):
            p=self.compute(a,b,op,preserve_polygons=True)
            t=self.compute(a,b,op,preserve_polygons=False)
            self.assertAlmostEqual(volume(p.vertices,p.faces),volume(t.vertices,t.faces),6)
            self.assertLessEqual(len(p.faces),len(t.faces))

    def test_bvh_and_brute_backends(self):
        a,b=box(),box((.5,.6,.7))
        ref=self.compute(a,b,'INTERSECT',acceleration='brute')
        other=self.compute(a,b,'INTERSECT',acceleration='bvh')
        self.assertAlmostEqual(volume(ref.vertices,ref.faces),volume(other.vertices,other.faces),6)

    def test_scipy_backend_if_available(self):
        try:
            from scipy.spatial import cKDTree  # noqa: F401
        except ImportError:
            self.skipTest('SciPy unavailable')
        a,b=box(),box((.5,.6,.7))
        ref=self.compute(a,b,'DIFFERENCE',acceleration='bvh')
        other=self.compute(a,b,'DIFFERENCE',acceleration='scipy')
        self.assertAlmostEqual(volume(ref.vertices,ref.faces),volume(other.vertices,other.faces),6)

    def test_reject_open_mesh(self):
        a,b=box(),box()
        with self.assertRaisesRegex(ValueError,'closed'):
            mesh_boolean(a[0],a[1][:-1],b[0],b[1],use_numba=False)

    def test_reject_invalid_operation(self):
        a,b=box(),box()
        with self.assertRaisesRegex(ValueError,'operation'):
            mesh_boolean(*a,*b,operation='CUT',use_numba=False)

    def test_reject_invalid_tolerance(self):
        a,b=box(),box()
        with self.assertRaisesRegex(ValueError,'tolerance'):
            mesh_boolean(*a,*b,tolerance=0,use_numba=False)

    def test_output_numpy_data_types_and_empty_shapes(self):
        a,b=box(),box((4,0,0))
        out=self.compute(a,b,'INTERSECT')
        self.assertEqual(out.vertices.shape,(0,3))
        self.assertEqual(out.edges.shape,(0,2))
        self.assertEqual(out.face_sources.shape,(0,))
        self.assertEqual(out.cut_edges_mask.shape,(0,))

    def test_rotated_boxes(self):
        a,b=box(),box((.42,.15,.23))
        angles=(.2,.13,-.18)
        x,y,z=angles
        cx,sx=np.cos(x),np.sin(x)
        cy,sy=np.cos(y),np.sin(y)
        cz,sz=np.cos(z),np.sin(z)
        Rx=np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]])
        Ry=np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])
        Rz=np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])
        # Rotate about the translated box's own center.
        b=( (b[0]-np.array((.42,.15,.23)))@(Rz@Ry@Rx).T+np.array((.42,.15,.23)), b[1])
        results={op:self.compute(a,b,op) for op in ('UNION','INTERSECT','DIFFERENCE')}
        vols={op:volume(r.vertices,r.faces) for op,r in results.items()}
        self.assertAlmostEqual(vols['UNION']+vols['INTERSECT'],16,5)
        self.assertAlmostEqual(vols['DIFFERENCE']+vols['INTERSECT'],8,5)


    def test_all_operations_numba_and_numpy_outputs_match(self):
        """End-to-end parity of geometry, seam masks and source faces across both paths."""
        from mesh_boolean_helpers import _winding_inside_fast

        if _winding_inside_fast is None:
            self.skipTest('Numba is optional and is not installed')
        cases = (
            (box(), box((0.55, 0.3, 0.1))),
            (box(size=3.0), octahedron(size=1.3)),
            (box(size=1.1), box(size=2.0)),
        )
        for case_index, (a, b) in enumerate(cases):
            for operation in ('UNION', 'DIFFERENCE', 'INTERSECT'):
                with self.subTest(case=case_index, operation=operation):
                    numpy_result = mesh_boolean(*a, *b, operation=operation, use_numba=False)
                    numba_result = mesh_boolean(*a, *b, operation=operation, use_numba=True)
                    np.testing.assert_array_equal(numpy_result.vertices, numba_result.vertices)
                    np.testing.assert_array_equal(numpy_result.edges, numba_result.edges)
                    self.assertEqual(numpy_result.faces, numba_result.faces)
                    np.testing.assert_array_equal(numpy_result.face_sources, numba_result.face_sources)
                    np.testing.assert_array_equal(numpy_result.cut_edges_mask, numba_result.cut_edges_mask)


if __name__=='__main__':
    unittest.main(verbosity=2)
