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

import os
from math import cos, sin, pi

import bpy
import blf
import gpu
from bpy.props import FloatProperty, BoolProperty, IntProperty
from bpy.types import SpaceNodeEditor
from gpu_extras.batch import batch_for_shader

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

    show_value_badge: BoolProperty(
        default=True, name="Show Value Above Node",
        description="Show the number this node outputs above the node, when its input is not linked"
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
        layout.prop(self, "show_value_badge")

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


# ---- value badge: the output value drawn just above each Number node ----
# One draw handler serves every Number node in the tree being shown, so nothing
# needs adding or removing per node (no stray badges after delete, copy or undo).

BADGE_GAP = 4         # between badge and node top, in node editor units
BADGE_PAD_X = 6
BADGE_PAD_Y = 4
BADGE_RADIUS = 4
BADGE_ACCENT = 3      # width of the coloured edge on the left
BADGE_TEXT_SIZE = 11
BADGE_BACKGROUND = (0.08, 0.08, 0.08, 0.88)
BADGE_TEXT_COLOR = (1.0, 1.0, 1.0, 1.0)

_badge_handle = None
_badge_font_id = None


def format_badge_value(value):
    """7 significant digits; very small or large floats switch to e-notation"""
    if isinstance(value, int):
        return str(value)
    return f"{value:.7g}"


def badge_font():
    """Blender's bundled monospace font, or the default font if it can't be found"""
    global _badge_font_id
    if _badge_font_id is None:
        _badge_font_id = 0
        fonts_dir = bpy.utils.system_resource('DATAFILES', path='fonts')
        for name in ('DejaVuSansMono.woff2', 'DejaVuSansMono.ttf', 'bmonofont-i18n.ttf'):
            path = os.path.join(fonts_dir, name)
            if os.path.exists(path):
                font_id = blf.load(path)
                if font_id != -1:
                    _badge_font_id = font_id
                    break
    return _badge_font_id


def rounded_rect_triangles(x0, y0, x1, y1, radii, segments=4):
    """triangles filling a rectangle with rounded corners;
    radii are for the corners (bottom left, bottom right, top right, top left)"""
    corners = [(x0, y0, pi), (x1, y0, 1.5 * pi), (x1, y1, 0.0), (x0, y1, 0.5 * pi)]
    signs = [(1, 1), (-1, 1), (-1, -1), (1, -1)]
    outline = []
    for (cx, cy, start), (sx, sy), r in zip(corners, signs, radii):
        if r <= 0:
            outline.append((cx, cy))
            continue
        ox, oy = cx + sx * r, cy + sy * r
        for i in range(segments + 1):
            angle = start + (pi / 2) * i / segments
            outline.append((ox + r * cos(angle), oy + r * sin(angle)))
    center = ((x0 + x1) / 2, (y0 + y1) / 2)
    tris = []
    for a, b in zip(outline, outline[1:] + outline[:1]):
        tris.extend((center, a, b))
    return tris


def draw_badge(x, y, text, accent_color, scale=1.0):
    """draw the badge with its bottom left corner at x, y"""
    font_id = badge_font()
    blf.size(font_id, BADGE_TEXT_SIZE * scale)
    text_width, _ = blf.dimensions(font_id, text)
    _, digit_height = blf.dimensions(font_id, "0")

    pad_x, pad_y = BADGE_PAD_X * scale, BADGE_PAD_Y * scale
    accent, radius = BADGE_ACCENT * scale, BADGE_RADIUS * scale
    width = accent + pad_x + text_width + pad_x
    height = pad_y + digit_height + pad_y

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    # the accent sits underneath; the dark body covers all of it but a thin edge on the left
    for (x0, radii), color in [
            ((x, (radius, radius, radius, radius)), accent_color),
            ((x + accent, (0, radius, radius, 0)), BADGE_BACKGROUND)]:
        tris = rounded_rect_triangles(x0, y, x + width, y + height, radii)
        batch = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", color)
        batch.draw(shader)

    blf.position(font_id, x + accent + pad_x, y + pad_y, 0)
    blf.color(font_id, *BADGE_TEXT_COLOR)
    blf.draw(font_id, text)
    gpu.state.blend_set('NONE')


def draw_value_badges():
    """node editor draw handler: a badge above every Number node that shows one"""
    space = bpy.context.space_data
    tree = space.edit_tree
    if tree is None or tree.bl_idname not in {'SverchCustomTreeType', 'SvGroupTree'}:
        return

    ui_scale = bpy.context.preferences.system.ui_scale
    accent_color = bpy.context.preferences.themes[0].user_interface.wcol_radio.inner_sel[:]
    for node in tree.nodes:
        if node.bl_idname != SvNumberNode.bl_idname:
            continue
        # a collapsed node already shows its value in its label
        if not node.show_value_badge or node.hide or node.inputs[0].is_linked:
            continue
        x, y = node.absolute_location
        x, y = x * ui_scale, y * ui_scale + BADGE_GAP * ui_scale
        draw_badge(x, y, format_badge_value(node.get_value()), accent_color, ui_scale)


def register():
    global _badge_handle
    bpy.utils.register_class(SvNumberNode)
    _badge_handle = SpaceNodeEditor.draw_handler_add(draw_value_badges, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _badge_handle, _badge_font_id
    if _badge_handle is not None:
        SpaceNodeEditor.draw_handler_remove(_badge_handle, 'WINDOW')
        _badge_handle = None
    _badge_font_id = None
    bpy.utils.unregister_class(SvNumberNode)

