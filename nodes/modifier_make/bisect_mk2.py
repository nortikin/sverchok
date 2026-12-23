# SPDX-License-Identifier: GPL-3.0-or-later
"""Bisect MK2 with a NumPy default and explicit BMesh alternative."""

from contextlib import contextmanager
from dataclasses import dataclass

import bpy
import numpy as np
from bpy.props import (BoolProperty, BoolVectorProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty)
from mathutils import Vector, Matrix

from sverchok.node_tree import SverchCustomTreeNode
from sverchok.data_structure import (updateNode, ensure_min_nesting,
                                     get_data_nesting_level, list_match_func)
from sverchok.utils.sv_itertools import process_matched
from sverchok.utils.mesh_functions import mesh_join
from sverchok.utils.nodes_mixins.recursive_nodes import SvRecursiveNode
from sverchok.utils.mesh.mesh_bisect_numpy import (
    bisect_mesh, PreparedBisectMesh, BisectResult, _plane_parameters,
    bisect_sequence, between_plane_steps)


MASK_OUTPUTS = ('Cut Vertices Mask', 'Cut Edges Mask', 'New Vertices Mask',
                'Cap Faces Mask', 'Face Side')
PROVENANCE_OUTPUTS = ('Original Vertex Index', 'Vertex Sources',
                      'Vertex Factor', 'Original Face Index')
EDGE_OUTPUTS = ('Original Edge Index',)
WEIGHT_OUTPUTS = ('Vertex Source Indices', 'Vertex Source Weights')
CONTOUR_PATH_OUTPUTS = ('Section Contours', 'Section Contours 2D', 'Section Closed')
CONTOUR_TOPOLOGY_OUTPUTS = ('Contour Edges', 'Contour Polygons')
CONTOUR_OUTPUTS = CONTOUR_PATH_OUTPUTS + CONTOUR_TOPOLOGY_OUTPUTS
METADATA_OUTPUTS = MASK_OUTPUTS + PROVENANCE_OUTPUTS + EDGE_OUTPUTS + WEIGHT_OUTPUTS + CONTOUR_OUTPUTS
VECTOR_OUTPUTS = CONTOUR_OUTPUTS[:2]
# UI groups are independent of the internal metadata computation groups.
OUTPUT_GROUPS = (
    ('show_mask', MASK_OUTPUTS[:-1]),
    ('show_mesh_data', MASK_OUTPUTS[-1:] + PROVENANCE_OUTPUTS + EDGE_OUTPUTS + WEIGHT_OUTPUTS),
    ('show_contours', CONTOUR_OUTPUTS),
)
OPERATION_ITEMS = [
    ('INDEPENDENT','Independent','Cut each original mesh independently',0),
    ('SPLIT','Split','Return positive and negative pieces per plane',1),
    ('SEQUENTIAL','Sequential','Apply every plane to the preceding result',2),
    ('BETWEEN','Between Planes','Keep the slab between two parallel planes',3),
    # Kept as an RNA serialization alias, not offered in the node's menu.
    ('SECTION_SURFACE','Section Surface (legacy)','Migrates to Independent + both Remove flags + Fill',4),
]


class SvBisectOperationMenu(bpy.types.Menu):
    bl_idname = 'SV_MT_bisect_mk2_operation'
    bl_label = 'Operation'

    def draw(self, context):
        for identifier,label,_,_value in OPERATION_ITEMS[:-1]:
            self.layout.prop_enum(context.node,'operation',identifier,text=label)


@dataclass(frozen=True)
class PlaneCut:
    point: object
    normal: object
    threshold: float


@dataclass
class _BMeshResult:
    """Native legacy output; convert to arrays only when actually requested."""
    vertices: list
    edges: list
    faces: list


def _per_object_values(data, level):
    """Accept a flat sequence or the usual one-group Sverchok socket data."""
    if get_data_nesting_level(data) == level + 1:
        if len(data) == 1:
            return data[0]
        if len(data) and all(len(group) == 1 for group in data):
            return [group[0] for group in data]
    return data


