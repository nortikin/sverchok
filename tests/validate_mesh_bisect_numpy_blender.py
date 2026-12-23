# SPDX-License-Identifier: GPL-3.0-or-later
"""Real Blender registration and node processing smoke test.

From the Sverchok root:

  blender -b --factory-startup \
    --python tests/validate_mesh_bisect_numpy_blender.py

Imports the working tree, not Blender's installed Sverchok copy.
"""
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))

V = [(-1,-1,-1), (1,-1,-1), (1,1,-1), (-1,1,-1),
     (-1,-1,1), (1,-1,1), (1,1,1), (-1,1,1)]
F = [[0,3,2,1], [4,5,6,7], [0,1,5,4],
     [1,2,6,5], [2,3,7,6], [3,0,4,7]]

def geometry(node, params):
    return node.process_data(params)[:3]


def contour_data(node, result):
    return tuple(result[node.outputs.find(name)] for name in (
        'Section Contours', 'Section Contours 2D', 'Section Closed',
        'Contour Edges', 'Contour Polygons'))


# Enable through Blender so AddonPreferences exists during registration.
assert bpy.ops.preferences.addon_enable(module='sverchok') == {'FINISHED'}
assert bpy.context.preferences.addons.get('sverchok') is not None
try:
    # Blender may reload addon modules during enable. Import classes only
    # after registration so PlaneCut is the same class used by the node.
    from sverchok import old_nodes
    from sverchok.utils.sv_bmesh_utils import bmesh_from_pydata
    from sverchok.utils.sv_json_export import JSONExporter
    from sverchok.utils.sv_json_import import JSONImporter
    from sverchok.nodes.modifier_make.bisect_mk2 import METADATA_OUTPUTS, OUTPUT_GROUPS, PlaneCut
    from sverchok.ui.nodes_replacement import deep_copy_property_group
    from sverchok.core.update_system import SearchTree

    # Exercise the actual replacement hooks on a connected legacy tree,
    # including generic property copying and socket relinking. No GUI
    # context is needed for these steps of the replacement operator.
    migration = bpy.data.node_groups.new('Bisect connected migration','SverchCustomTreeType')
    try:
        old_nodes.register_old('SvBisectNode')
        with migration.init_tree():
            box = migration.nodes.new('SvBoxNodeMk2')
            box.Size = 2.
            matrix = migration.nodes.new('SvMatrixInNodeMK4')
            matrix.location_ = (0,0,.137)
            original = migration.nodes.new('SvBisectNode')
            original.inner,original.fill = True,True
            original.threshold = .00002
            viewer = migration.nodes.new('SvViewerDrawMk4')
            migration.links.new(box.outputs['Vers'],original.inputs['vertices'])
            migration.links.new(box.outputs['Pols'],original.inputs['edg_pol'])
            migration.links.new(matrix.outputs['Matrices'],original.inputs['cut_matrix'])
            for out,inp in (('vertices','Vertices'),('edges','Edges'),('polygons','Polygons')):
                migration.links.new(original.outputs[out],viewer.inputs[inp])

        def evaluate_migration():
            graph = SearchTree(migration)
            for node in graph.sort_nodes(list(migration.nodes)):
                graph.update_node(node,suppress=False)
            return tuple([list(map(list,group)) for group in viewer.inputs[name].sv_get()]
                         for name in ('Vertices','Edges','Polygons'))

        expected = evaluate_migration()
        assert len(expected[0]) == 1 and len(expected[2][0]) == 6

        class IdentityMapping:
            def get_new_input_name(self,name):
                return name
            def get_new_output_name(self,name):
                return name

        with migration.init_tree():
            replacement = migration.nodes.new('SvBisectNodeMK2')
            deep_copy_property_group(original,replacement)
            replacement.migrate_props_pre_relink(original)
            replacement.migrate_links_from(original,IdentityMapping())
            replacement.migrate_from(original)
            migration.nodes.remove(original)
        assert replacement.input_mode == 'LEGACY'
        assert replacement.implementation == 'BMESH'
        assert replacement.inner and replacement.fill
        assert np.isclose(replacement.threshold,.00002)
        assert len(migration.links) == 6
        assert evaluate_migration() == expected
        print('CONNECTED LEGACY BISECT REPLACEMENT: OK',flush=True)
        # Force an exception after allocating the temporary BMesh. Verify
        # that the copy is freed, without changing the legacy helper.
        from unittest.mock import patch
        from sverchok.old_nodes import bisect as legacy_module
        captured=[]
        def fail(work,*args,**kwargs):
            captured.append(work)
            raise RuntimeError('intentional cut failure')
        with patch.object(legacy_module,'bisect_bmesh',side_effect=fail):
            try:
                replacement._bisect(V,F,Matrix.Identity(4))
            except RuntimeError as exc:
                assert str(exc)=='intentional cut failure'
            else:
                raise AssertionError('Expected cut failure')
        assert len(captured)==1 and not captured[0].is_valid
        assert evaluate_migration()==expected
        print('BMESH TEMPORARY CLEANUP: OK',flush=True)
    finally:
        bpy.data.node_groups.remove(migration)

    # BMesh must prepare the source once for independent cuts, including
    # Split / inverted Between, and never leak the source or working copies.
    prepared_tree=bpy.data.node_groups.new('Bisect prepared BMesh','SverchCustomTreeType')
    try:
        from mathutils import Vector
        from sverchok.utils import sv_bmesh_utils as bmesh_utils
        from sverchok.utils.mesh_functions import mesh_join
        node=prepared_tree.nodes.new('SvBisectNodeMK2')
        node.implementation='BMESH'
        node.input_mode='LEGACY'
        node.inner=node.outer=node.fill=True
        mats=[Matrix.Translation((0,0,z)) for z in (-.43,.137,.61)]
        params=[[V],[F],[mats]]
        # Legacy prepares once and copies for each plane. Keep its exact
        # geometry/index order, with MK2's usual list rather than tuple rows.
        source=bmesh_from_pydata(V,[],F)
        try:
            pieces=[legacy_module.bisect_bmesh(source.copy(),mat.to_translation(),
                                                Vector((0,0,1.)),True,True,True,
                                                node.threshold) for mat in mats]
        finally:
            source.free()
        expected=([list(map(list,v)) for v,e,f in pieces],
                  [e for v,e,f in pieces],[f for v,e,f in pieces])
        sources=[]
        def build(*args,**kwargs):
            bm=bmesh_from_pydata(*args,**kwargs)
            sources.append(bm)
            return bm
        def checked(data, count):
            sources.clear()
            with patch.object(bmesh_utils,'bmesh_from_pydata',side_effect=build):
                result=geometry(node,data)
            assert len(sources)==count, (node.operation,len(sources),count)
            assert all(not bm.is_valid for bm in sources)
            return result

        for mode,ref in (('FLAT',expected),('NONE',tuple([x] for x in expected)),
                         ('JOIN',tuple(list(group) for group in mesh_join(*expected)))):
            node.correct_output=mode
            assert checked(params,1)==tuple(ref), mode
        node.correct_output='FLAT'
        # Native BMesh lists, and the optional NumPy arrays, are equivalent.
        for flags in ((True,False),(False,True),(True,True)):
            node.out_np=flags
            result=checked(params,1)
            for i,flag in enumerate(flags):
                for actual,ref in zip(result[i],expected[i]):
                    if flag:
                        assert isinstance(actual,np.ndarray)
                        np.testing.assert_array_equal(actual,ref)
                    else:
                        assert isinstance(actual,list) and actual==ref
            assert result[2]==expected[2]
        node.out_np=(False,False)
        # Each object has its own source. Never reuse across objects.
        assert checked([[V,V],[F,F],[mats,mats]],2)==tuple(x+x for x in expected)
        node.operation='SPLIT'
        assert len(checked(params,1)[0])==6
        node.slice_mode=True
        assert len(checked([[V],[F],[mats[0]]],1)[0])==2
        node.slice_mode=False
        node.operation='BETWEEN'
        node.invert=True
        assert len(checked([[V],[F],[[mats[0],mats[-1]]]],1)[0])==1
        # Sequential cuts have different input geometry in each step.
        node.operation='SEQUENTIAL'
        node.inner,node.outer=True,False
        assert len(checked(params,3)[0])==1

        # In a later cut failure both source and work copies are freed.
        node.operation='INDEPENDENT'
        node.inner=node.outer=True
        sources.clear()
        work_meshes=[]
        original_bisect=legacy_module.bisect_bmesh
        def fail_second(work,*args,**kwargs):
            work_meshes.append(work)
            if len(work_meshes)==2:
                raise RuntimeError('intentional second cut failure')
            return original_bisect(work,*args,**kwargs)
        with patch.object(bmesh_utils,'bmesh_from_pydata',side_effect=build), \
             patch.object(legacy_module,'bisect_bmesh',side_effect=fail_second):
            try:
                geometry(node,params)
            except RuntimeError as exc:
                assert str(exc)=='intentional second cut failure'
            else:
                raise AssertionError('Expected cut failure')
        assert len(sources)==1 and not sources[0].is_valid
        assert len(work_meshes)==2 and all(not bm.is_valid for bm in work_meshes)
        assert checked(params,1)==expected
        print('BMESH PREPARATION, OUTPUT TYPES AND LIFETIME: OK',flush=True)
    finally:
        bpy.data.node_groups.remove(prepared_tree)

    tree = bpy.data.node_groups.new('Bisect NumPy smoke', 'SverchCustomTreeType')
    try:
        assert old_nodes.is_old('SvBisectNode')
        assert not old_nodes.is_old('SvBisectNodeMK2')
        old_nodes.register_old('SvBisectNode')
        legacy = tree.nodes.new('SvBisectNode')
        candidate = tree.nodes.new('SvBisectNodeMK2')
        assert candidate.implementation == 'NUMPY'
        assert candidate.input_mode == 'SEPARATE'
        assert candidate.width == 180
        assert [len(names) for _,names in OUTPUT_GROUPS] == [4,8,5]
        assert not candidate.flatten_contours
        assert candidate.outputs['Contour Edges'].bl_idname == 'SvStringsSocket'
        assert candidate.outputs['Contour Polygons'].bl_idname == 'SvStringsSocket'
        candidate.show_contours = True
        assert not candidate.outputs['Contour Edges'].hide
        assert candidate.outputs['Contour Polygons'].hide
        candidate.fill = True
        assert not candidate.outputs['Contour Polygons'].hide
        candidate.fill = False
        assert candidate.outputs['Contour Polygons'].hide
        candidate.show_contours = False
        # The layout is callable without a GUI; check the controls are
        # exposed in the intended panel/menu and not on a collapsed node.
        class LayoutRecorder:
            def __init__(self):
                self.props = []
                self.operators = []
            def operator(self, operator_id, **kwargs):
                from types import SimpleNamespace
                op = SimpleNamespace(inputs_mapping=[],outputs_mapping=[])
                self.operators.append((operator_id,op))
                return op
            def prop(self, node, prop, **kwargs):
                self.props.append((prop, kwargs.get('index')))
            def row(self, **kwargs):
                return self
            def column(self, **kwargs):
                return self
            def __getattr__(self, name):
                return lambda *args, **kwargs: None
        for expanded in (False, True):
            candidate.show_contours = expanded
            layout=LayoutRecorder()
            candidate.draw_buttons(None,layout)
            assert (('flatten_contours',None) in layout.props)==expanded
            layout=LayoutRecorder()
            candidate.draw_buttons_ext(None,layout)
            assert layout.props.count(('flatten_contours',None))==1
        candidate.show_contours=False
        layout=LayoutRecorder()
        candidate.rclick_menu(None,layout)
        assert ('out_np',0) in layout.props and ('out_np',1) in layout.props
        old_layout=LayoutRecorder()
        legacy.rclick_menu(None,old_layout)
        replacements=[op for operator_id,op in old_layout.operators
                      if operator_id=='node.sv_replace_node']
        assert len(replacements)==1
        assert replacements[0].old_node_name==legacy.name
        assert replacements[0].new_bl_idname=='SvBisectNodeMK2'
        assert OUTPUT_GROUPS[1][1][0] == 'Face Side'
        assert OUTPUT_GROUPS[1][1][-1] == 'Vertex Source Weights'
        assert all(candidate.outputs[name].hide for name in METADATA_OUTPUTS)
        assert not any(candidate.outputs[name].hide for name in ('vertices','edges','polygons'))
        for prop,names in OUTPUT_GROUPS:
            setattr(candidate,prop,True)
            assert all(not candidate.outputs[name].hide for name in names
                       if name != 'Contour Polygons')
            assert all(candidate.outputs[name].hide for name in METADATA_OUTPUTS if name not in names)
            setattr(candidate,prop,False)
        # Linked sockets remain visible and keep their links when folded.
        target=tree.nodes.new('ListLengthNode')
        for prop,names in OUTPUT_GROUPS:
            setattr(candidate,prop,True)
            socket=candidate.outputs[names[0]]
            link=tree.links.new(socket,target.inputs['Data'])
            setattr(candidate,prop,False)
            assert socket.is_linked and not socket.hide
            assert all(candidate.outputs[name].hide for name in names[1:])
            tree.links.remove(link)
            candidate.sv_update()
            assert socket.hide
        tree.nodes.remove(target)
        candidate.show_mesh_data=True
        visibility_data=JSONExporter.get_tree_structure(tree)
        restored=bpy.data.node_groups.new('Bisect visibility','SverchCustomTreeType')
        try:
            importer=JSONImporter(visibility_data)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            copied=restored.nodes[candidate.name]
            assert copied.show_mesh_data and not copied.show_mask and not copied.show_contours
            assert copied.width==180
            for prop,names in OUTPUT_GROUPS:
                assert all(copied.outputs[name].hide != getattr(copied,prop) for name in names)
        finally:
            bpy.data.node_groups.remove(restored)
        candidate.show_mesh_data=False
        print('BISECT OUTPUT GROUP VISIBILITY: OK',flush=True)
        edge_candidate=tree.nodes.new('SvBisectNodeMK2')
        edge_target=tree.nodes.new('ListLengthNode')
        edge_candidate.show_mesh_data=True
        edge_output=edge_candidate.outputs['Original Edge Index']
        assert not edge_output.hide and edge_output.bl_idname=='SvStringsSocket'
        tree.links.new(edge_output,edge_target.inputs['Data'])
        explicit=[[4,7],[0,4],[1,5],[2,6],[3,7],[5,4],[5,6],[6,7],
                  [0,1],[1,2],[2,3],[3,0]]
        edge_candidate.inner=True
        edge_candidate.fill=True
        cuts=[PlaneCut((0,0,z),(0,0,1),1e-5) for z in (0.,.5)]
        params=[[V],[explicit],[F],[cuts]]
        expected_names=('vertices','edges','polygons',*METADATA_OUTPUTS)
        actual_names=tuple(socket.name for socket in edge_candidate.outputs)
        assert actual_names==expected_names, actual_names
        assert edge_candidate.outputs['Original Edge Index'].is_linked
        index=expected_names.index('Original Edge Index')
        flat_edge=edge_candidate.process_data(params)
        assert len(flat_edge[index])==2, (index,[len(g) for g in flat_edge],
                                         edge_candidate.correct_output)
        for v,e,origins in zip(flat_edge[0],flat_edge[1],flat_edge[index]):
            assert len(e)==len(origins)
            assert sorted(i for i in origins if i>=0)==list(range(8))
            assert origins.count(-1)==4
        assert all(not data for i,data in enumerate(flat_edge[3:],3) if i!=index)
        edge_candidate.correct_output='NONE'
        assert edge_candidate.process_data(params)[index]==[flat_edge[index]]
        edge_candidate.correct_output='JOIN'
        assert edge_candidate.process_data(params)[index]==[[i for g in flat_edge[index] for i in g]]
        edge_candidate.correct_output='FLAT'
        edge_candidate.slice_mode=True
        assert edge_candidate.process_data([[V,V],[explicit,explicit],[F,F],cuts])[index]==flat_edge[index]
        edge_candidate.slice_mode=False
        edge_candidate.operation='SEQUENTIAL'
        assert edge_candidate.process_data(params)[index]==[flat_edge[index][1]]
        edge_candidate.operation='BETWEEN'
        result=edge_candidate.process_data(params)
        assert sorted(i for i in result[index][0] if i>=0)==[1,2,3,4]
        # Inverted slab: one output mesh, two disconnected pieces, original
        # edge indices from the same input (no offset to source indices).
        edge_candidate.invert=True
        exterior=edge_candidate.process_data(params)
        assert len(exterior[0])==1 and len(exterior[0][0])==16
        assert len(exterior[2][0])==12
        assert sorted(i for i in exterior[index][0] if i>=0)==sorted(list(range(12))+[1,2,3,4])
        assert exterior[index][0].count(-1)==8
        xyz=np.asarray(exterior[0][0])
        assert np.all((xyz[:,2]<=1e-5)|(xyz[:,2]>=.5-1e-5))
        edge_candidate.show_mask=True
        edge_candidate.show_contours=True
        mask_target=tree.nodes.new('ListLengthNode')
        contour_target=tree.nodes.new('ListLengthNode')
        tree.links.new(edge_candidate.outputs['Cut Vertices Mask'],mask_target.inputs['Data'])
        tree.links.new(edge_candidate.outputs['Section Contours'],contour_target.inputs['Data'])
        exterior=edge_candidate.process_data(params)
        assert sum(exterior[3][0])==8 and sum(exterior[4][0])==8
        assert sum(exterior[6][0])==2
        xyz,uv,closed,cedges,cpolys=contour_data(edge_candidate,exterior)
        assert closed==[[True,True]]
        assert sorted(round(float(np.asarray(p)[:,2].mean()),5) for p in xyz[0])==[0.,.5]
        for path in uv[0]:
            assert np.all(np.asarray(path)[:,2]==0)
        edge_candidate.flatten_contours=True
        cx,cu,cc,ce,cp=contour_data(edge_candidate,edge_candidate.process_data(params))
        assert [len(path) for path in cx]==[4,4]
        assert cx==xyz[0] and cu==uv[0] and cc==closed[0]
        assert ce==[[[0,1],[1,2],[2,3],[3,0]]]*2
        assert cp==[[[0,1,2,3]]]*2
        edge_candidate.flatten_contours=False
        tree.nodes.remove(mask_target)
        tree.nodes.remove(contour_target)
        # Reversed input order and normals preserve the retained region.
        reversed_cuts=[PlaneCut((0,0,.5),(0,0,-1),1e-5),cuts[0]]
        rev=edge_candidate.process_data([[V],[explicit],[F],[reversed_cuts]])
        assert sorted(map(tuple,rev[0][0]))==sorted(map(tuple,exterior[0][0]))
        assert sorted(rev[index][0])==sorted(exterior[index][0])
        edge_candidate.out_np=(True,True)
        np_out=edge_candidate.process_data(params)
        assert isinstance(np_out[0][0],np.ndarray) and isinstance(np_out[1][0],np.ndarray)
        edge_candidate.out_np=(False,False)
        tree.nodes.remove(edge_target)
        for engine in ('NUMPY','BMESH'):
            edge_candidate.implementation=engine
            edge_candidate.fill=False
            unfilled=geometry(edge_candidate,params)
            assert len(unfilled[0])==1 and len(unfilled[0][0])==16
            assert len(unfilled[2][0])==10
            edge_candidate.fill=True
            filled=geometry(edge_candidate,params)
            assert len(filled[0])==1 and len(filled[0][0])==16
            from collections import Counter
            incidence=Counter(tuple(sorted((a,b))) for face in filled[2][0]
                              for a,b in zip(face,face[1:]+face[:1]))
            assert set(incidence.values())=={2}
            # Slab outside the cube: entire original mesh survives.
            outside=[PlaneCut((0,0,z),(0,0,1),1e-5) for z in (2.,3.)]
            assert len(geometry(edge_candidate,[[V],[explicit],[F],[outside]])[0][0])==8
            # Slab containing the cube: empty result, unless Clean Output.
            enclosing=[PlaneCut((0,0,z),(0,0,1),1e-5) for z in (-2.,2.)]
            edge_candidate.remove_empty=False
            assert geometry(edge_candidate,[[V],[explicit],[F],[enclosing]])==([[]],[[]],[[]])
            edge_candidate.remove_empty=True
            assert geometry(edge_candidate,[[V],[explicit],[F],[enclosing]])==([],[],[])
            edge_candidate.remove_empty=False
        edge_candidate.implementation='NUMPY'
        # Saved invert mode survives a native JSON round trip.
        saved=JSONExporter.get_tree_structure(tree)
        restored=bpy.data.node_groups.new('Bisect inverted slab','SverchCustomTreeType')
        try:
            importer=JSONImporter(saved)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            copied=restored.nodes[edge_candidate.name]
            assert copied.operation=='BETWEEN' and copied.invert
        finally:
            bpy.data.node_groups.remove(restored)
        edge_target=tree.nodes.new('ListLengthNode')
        tree.links.new(edge_candidate.outputs['Original Edge Index'],edge_target.inputs['Data'])
        edge_candidate.operation='SPLIT'
        result=edge_candidate.process_data(params)
        assert len(result[index])==4
        assert all(len(e)==len(indices) for e,indices in zip(result[1],result[index]))
        tree.nodes.remove(edge_candidate)
        tree.nodes.remove(edge_target)
        print('BISECT ORIGINAL EDGE INDEX: OK',flush=True)
        assert candidate.inputs['edg_pol'].hide
        assert not candidate.inputs['edges'].hide and not candidate.inputs['polygons'].hide
        assert legacy.replacement_nodes[0][0] == 'SvBisectNodeMK2'
        candidate.migrate_from(legacy)
        assert candidate.implementation == 'BMESH'
        assert candidate.input_mode == 'LEGACY'
        # Exact legacy geometry and index order with the BMesh alternative.
        bm = bmesh_from_pydata(V, [], F)
        try:
            for inner,outer,fill in ((False,False,False),(True,False,False),
                                     (False,True,True),(True,False,True),
                                     (True,True,False)):
                for n in (legacy,candidate):
                    n.inner,n.outer,n.fill = inner,outer,fill
                mats = [Matrix.Identity(4),Matrix.Translation((0,0,.137))]
                expected = legacy.process_data([[bm],[mats]])
                actual = geometry(candidate, [[V],[F],[mats]])
                for a,b in zip(expected,actual):
                    assert [list(map(list,g)) for g in a] == [list(map(list,g)) for g in b]
        finally:
            bm.free()
        # A saved original node must still import as the original ID, not MK2.
        exported = JSONExporter.get_tree_structure(tree)
        restored = bpy.data.node_groups.new('Bisect legacy compatibility','SverchCustomTreeType')
        try:
            importer = JSONImporter(exported)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            assert restored.nodes[legacy.name].bl_idname == 'SvBisectNode'
            assert restored.nodes[candidate.name].implementation == 'BMESH'
        finally:
            bpy.data.node_groups.remove(restored)
        candidate.implementation = 'NUMPY'
        candidate.inner = candidate.outer = candidate.fill = False
        for node in (legacy, candidate):
            expected_inputs = ['vertices', 'edg_pol', 'cut_matrix']
            if node == candidate:
                expected_inputs.append('Threshold')
            assert [sock.name for sock in node.inputs if not sock.hide] == expected_inputs
            assert [sock.name for sock in node.outputs][:3] == ['vertices', 'edges', 'polygons']
        assert tuple(s.name for s in candidate.outputs[3:]) == METADATA_OUTPUTS
        assert all(candidate.outputs[name].bl_idname=='SvVerticesSocket'
                   for name in ('Section Contours','Section Contours 2D'))
        assert candidate.bl_idname != legacy.bl_idname
        candidate.inner = True
        candidate.fill = True
        verts, edges, faces = geometry(candidate, 
            [[V], [F], [[Matrix.Identity(4)]]])
        assert len(verts) == len(edges) == len(faces) == 1
        assert len(verts[0]) == 8 and len(faces[0]) == 6
        # Hollow cube: the cap must have a hole, and the complete result
        # must have exactly two incident faces on each undirected edge.
        from collections import Counter
        hollow_v = V + [tuple(.4*x for x in v) for v in V]
        hollow_f = F + [[i+8 for i in reversed(f)] for f in F]
        hv, he, hf = geometry(candidate, 
            [[hollow_v], [hollow_f], [[Matrix.Identity(4)]]])
        assert len(hv[0]) == 16
        incidence = Counter(tuple(sorted((a,b))) for face in hf[0]
                            for a,b in zip(face,face[1:]+face[:1]))
        assert set(incidence.values()) == {2}
        cap = [face for face in hf[0] if all(abs(hv[0][i][2]) < 1e-8 for i in face)]
        assert len(cap) < 8 and any(len(face) > 3 for face in cap)
        candidate.cap_mode='TRIANGLES'
        tv,te,tf=geometry(candidate,[[hollow_v],[hollow_f],[[Matrix.Identity(4)]]])
        assert len([face for face in tf[0] if all(abs(tv[0][i][2])<1e-8 for i in face)])==8
        candidate.cap_mode='NGONS'
        candidate.correct_output = 'FLAT'
        mats = [Matrix.Translation((0, 0, z)) for z in (-0.5, 0.5, 2.)]
        many = geometry(candidate, [[V], [F], [mats]])
        expected = [geometry(candidate, [[V], [F], [[mat]]]) for mat in mats]
        for output, single in zip(many, zip(*expected)):
            assert output == [x[0] for x in single]
        candidate.out_np = (True, True)
        many = geometry(candidate, [[V], [F], [mats]])
        assert all(hasattr(v, 'shape') for v in many[0] + many[1])
        # All output modes preserve list matching and index offsets.
        candidate.out_np = (False, False)
        candidate.remove_empty = True
        flat = geometry(candidate, [[V], [F], [mats]])
        assert [len(x) for x in flat] == [2,2,2]
        candidate.correct_output = 'NONE'
        nested = geometry(candidate, [[V], [F], [mats]])
        assert nested == tuple([x] for x in flat)
        candidate.correct_output = 'JOIN'
        for flags in ((False,False),(True,False),(False,True),(True,True)):
            candidate.out_np = flags
            jv,je,jf = geometry(candidate, [[V], [F], [mats]])
            assert len(jv) == len(je) == len(jf) == 1
            assert isinstance(jv[0], np.ndarray) == flags[0]
            assert isinstance(je[0], np.ndarray) == flags[1]
            assert len(jv[0]) == sum(map(len,flat[0]))
            assert len(je[0]) == sum(map(len,flat[1]))
            assert len(jf[0]) == sum(map(len,flat[2]))
            assert all(0 <= i < len(jv[0]) for face in jf[0] for i in face)
        candidate.out_np = (False,False)
        candidate.correct_output = 'FLAT'
        candidate.slice_mode = True
        per_object = geometry(candidate, [[V,V], [F,F], mats[:2]])
        assert per_object == flat
        candidate.slice_mode = False
        from_iterator = geometry(candidate, [[V], [F], [iter(mats)]])
        assert from_iterator == flat
        candidate.inner = candidate.outer = True
        candidate.fill = False
        section = geometry(candidate, [[V], [F], [[Matrix.Identity(4)]]])
        assert len(section[0][0]) == len(section[1][0]) == 4
        assert section[2] == [[]]
        # Attach sinks to the new outputs to activate metadata. Masks must
        # align with all geometry modes, even after dropping empty cuts.
        sink = tree.nodes.new('SvViewerDrawMk4')
        tree.links.new(candidate.outputs['Cap Faces Mask'], sink.inputs['Edges'])
        tree.links.new(candidate.outputs['Original Face Index'], sink.inputs['Polygons'])
        candidate.outer = False
        candidate.fill = True
        flat = candidate.process_data([[V],[F],[mats]])
        assert [len(x) for x in flat[:12]] == [2]*12
        assert all(not g for g in flat[12:])
        for v,e,f,cv,ce,nv,cap,side,orig,pairs,factors,src in zip(*flat[:12]):
            assert [len(orig),len(pairs),len(factors),len(src)] == [len(v)]*3+[len(f)]
            assert [i == -1 for i in orig] == nv
            assert [i == -1 for i in src] == cap
            source=np.asarray(V)
            a,b=np.asarray(pairs).T
            np.testing.assert_allclose(v,source[a]+np.asarray(factors)[:,None]*(source[b]-source[a]))
            assert [len(cv),len(ce),len(nv),len(cap),len(side)] == [
                len(v),len(e),len(v),len(f),len(f)]
            assert sum(cv) == sum(ce) == sum(nv) == 4
            assert sum(cap) == 1 and side.count(0) == 1
        candidate.correct_output = 'NONE'
        assert candidate.process_data([[V],[F],[mats]]) == tuple([x] for x in flat)
        candidate.correct_output = 'JOIN'
        joined = candidate.process_data([[V],[F],[mats]])
        for i in range(3,12):
            assert joined[i] == [[item for group in flat[i] for item in group]]
        candidate.correct_output = 'FLAT'
        candidate.slice_mode = True
        assert candidate.process_data([[V,V],[F,F],mats[:2]]) == flat
        candidate.implementation = 'BMESH'
        try:
            candidate.process_data([[V],[F],[mats[0]]])
        except ValueError as exc:
            assert 'NumPy' in str(exc)
        else:
            raise AssertionError('BMesh must not emit inaccurate masks')
        # Both engines accept simultaneous surfaces and loose edges.
        for link in list(tree.links):
            tree.links.remove(link)
        candidate.input_mode = 'SEPARATE'
        candidate.slice_mode = False
        candidate.inner = True
        candidate.outer = False
        candidate.fill = True
        mixed_v = V + [(3,0,-1),(3,0,1)]
        mixed_e = [[0,1],[1,0],[8,9]]
        for engine in ('NUMPY','BMESH'):
            candidate.implementation = engine
            v,e,f = geometry(candidate, [[mixed_v],[mixed_e],[F],[[Matrix.Identity(4)]]])
            assert len(v[0]) == 10 and len(f[0]) == 6
            assert len(e[0]) == 13
            assert sum(all(v[0][i][0] == 3 for i in edge) for edge in e[0]) == 1
        # Exercise the actual graph and optional sockets in Shortest mode.
        from sverchok.core.update_system import SearchTree
        box = tree.nodes.new('SvBoxNodeMk2')
        matrix = tree.nodes.new('SvMatrixInNodeMK4')
        box.Size = 2.
        candidate.implementation = 'NUMPY'
        candidate.list_match = 'SHORT'
        tree.links.new(box.outputs['Vers'], candidate.inputs['vertices'])
        tree.links.new(box.outputs['Pols'], candidate.inputs['polygons'])
        tree.links.new(matrix.outputs['Matrices'], candidate.inputs['cut_matrix'])
        tree.links.new(candidate.outputs['vertices'], sink.inputs['Vertices'])
        tree.links.new(candidate.outputs['polygons'], sink.inputs['Polygons'])
        graph=SearchTree(tree)
        for node in graph.sort_nodes([box,matrix,candidate]):
            graph.update_node(node,suppress=False)
        assert len(candidate.outputs['vertices'].sv_get()[0]) == 8
        assert len(candidate.outputs['polygons'].sv_get()[0]) == 6
        tree.links.new(box.outputs['Edgs'], candidate.inputs['edges'])
        graph=SearchTree(tree)
        for node in graph.sort_nodes([box,matrix,candidate]):
            graph.update_node(node,suppress=False)
        assert len(candidate.outputs['vertices'].sv_get()[0]) == 8
        assert len(candidate.outputs['polygons'].sv_get()[0]) == 6
        # A mode switch must keep existing links.
        link_count=len(tree.links)
        candidate.input_mode='LEGACY'
        candidate.input_mode='SEPARATE'
        assert len(tree.links)==link_count
        # Direct point/normal agrees exactly with equivalent matrix for
        # axis-aligned planes, and with arbitrary normalized directions.
        for engine in ('NUMPY','BMESH'):
            candidate.implementation = engine
            candidate.plane_mode = 'POINT_NORMAL'
            # Blender does not hide connected sockets. The inactive link is
            # preserved and ignored rather than destroyed.
            assert candidate.inputs['cut_matrix'].is_linked
            assert not candidate.inputs['Point'].hide and not candidate.inputs['Normal'].hide
            assert not candidate.inputs['Threshold'].hide
            for z in (0.,.137,.9):
                point=(0.,0.,z)
                # Compare the same float32 point used by Matrix.
                mat=Matrix.Translation(point)
                cut=candidate._plane_cut({'Point':tuple(mat.to_translation()),'Normal':(0,0,3)})
                expected=geometry(candidate,[[V],[[]],[F],[[mat]]])
                actual=geometry(candidate,[[V],[[]],[F],[[cut]]])
                assert actual==expected
            candidate.plane_mode = 'MATRIX'
        candidate.implementation='NUMPY'
        candidate.plane_mode='POINT_NORMAL'
        candidate.plane_point=(0,0,0)
        candidate.plane_normal=(0,0,2)
        matrix.location_=(0,0,.8)
        graph=SearchTree(tree)
        for node in graph.sort_nodes([box,matrix,candidate]):
            graph.update_node(node,suppress=False)
        assert len(candidate.outputs['vertices'].sv_get()[0])==8
        assert np.isclose(np.min(np.asarray(candidate.outputs['vertices'].sv_get()[0])[:,2]),0.)
        # Multiple linked points and tolerances in the actual graph; the
        # unlinked normal remains a constant even under Shortest matching.
        heights=tree.nodes.new('SvGenNumberRange')
        heights.range_mode='RANGE_COUNT'
        heights.start_float=-.5
        heights.stop_float=.5
        heights.count_=3
        points=tree.nodes.new('GenVectorsNode')
        tree.links.new(heights.outputs['Range'],points.inputs['Z'])
        tree.links.new(points.outputs['Vectors'],candidate.inputs['Point'])
        tolerances=tree.nodes.new('SvGenNumberRange')
        tolerances.range_mode='RANGE_COUNT'
        tolerances.start_float=1e-5
        tolerances.stop_float=2e-5
        tolerances.count_=3
        tree.links.new(tolerances.outputs['Range'],candidate.inputs['Threshold'])
        graph=SearchTree(tree)
        for node in graph.sort_nodes([box,matrix,heights,points,tolerances,candidate]):
            graph.update_node(node,suppress=False)
        results=candidate.outputs['vertices'].sv_get()
        assert len(results)==3
        for vertices,z in zip(results,(-.5,0.,.5)):
            assert np.isclose(np.min(np.asarray(vertices)[:,2]),z)
        # A linked tolerance can preserve points that a smaller value removes.
        candidate.fill=False
        candidate.inner=True
        v=[(0,0,-.01),(0,0,.01)]
        cuts=[PlaneCut((0,0,0),(0,0,1),t) for t in (0.,.02)]
        result=geometry(candidate,[[v],[[]],[[]],[cuts]])
        assert [len(g) for g in result[0]]==[1,2]
        for fields in ({'Normal':(0,0,0)},{'Threshold':-1},
                       {'Point':(float('nan'),0,0)}):
            try:
                candidate._plane_cut(fields)
            except ValueError:
                pass
            else:
                raise AssertionError('Invalid plane accepted')
        # Round-trip the new settings and links as well as older examples.
        data=JSONExporter.get_tree_structure(tree)
        restored=bpy.data.node_groups.new('Bisect point normal','SverchCustomTreeType')
        try:
            importer=JSONImporter(data)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            copied=restored.nodes[candidate.name]
            assert copied.plane_mode=='POINT_NORMAL'
            assert tuple(copied.plane_normal)==tuple(candidate.plane_normal)
            assert copied.inputs['Point'].is_linked and copied.inputs['Threshold'].is_linked
            assert copied.inputs['cut_matrix'].is_linked
        finally:
            bpy.data.node_groups.remove(restored)
        # Split returns positive then negative, independent of Remove flags.
        for link in list(tree.links):
            tree.links.remove(link)
        candidate.correct_output='FLAT'
        candidate.slice_mode=False
        candidate.remove_empty=False
        candidate.fill=True
        for engine in ('NUMPY','BMESH'):
            candidate.implementation=engine
            candidate.operation='INDEPENDENT'
            candidate.inner,candidate.outer=True,False
            cut=PlaneCut((0,0,0),(0,0,1),1e-5)
            params=[[V],[[]],[F],[[cut]]]
            pos=geometry(candidate,params)
            candidate.inner,candidate.outer=False,True
            neg=geometry(candidate,params)
            candidate.operation='SPLIT'
            actual=geometry(candidate,params)
            assert actual==tuple(a+b for a,b in zip(pos,neg))
            assert len(actual[0])==2
        candidate.implementation='NUMPY'
        tree.links.new(candidate.outputs['Cap Faces Mask'],sink.inputs['Edges'])
        tree.links.new(candidate.outputs['Original Vertex Index'],sink.inputs['Vertices'])
        cuts=[PlaneCut((0,0,z),(0,0,1),1e-5) for z in (0.,.5,2.)]
        params=[[V],[[]],[F],[cuts]]
        flat=candidate.process_data(params)
        assert len(flat[0])==6 and not flat[0][4] and len(flat[0][5])==8
        assert [sum(g) for g in flat[6]]==[1,1,1,1,0,0]
        candidate.remove_empty=True
        flat=candidate.process_data(params)
        assert len(flat[0])==5
        candidate.correct_output='NONE'
        assert candidate.process_data(params)==tuple([g] for g in flat)
        candidate.correct_output='JOIN'
        joined=candidate.process_data(params)
        assert len(joined[0])==1
        for i in range(3,12):
            assert joined[i]==[[x for group in flat[i] for x in group]]
        candidate.correct_output='FLAT'
        candidate.slice_mode=True
        assert candidate.process_data([[V],[[]],[F],cuts[:1]])==tuple(g[:2] for g in flat)
        candidate.out_np=(True,True)
        v,e,f=geometry(candidate,[[V],[[]],[F],cuts[:1]])
        assert all(isinstance(a,np.ndarray) for a in v+e)
        assert not np.shares_memory(v[0],v[1])
        # Successive cuts return one final mesh, even if Per Object was
        # previously enabled. Two perpendicular cuts generate four-source
        # intersections; the weighted sockets reconstruct their coordinates.
        candidate.out_np=(False,False)
        candidate.operation='SEQUENTIAL'
        candidate.inner,candidate.outer=True,False
        candidate.fill=True
        cuts=[PlaneCut((0,0,0),normal,1e-5) for normal in ((0,0,1),(1,0,0))]
        tree.links.new(candidate.outputs['Vertex Source Weights'],sink.inputs['Polygons'])
        final=candidate.process_data([[V],[[]],[F],[cuts]])
        assert len(final[0])==1 and len(final[0][0])==8
        xyz=np.asarray(final[0][0])
        assert np.all(xyz[:,[0,2]]>=-1e-5)
        assert sum(final[6][0])==2
        assert sum(final[3][0])==6
        indices,weights=final[13][0],final[14][0]
        assert max(map(len,indices))==4
        np.testing.assert_allclose(xyz,[np.asarray(V)[ids].T@w
                                        for ids,w in zip(indices,weights)],atol=1e-10)
        link=tree.links.new(candidate.outputs['Vertex Factor'],sink.inputs['Edges'])
        try:
            candidate.process_data([[V],[[]],[F],[cuts]])
        except ValueError as exc:
            assert 'Vertex Source Weights' in str(exc)
        else:
            raise AssertionError('Ambiguous pair representation accepted')
        tree.links.remove(link)
        candidate.operation='BETWEEN'
        cuts=[PlaneCut((0,0,.5),(0,0,-1),1e-5),
              PlaneCut((0,0,-.5),(0,0,1),1e-5)]
        final=candidate.process_data([[V],[[]],[F],[cuts]])
        assert len(final[0])==1
        assert np.allclose(np.min(final[0][0],axis=0),(-1,-1,-.5))
        assert np.allclose(np.max(final[0][0],axis=0),(1,1,.5))
        for link in list(tree.links):
            tree.links.remove(link)
        for engine in ('NUMPY','BMESH'):
            candidate.implementation=engine
            final=geometry(candidate,[[V],[[]],[F],[cuts]])
            assert len(final[0])==1 and len(final[0][0])==8
            assert np.allclose(np.min(final[0][0],axis=0),(-1,-1,-.5))
            assert np.allclose(np.max(final[0][0],axis=0),(1,1,.5))
        # Verify the linked plane-group path, not only process_data calls.
        candidate.implementation='NUMPY'
        candidate.operation='SEQUENTIAL'
        candidate.plane_mode='POINT_NORMAL'
        candidate.plane_normal=(0,0,1)
        candidate.inner,candidate.outer=True,False
        tree.links.new(box.outputs['Vers'],candidate.inputs['vertices'])
        tree.links.new(box.outputs['Pols'],candidate.inputs['polygons'])
        tree.links.new(heights.outputs['Range'],points.inputs['Z'])
        tree.links.new(points.outputs['Vectors'],candidate.inputs['Point'])
        tree.links.new(candidate.outputs['vertices'],sink.inputs['Vertices'])
        graph=SearchTree(tree)
        for node in graph.sort_nodes([box,heights,points,candidate]):
            graph.update_node(node,suppress=False)
        final=candidate.outputs['vertices'].sv_get()
        assert len(final)==1 and np.isclose(np.min(np.asarray(final[0])[:,2]),.5)
        # Cap mode changes only new caps. Both Remove flags plus Fill
        # now return the section surface in Independent mode.
        for link in list(tree.links):
            tree.links.remove(link)
        candidate.slice_mode=False
        candidate.correct_output='FLAT'
        candidate.operation='INDEPENDENT'
        candidate.cap_mode='TRIANGLES'
        candidate.fill=True
        cut=PlaneCut((0,0,0),(0,0,1),1e-5)
        params=[[V],[[]],[F],[[cut]]]
        tree.links.new(candidate.outputs['Cap Faces Mask'],sink.inputs['Edges'])
        full=candidate.process_data(params)
        assert len(full[2][0])==7 and sum(full[6][0])==2
        assert all(len(f)==3 for f,m in zip(full[2][0],full[6][0]) if m)
        candidate.operation='INDEPENDENT'
        candidate.fill=True
        candidate.inner=candidate.outer=True
        section=candidate.process_data(params)
        assert [len(g[0]) for g in section[:3]]==[4,5,2]
        assert sum(section[4][0])==4 and all(section[6][0])
        assert all(p[2]==0 for p in section[0][0])
        candidate.cap_mode='NGONS'
        section=candidate.process_data(params)
        assert [len(g[0]) for g in section[:3]]==[4,4,1]
        candidate.cap_mode='TRIANGLES'
        candidate.correct_output='JOIN'
        cuts=[PlaneCut((0,0,z),(0,0,1),1e-5) for z in (-.5,.5)]
        section=candidate.process_data([[V],[[]],[F],[cuts]])
        assert [len(g[0]) for g in section[:3]]==[8,10,4]
        assert sum(section[4][0])==8
        # Round-trip the new operation and cap type.
        data=JSONExporter.get_tree_structure(tree)
        restored=bpy.data.node_groups.new('Bisect Section Surface','SverchCustomTreeType')
        try:
            importer=JSONImporter(data)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            copied=restored.nodes[candidate.name]
            assert copied.operation=='INDEPENDENT' and copied.cap_mode=='TRIANGLES'
            assert copied.inner and copied.outer and copied.fill
        finally:
            bpy.data.node_groups.remove(restored)
        # Import an older MK2 JSON whose mode and socket types predate this
        # change, then verify migration before the user connects new nodes.
        legacy_data=JSONExporter.get_tree_structure(tree)
        record=legacy_data['main_tree']['nodes'][candidate.name]
        record['properties']['operation']='SECTION_SURFACE'
        record['properties']['inner']=False
        record['properties']['outer']=False
        record['properties']['fill']=False
        for name in ('Section Contours','Section Contours 2D'):
            record['outputs'][name]['bl_idname']='SvStringsSocket'
        for name in ('Contour Edges','Contour Polygons'):
            record['outputs'].pop(name,None)
        restored=bpy.data.node_groups.new('Bisect development JSON','SverchCustomTreeType')
        try:
            importer=JSONImporter(legacy_data)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            copied=restored.nodes[candidate.name]
            assert copied.operation=='INDEPENDENT' and copied.inner and copied.outer and copied.fill
            assert all(copied.outputs[name].bl_idname=='SvVerticesSocket'
                       and copied.outputs[name].identifier==name
                       for name in ('Section Contours','Section Contours 2D'))
            assert all(copied.outputs[name].bl_idname=='SvStringsSocket'
                       for name in ('Contour Edges','Contour Polygons'))
        finally:
            bpy.data.node_groups.remove(restored)
        # Ordered contour sockets: both cap diagonals and original mesh
        # geometry away from the plane must be absent.
        xyz_link=tree.links.new(candidate.outputs['Section Contours'],sink.inputs['Vertices'])
        closed_link=tree.links.new(candidate.outputs['Section Closed'],sink.inputs['Polygons'])
        candidate.correct_output='FLAT'
        section_params=[[V],[[]],[F],[cuts]]
        section=contour_data(candidate,candidate.process_data(section_params))
        for i,z in enumerate((-.5,.5)):
            xyz,uv,closed=(g[i] for g in section[:3])
            assert len(xyz)==len(uv)==1 and closed==[True]
            assert len(xyz[0])==len(uv[0])==4
            assert np.asarray(uv[0]).shape==(4,3) and np.all(np.asarray(uv[0])[:,2]==0)
            assert np.allclose(np.asarray(xyz[0])[:,2],z)
        candidate.correct_output='NONE'
        nested=contour_data(candidate,candidate.process_data(section_params))
        assert nested[:4]==tuple([g] for g in section[:4])
        candidate.correct_output='JOIN'
        joined=contour_data(candidate,candidate.process_data(section_params))
        assert joined[:4]==tuple([[item for group in g for item in group]] for g in section[:4])
        # Connecting just contour topology also computes the vertex paths.
        tree.links.remove(xyz_link)
        tree.links.remove(closed_link)
        edge_sink=tree.nodes.new('ListLengthNode')
        poly_sink=tree.nodes.new('ListLengthNode')
        candidate.show_contours=True
        candidate.fill=True
        tree.links.new(candidate.outputs['Contour Edges'],edge_sink.inputs['Data'])
        tree.links.new(candidate.outputs['Contour Polygons'],poly_sink.inputs['Data'])
        candidate.flatten_contours=True
        flat_join=contour_data(candidate,candidate.process_data(section_params))
        assert [len(path) for path in flat_join[0]]==[4,4]
        assert [len(path) for path in flat_join[1]]==[4,4]
        assert flat_join[2]==[True,True]
        assert flat_join[3]==[[[0,1],[1,2],[2,3],[3,0]]]*2
        assert flat_join[4]==[[[0,1,2,3]]]*2
        candidate.correct_output='FLAT'
        flat=contour_data(candidate,candidate.process_data(section_params))
        assert flat==flat_join
        assert all(len(path)==4 for path in flat[0])
        assert flat[3]==[[[0,1],[1,2],[2,3],[3,0]]]*2
        assert flat[4]==[[[0,1,2,3]]]*2
        candidate.correct_output='NONE'
        assert contour_data(candidate,candidate.process_data(section_params))==flat
        candidate.correct_output='FLAT'
        # Two disconnected loops at one plane, without any welding.
        double_v=V+[(x+4,y,z) for x,y,z in V]
        double_f=F+[[i+len(V) for i in f] for f in F]
        double_params=[[double_v],[[]],[double_f],[[cuts[0]]]]
        flat_double=contour_data(candidate,candidate.process_data(double_params))
        assert [len(path) for path in flat_double[0]]==[4,4]
        assert flat_double[2]==[True,True]
        assert flat_double[3:]==flat_join[3:]
        candidate.flatten_contours=False
        separate=contour_data(candidate,candidate.process_data(double_params))
        assert [len(path) for path in separate[0][0]]==[4,4]
        assert separate[3]==[[[[0,1],[1,2],[2,3],[3,0]]]*2]
        assert separate[4]==[[[[0,1,2,3]]]*2]
        assert flat_double==tuple(g[0] for g in separate)
        candidate.fill=False
        assert contour_data(candidate,candidate.process_data(double_params))[4]==[]
        assert candidate.outputs['Contour Polygons'].is_linked
        tree.nodes.remove(poly_sink)
        candidate.sv_update()
        assert candidate.outputs['Contour Polygons'].hide
        tree.nodes.remove(edge_sink)
        tree.links.new(candidate.outputs['Section Contours'],sink.inputs['Vertices'])
        tree.links.new(candidate.outputs['Section Closed'],sink.inputs['Polygons'])
        candidate.flatten_contours=True
        data=JSONExporter.get_tree_structure(tree)
        restored=bpy.data.node_groups.new('Bisect flatten contours','SverchCustomTreeType')
        try:
            importer=JSONImporter(data)
            importer.import_into_tree(restored)
            assert not importer.has_fails, importer.fail_massage
            assert restored.nodes[candidate.name].flatten_contours
        finally:
            bpy.data.node_groups.remove(restored)
        candidate.flatten_contours=False
        candidate.operation='BETWEEN'
        candidate.fill=True
        slab=contour_data(candidate,candidate.process_data(section_params))
        assert slab[2]==[[True]]
        assert np.allclose(np.asarray(slab[0][0][0])[:,2],.5)
        candidate.operation='INDEPENDENT'
        candidate.implementation='BMESH'
        try:
            candidate.process_data(params)
        except ValueError as exc:
            assert 'NumPy' in str(exc)
        else:
            raise AssertionError('Unsupported BMesh triangle cap/metadata accepted')
        print('BLENDER BISECT NODE SMOKE: OK (legacy, metadata, topology, plane inputs, tolerance, split, sequential, between, cap modes, section surface, contours)')
    finally:
        bpy.data.node_groups.remove(tree)
finally:
    bpy.ops.preferences.addon_disable(module='sverchok')
