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
from bpy.props import BoolProperty, FloatProperty

from sverchok.dependencies import numba
from sverchok.node_tree import SverchCustomTreeNode
from sverchok.data_structure import (zip_long_repeat, updateNode)
from sverchok.utils.pulga_physics_modular_core import SvSpringsForce

class SvPulgaSpringsForceNode(SverchCustomTreeNode, bpy.types.Node):
    """
    Triggers: Flexible coils
    Tooltip: Creates Springs (Flexible coils) from edges index
    """
    bl_idname = 'SvPulgaSpringsForceNode'
    bl_label = 'Pulga Springs Force'
    bl_icon = 'MOD_PHYSICS'
    sv_icon = 'SV_PULGA_SPRINGS_FORCE'

    fixed_len: FloatProperty(
        name='Rest Length', description='Specify spring rest length, 0 to calculate it from initial position',
        default=0.0, update=updateNode)
    stiffness: FloatProperty(
        name='Stiffness', description='Springs stiffness constant',
        default=0.1, precision=4,
        update=updateNode)
    clamp: FloatProperty(
        name='Clamp', description='Limit the springs force, proportional  to rest length. 0 to disable clamping',
        default=0.0, precision=4,
        update=updateNode)

    mass_dependent: BoolProperty(name='mass_dependent', update=updateNode)

    use_numba: BoolProperty(
        name='Use Numba',
        description='Accelerate spring calculations with Numba when available',
        default=True, update=updateNode)

    def sv_draw_buttons_ext(self, context, layout):
        row = layout.row()
        row.enabled = numba is not None and not numba.config.DISABLE_JIT
        row.prop(self, "use_numba")
        if not row.enabled:
            layout.label(text="Numba JIT unavailable", icon='INFO')

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', "Springs")
        self.inputs.new('SvStringsSocket', "Stiffness").prop_name = 'stiffness'
        self.inputs.new('SvStringsSocket', "Length").prop_name = 'fixed_len'
        self.inputs.new('SvStringsSocket', "Clamp").prop_name = 'clamp'

        self.outputs.new('SvPulgaForceSocket', "Force")

    def process(self):

        if not any(s.is_linked for s in self.outputs):
            return
        springs_in = self.inputs["Springs"].sv_get(deepcopy=False)
        stiffness_in = self.inputs["Stiffness"].sv_get(deepcopy=False)
        lengths_in = self.inputs["Length"].sv_get(deepcopy=False)
        clamp_in = self.inputs["Clamp"].sv_get(deepcopy=False)
        forces_out = []
        use_fix_len = self.inputs["Length"].is_linked
        for force_params in zip_long_repeat(springs_in, stiffness_in, lengths_in, clamp_in):

            forces_out.append(SvSpringsForce(*force_params, use_fix_len, use_numba=self.use_numba))
        self.outputs[0].sv_set([forces_out])




def register():
    bpy.utils.register_class(SvPulgaSpringsForceNode)


def unregister():
    bpy.utils.unregister_class(SvPulgaSpringsForceNode)
