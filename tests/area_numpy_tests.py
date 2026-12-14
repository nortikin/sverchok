# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender integration and legacy numerical reference, not a runtime dependency."""
import unittest
from unittest.mock import patch
import numpy as np
from mathutils import Vector
from mathutils.geometry import area_tri as area
from mathutils.geometry import tessellate_polygon as tessellate
from sverchok.utils.testing import EmptyTreeTestCase
from sverchok.core.socket_data import sv_set_socket
from sverchok.utils.modules import area_kernel as ak
from sverchok.utils.modules import polygon_utils as pu


def legacy_reference(verts, polygons, sum_faces=False):
    '''
    returns pols area as [float, float,...]
    vertices: list as [vertex, vertex, ...], being each vertex [float, float, float].
    faces: list as [polygon, polygon,..], being each polygon [int, int, ...].
    sum_faces if True it will return the sum of the areas as [float]
    '''
    areas = []
    concat_area = areas.append

    for polygon in polygons:
        num = len(polygon)
        if num == 3:
            concat_area(area(verts[polygon[0]], verts[polygon[1]], verts[polygon[2]]))
        elif num == 4:
            area_1 = area(verts[polygon[0]], verts[polygon[1]], verts[polygon[2]])
            area_2 = area(verts[polygon[0]], verts[polygon[2]], verts[polygon[3]])
            concat_area(area_1 + area_2)
        elif num > 4:
            ngon_area = 0.0
            subcoords = [Vector(verts[idx]) for idx in polygon]
            for tri in tessellate([subcoords]):
                ngon_area += area(*[verts[polygon[i]] for i in tri])
            concat_area(ngon_area)
        else:
            concat_area(0)

    if sum_faces:
        areas = [sum(areas)]

    return areas



class AreaKernelTests(unittest.TestCase):
    def test_triangle_quad_legacy_parity(self):
        rng = np.random.default_rng(42)
        v = rng.normal(size=(500,3)).astype(np.float32)
        for sides in (3,4):
            f = rng.integers(0,len(v),size=(1000,sides))
            f[0] = 0
            for verts,faces in ((v,f), (v.tolist(),f.tolist()), (v,f.tolist()),
                                (v.tolist(),f), (v,f[:1])):
                for summed in (False,True):
                    expected = legacy_reference(verts,faces,summed)
                    actual = ak.areas_from_polygons(verts,faces,summed)
                    np.testing.assert_allclose(actual,expected,rtol=3e-6,atol=2e-6)
                    self.assertEqual(pu.areas_from_polygons(verts,faces,summed),actual)

    def test_planar_ngon_legacy_parity(self):
        for v in ([[0,0,0],[3,0,0],[3,3,0],[1,1,0],[0,3,0]],
                  [[0,0,1],[2,0,1],[3,1,1],[1,3,1],[-1,1,1]]):
            for f in ([[0,1,2,3,4]], [[4,3,2,1,0]], [[0,1,2],[0,1,2,3,4],[]]):
                np.testing.assert_allclose(ak.areas_from_polygons(v,f),
                                           legacy_reference(v,f),rtol=3e-6,atol=2e-6)

    def test_warped_ngon_legacy_parity(self):
        v = [[0,0,0],[3,0,0],[4,2,1],[2,4,0],[0,2,2]]
        f = [[0,1,2,3,4]]
        old = legacy_reference(v,f)[0]
        new = ak.areas_from_polygons(v,f)[0]
        print('AREA_WARPED_NGON_LEGACY',old,new,flush=True)
        np.testing.assert_allclose(new,old,rtol=2e-6,atol=1e-7)


    def test_warped_ngon_compatibility_sample(self):
        rng = np.random.default_rng(2026)
        for kind in ('convex','concave'):
            errors = []
            for sides in (5,8,12,24):
                angles = np.arange(sides)*2*np.pi/sides
                for _ in range(20):
                    radius = np.ones(sides) if kind == 'convex' else np.where(
                        np.arange(sides)%2,0.45,1.0)
                    v = np.column_stack((radius*np.cos(angles),radius*np.sin(angles),
                                         rng.uniform(-0.2,0.2,sides)))
                    f = [list(range(sides))]
                    old = legacy_reference(v,f)[0]
                    new = ak.areas_from_polygons(v,f)[0]
                    errors.append(abs(new-old)/old)
                    np.testing.assert_allclose(new,old,rtol=2e-6,atol=1e-7)
            print('AREA_WARPED_SAMPLE',kind,len(errors),
                  'median',float(np.median(errors)),'max',max(errors),
                  'within_1pct',sum(e<=0.01 for e in errors),flush=True)

    def test_sweep_against_legacy(self):
        from sverchok.utils.modules.area_scanfill import sweep_area, sweep_triangles
        rng = np.random.default_rng(2026)
        for kind in ('convex','concave'):
            errors=[]
            failures=0
            for sides in (5,8,12,24):
                angles=np.arange(sides)*2*np.pi/sides
                for _ in range(20):
                    radius=np.ones(sides) if kind=='convex' else np.where(
                        np.arange(sides)%2,.45,1.)
                    v=np.column_stack((radius*np.cos(angles),radius*np.sin(angles),
                                       rng.uniform(-.2,.2,sides)))
                    old=legacy_reference(v,[list(range(sides))])[0]
                    try:
                        new=sweep_area(v)
                    except ValueError:
                        failures+=1
                        continue
                    error = abs(new-old)/old
                    errors.append(error)
                    if error > 2e-6:
                        old_tris = tessellate([[Vector(p) for p in v]])
                        print('AREA_SWEEP_MISMATCH',kind,sides,error,
                              'legacy',old_tris,'new',sweep_triangles(v),
                              'points',v.tolist(),flush=True)
            print('AREA_SWEEP_SAMPLE',kind,len(errors),'failed',failures,
                  'median',float(np.median(errors)) if errors else None,
                  'max',max(errors,default=None),
                  'within_1pct',sum(e<=.01 for e in errors),flush=True)
            self.assertEqual(failures,0)
            self.assertLessEqual(max(errors),2e-6)


    def test_explicit_mathutils_backend(self):
        from sverchok.utils.modules.area_legacy import areas_from_polygons_legacy
        v = np.array([[0,0,0],[3,0,0],[3,3,1],[1,1,0.5],[0,3,0]], dtype=float)
        f = [[0,1,2], [0,1,2,3], [0,1,2,3,4], [0,1], []]
        for verts in (v, v.tolist()):
            for faces in (f, f[:0], [np.array(face, dtype=np.intp) for face in f]):
                for summed in (False, True):
                    self.assertEqual(areas_from_polygons_legacy(verts, faces, summed),
                                     legacy_reference(verts, faces, summed))


