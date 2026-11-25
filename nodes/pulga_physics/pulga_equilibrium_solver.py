# SPDX-License-Identifier: GPL3

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from sverchok.data_structure import updateNode, zip_long_repeat
from sverchok.node_tree import SverchCustomTreeNode
from sverchok.utils.pulga_equilibrium import _spring_values_numba, solve_equilibrium


class SvPulgaEquilibriumSolverNode(SverchCustomTreeNode, bpy.types.Node):
    """Find static equilibrium for springs, constant vectors and pins."""
    bl_idname = "SvPulgaEquilibriumSolverNode"
    bl_label = "Pulga Equilibrium Solver"
    bl_icon = "MOD_PHYSICS"

    method: EnumProperty(
        name="Method", items=[
            ("AUTO", "Auto", "Start with NumPy and try Newton if convergence slows"),
            ("NUMPY", "NumPy", "Limited-memory energy minimization"),
            ("SCIPY", "SciPy Newton", "Sparse tangent stiffness with line search"),
        ], default="AUTO", update=updateNode)
    tolerance: FloatProperty(
        name="Force Tolerance", description="Maximum absolute unbalanced force per free axis",
        default=1e-6, min=1e-12, precision=8, update=updateNode)
    max_iterations: IntProperty(
        name="Max Iterations", default=2000, min=1, update=updateNode)
    radius: FloatProperty(name="Radius", default=1., min=0., update=updateNode)
    density: FloatProperty(name="Density", default=1., min=0., update=updateNode)
    use_numba: BoolProperty(
        name="Use Numba", description="Compile spring energy and forces for the selected method",
        default=True, update=updateNode)

    def sv_init(self, context):
        self.width = 220
        self.inputs.new("SvVerticesSocket", "Initial_Pos")
        self.inputs.new("SvPulgaForceSocket", "Forces")
        self.inputs.new("SvStringsSocket", "rads_in").prop_name = "radius"
        self.inputs.new("SvStringsSocket", "Density").prop_name = "density"
        self.outputs.new("SvVerticesSocket", "Vertices")
        self.outputs.new("SvVerticesSocket", "Pins Reactions")
        for name in ("Residual", "Converged", "Iterations", "Status"):
            self.outputs.new("SvStringsSocket", name)

    def sv_draw_buttons(self, context, layout):
        layout.prop(self, "method")
        layout.prop(self, "tolerance")
        layout.prop(self, "max_iterations")

    def sv_draw_buttons_ext(self, context, layout):
        self.sv_draw_buttons(context, layout)
        row = layout.row()
        row.enabled = _spring_values_numba is not None
        row.prop(self, "use_numba")

    def process(self):
        if not self.inputs["Initial_Pos"].is_linked or not any(s.is_linked for s in self.outputs):
            return
        vertices = self.inputs["Initial_Pos"].sv_get(deepcopy=False)
        forces = self.inputs["Forces"].sv_get(default=[[]], deepcopy=False)
        radii = self.inputs["rads_in"].sv_get(deepcopy=False)
        density = self.inputs["Density"].sv_get(deepcopy=False)
        method = self.method
        results = [[] for socket in self.outputs]
        for verts, radius, rho, force_set in zip_long_repeat(vertices, radii, density, forces):
            result = solve_equilibrium(verts, radius, rho, force_set, self.tolerance,
                                       self.max_iterations, method, self.use_numba)
            results[0].append(result.vertices.tolist())
            results[1].append(result.reactions.tolist())
            for output, value in zip(results[2:], result[2:]):
                output.append([value])
        for socket, output in zip(self.outputs, results):
            if socket.is_linked:
                socket.sv_set(output)


def register():
    bpy.utils.register_class(SvPulgaEquilibriumSolverNode)


def unregister():
    bpy.utils.unregister_class(SvPulgaEquilibriumSolverNode)