class SvBisectNodeMK2(SverchCustomTreeNode, bpy.types.Node, SvRecursiveNode):
    """Triggers: bisect numpy plane cut; Tooltip: Cut a mesh with an infinite plane"""
    bl_idname = 'SvBisectNodeMK2'
    bl_label = 'Bisect'
    bl_icon = 'MOD_BOOLEAN'
    sv_icon = 'SV_BISECT'
    bl_width_default = 180

    def update_output_visibility(self, context):
        self._sync_output_visibility()

    show_mask: BoolProperty(
        name='Mask', description='Show cut, new vertex and cap face masks',
        default=False, update=update_output_visibility)
    show_mesh_data: BoolProperty(
        name='Mesh Data', description='Show Face Side and source/interpolation data',
        default=False, update=update_output_visibility)
    show_contours: BoolProperty(
        name='Contours', description='Show section contours, topology and closed flags',
        default=False, update=update_output_visibility)

    flatten_contours: BoolProperty(
        name='Flatten Contours',
        description='Output each contour as an independent mesh, removing result grouping',
        default=False, update=updateNode)

    implementation: EnumProperty(
        name='Implementation', description='Geometry engine; topology and ordering may differ',
        items=[('NUMPY', 'NumPy', 'Vectorized NumPy mesh clipping'),
               ('BMESH', 'BMesh', 'Blender BMesh clipping')],
        default='NUMPY', update=updateNode)

    def update_input_mode(self, context):
        self._sync_input_visibility()
        updateNode(self, context)

    input_mode: EnumProperty(
        name='Topology Inputs',
        items=[('SEPARATE', 'Edges + Polygons', 'Separate sockets; loose edges are retained'),
               ('LEGACY', 'Combined', 'Original edges-or-polygons socket')],
        default='SEPARATE', update=update_input_mode)

    plane_mode: EnumProperty(
        name='Plane Input',
        items=[('MATRIX', 'Matrix', 'Plane origin and local Z from matrix'),
               ('POINT_NORMAL', 'Point + Normal', 'Explicit point and normal')],
        default='MATRIX', update=update_input_mode)
    plane_point: FloatVectorProperty(
        name='Point', size=3, default=(0.,0.,0.), update=updateNode)
    plane_normal: FloatVectorProperty(
        name='Normal', size=3, default=(0.,0.,1.), update=updateNode)

    def migrate_props_pre_relink(self, old_node):
        if old_node.bl_idname == 'SvBisectNode':
            self.input_mode = 'LEGACY'

    def migrate_from(self, old_node):
        if old_node.bl_idname == 'SvBisectNode':
            # New nodes default to NumPy. An explicit replacement of a legacy
            # node starts with BMesh to minimize unexpected topology changes.
            self.implementation = 'BMESH'
            self.input_mode = 'LEGACY'

    operation: EnumProperty(
        name='Operation',
        items=OPERATION_ITEMS,
        default='INDEPENDENT', update=updateNode)

    invert: BoolProperty(
        name='Invert', description='Between Planes: remove the slab and keep both exterior regions',
        default=False, update=updateNode)

    inner: BoolProperty(
        name='Inner', description='Remove the negative side of the cutting plane',
        default=False, update=updateNode)
    outer: BoolProperty(
        name='Outer', description='Remove the positive side of the cutting plane',
        default=False, update=updateNode)
    def update_fill(self, context):
        self._sync_output_visibility()
        updateNode(self, context)

    fill: BoolProperty(
        name='Fill', description='Cap closed section loops, preserving holes, when one side is removed',
        default=False, update=update_fill)
    cap_mode: EnumProperty(
        name='Cap Type',
        items=[('NGONS','N-gons','Simple caps as n-gons; dissolve internal diagonals around holes'),
               ('TRIANGLES','Triangles','Triangulate only generated caps')],
        default='NGONS', update=updateNode)
    slice_mode: BoolProperty(
        name='Per Object', default=False, update=updateNode,
        description='Match one matrix per object; otherwise slice each object with all matrices')
    remove_empty: BoolProperty(
        name='Clean Output', default=False, update=updateNode,
        description='Remove empty mesh results')
    correct_output: EnumProperty(
        name='Simplify Output',
        description='Output nesting when applying several matrices to each mesh',
        items=[
            ('NONE', 'None', 'Retain the matrix level'),
            ('JOIN', 'Join', 'Join the mesh objects produced for each input object'),
            ('FLAT', 'Flat Output', 'One resulting Sverchok object per matrix'),
        ], default='FLAT', update=updateNode)
    threshold: FloatProperty(
        name='Threshold', description='Distance below which vertices count as on the plane',
        default=1e-5, precision=5, min=0.0, update=updateNode)
    out_np: BoolVectorProperty(
        name='Output NumPy', description='Output vertices and edges as NumPy arrays',
        size=2, default=(False, False), update=updateNode)

    def sv_init(self, context):
        # Preserve the three legacy input names and geometry output names
        # for replacement and JSON import; new sockets are appended/reordered.
        self.inputs.new('SvVerticesSocket', 'vertices')
        self.inputs.new('SvStringsSocket', 'edg_pol')
        self.inputs.new('SvMatrixSocket', 'cut_matrix')
        self._ensure_topology_sockets()
        self._ensure_plane_sockets()
        self.outputs.new('SvVerticesSocket', 'vertices')
        self.outputs.new('SvStringsSocket', 'edges')
        self.outputs.new('SvStringsSocket', 'polygons')
        self._ensure_metadata_sockets()
        self._sync_output_visibility()

    def _sync_output_visibility(self):
        for prop, names in OUTPUT_GROUPS:
            show = getattr(self, prop)
            for name in names:
                socket = self.outputs.get(name)
                if socket is not None:
                    # Never use hide_safe: that removes connected links.
                    active = show and (name != 'Contour Polygons' or self.fill)
                    hidden = not active and not socket.is_linked
                    if socket.hide != hidden:
                        socket.hide = hidden

    def _sync_input_visibility(self):
        for name in ('edg_pol', 'edges', 'polygons'):
            socket = self.inputs.get(name)
            if socket is not None:
                # Do not destroy links when the user changes modes.
                inactive = (self.input_mode != 'LEGACY' if name == 'edg_pol'
                            else self.input_mode == 'LEGACY')
                socket.hide = inactive and not socket.is_linked

        for name in ('cut_matrix','Point','Normal'):
            socket = self.inputs.get(name)
            if socket is not None:
                inactive = (self.plane_mode != 'MATRIX' if name == 'cut_matrix'
                            else self.plane_mode == 'MATRIX')
                socket.hide = inactive and not socket.is_linked

    def _ensure_plane_sockets(self):
        for name, kind, prop in (
                ('Point','SvVerticesSocket','plane_point'),
                ('Normal','SvVerticesSocket','plane_normal'),
                ('Threshold','SvStringsSocket','threshold')):
            socket = self.inputs.get(name)
            if socket is None:
                socket = self.inputs.new(kind,name)
            socket.prop_name = prop
        self._sync_input_visibility()

    def _ensure_topology_sockets(self):
        for name in ('edges', 'polygons'):
            if self.inputs.get(name) is None:
                self.inputs.new('SvStringsSocket', name)
        for i, name in enumerate(('vertices','edges','polygons','edg_pol','cut_matrix')):
            index = self.inputs.find(name)
            if index >= 0 and index != i:
                self.inputs.move(index,i)
        self._sync_input_visibility()

    def _upgrade_contour_socket(self, name):
        socket = self.outputs.get(name)
        if socket is None or socket.bl_idname == 'SvVerticesSocket':
            return
        index = self.outputs.find(name)
        identifier = socket.identifier
        targets = [link.to_socket for link in socket.links]
        hide = socket.hide
        socket.sv_forget()
        self.outputs.remove(socket)
        new = self.outputs.new('SvVerticesSocket',name,identifier=identifier)
        self.outputs.move(len(self.outputs)-1,index)
        new.hide = hide
        for target in targets:
            self.id_data.links.new(new,target)

    def _ensure_metadata_sockets(self):
        for index,name in enumerate(('vertices','edges','polygons')):
            current = self.outputs.find(name)
            if current >= 0 and current != index:
                self.outputs.move(current,index)
        for index,name in enumerate(METADATA_OUTPUTS,3):
            if self.outputs.get(name) is None:
                kind = 'SvVerticesSocket' if name in VECTOR_OUTPUTS else 'SvStringsSocket'
                self.outputs.new(kind,name)
            elif name in VECTOR_OUTPUTS:
                self._upgrade_contour_socket(name)
            current = self.outputs.find(name)
            if current != index:
                self.outputs.move(current,index)

    def _normalize_legacy_operation(self):
        if self.operation == 'SECTION_SURFACE':
            # Convert the development-era enum value without triggering a
            # second graph evaluation from a property update callback.
            self['operation'] = 0
            self['inner'] = True
            self['outer'] = True
            self['fill'] = True

    def sv_update(self):
        # Socket changes can trigger updates during sv_init or JSON import.
        # Do not populate a partially constructed collection: sv_init and
        # load_from_json do that explicitly. Upgrade complete older MK2
        # collections on their next normal tree update.
        expected = ('vertices','edges','polygons',*METADATA_OUTPUTS)
        if all(self.outputs.get(name) is not None for name in expected
               if name not in EDGE_OUTPUTS + CONTOUR_TOPOLOGY_OUTPUTS):
            self._ensure_metadata_sockets()
        self._sync_output_visibility()

    def load_from_json(self, data, version):
        # The importer restores the serialized socket collection, which may
        # predate new fixed outputs. Preserve existing socket identifiers.
        if self.inputs.get('edges') is None and self.inputs.get('polygons') is None:
            self.input_mode = 'LEGACY'
        self._ensure_topology_sockets()
        self._ensure_plane_sockets()
        self._ensure_metadata_sockets()
        self._normalize_legacy_operation()
        self._sync_output_visibility()

    @property
    def sv_internal_links(self):
        if self.input_mode == 'LEGACY':
            return [(self.inputs['vertices'], self.outputs['vertices']),
                    (self.inputs['edg_pol'], self.outputs['polygons'])]
        return [(self.inputs[name], self.outputs[name])
                for name in ('vertices','edges','polygons')]

    def draw_buttons(self, context, layout):
        layout.prop(self, 'plane_mode', text='')
        layout.context_pointer_set('node',self)
        label = dict((item[0],item[1]) for item in OPERATION_ITEMS[:-1]).get(
            self.operation,'Independent')
        layout.menu(SvBisectOperationMenu.bl_idname,text=label)
        if self.operation in {'INDEPENDENT','SEQUENTIAL','SECTION_SURFACE'}:
            col = layout.column(align=True)
            col.label(text='Remove:')
            row = col.row(align=True)
            row.prop(self, 'inner', text='Inner', toggle=True)
            row.prop(self, 'outer', text='Outer', toggle=True)
        row = layout.row(align=True)
        row.prop(self, 'fill', text='Fill', toggle=True)
        if self.operation == 'BETWEEN':
            row.prop(self, 'invert', toggle=True)
        if not self._successive:
            row.prop(self, 'slice_mode', text='Per Object', toggle=True)
        if self.implementation == 'NUMPY' and self.fill:
            layout.prop(self, 'cap_mode', text='')
        layout.prop(self, 'remove_empty')
        row = layout.row(align=True)
        for prop, _ in OUTPUT_GROUPS:
            row.prop(self, prop, toggle=True)
        if self.show_contours:
            layout.prop(self, 'flatten_contours', toggle=True)

    def draw_buttons_ext(self, context, layout):
        layout.prop(self, 'implementation')
        layout.prop(self, 'input_mode')
        self.draw_buttons(context, layout)
        if not self.show_contours:
            layout.prop(self, 'flatten_contours', toggle=True)
        if not self._successive:
            layout.prop(self, 'correct_output')
        layout.prop(self, 'list_match')
        layout.label(text='Output NumPy:')
        row = layout.row(align=True)
        row.prop(self, 'out_np', index=0, text='Vertices', toggle=True)
        row.prop(self, 'out_np', index=1, text='Edges', toggle=True)
        layout.label(text='Engine choice may change topology and indices')

    def rclick_menu(self, context, layout):
        layout.prop_menu_enum(self, 'list_match', text='List Match')
        if not self.slice_mode and not self._successive:
            layout.prop_menu_enum(self, 'correct_output')
        layout.separator()
        layout.label(text='Output NumPy:')
        layout.prop(self, 'out_np', index=0, text='Vertices')
        layout.prop(self, 'out_np', index=1, text='Edges')

    @property
    def _successive(self):
        return self.operation in {'SEQUENTIAL','BETWEEN'}

    @property
    def _per_object(self):
        return self.slice_mode and not self._successive

    def _plane_cut(self, data):
        threshold = float(data.get('Threshold', self.threshold))
        if not np.isfinite(threshold) or threshold < 0:
            raise ValueError('Threshold must be nonnegative and finite')
        if self.plane_mode == 'MATRIX':
            mat = data.get('cut_matrix')
            if mat is None:
                mat = Matrix.Identity(4)
            pp = mat.to_translation()
            pno = Vector((0.,0.,1.)) @ mat.to_3x3().transposed()
        else:
            pp, pno, threshold = _plane_parameters(
                data.get('Point', self.plane_point[:]),
                data.get('Normal', self.plane_normal[:]), threshold)
        return PlaneCut(pp,pno,threshold)

    def process(self):
        # Match only active/linked sockets. Constants never truncate a
        # list of objects or planes when using Shortest matching.
        if not self.inputs['vertices'].is_linked or not any(s.is_linked for s in self.outputs):
            return
        legacy = self.input_mode == 'LEGACY'
        if legacy and not self.inputs['edg_pol'].is_linked:
            return
        names = ['vertices']
        if legacy:
            names.append('edg_pol')
        else:
            names.extend(name for name in ('edges','polygons') if self.inputs[name].is_linked)
        plane_names = ['cut_matrix'] if self.plane_mode == 'MATRIX' else ['Point','Normal']
        plane_names = [name for name in plane_names + ['Threshold']
                       if self.inputs[name].is_linked]
        names.extend(plane_names)
        nesting = []
        params = []
        for name in names:
            level = (2 if name in ('Point','Normal') else 1) if name in plane_names else 3
            if name in plane_names and not self._per_object:
                level += 1
            data = self.inputs[name].sv_get(deepcopy=False)
            if self._per_object and name in ('Point','Normal','Threshold'):
                data = _per_object_values(data, level)
            params.append(ensure_min_nesting(data, level))
            nesting.append(level)

        def evaluate(matched):
            if not matched:
                return tuple([] for _ in self.outputs)
            data = dict(zip(names, matched))
            verts = data['vertices']
            if self.plane_mode == 'MATRIX' and 'Threshold' not in plane_names:
                # The original matrix-only path, including exact BMesh
                # behavior. An unlinked identity matrix broadcasts.
                mats = data.get('cut_matrix')
                if mats is None:
                    mats = ([Matrix.Identity(4) for _ in verts] if self._per_object
                            else [[Matrix.Identity(4)] for _ in verts])
            else:
                mats = []
                for i in range(len(verts)):
                    fields = {name:data[name][i] for name in plane_names}
                    if self._per_object:
                        mats.append(self._plane_cut(fields))
                    elif not fields:
                        mats.append([self._plane_cut({})])
                    elif any(len(values)==0 for values in fields.values()):
                        mats.append([])
                    else:
                        groups = list_match_func[self.list_match](list(fields.values()))
                        mats.append([self._plane_cut(dict(zip(fields,items)))
                                     for items in zip(*groups)])
            if legacy:
                return self.process_data([verts,data['edg_pol'],mats])
            empty = [[] for _ in verts]
            return self.process_data([verts, data.get('edges',empty),
                                      data.get('polygons',empty), mats])

        result = process_matched(params, evaluate, self.list_match, nesting, len(self.outputs))
        for socket, data in zip(self.outputs, result):
            if socket.is_linked:
                socket.sv_set(data)

    def _list_geometry(self, result):
        if isinstance(result, _BMeshResult):
            # Legacy BMesh coordinates are tuples. MK2 list output has
            # always contained lists, so retain that socket data type.
            return [list(v) for v in result.vertices], result.edges, result.faces
        return result.vertices.tolist(), result.edges.tolist(), result.faces

    def _output(self, result):
        if isinstance(result, _BMeshResult):
            vertices = (np.asarray(result.vertices, dtype=np.float64).reshape(-1, 3)
                        if self.out_np[0] else [list(v) for v in result.vertices])
            edges = (np.asarray(result.edges, dtype=np.int64).reshape(-1, 2)
                     if self.out_np[1] else result.edges)
        else:
            vertices = result.vertices if self.out_np[0] else result.vertices.tolist()
            edges = result.edges if self.out_np[1] else result.edges.tolist()
        return vertices, edges, result.faces

    @staticmethod
    def _build_bmesh(vertices, edge_pol, edges):
        from sverchok.utils.sv_bmesh_utils import bmesh_from_pydata
        if edges is None:
            geometry = list(edge_pol)
            wire_edges = [list(g) for g in geometry if len(g) == 2]
            faces = [list(g) for g in geometry if len(g) >= 3]
        else:
            wire_edges, faces = edges, edge_pol
            if any(len(edge) != 2 for edge in wire_edges):
                raise ValueError('Edges input requires pairs of indices')
            if any(len(face) < 3 for face in faces):
                raise ValueError('Polygons input requires faces with at least three indices')
        return bmesh_from_pydata(vertices, wire_edges, faces)

    @contextmanager
    def _prepared_mesh(self, vertices, edge_pol, edges=None,
                       with_edge_provenance=False, reuse=True):
        """Own one immutable source mesh for all cuts of an input object."""
        if not reuse:
            yield None
        elif self.implementation == 'NUMPY':
            yield PreparedBisectMesh(vertices, edge_pol, edges=edges,
                                     with_edge_provenance=with_edge_provenance)
        else:
            bm = self._build_bmesh(vertices, edge_pol, edges)
            try:
                yield bm
            finally:
                bm.free()

    def _bisect_bmesh(self, bm, pp, pno, inner, outer, threshold):
        # Keep the original clipping operation and index update order.
        # Each independent cut owns a copy, never modifies the source.
        from sverchok.old_nodes.bisect import bisect_bmesh
        work = bm.copy()
        try:
            v, e, f = bisect_bmesh(work, Vector(pp), Vector(pno), outer,
                                   inner, self.fill, threshold)
            return _BMeshResult(v, e, f)
        finally:
            # The legacy helper frees its input on success, but an
            # exception before that point must not leak the copy.
            if work.is_valid:
                work.free()

    def _bisect(self, vertices, edge_pol, cut_mat, prepared=None,
                with_masks=False, with_provenance=False, edges=None,
                clear_inner=None, clear_outer=None, with_edge_provenance=False):
        pp,pno,threshold = self._plane_components(cut_mat)
        inner = self.inner if clear_inner is None else clear_inner
        outer = self.outer if clear_outer is None else clear_outer
        if self.implementation == 'BMESH':
            if prepared is not None:
                return self._bisect_bmesh(prepared, pp, pno, inner, outer, threshold)
            with self._prepared_mesh(vertices, edge_pol, edges) as bm:
                return self._bisect_bmesh(bm, pp, pno, inner, outer, threshold)
        options = dict(clear_inner=inner, clear_outer=outer,
                       fill=self.fill, threshold=threshold, with_masks=with_masks,
                       with_provenance=with_provenance, cap_mode=self.cap_mode)
        if prepared is not None:
            return prepared.bisect(pp, pno, **options)
        return bisect_mesh(vertices, edge_pol, pp, pno, edges=edges,
                           with_edge_provenance=with_edge_provenance, **options)

    def _cut_results(self, vertices, edge_pol, cut_mat, prepared=None,
                     with_masks=False, with_provenance=False, edges=None,
                     with_edge_provenance=False):
        if self.operation == 'INDEPENDENT':
            return (self._bisect(vertices, edge_pol, cut_mat, prepared,
                                 with_masks, with_provenance, edges=edges,
                                 with_edge_provenance=with_edge_provenance),)
        if self.implementation == 'BMESH':
            with self._prepared_mesh(vertices, edge_pol, edges,
                                     reuse=prepared is None) as local:
                source = prepared if prepared is not None else local
                return tuple(self._bisect(vertices, edge_pol, cut_mat, source,
                                          with_masks, with_provenance, edges=edges,
                                          clear_inner=inner, clear_outer=outer)
                             for inner,outer in ((True,False),(False,True)))
        pp,pno,threshold = self._plane_components(cut_mat)
        if prepared is None:
            prepared = PreparedBisectMesh(vertices, edge_pol, edges=edges,
                                          with_edge_provenance=with_edge_provenance)
        return prepared.split(pp,pno,fill=self.fill,threshold=threshold,
                              with_masks=with_masks,with_provenance=with_provenance,
                              cap_mode=self.cap_mode)

    def _plane_components(self, cut):
        if isinstance(cut, PlaneCut):
            return cut.point,cut.normal,cut.threshold
        return (cut.to_translation(),
                Vector((0.,0.,1.)) @ cut.to_3x3().transposed(),self.threshold)

    def _sequence_steps(self, cuts):
        planes = [self._plane_components(cut) for cut in cuts]
        if self.operation == 'BETWEEN':
            steps = between_plane_steps(planes,invert=self.invert)
        else:
            steps = [(*plane,self.inner,self.outer) for plane in planes]
        if not steps:
            raise ValueError('Sequential requires at least one plane')
        return steps

    def _cut_sequence(self, vertices, edge_pol, steps, edges,
                      with_masks, with_provenance, with_edge_provenance=False):
        if self.implementation == 'NUMPY':
            return bisect_sequence(vertices,edge_pol,steps,edges=edges,
                                   fill=self.fill,with_masks=with_masks,
                                   with_provenance=with_provenance,cap_mode=self.cap_mode,
                                   with_edge_provenance=with_edge_provenance)
        for point,normal,threshold,inner,outer in steps:
            result = self._bisect(vertices,edge_pol,PlaneCut(point,normal,threshold),
                                  edges=edges,clear_inner=inner,clear_outer=outer)
            if not len(result.vertices):
                break
            vertices,edge_pol,edges = result.vertices,result.faces,result.edges
        return result

    def process_data(self, params):
        self._normalize_legacy_operation()
        if not params:
            return tuple([] for _ in range(3 + len(METADATA_OUTPUTS)))
        if len(params) == 3:
            verts_s, edge_pol_s, cut_mats_s = params
            edges_s = [None] * len(verts_s)
        else:
            verts_s, edges_s, edge_pol_s, cut_mats_s = params
        verts_out, edges_out, polys_out = [], [], []
        metadata_out = [[] for _ in METADATA_OUTPUTS]
        with_contours = any(self.outputs[name].is_linked for name in CONTOUR_OUTPUTS
                            if name != 'Contour Polygons' or self.fill)
        with_masks = any(self.outputs[name].is_linked for name in MASK_OUTPUTS)
        need_masks = with_masks or with_contours
        with_weights = any(self.outputs[name].is_linked for name in WEIGHT_OUTPUTS)
        with_pairs = any(self.outputs[name].is_linked for name in ('Vertex Sources','Vertex Factor'))
        with_provenance = with_weights or any(
            self.outputs[name].is_linked for name in PROVENANCE_OUTPUTS)
        with_edge_provenance = self.outputs[EDGE_OUTPUTS[0]].is_linked
        with_metadata = need_masks or with_provenance or with_edge_provenance
        if self.implementation != 'NUMPY':
            if self.fill and self.cap_mode == 'TRIANGLES':
                raise ValueError('Triangle caps require the NumPy implementation')
            if with_metadata:
                raise ValueError('Topological metadata requires the NumPy implementation')

        def append_metadata(result, destination, plane=None):
            if with_masks:
                for out, data in zip(destination[:len(MASK_OUTPUTS)], result.masks.as_lists()):
                    out.append(data)
            if with_provenance:
                if with_pairs and np.any(result.provenance.vertex_sources < 0):
                    raise ValueError('Successive cuts can have more than two vertex sources; '
                                     'use Vertex Source Indices and Vertex Source Weights')
                for out, data in zip(destination[len(MASK_OUTPUTS):],
                                     result.provenance.as_lists()):
                    out.append(data)
            start = len(MASK_OUTPUTS)+len(PROVENANCE_OUTPUTS)
            if with_edge_provenance:
                destination[start].append(result.original_edge.tolist())
            if with_weights:
                start += len(EDGE_OUTPUTS)
                for out,data in zip(destination[start:start+len(WEIGHT_OUTPUTS)],
                                    result.weighted_sources()):
                    out.append(data)
            if with_contours:
                from sverchok.utils.mesh.mesh_bisect_contours import section_contours
                start = len(METADATA_OUTPUTS) - len(CONTOUR_OUTPUTS)
                for out,data in zip(destination[start:start+len(CONTOUR_PATH_OUTPUTS)],
                                    section_contours(result,*plane)):
                    out.append(data)

        if self._successive:
            for vertices,edge_pol,cuts,edges in zip(verts_s,edge_pol_s,cut_mats_s,edges_s):
                steps = self._sequence_steps(cuts)
                if self.operation == 'BETWEEN' and self.invert:
                    # Union of two disjoint half-spaces, not their intersection.
                    # Both cuts start from the original mesh and retain its IDs.
                    pieces = []
                    local_metadata = [[] for _ in METADATA_OUTPUTS]
                    with self._prepared_mesh(vertices, edge_pol, edges,
                                             with_edge_provenance) as prepared:
                        for point,normal,threshold,inner,outer in steps:
                            piece = self._bisect(
                                vertices,edge_pol,PlaneCut(point,normal,threshold),
                                prepared=prepared,edges=edges,clear_inner=inner,
                                clear_outer=outer,with_masks=need_masks,
                                with_provenance=with_provenance,
                                with_edge_provenance=with_edge_provenance)
                            pieces.append(piece)
                            append_metadata(piece,local_metadata,
                                            (point,normal,threshold) if with_contours else None)
                    if self.remove_empty and not any(len(p.vertices) for p in pieces):
                        continue
                    offset = len(pieces[0].vertices)
                    result = BisectResult(
                        np.concatenate([np.asarray(p.vertices, dtype=np.float64).reshape(-1, 3)
                                        for p in pieces]),
                        np.concatenate((np.asarray(pieces[0].edges, dtype=np.int64).reshape(-1, 2),
                                        np.asarray(pieces[1].edges, dtype=np.int64).reshape(-1, 2)+offset)),
                        pieces[0].faces + [[i+offset for i in f] for f in pieces[1].faces])
                    if with_metadata:
                        for out,data in zip(metadata_out,local_metadata):
                            out.append([item for group in data for item in group])
                else:
                    result = self._cut_sequence(vertices,edge_pol,steps,edges,
                                                need_masks,with_provenance,with_edge_provenance)
                    if self.remove_empty and not len(result.vertices):
                        continue
                    append_metadata(result,metadata_out,steps[-1][:3] if with_contours else None)
                v,e,f = self._output(result)
                verts_out.append(v)
                edges_out.append(e)
                polys_out.append(f)
        elif self._per_object:
            for vertices, edge_pol, mat, edges in zip(verts_s, edge_pol_s, cut_mats_s, edges_s):
                for result in self._cut_results(
                        vertices, edge_pol, mat, with_masks=need_masks,
                        with_provenance=with_provenance, edges=edges,
                        with_edge_provenance=with_edge_provenance):
                    if self.remove_empty and not len(result.vertices):
                        continue
                    v, e, f = self._output(result)
                    verts_out.append(v)
                    edges_out.append(e)
                    polys_out.append(f)
                    append_metadata(result, metadata_out,
                                    self._plane_components(mat) if with_contours else None)
        else:
            for vertices, edge_pol, cut_mats, edges in zip(verts_s, edge_pol_s, cut_mats_s, edges_s):
                vs, es, ps = [], [], []
                local_metadata = [[] for _ in METADATA_OUTPUTS] if with_metadata else None
                if not hasattr(cut_mats, '__len__'):
                    cut_mats = list(cut_mats)
                with self._prepared_mesh(vertices, edge_pol, edges,
                                         with_edge_provenance,
                                         reuse=len(cut_mats) > 1) as prepared:
                    for mat in cut_mats:
                        for result in self._cut_results(
                                vertices, edge_pol, mat, prepared,
                                need_masks, with_provenance, edges=edges,
                                with_edge_provenance=with_edge_provenance):
                            if self.remove_empty and not len(result.vertices):
                                continue
                            if self.correct_output == 'JOIN':
                                v, e, f = self._list_geometry(result)
                            else:
                                v, e, f = self._output(result)
                            if self.correct_output == 'FLAT':
                                verts_out.append(v)
                                edges_out.append(e)
                                polys_out.append(f)
                                append_metadata(result, metadata_out,
                                                self._plane_components(mat) if with_contours else None)
                            else:
                                vs.append(v)
                                es.append(e)
                                ps.append(f)
                                append_metadata(result, local_metadata,
                                                self._plane_components(mat) if with_contours else None)
                if self.correct_output == 'NONE':
                    verts_out.append(vs)
                    edges_out.append(es)
                    polys_out.append(ps)
                    if with_metadata:
                        for out, data in zip(metadata_out, local_metadata):
                            out.append(data)
                elif self.correct_output == 'JOIN' and vs:
                    joined = mesh_join(vs, es, ps)
                    verts_out.extend(np.asarray(v, dtype=np.float64) if self.out_np[0] else v
                                     for v in joined[0])
                    edges_out.extend(np.asarray(e, dtype=np.int64).reshape(-1, 2)
                                     if self.out_np[1] else e for e in joined[1])
                    polys_out.extend(joined[2])
                    if with_metadata:
                        for out, data in zip(metadata_out, local_metadata):
                            out.append([item for group in data for item in group])
        if with_contours:
            # Each contour keeps its own vertices and local indices.
            # Flatten removes only the grouping by input/cut result.
            from sverchok.utils.mesh.mesh_bisect_contours import contour_output_geometry
            start = len(METADATA_OUTPUTS) - len(CONTOUR_OUTPUTS)
            xyz, planar, closed = metadata_out[start:start+len(CONTOUR_PATH_OUTPUTS)]
            outputs = [[] for _ in CONTOUR_OUTPUTS]

            def format_paths(groups, destination):
                for out, data in zip(destination, contour_output_geometry(
                        *groups, fill=self.fill)):
                    if self.flatten_contours:
                        out.extend(data)
                    else:
                        out.append(data)

            if not self._successive and not self._per_object and self.correct_output == 'NONE':
                for grouped in zip(xyz, planar, closed):
                    local = outputs if self.flatten_contours else [[] for _ in CONTOUR_OUTPUTS]
                    for paths in zip(*grouped):
                        format_paths(paths, local)
                    if not self.flatten_contours:
                        for out, data in zip(outputs, local):
                            out.append(data)
            else:
                for paths in zip(xyz, planar, closed):
                    format_paths(paths, outputs)
            metadata_out[start:] = outputs
        if not self.fill:
            # Clear even a previously linked polygon output while Fill is off.
            metadata_out[-1] = []
        return (verts_out, edges_out, polys_out, *metadata_out)


def register():
    bpy.utils.register_class(SvBisectOperationMenu)
    bpy.utils.register_class(SvBisectNodeMK2)


def unregister():
    bpy.utils.unregister_class(SvBisectNodeMK2)
    bpy.utils.unregister_class(SvBisectOperationMenu)
