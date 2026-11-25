# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the Pulga JSON examples inside Blender with Sverchok enabled.

Run from Blender's text editor or with --python. No scene, workspace, render
or preference settings are changed. Meshes are created by the example viewers.
"""
import json
from pathlib import Path

import bpy
import sverchok
from sverchok.utils.sv_json_export import JSONExporter
from sverchok.core.update_system import UpdateTree

DESTINATION = Path(sverchok.__file__).resolve().parent / 'json_examples' / 'pulga physics'


def option(node, property_name, label):
    items = node.bl_rna.properties[property_name].enum_items
    setattr(node, property_name, next(i.identifier for i in items if label in (i.name, i.identifier)))


class Example:
    def __init__(self, name):
        self.tree = bpy.data.node_groups.new(name, 'SverchCustomTreeType')
        self.tree.sv_process = False

    def frame(self, label, location):
        frame = self.tree.nodes.new('NodeFrame')
        frame.label = label
        frame.location = location
        frame.use_custom_color = True
        frame.color = (.12, .19, .23)
        frame.label_size = 22
        return frame

    def node(self, kind, frame, location, **properties):
        node = self.tree.nodes.new(kind)
        node.parent = frame
        node.location = location
        node.width = 210
        for key, value in properties.items():
            setattr(node, key, value)
        return node

    def link(self, source, target, output=0, input=0):
        self.tree.links.new(source.outputs[output], target.inputs[input])

    def formula(self, expression, frame, location, vectors=False, variable=None):
        node = self.node('SvFormulaNodeMk5', frame, location, formula1=expression)
        if vectors:
            option(node, 'output_type', 'Vector')
        if variable:
            option(node, 'wrapping', '-1')
            self.link(variable, node, input='n')
        return node

    def join(self, nodes, frame, location, level):
        node = self.node('ListJoinNode', frame, location, JoinLevel=level)
        for source in nodes:
            self.link(source, node, input=len(node.inputs)-1)
            node.sv_update()
        return node

    def finish(self, vertices, edges, forces, solver_frame, view_frame, dynamic=False):
        joined = self.join(forces, solver_frame, (0, 0), 2)
        solver = self.node('SvPulgaPhysicsSolverNode' if dynamic else 'SvPulgaEquilibriumSolverNode',
                           solver_frame, (260, 0))
        if dynamic:
            solver.iterations = 35
            solver.rads_in = .15
            solver.max_vel = .1
        else:
            solver.tolerance = 1e-6
            solver.max_iterations = 3000
        self.link(vertices, solver, input='Initial_Pos')
        self.link(joined, solver, input='Forces')
        viewer = self.node('SvMeshViewer', view_frame, (0, 0), show_wireframe=True,
                           object_color=(.08, .55, .8, 1.), hide=True)
        self.link(solver, viewer, 'Vertices', 'vertices')
        self.link(edges, viewer, input='edges')
        names = ('Rads', 'Velocity') if dynamic else ('Residual', 'Converged', 'Iterations', 'Status')
        # A single Stethoscope shows the diagnostics in this documented order.
        diagnostic = self.node('ListJoinNode', view_frame, (0, -100), JoinLevel=1)
        for name in names:
            self.link(solver, diagnostic, name, len(diagnostic.inputs)-1)
            diagnostic.sv_update()
        scope = self.node('SvStethoscopeNodeMK2', view_frame, (0, -400), rounding=8, compact=True)
        self.link(diagnostic, scope)
        self.tree.sv_process = True
        self.tree.force_update()
        list(UpdateTree.main_update(self.tree))
        if not dynamic:
            assert solver.outputs['Converged'].sv_get() == [[True]], self.diagnostics(solver)
        return solver

    @staticmethod
    def diagnostics(solver):
        return {s.name: s.sv_get() for s in solver.outputs if s.is_linked and s.name != 'Vertices'}

    def export(self, filename):
        DESTINATION.mkdir(parents=True, exist_ok=True)
        for frame, location in zip((n for n in self.tree.nodes if n.type == 'FRAME'),
                                   ((0, 0), (620, 0), (0, -780), (620, -780))):
            frame.location = location
        structure = JSONExporter.get_tree_structure(self.tree)
        (DESTINATION / filename).write_text(json.dumps(structure, indent=2) + '\n')
        return self.tree


def build_examples():
    trees = []
    ex = Example('Pulga - analytic spring')
    geometry = ex.frame('01 Geometry | L0=1, k=10', (-1000, 350))
    forces = ex.frame('02 Forces | free load +2 X', (-500, 350))
    solving = ex.frame('03 Equilibrium | x=1.2, Rx=-2', (50, 350))
    viewing = ex.frame('04 Residual / flag / steps / status', (720, 350))
    vertices = ex.formula('[(0.,0.,0.), (1.,0.,0.)]', geometry, (0, 0), True)
    edges = ex.formula('[(0,1)]', geometry, (0, -200))
    pins = ex.formula('[0]', geometry, (0, -380))
    load = ex.formula('[(0.,0.,0.), (2.,0.,0.)]', geometry, (0, -560), True)
    spring = ex.node('SvPulgaSpringsForceNode', forces, (0, 0), stiffness=10., fixed_len=1.)
    ex.link(edges, spring, input='Springs')
    vector = ex.node('SvPulgaVectorForceNodeMk2', forces, (0, -260))
    ex.link(load, vector, input='Force')
    pin = ex.node('SvPulgaPinForceNode', forces, (0, -470))
    ex.link(pins, pin, input='Pins')
    solver = ex.finish(vertices, edges, [spring, vector, pin], solving, viewing)
    reaction = ex.node('SvStethoscopeNodeMK2', solving, (260, -460), rounding=8)
    ex.link(solver, reaction, 'Pins Reactions')
    ex.tree.force_update()
    list(UpdateTree.main_update(ex.tree))
    trees.append(ex.export('01 analytic spring.json'))

    for kind, filename in (('chain', '02 hanging chain.json'),
                            ('net', '03 four corner net.json'),
                            ('goals', '04 pin goals grid.json')):
        ex = Example('Pulga - ' + kind)
        geometry = ex.frame('01 Geometry | n = resolution', (-1100, 350))
        forces = ex.frame('02 Springs, gravity, supports', (-490, 350))
        solving = ex.frame('03 Equilibrium | tolerance 1e-6', (60, 350))
        viewing = ex.frame('04 Residual / flag / steps / status', (730, 350))
        resolution = ex.node('SvNumberNode', geometry, (0, 0))
        option(resolution, 'selected_mode', 'int')
        resolution.int_ = 13 if kind == 'chain' else 7
        if kind == 'chain':
            vertices = ex.formula('[(8.*i/(n-1)-4.,0.,0.) for i in np.arange(n)]', geometry, (0, -180), True, resolution)
            edges = ex.formula('[(i,i+1) for i in np.arange(n-1)]', geometry, (0, -380), variable=resolution)
            pins = ex.formula('[0,n-1]', geometry, (0, -580), variable=resolution)
        else:
            vertices = ex.node('SvPlaneNodeMk3', geometry, (0, -180), center=True, sizex=8., sizey=8.)
            ex.link(resolution, vertices, input='Num X')
            ex.link(resolution, vertices, input='Num Y')
            edges = vertices
            pins = ex.formula('[0,n-1,n*(n-1),n*n-1]', geometry, (260, -180), variable=resolution)
        spring = ex.node('SvPulgaSpringsForceNode', forces, (0, 0), stiffness=15.)
        ex.link(edges, spring, 'Edges' if kind != 'chain' else 0, 'Springs')
        vector = ex.node('SvPulgaVectorForceNodeMk2', forces, (0, -260), force=(0., 0., -1.),
                         magnitude=.12, mass_proportional=False)
        pin = ex.node('SvPulgaPinForceNode', forces, (0, -480))
        ex.link(pins, pin, input='Pins')
        if kind == 'goals':
            goals = ex.formula('[(-4.,-4.,0.),(4.,-4.,1.5),(-4.,4.,1.5),(4.,4.,0.)]', geometry, (260, -420), True)
            ex.link(goals, pin, input='Pins Goal')
        # Plane has multiple outputs; use a reroute with the normal native socket type.
        if kind != 'chain':
            edge_route = ex.node('NodeReroute', geometry, (490, -400))
            ex.link(edges, edge_route, 'Edges')
            edges = edge_route
        ex.finish(vertices, edges, [spring, vector, pin], solving, viewing)
        trees.append(ex.export(filename))

    ex = Example('Pulga - variable mass')
    geometry = ex.frame('01 Two particles | densities 1 and 4', (-1000, 350))
    forces = ex.frame('02 Grow radius before applying a fixed load', (-500, 350))
    solving = ex.frame('03 Dynamic solver | 35 steps, no accumulation', (40, 350))
    viewing = ex.frame('04 Result | current radii, velocities', (720, 350))
    vertices = ex.formula('[(-1.,0.,0.),(1.,0.,0.)]', geometry, (0, 0), True)
    edges = ex.formula('[(0,1)]', geometry, (0, -200))
    density = ex.formula('[1.,4.]', geometry, (0, -390))
    fit = ex.node('SvPulgaFitForceNodeMk2', forces, (0, 0), force=.01, min_rad=.1, max_rad=.5)
    option(fit, 'algorithm', 'Brute Force')
    vector = ex.node('SvPulgaVectorForceNodeMk2', forces, (0, -260), force=(0., 0., -1.),
                     magnitude=.00002, mass_proportional=False)
    solver = ex.finish(vertices, edges, [fit, vector], solving, viewing, True)
    ex.link(density, solver, input='Density')
    ex.tree.force_update()
    list(UpdateTree.main_update(ex.tree))
    trees.append(ex.export('05 variable mass dynamics.json'))
    return trees


if __name__ == '__main__':
    for tree in build_examples():
        print('Created', tree.name)