class AreaNodeTests(EmptyTreeTestCase):
    def test_groups_and_ungrouped(self):
        self.tree.sv_process = False
        node = self.tree.nodes.new('SvAreaNodeMK2')
        v = np.array([[0., 0., 0.], [1., 0., 0.],
                      [1., 1., 1.], [0., 1., 0.]])
        f = np.tile([[0, 1, 2], [0, 2, 3], [0, 0, 0]], (40, 1))
        def link(name):
            src = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(src.outputs[0], node.inputs[name])
        for name in ('vertices', 'polygons', 'groups_id'):
            link(name)
        for out in node.outputs:
            sink = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(out, sink.inputs[0])
        for ids in ([2, None, 1] * 40, [2, None] * 40, [], [2] * 130):
            for summed in (False, True):
                node.sum_faces = summed
                sv_set_socket(node.inputs['groups_id'], [ids])
                sv_set_socket(node.inputs['vertices'], [v.tolist()])
                sv_set_socket(node.inputs['polygons'], [f.tolist()])
                node.process()
                ref = [s.sv_get() for s in node.outputs]
                sv_set_socket(node.inputs['vertices'], [v])
                sv_set_socket(node.inputs['polygons'], [f])
                node.process()
                np.testing.assert_allclose(node.outputs['area'].sv_get(), ref[0],
                                           rtol=2e-6, atol=1e-7)
                self.assertEqual(node.outputs['groups_id'].sv_get(), ref[1])
        # Invalid unused indices must not be evaluated when summing groups.
        node.sum_faces = True
        invalid = f.copy()
        invalid[-1] = [99, 99, 99]
        sv_set_socket(node.inputs['groups_id'], [[0] * (len(f) - 1)])
        sv_set_socket(node.inputs['polygons'], [invalid])
        node.process()
        expected = legacy_reference(v, f[:-1], True)
        np.testing.assert_allclose(node.outputs['area'].sv_get(), [expected],
                                   rtol=2e-6)


    def test_implementation_selection(self):
        from sverchok.utils.modules import area_legacy
        self.tree.sv_process = False
        node = self.tree.nodes.new('SvAreaNodeMK2')
        self.assertEqual(node.implementation, 'NUMPY_NUMBA')
        items = node.bl_rna.properties['implementation'].enum_items
        self.assertEqual(items['NUMPY_NUMBA'].name, 'NumPy / Numba')
        self.assertEqual(items['MATHUTILS'].name, 'Mathutils (Legacy)')
        v = [[0,0,0],[3,0,0],[3,3,1],[1,1,.5],[0,3,0]]
        f = [[0,1,2], [0,1,2,3], [0,1,2,3,4], []]
        for name in ('vertices', 'polygons', 'groups_id'):
            src = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(src.outputs[0], node.inputs[name])
        for out in node.outputs:
            sink = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(out, sink.inputs[0])
        sv_set_socket(node.inputs['vertices'], [v])
        sv_set_socket(node.inputs['polygons'], [f])
        for implementation in ('NUMPY_NUMBA', 'MATHUTILS', 'NUMPY_NUMBA'):
            node.implementation = implementation
            for ids in ([2,None,2,1], [2,None], [], [2]*6):
                sv_set_socket(node.inputs['groups_id'], [ids])
                for summed in (False, True):
                    node.sum_faces = summed
                    with patch.object(area_legacy, 'areas_from_polygons_legacy',
                                      wraps=area_legacy.areas_from_polygons_legacy) as legacy:
                        node.process()
                        self.assertEqual(legacy.called, implementation == 'MATHUTILS')
                    if summed:
                        expected_ids = sorted(set(ids[:len(f)]), key=lambda x: (x is not None, x))
                        expected = [legacy_reference(v, [face for face, g in zip(f, ids)
                                                        if g == key], True)[0]
                                    for key in expected_ids]
                    else:
                        expected_ids = list(ids)
                        expected = legacy_reference(v, f)
                    actual = node.outputs['area'].sv_get()
                    if implementation == 'MATHUTILS':
                        self.assertEqual(actual, [expected])
                    else:
                        np.testing.assert_allclose(actual, [expected], rtol=2e-6, atol=1e-7)
                    self.assertEqual(node.outputs['groups_id'].sv_get(), [expected_ids])
        node.implementation = 'MATHUTILS'
        node.sum_faces = True
        sv_set_socket(node.inputs['polygons'], [f + [[99,99,99]]])
        sv_set_socket(node.inputs['groups_id'], [[0]*len(f)])
        node.process()
        self.assertEqual(node.outputs['area'].sv_get(), [legacy_reference(v,f,True)])


    def test_output_numpy(self):
        self.tree.sv_process = False
        node = self.tree.nodes.new('SvAreaNodeMK2')
        self.assertFalse(node.output_numpy)
        v = np.array([[0,0,0],[3,0,0],[3,3,0],[1,1,.5],[0,3,0]],dtype=np.float32)
        f = [[0,1,2],[0,1,2,3],[0,1,2,3,4],[]]*40
        ids = [2,None,1,2]*40
        for name in ('vertices','polygons','groups_id'):
            src = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(src.outputs[0],node.inputs[name])
        for out in node.outputs:
            sink = self.tree.nodes.new('NodeReroute')
            self.tree.links.new(out,sink.inputs[0])
        sv_set_socket(node.inputs['vertices'],[v,v])
        sv_set_socket(node.inputs['polygons'],[f,[]])
        sv_set_socket(node.inputs['groups_id'],[ids,[]])
        for implementation in ('NUMPY_NUMBA','MATHUTILS'):
            node.implementation = implementation
            for summed in (False,True):
                node.sum_faces = summed
                node.output_numpy = False
                node.process()
                expected = node.outputs['area'].sv_get()
                keys = node.outputs['groups_id'].sv_get()
                self.assertTrue(all(isinstance(a,list) for a in expected))
                node.output_numpy = True
                node.process()
                actual = node.outputs['area'].sv_get()
                self.assertIsInstance(actual,list)
                self.assertEqual(len(actual),2)
                for arr,want in zip(actual,expected):
                    self.assertIsInstance(arr,np.ndarray)
                    self.assertEqual(arr.dtype,np.dtype(np.float64))
                    self.assertEqual(arr.ndim,1)
                    np.testing.assert_allclose(arr,want,rtol=2e-6,atol=1e-7)
                self.assertEqual(node.outputs['groups_id'].sv_get(),keys)
