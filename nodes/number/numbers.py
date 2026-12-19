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
from bpy.props import FloatProperty, BoolProperty, IntProperty

from sverchok.node_tree import SverchCustomTreeNode
from sverchok.data_structure import updateNode
from sverchok.settings import get_param
from sverchok.utils.nodes_mixins.draft_mode import DraftMode
from sverchok.utils.nodes_mixins.show_3d_properties import Show3DProperties


def uget(self, origin):
    return self[origin]

def uset(self, value, origin, min_prop, max_prop):
    MAX = getattr(self, max_prop)
    MIN = getattr(self, min_prop)

    # rudimentary min max flipping
    MAX, MIN = (MAX, MIN) if MAX >= MIN else (MIN, MAX)

    if MIN <= value <= MAX:
        self[origin] = value
    elif value > MAX:
        self[origin] = MAX
    else:
        self[origin] = MIN
    return None

# if you are preparing new MK node version, please:
# change nodes/logic/evolver - GENE_NODES by adding new bl_idname
class SvNumberNode(Show3DProperties, DraftMode, SverchCustomTreeNode, bpy.types.Node):
    ''' Integer / Float input value. [default]
    mode: [float] / int
    limits float: min / max [-500/+500]
    limits int: min / max [-1024/+1024]
    a float: [0.] - input value
    '''
    bl_idname = 'SvNumberNode'
    bl_label = 'A Number'
    bl_icon = 'DOT'

    def wrapped_update(self, context):
        kind = self.selected_mode
        prop_name = kind + '_'
        socket = self.inputs[0].replace_socket('SvStringsSocket', kind.title())
        socket.prop_name = prop_name
        socket.custom_draw = 'value_custom_draw'
        self.outputs[0].replace_socket('SvStringsSocket', kind.title()).custom_draw = 'mode_custom_draw'
        updateNode(self, context)

    int_: IntProperty(
        default=0, name="an int", update=updateNode,
        description = "Integer value",
        get=lambda s: uget(s, 'int_'),
        set=lambda s, val: uset(s, val, 'int_', 'int_min', 'int_max')
    ) # type: ignore
    int_draft_ : IntProperty(
        default=0, name="[D] an int", update=updateNode,
        description = "Integer value (draft mode)",
        get=lambda s: uget(s, 'int_draft_'),
        set=lambda s, val: uset(s, val, 'int_draft_', 'int_min', 'int_max')
    ) # type: ignore
    int_min: IntProperty(
        default=-1024,
        description='minimum'
    ) # type: ignore
    int_max: IntProperty(
        default=1024,
        description='maximum'
    ) # type: ignore

    float_: FloatProperty(
        default=0.0, name="a float", update=updateNode,
        description = "Floating-point value",
        get=lambda s: uget(s, 'float_'),
        set=lambda s, val: uset(s, val, 'float_', 'float_min', 'float_max')
    ) # type: ignore
    float_draft_: FloatProperty(
        default=0.0, name="[D] a float",
        description = "Floating-point value (draft mode)",
        update=updateNode,
        get=lambda s: uget(s, 'float_draft_'),
        set=lambda s, val: uset(s, val, 'float_draft_', 'float_min', 'float_max')) # type: ignore
    float_min: FloatProperty(
        default=-500.0, description='minimum'
    ) # type: ignore
    float_max: FloatProperty(
        default=500.0,
        description='maximum'
    ) # type: ignore

    mode_options = [(k, k, '', i) for i, k in enumerate(["float", "int"])]

    selected_mode: bpy.props.EnumProperty(
        items=mode_options,
        default="float",
        update=wrapped_update
    ) # type: ignore

    show_limits: BoolProperty(
        default=False,
        description = "Show range of value"
    ) # type: ignore

    scientific: BoolProperty(
        default=False, name="Scientific", update=updateNode,
        description="Multiply the value by 10^exponent"
    ) # type: ignore
    exponent: IntProperty(
        default=0, name="exponent", min=-8, max=8, update=updateNode,
        description="Power of ten the value is multiplied by"
    ) # type: ignore

    draft_properties_mapping = dict(float_ = 'float_draft_', int_ = 'int_draft_')

    def sv_init(self, context):
        self['float_'] = 0.0
        self['int_'] = 0
        self['float_draft_'] = 0.0
        self['int_draft_'] = 0
        socket = self.inputs.new('SvStringsSocket', "Float")
        socket.prop_name = 'float_'
        socket.custom_draw = 'value_custom_draw'
        self.outputs.new('SvStringsSocket', "Float").custom_draw = 'mode_custom_draw'

    def mode_custom_draw(self, socket, context, layout):
        c1 = layout.column()
        r1 = c1.row(align=True)
        r1.prop(self, 'selected_mode', expand=True)
        # a narrow toggle, about as wide as the settings icon, so float/int keep their room
        e_toggle = r1.row(align=True)
        e_toggle.ui_units_x = 1.2
        e_toggle.prop(self, 'scientific', text='E', toggle=True)
        r1.prop(self, 'show_limits', icon='SETTINGS', text='')
        if self.scientific and not self.inputs[0].custom_draw:
            # nodes made before the value row had its own draw: show the exponent here instead
            c1.prop(self, 'exponent', text='E')
        if self.show_limits:
            c2 = c1.row().column(align=True)
            kind = self.selected_mode
            c2.prop(self, kind + '_min', text='min')
            c2.prop(self, kind + '_max', text='max')

    def value_custom_draw(self, socket, context, layout):
        """the value slider, with the exponent beside it in scientific mode"""
        if socket.is_linked:
            layout.label(text=f"{socket.label or socket.name}. {socket.objects_number or ''}")
            return
        row = layout.row(align=True)
        if get_param('show_input_menus', 'QUICKLINK') == 'ALL':
            socket.draw_link_input_menu(context, row, self)
        # no "Float"/"Int" text on the slider, the mode buttons above already say which
        if self.scientific:
            # the exponent takes a share of the row, so it stays readable when the node is narrow;
            # no "E" text in it, the E toggle above already says what it is
            split = row.split(factor=0.62, align=True)
            split.prop(self, socket.get_prop_name(), text=socket.label or "")
            split.prop(self, 'exponent', text="")
        else:
            row.prop(self, socket.get_prop_name(), text=socket.label or "")

    def get_prop_name(self):
        if self.id_data.sv_draft:
            if self.selected_mode == 'float':
                prop_name = 'float_draft_'
            else:
                prop_name = 'int_draft_'
        else:
            if self.selected_mode == 'float':
                prop_name = 'float_'
            else:
                prop_name = 'int_'
        return prop_name

    def get_value(self):
        value = getattr(self, self.get_prop_name())
        if self.scientific:
            # int * 10**(positive int) stays int; a negative exponent gives a float.
            # Divide for negative exponents: 7 / 10 is 0.7, where 7 * 10**-1 is 0.7000000000000001
            if self.exponent >= 0:
                value = value * 10 ** self.exponent
            else:
                value = value / 10 ** -self.exponent
        return value
    
    def draw_buttons(self, context, layout):
        #layout.label(text="1234")
        pass
    
    def draw_buttons_ext(self, context, layout):
        layout.prop(self, "draw_3dpanel", icon="PLUGIN")

        c1 = layout.column()
        r1 = c1.row(align=True)
        r1.prop(self, 'selected_mode', expand=True)
        #r1.prop(self, 'show_limits', icon='SETTINGS', text='')
        #if self.show_limits:
        c2 = c1.row().column(align=True)
        kind = self.selected_mode
        c2.prop(self, kind + '_min', text='min')
        c2.prop(self, kind + '_max', text='max')

    def draw_buttons_3dpanel(self, layout):
        row = layout.row(align=True)
        prop_name = self.get_prop_name()
        row.prop(self, prop_name,
                 text=self.label if self.label else self.name)
        if self.scientific:
            row.prop(self, 'exponent', text='E')
        colo = row.row(align=True)
        colo.scale_x = 0.8
        if self.show_limits:
            colo.prop(self, self.selected_mode + '_min', text='', slider=True, emboss=False)
            colo.prop(self, self.selected_mode + '_max', text='', slider=True, emboss=False)
        colo.prop(self, 'show_limits', icon='SETTINGS', text='')

    def draw_label(self):
        prop_name = self.get_prop_name()
        kind = self.selected_mode

        if self.hide:
            if not self.inputs[0].links:
                value = self.get_value()
                if self.scientific:
                    label = f"{kind.title()}: {getattr(self, prop_name)}E{self.exponent}"
                elif kind == 'float':
                    label = f"Float: {value:.3f}"
                else:
                    label = f"Int: {value}"
            else:
                label = kind.title()
        else:
            label = self.label or self.name

        if self.id_data.sv_draft:
            label = f"[D] {label}"

        return label


    def process(self):

        if not self.inputs[0].is_linked:
            self.outputs[0].sv_set([[self.get_value()]])
        else:
            # found_data = self.inputs[0].sv_get()

            # if found data contains ints, but the mode is float then auto cast..
            # same for float to int.

            self.outputs[0].sv_set(self.inputs[0].sv_get())

    def does_support_draft_mode(self):
        return True


def register():
    bpy.utils.register_class(SvNumberNode)


def unregister():
    bpy.utils.unregister_class(SvNumberNode)

