# SPDX-License-Identifier: GPL-3.0-or-later
"""Import and socket-behavior checks without Blender; not a Blender integration test."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import TestCase, main, mock
import importlib.util
import sys
import unittest
import numpy as np

ROOT=Path(__file__).resolve().parents[1]

class FakeSocket:
    def __init__(self,name, data=None, linked=True):
        self.name=name
        self.data=data if data is not None else [[]]
        self.is_linked=linked
        self.hide_safe=False
        self.output=None
    def sv_get(self,default=None):
        return self.data if self.data is not None else default
    def sv_set(self,v):
        self.output=v

class FakeSockets(list):
    def __getitem__(self,key):
        if isinstance(key,str):
            for s in self:
                if s.name==key:return s
            raise KeyError(key)
        return super().__getitem__(key)
    def __contains__(self,key):
        if isinstance(key,str):return any(s.name==key for s in self)
        return super().__contains__(key)
    def new(self,kind,name):
        socket=FakeSocket(name,linked=False)
        self.append(socket)
        return socket

def fake_result(offset=0):
    return SimpleNamespace(vertices=np.array([[offset,0.,0.],[offset+1,0.,0.]]),
                           edges=np.array([[0,1]],dtype=np.int64),
                           faces=[[0,1,1]],
                           face_sources=np.array([0],dtype=np.int64),
                           cut_edges_mask=np.array([False]))

class FrontendTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oldmodules={k:v for k,v in sys.modules.items() if k=='bpy' or k.startswith('bpy.')
                        or k=='sverchok' or k.startswith('sverchok.')}
        cls.saved_names=set(cls.oldmodules)
        bpy=ModuleType('bpy'); bpy.__path__=[]
        bpy.types=SimpleNamespace(Node=type('BlenderNode',(),{}))
        bpy.utils=SimpleNamespace(register_class=lambda _:None,unregister_class=lambda _:None)
        props=ModuleType('bpy.props')
        for p in ('BoolProperty','BoolVectorProperty','EnumProperty','FloatProperty'):
            setattr(props,p,lambda **kw:None)
        bpy.props=props
        sys.modules['bpy']=bpy;sys.modules['bpy.props']=props
        def module(name):
            m=ModuleType(name);m.__path__=[];sys.modules[name]=m;return m
        for name in ('sverchok','sverchok.nodes','sverchok.nodes.modifier_make',
                     'sverchok.utils','sverchok.utils.mesh'):
            module(name)
        tree=module('sverchok.node_tree')
        class CustomTree:
            @property
            def sv_internal_links(self):return []
        tree.SverchCustomTreeNode=CustomTree
        ds=module('sverchok.data_structure');ds.updateNode=lambda *args:None
        def zip_long_repeat(*groups):
            maxlen=max((len(g) for g in groups),default=0)
            if any(not len(g) for g in groups):return iter(())
            return zip(*[list(g)+[g[-1]]*(maxlen-len(g)) for g in groups])
        ds.zip_long_repeat=zip_long_repeat
        engine=module('sverchok.utils.mesh.mesh_boolean')
        engine.mesh_boolean=mock.Mock(return_value=fake_result())
        engine.accumulate_mesh_boolean=mock.Mock(return_value=[fake_result()])
        cut=module('sverchok.utils.mesh.mesh_cut')
        cut.HAS_SCIPY=True;cut.HAS_NUMBA=True
        cls.solver=engine.mesh_boolean
        cls.acc=engine.accumulate_mesh_boolean
        name='sverchok.nodes.modifier_make.mesh_boolean_numpy'
        spec=importlib.util.spec_from_file_location(name,ROOT/'nodes/modifier_make/mesh_boolean_numpy.py')
        mod=importlib.util.module_from_spec(spec);sys.modules[name]=mod;spec.loader.exec_module(mod)
        cls.cls=mod.SvMeshBooleanNpNode

    @classmethod
    def tearDownClass(cls):
        for name in list(sys.modules):
            if name=='bpy' or name.startswith('bpy.') or name=='sverchok' or name.startswith('sverchok.'):
                if name not in cls.saved_names:sys.modules.pop(name,None)
        sys.modules.update(cls.oldmodules)

    def setUp(self):
        self.solver.reset_mock();self.acc.reset_mock()
        self.solver.return_value=fake_result()
        self.acc.return_value=[fake_result(1),fake_result(2)]
        self.node=self.cls()
        self.node.inputs=FakeSockets()
        self.node.outputs=FakeSockets()
        self.node.nest_objs=False
        self.node.out_last=True
        self.node.operation='UNION'
        self.node.acceleration='AUTO'
        self.node.tolerance=1e-6
        self.node.preserve_polygons=True
        self.node.out_np=(False,False)
        self.node.advanced_outputs=False
        self.node.sv_init(None)
        for name, val in zip(('Vertices A','Faces A','Vertices B','Faces B'),
                             ([[[0,0,0]]],[[[0,1,2]]],[[[1,0,0]]],[[[0,1,2]]])):
            self.node.inputs[name].data=val
        for o in self.node.outputs:o.is_linked=True

    def test_primary_ids_and_socket_order(self):
        self.assertEqual(self.cls.bl_idname,'SvMeshBooleanNpNode')
        self.assertEqual(self.cls.bl_label, 'Mesh Boolean (NumPy)')
        self.assertEqual([o.name for o in self.node.outputs],
                        ['Vertices','Edges','Faces','Face Sources','Cut Edges Mask'])
        self.assertEqual(len(self.node.inputs),6)
        self.assertTrue(self.node.inputs['Vertices Nested'].hide_safe)

    def test_regular_mode_remains_same_output_contract(self):
        self.node.process()
        self.solver.assert_called_once()
        self.acc.assert_not_called()
        self.assertEqual(len(self.node.outputs['Faces'].output),1)
        self.assertIsInstance(self.node.outputs['Vertices'].output[0],list)
        self.assertIsInstance(self.node.outputs['Edges'].output[0],list)
        self.assertEqual(self.node.outputs['Cut Edges Mask'].output,[[False]])

    def test_numpy_toggles(self):
        self.node.out_np=(True,False)
        self.node.process()
        self.assertIsInstance(self.node.outputs['Vertices'].output[0],np.ndarray)
        self.assertIsInstance(self.node.outputs['Edges'].output[0],list)

    def test_nested_output_all_stages(self):
        self.node.nest_objs=True;self.node.out_last=False
        self.node.update_mode(None)
        self.node.inputs['Vertices Nested'].data=[[[0,0,0]],[[1,0,0]],[[2,0,0]]]
        self.node.inputs['Faces Nested'].data=[[[0,1,2]],[[0,1,2]],[[0,1,2]]]
        self.node.process()
        self.acc.assert_called_once()
        self.assertFalse(self.acc.call_args.kwargs['only_final'])
        self.assertEqual(self.acc.call_args.args[0],self.node.inputs['Vertices Nested'].data)
        self.assertEqual(len(self.node.outputs['Vertices'].output),2)
        self.assertEqual(len(self.node.outputs['Face Sources'].output),2)
        self.assertEqual(len(self.node.sv_internal_links),2)
        self.solver.assert_not_called()
        self.assertFalse(self.node.inputs['Vertices Nested'].hide_safe)
        self.assertTrue(self.node.inputs['Vertices A'].hide_safe)

    def test_nested_final(self):
        self.node.nest_objs=True;self.node.out_last=True
        self.node.process()
        self.assertTrue(self.acc.call_args.kwargs['only_final'])

    def test_unlinked_skip(self):
        for o in self.node.outputs:o.is_linked=False
        self.node.process()
        self.solver.assert_not_called();self.acc.assert_not_called()


if __name__=='__main__':unittest.main(verbosity=2)
