# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate and round-trip real Sverchok JSON examples in Blender.

blender -b --factory-startup --python-exit-code 1 \
    --python tests/generate_bisect_numpy_examples.py -- /tmp/bisect-examples

No external files, custom scripts in nodes, or GPU drawing are required.
The Viewer Draw nodes are retained in the exports for interactive preview.
"""
from collections import Counter
import json
from pathlib import Path
import sys

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
import sverchok
from sverchok.utils.sv_json_export import JSONExporter
from sverchok.utils.sv_json_import import JSONImporter
from sverchok.core.update_system import SearchTree


def add(tree, kind, name, xy, **props):
    node = tree.nodes.new(kind)
    node.name = name
    node.label = name
    node.location = xy
    node.width = 180
    for key, value in props.items():
        setattr(node, key, value)
    return node


def link(tree, a, output, b, input):
    tree.links.new(a.outputs[output], b.inputs[input])


LEGACY_CASES = ('01 Split box','02 Closed half box',
                '03 Multiple sections','04 Hollow torus')
NEW_CASES = ('05 Split closed halves','06 Between parallel planes',
             '07 Sequential perpendicular cuts','08 Triangular section surface',
             '09 Hollow section contours')


def build(tree, case):
    if case in NEW_CASES:
        return build_advanced(tree,case)
    with tree.init_tree():
        if case == '04 Hollow torus':
            source = add(tree, 'SvTorusNodeMK2', 'Closed torus', (0, 160),
                         torus_R=2., torus_r=.6, torus_n1=48, torus_n2=17)
            vs, fs = 'Vertices', 'Polygons'
        else:
            source = add(tree, 'SvBoxNodeMk2', 'Box', (0, 160),
                         Size=2., Divx=1, Divy=1, Divz=1)
            vs, fs = 'Vers', 'Pols'
        matrix = add(tree, 'SvMatrixInNodeMK4', 'Cut plane', (250, -140))
        if case == '03 Multiple sections':
            heights = add(tree, 'SvGenNumberRange', 'Five heights', (-250,-140),
                          range_mode='RANGE_COUNT', start_float=-.8,
                          stop_float=.8, count_=5)
            locations = add(tree, 'GenVectorsNode', 'Z locations', (0,-140))
            link(tree, heights, 'Range', locations, 'Z')
            link(tree, locations, 'Vectors', matrix, 'Location')
        else:
            matrix.location_ = (0.,0.,.137 if case == '04 Hollow torus' else 0.)
        is_section = case == '03 Multiple sections'
        fill = case in ('02 Closed half box', '04 Hollow torus')
        bisect = add(tree, 'SvBisectNodeMK2', 'Bisect MK2', (510,160),
                     inner=fill or is_section, outer=is_section,
                     fill=fill, correct_output='FLAT', input_mode='LEGACY')
        viewer = add(tree, 'SvViewerDrawMk4', 'Result', (780,160))
        link(tree, source, vs, bisect, 'vertices')
        link(tree, source, fs, bisect, 'edg_pol')
        link(tree, matrix, 'Matrices', bisect, 'cut_matrix')
        for output, input in (('vertices','Vertices'), ('edges','Edges'),
                              ('polygons','Polygons')):
            link(tree, bisect, output, viewer, input)
    tree.update()


def build_advanced(tree,case):
    with tree.init_tree():
        torus = case == '09 Hollow section contours'
        if torus:
            source = add(tree,'SvTorusNodeMK2','Closed torus',(0,240),
                         torus_R=2.,torus_r=.6,torus_n1=48,torus_n2=17)
            vs,fs='Vertices','Polygons'
        else:
            source = add(tree,'SvBoxNodeMk2','Box',(0,240),
                         Size=2.,Divx=1,Divy=1,Divz=1)
            vs,fs='Vers','Pols'
        sequential=case=='07 Sequential perpendicular cuts'
        between=case=='06 Between parallel planes'
        operation={'05 Split closed halves':'SPLIT',
                   '06 Between parallel planes':'BETWEEN',
                   '07 Sequential perpendicular cuts':'SEQUENTIAL',
                   '08 Triangular section surface':'INDEPENDENT',
                   '09 Hollow section contours':'INDEPENDENT'}[case]
        section = case in ('08 Triangular section surface','09 Hollow section contours')
        bisect=add(tree,'SvBisectNodeMK2','Bisect MK2',(510,240),
                   input_mode='SEPARATE',plane_mode='POINT_NORMAL',
                   operation=operation,inner=sequential or section,outer=section,fill=True,
                   cap_mode='TRIANGLES' if case=='08 Triangular section surface' else 'NGONS',
                   correct_output='FLAT')
        link(tree,source,vs,bisect,'vertices')
        link(tree,source,fs,bisect,'polygons')
        if not torus:
            link(tree,source,'Edgs',bisect,'edges')
        if sequential:
            # Two normals, Z then X; the point remains the origin.
            xs=add(tree,'SvGenNumberRange','X components',(-250,-120),
                   range_mode='RANGE_COUNT',start_float=0.,stop_float=1.,count_=2)
            zs=add(tree,'SvGenNumberRange','Z components',(-250,-400),
                   range_mode='RANGE_COUNT',start_float=1.,stop_float=0.,count_=2)
            normals=add(tree,'GenVectorsNode','Two normals',(0,-120))
            link(tree,xs,'Range',normals,'X')
            link(tree,zs,'Range',normals,'Z')
            link(tree,normals,'Vectors',bisect,'Normal')
        elif between:
            heights=add(tree,'SvGenNumberRange','Slab limits',(-250,-120),
                        range_mode='RANGE_COUNT',start_float=-.5,stop_float=.5,count_=2)
            points=add(tree,'GenVectorsNode','Plane points',(0,-120))
            link(tree,heights,'Range',points,'Z')
            link(tree,points,'Vectors',bisect,'Point')
        elif torus:
            bisect.plane_point=(0.,0.,.137)
        viewer=add(tree,'SvViewerDrawMk4','Result',(820,240))
        for output,input in (('vertices','Vertices'),('edges','Edges'),('polygons','Polygons')):
            link(tree,bisect,output,viewer,input)
        # Native sinks leave the relevant metadata sockets active and
        # make the output data available for the round-trip checks.
        fields = (('Vertex Source Indices','Vertex Source Weights','Cap Faces Mask')
                  if sequential else
                  ('Section Contours','Section Contours 2D','Section Closed')
                  if torus else ('Cap Faces Mask',))
        # Expand the groups demonstrated by this particular example.
        bisect.show_mask = 'Cap Faces Mask' in fields
        bisect.show_mesh_data = sequential
        bisect.show_contours = torus
        for i,name in enumerate(fields):
            sink=add(tree,'ListLengthNode',name,(820,-120-120*i),level=1)
            link(tree,bisect,name,sink,'Data')
    tree.update()


def evaluate(tree, case):
    # Use Sverchok's actual socket-transfer and implicit-conversion machinery.
    # Calling process() directly leaves linked input sockets without data.
    # A synchronous traversal avoids dependency on GUI timers in background
    # Blender; errors must propagate rather than being logged and suppressed.
    graph = SearchTree(tree)
    for node in graph.sort_nodes(list(tree.nodes)):
        graph.update_node(node, suppress=False)
    viewer = tree.nodes['Result']
    v,e,f = [viewer.inputs[name].sv_get(deepcopy=True)
             for name in ('Vertices','Edges','Polygons')]
    assert len(v) == len(e) == len(f)
    if case == '01 Split box':
        assert len(v) == 1 and len(v[0]) == 12 and len(f[0]) == 10
    elif case == '02 Closed half box':
        assert len(v) == 1 and len(v[0]) == 8 and len(f[0]) == 6
        assert np.all(np.asarray(v[0])[:,2] >= -1e-5)
    elif case == '03 Multiple sections':
        assert len(v) == 5
        for vertices,edges,faces,z in zip(v,e,f,np.linspace(-.8,.8,5)):
            assert len(vertices) == len(edges) == 4 and len(faces) == 0
            assert np.allclose(np.asarray(vertices)[:,2],z,atol=1e-5)
    elif case == '04 Hollow torus':
        assert len(v) == 1
        verts = np.asarray(v[0])
        cap = [face for face in f[0] if np.allclose(verts[face,2],.137,atol=1e-5)]
        assert cap and any(len(face) > 3 for face in cap)
        incidence = Counter(tuple(sorted((a,b))) for face in f[0]
                            for a,b in zip(face,face[1:]+face[:1]))
        assert set(incidence.values()) == {2}
        from sverchok.utils.mesh.mesh_bisect_caps import inside,validate_contours
        assert len(cap)==2
        for face in cap:
            validate_contours([face],verts[:,:2])
            assert not inside((0.,0.),face,verts[:,:2])
    elif case in NEW_CASES:
        bisect=tree.nodes['Bisect MK2']
        fields = [node for node in tree.nodes if node.bl_idname=='ListLengthNode']
        metadata={node.name:node.inputs['Data'].sv_get(deepcopy=True)
                  for node in fields}
        if case=='05 Split closed halves':
            assert len(v)==2
            assert all(len(vv)==8 and len(ff)==6 for vv,ff in zip(v,f))
            assert np.min(np.asarray(v[0])[:,2])>=-1e-5
            assert np.max(np.asarray(v[1])[:,2])<=1e-5
            assert [sum(g) for g in metadata['Cap Faces Mask']]==[1,1]
        elif case=='06 Between parallel planes':
            assert len(v)==1 and len(v[0])==8 and len(f[0])==6
            np.testing.assert_allclose(np.min(v[0],axis=0),(-1,-1,-.5))
            np.testing.assert_allclose(np.max(v[0],axis=0),(1,1,.5))
            assert sum(metadata['Cap Faces Mask'][0])==2
        elif case=='07 Sequential perpendicular cuts':
            assert len(v)==1 and len(v[0])==8 and len(f[0])==6
            assert np.all(np.asarray(v[0])[:,[0,2]]>=-1e-5)
            assert sum(metadata['Cap Faces Mask'][0])==2
            ids,weights=(metadata[name][0] for name in
                         ('Vertex Source Indices','Vertex Source Weights'))
            xyz=np.asarray(tree.nodes['Box'].outputs['Vers'].sv_get()[0])
            assert max(map(len,ids))==4
            np.testing.assert_allclose(v[0],[xyz[i].T@w for i,w in zip(ids,weights)],
                                       atol=1e-9)
        elif case=='08 Triangular section surface':
            assert len(v)==1 and (len(v[0]),len(e[0]),len(f[0]))==(4,5,2)
            assert all(len(face)==3 for face in f[0])
            assert all(metadata['Cap Faces Mask'][0])
            assert np.allclose(np.asarray(v[0])[:,2],0.)
        else:
            assert len(v)==1 and any(len(face)>3 for face in f[0])
            assert metadata['Section Closed']==[[True,True]]
            paths=metadata['Section Contours'][0]
            uv=metadata['Section Contours 2D'][0]
            assert len(paths)==len(uv)==2
            assert sorted(map(len,paths))==sorted(map(len,uv))==[48,48]
            assert all(np.asarray(p).shape==(48,3) and np.all(np.asarray(p)[:,2]==0) for p in uv)
            assert all(np.allclose(np.asarray(p)[:,2],.137,atol=1e-5) for p in paths)
            from sverchok.utils.mesh.mesh_bisect_caps import inside,validate_contours
            assert len(f[0])==2
            xy=np.asarray(v[0])[:,:2]
            for face in f[0]:
                validate_contours([face],xy)
                assert not inside((0.,0.),face,xy)
        return v,e,f,metadata
    return v,e,f


def plain(value):
    if isinstance(value,dict):
        return {key:plain(v) for key,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [plain(v) for v in value]
    if isinstance(value,np.ndarray):
        return value.tolist()
    return value


def signature(tree):
    return sorted((link.from_node.name, link.from_socket.name,
                   link.to_node.name, link.to_socket.name) for link in tree.links)


def main():
    directory = Path(sys.argv[sys.argv.index('--')+1])
    directory.mkdir(parents=True, exist_ok=True)
    assert bpy.ops.preferences.addon_enable(module='sverchok') == {'FINISHED'}
    try:
        for case in LEGACY_CASES + NEW_CASES:
            original = bpy.data.node_groups.new(case,'SverchCustomTreeType')
            imported = bpy.data.node_groups.new(case+' imported','SverchCustomTreeType')
            try:
                print(f'Building and evaluating example: {case}',flush=True)
                build(original,case)
                expected = evaluate(original,case)
                data = JSONExporter.get_tree_structure(original)
                path = directory / (case+'.json')
                path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',
                                encoding='utf-8')
                # In CI also verify the exact files shipped in the Examples
                # menu, rather than only testing freshly generated exports.
                committed = ROOT / 'json_examples' / 'Bisect MK2' / path.name
                import_path = committed if '--check-committed' in sys.argv else path
                print(f'Reimporting example: {import_path}',flush=True)
                importer = JSONImporter.init_from_path(str(import_path))
                importer.import_into_tree(imported)
                assert not importer.has_fails, importer.fail_massage
                assert len(original.nodes) == len(imported.nodes)
                assert signature(original) == signature(imported)
                for name in original.nodes.keys():
                    a,b = original.nodes[name], imported.nodes[name]
                    assert a.bl_idname == b.bl_idname
                    assert [s.name for s in a.inputs] == [s.name for s in b.inputs]
                    assert [s.identifier for s in a.inputs] == [s.identifier for s in b.inputs]
                    assert [s.name for s in a.outputs] == [s.name for s in b.outputs]
                    assert [s.bl_idname for s in a.outputs] == [s.bl_idname for s in b.outputs]
                    assert [s.identifier for s in a.outputs] == [s.identifier for s in b.outputs]
                    assert np.allclose(a.location,b.location,atol=1e-5), name
                    if a.bl_idname=='SvBisectNodeMK2':
                        from sverchok.nodes.modifier_make.bisect_mk2 import OUTPUT_GROUPS
                        for prop,names in OUTPUT_GROUPS:
                            assert getattr(a,prop)==getattr(b,prop), (case,prop)
                            assert [a.outputs[n].hide for n in names]==[b.outputs[n].hide for n in names], (case,prop)
                        assert b.width==180
                actual = evaluate(imported,case)
                assert plain(expected) == plain(actual), case
                print(f'BISECT EXAMPLE ROUNDTRIP OK: {path.name}',flush=True)
                # Retain exact exported JSON in the CI log as well as the
                # downloadable artifact, for review and later inclusion.
                if '--log-json' in sys.argv:
                    print('BISECT_EXAMPLE_JSON '+json.dumps(
                        {'filename':path.name,'tree':data},separators=(',',':')),flush=True)
            finally:
                bpy.data.node_groups.remove(imported)
                bpy.data.node_groups.remove(original)
    finally:
        bpy.ops.preferences.addon_disable(module='sverchok')


if __name__ == '__main__':
    main()
