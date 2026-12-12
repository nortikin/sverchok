# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

import bpy
from bpy.props import EnumProperty, BoolProperty

from sverchok.node_tree import SverchCustomTreeNode
from sverchok.data_structure import zip_long_repeat, updateNode
from sverchok.utils.nodes_mixins.sockets_config import ModifierNode
from sverchok.utils.mesh.separate_loose_mesh_mk2 import separate_mesh_with_analysis, resolve_backend


class SvSeparateMeshNodeMk2(ModifierNode, SverchCustomTreeNode, bpy.types.Node):
    """Separate Loose mesh parts"""
    bl_idname = 'SvSeparateMeshNodeMk2'
    bl_label = 'Separate Loose Parts'
    bl_icon = 'OUTLINER_OB_EMPTY'
    sv_icon = 'SV_SEPARATE_LOOSE_PARTS'

    backend: EnumProperty(
        name='Backend',
        items=[('PYTHON', 'Python', 'Union/find without optional dependencies'),
               ('NUMPY', 'NumPy', 'Vectorized connected components'),
               ('NUMBA', 'Numba', 'Compiled union/find, Python fallback if unavailable'),
               ('AUTO', 'Auto', 'Python for tiny lists, Numba for large dense vertex-connected meshes, NumPy otherwise')],
        default='NUMPY', update=updateNode)

    numpy_output: BoolProperty(
        name='NumPy Output', description='Output independent NumPy arrays for geometry and indices; ragged polygons remain lists',
        default=False, update=updateNode)

    include_isolated: BoolProperty(
        name='Include Isolated Vertices', description='Keep vertices not referenced by any edge or polygon as singleton parts',
        default=True, update=updateNode)

    group_by_mesh: BoolProperty(
        name='Group by Mesh', description='Keep the parts of each matched input mesh in a separate list',
        default=False, update=updateNode)

    connectivity: EnumProperty(
        name='Connectivity',
        items=[('VERTEX', 'Shared Vertices', 'All elements connected by a common vertex'),
               ('EDGE', 'Shared Edges', 'Faces must share a boundary edge; free wires connect separately')],
        default='VERTEX', update=updateNode)

    def _ensure_sockets(self):
        # The JSON importer recreates sockets from the saved schema. Early
        # migrated examples have only Vertices/Edges and need the remaining
        # static sockets restored before the importer reconnects links.
        geometry = (('SvVerticesSocket', 'Vertices'),
                    ('SvStringsSocket', 'Edges'),
                    ('SvStringsSocket', 'Polygons'))
        analysis = tuple(('SvStringsSocket', name) for name in (
            'Vertex Indices', 'Edge Indices', 'Polygon Indices', 'Mesh Index',
            'Vertex Component ID', 'Part Count'))
        for sockets, schema in ((self.inputs, geometry),
                                (self.outputs, geometry + analysis)):
            for position, (socket_type, name) in enumerate(schema):
                if name not in sockets:
                    sockets.new(socket_type, name)
                current = list(sockets.keys()).index(name)
                if current != position:
                    sockets.move(current, position)

    def sv_init(self, context):
        self._ensure_sockets()

    def load_from_json(self, node_data, import_version):
        self._ensure_sockets()

    def draw_buttons(self, context, layout):
        layout.prop(self, 'connectivity', text='')
        layout.prop(self, 'backend', text='')
        if self.backend not in ('PYTHON', 'AUTO') and resolve_backend(self.backend) != self.backend:
            layout.label(text='Using Python fallback')

    def draw_buttons_ext(self, context, layout):
        layout.prop(self, 'numpy_output')
        layout.prop(self, 'include_isolated')
        layout.prop(self, 'group_by_mesh')

    def process(self):
        linked = tuple(s.is_linked for s in self.outputs)
        if not any(linked):
            return
        vertices = self.inputs['Vertices'].sv_get(deepcopy=False, default=[])
        edges = self.inputs['Edges'].sv_get(deepcopy=False, default=[[]])
        polygons = self.inputs['Polygons'].sv_get(deepcopy=False, default=[[]])
        result = [[] for _ in self.outputs]
        if len(vertices):
            for mesh_index, (v, e, p) in enumerate(zip_long_repeat(
                    vertices, edges if len(edges) else [[]],
                    polygons if len(polygons) else [[]])):
                parts, count, component_ids = separate_mesh_with_analysis(
                    v, e, p, backend=self.backend, outputs=linked[:6],
                    numpy_output=self.numpy_output,
                    include_isolated=self.include_isolated, component_ids=linked[7],
                    connectivity=self.connectivity)
                for out, data, want in zip(result, parts, linked):
                    if want:
                        if self.group_by_mesh:
                            out.append(data)
                        else:
                            out.extend(data)
                if linked[6]:
                    indices = [[mesh_index] for _ in range(count)]
                    if self.group_by_mesh:
                        result[6].append(indices)
                    else:
                        result[6].extend(indices)
                if linked[7]:
                    result[7].append(component_ids)
                if linked[8]:
                    result[8].append([count])
        for socket, data in zip(self.outputs, result):
            if socket.is_linked:
                socket.sv_set(data)


def register():
    bpy.utils.register_class(SvSeparateMeshNodeMk2)


def unregister():
    bpy.utils.unregister_class(SvSeparateMeshNodeMk2)
