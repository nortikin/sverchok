# SPDX-License-Identifier: GPL-3.0-or-later
"""Benchmark Bisect on actual inputs of the bundled CNC circle / Panno examples.

Only the upstream nodes of Bisect are imported. The downstream nesting,
DXF, SVG and spreadsheet nodes (and their optional dependencies) are not
needed. All upstream geometry and plane-generation nodes are evaluated in
Blender. The timings include mesh preparation and list output conversion,
not the upstream geometry generation or node-tree scheduling. No timing
threshold is enforced. An optional second argument selects the example.
"""
import csv
import json
from pathlib import Path
import statistics
import sys
import time

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))


def main():
    args = sys.argv[sys.argv.index('--')+1:]
    output = Path(args[0])
    example = args[1] if len(args)>1 else 'CNC_CIRCLE_BISEECT_NEST_EXPORT'
    expected_planes = {'CNC_CIRCLE_BISEECT_NEST_EXPORT':67,'CNC_PANNO':30}[example]
    output.parent.mkdir(parents=True,exist_ok=True)
    assert bpy.ops.preferences.addon_enable(module='sverchok') == {'FINISHED'}
    from sverchok.utils.sv_json_import import JSONImporter
    from sverchok.core.update_system import SearchTree, prepare_input_data
    from sverchok.data_structure import ensure_min_nesting
    from sverchok.utils.sv_bmesh_utils import bmesh_from_pydata

    path = ROOT/'json_examples/CNC'/f'{example}.json'
    data = json.loads(path.read_text())
    main_tree=data['main_tree']
    # Preserve the exact transitive input graph and settings from the example.
    bisect_names = [name for name, record in main_tree['nodes'].items()
                    if record['bl_idname'] in {'SvBisectNode', 'SvBisectNodeMK2'}]
    assert len(bisect_names) == 1, bisect_names
    bisect_name = bisect_names[0]
    keep={bisect_name}
    while True:
        ancestors={link['from_node'] for link in main_tree['links']
                   if link['to_node'] in keep}
        if ancestors <= keep:
            break
        keep.update(ancestors)
    main_tree['nodes']={name:record for name,record in main_tree['nodes'].items()
                        if name in keep}
    for record in main_tree['nodes'].values():
        record.get('attributes',{}).pop('parent',None)
    main_tree['links']=[link for link in main_tree['links']
                        if link['from_node'] in keep and link['to_node'] in keep]

    tree=bpy.data.node_groups.new(f'{example} Bisect benchmark','SverchCustomTreeType')
    try:
        importer=JSONImporter(data)
        importer.import_into_tree(tree)
        assert not importer.has_fails, importer.fail_massage
        original=tree.nodes[bisect_name]
        graph=SearchTree(tree)
        # Its input sockets stay linked even without downstream viewers.
        for node in graph.sort_nodes(list(tree.nodes)):
            if node != original:
                graph.update_node(node,suppress=False)
        # SearchTree normally populates the input socket cache immediately
        # before running process(). Here the consumer is timed separately.
        prepare_input_data(graph.previous_sockets(original),original.inputs)
        verts=ensure_min_nesting(original.inputs['vertices'].sv_get(),3)
        is_mk2 = original.bl_idname == 'SvBisectNodeMK2'
        combined = not is_mk2 or original.input_mode == 'LEGACY'
        faces_socket = 'edg_pol' if combined else 'polygons'
        faces=ensure_min_nesting(original.inputs[faces_socket].sv_get(),3)
        if not combined:
            assert not original.inputs['edges'].is_linked, 'Benchmark expects polygon-only topology'
            assert original.plane_mode == 'MATRIX' and original.operation == 'INDEPENDENT'
        planes=ensure_min_nesting(original.inputs['cut_matrix'].sv_get(),2)
        assert len(verts)==len(faces)==len(planes)==1
        assert len(planes[0])==expected_planes and original.inner and original.outer and original.fill
        # Both MK2 engines use identical inputs, flags and output conversion.
        candidate=tree.nodes.new('SvBisectNodeMK2')
        candidate.input_mode='LEGACY' if combined else 'SEPARATE'
        if is_mk2:
            from sverchok import old_nodes
            old_nodes.register_old('SvBisectNode')
            legacy_node=tree.nodes.new('SvBisectNode')
        else:
            legacy_node=original
        for node in (candidate, legacy_node):
            node.inner,node.outer,node.fill=original.inner,original.outer,original.fill
            node.threshold=original.threshold
            node.correct_output=original.correct_output
            node.slice_mode=original.slice_mode
            node.remove_empty=original.remove_empty
        params=[verts,faces,planes] if combined else [verts,[[] for _ in verts],faces,planes]
        rows=[]

        def legacy():
            bm=bmesh_from_pydata(verts[0],[],faces[0])
            try:
                return legacy_node.process_data([[bm],planes])
            finally:
                bm.free()

        def run(fn):
            fn()  # warm up
            times=[]
            for _ in range(7):
                start=time.perf_counter_ns()
                result=fn()[:3]
                times.append((time.perf_counter_ns()-start)/1e6)
            assert all(len(group)==len(planes[0]) for group in result)
            for v,e,f in zip(*result):
                assert all(0<=i<len(v) for row in e+f for i in row)
            return statistics.median(times),tuple(sum(map(len,g)) for g in result),result

        reference=None
        for engine in ('Legacy BMesh','BMESH','NUMPY'):
            if engine=='Legacy BMesh':
                fn=legacy
            else:
                candidate.implementation=engine
                fn=lambda:candidate.process_data(params)
            elapsed,counts,result=run(fn)
            if engine=='Legacy BMesh':
                reference=([list(map(list,v)) for v in result[0]],result[1],result[2])
            elif engine=='BMESH':
                assert result==reference, 'MK2 BMesh changed the legacy geometry or indexing'
            row=dict(example=example,engine=engine,ms=elapsed,planes=len(planes[0]),
                     input_vertices=len(verts[0]),input_faces=len(faces[0]),
                     largest_face=max(map(len,faces[0])),
                     output_vertices=counts[0],output_edges=counts[1],output_faces=counts[2])
            rows.append(row)
            print(row,flush=True)
        with output.open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    finally:
        bpy.data.node_groups.remove(tree)


if __name__=='__main__':
    main()
