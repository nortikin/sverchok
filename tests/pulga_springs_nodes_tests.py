# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

from sverchok import old_nodes
import sverchok
from sverchok.core.update_system import UpdateTree
from sverchok.nodes.pulga_physics import pulga_physics_solver
from sverchok.utils.sv_json_export import JSONExporter
from sverchok.utils.sv_json_import import JSONImporter


class PulgaSpringsNodeTests(unittest.TestCase):
    def setUp(self):
        self.tree = bpy.data.node_groups.new('Pulga regression', 'SverchCustomTreeType')
        self.tree.sv_process = False

    def tearDown(self):
        bpy.data.node_groups.remove(self.tree)

    def test_registration_controls_and_round_trip(self):
        for node_type in ('SvPulgaSpringsForceNode', 'SvPulgaPhysicsSolverNode',
                          'SvPulgaEquilibriumSolverNode', 'SvPulgaVectorForceNodeMk2',
                          'SvPulgaFitForceNodeMk2', 'SvPulgaPinForceNode'):
            self.tree.nodes.new(node_type)
        equilibrium = next(n for n in self.tree.nodes if n.bl_idname == 'SvPulgaEquilibriumSolverNode')
        equilibrium.tolerance = 0
        self.assertGreater(equilibrium.tolerance, 0)
        self.assertTrue(equilibrium.use_numba)
        self.assertEqual([s.name for s in equilibrium.outputs],
                         ['Vertices', 'Pins Reactions', 'Residual', 'Converged', 'Iterations', 'Status'])
        structure = JSONExporter.get_tree_structure(self.tree)
        self.tree.nodes.clear()
        importer = JSONImporter(structure)
        importer.import_into_tree(self.tree)
        self.assertFalse(importer.has_fails, importer.fail_massage)
        self.assertEqual(len(self.tree.nodes), 6)

    def test_real_replacement_operator_preserves_properties_and_connections(self):
        area = bpy.context.screen.areas[0]
        original_type = area.type
        try:
            area.type = 'NODE_EDITOR'
            area.spaces.active.tree_type = 'SverchCustomTreeType'
            area.spaces.active.node_tree = self.tree
            region = next(r for r in area.regions if r.type == 'WINDOW')
            for kind in ('Vector', 'Fit'):
                with self.subTest(kind=kind):
                    old_id = 'SvPulga' + kind + 'ForceNode'
                    new_id = old_id + 'Mk2'
                    old_nodes.register_old(old_id)
                    old = self.tree.nodes.new(old_id)
                    old.label = 'Saved label'
                    old.location = (40, 70)
                    old.force = (1., 2., 3.) if kind == 'Vector' else .23
                    if kind == 'Vector':
                        old.magnitude = .31
                        old.mass_proportional = True
                    else:
                        old.mode = 'Percent'
                        old.algorithm = 'Brute_Force'
                        old.min_rad = .2
                        old.max_rad = 2.5
                    source = self.tree.nodes.new('SvNumberNode')
                    sink = self.tree.nodes.new('SvPulgaPhysicsSolverNode')
                    self.tree.links.new(source.outputs[0], old.inputs[1 if kind == 'Vector' else 0])
                    self.tree.links.new(old.outputs[0], sink.inputs['Forces'])
                    with bpy.context.temp_override(area=area, region=region):
                        result = bpy.ops.node.sv_replace_node(old_node_name=old.name, new_bl_idname=new_id)
                    self.assertEqual(result, {'FINISHED'})
                    new = self.tree.nodes.active
                    self.assertEqual(new.bl_idname, new_id)
                    self.assertEqual(new.label, 'Saved label')
                    self.assertAlmostEqual(new.location.x, 40)
                    self.assertTrue(new.outputs[0].is_linked)
                    self.assertTrue(new.inputs[1 if kind == 'Vector' else 0].is_linked)
                    if kind == 'Vector':
                        self.assertTrue(new.mass_proportional)
                        self.assertAlmostEqual(new.magnitude, .31)
                        self.assertEqual(tuple(new.force), (1., 2., 3.))
                    else:
                        self.assertEqual(new.mode, 'Percent')
                        self.assertEqual(new.algorithm, 'Brute_Force')
                        self.assertAlmostEqual(new.force, .23)
                        self.assertAlmostEqual(new.min_rad, .2)
                        self.assertAlmostEqual(new.max_rad, 2.5)
                    self.tree.nodes.clear()
        finally:
            area.type = original_type

    def test_fit_node_matches_objects_instead_of_truncating(self):
        node = self.tree.nodes.new('SvPulgaFitForceNodeMk2')
        source = self.tree.nodes.new('SvNumberNode')
        sink = self.tree.nodes.new('SvPulgaPhysicsSolverNode')
        self.tree.links.new(source.outputs[0], node.inputs['Magnitude'])
        self.tree.links.new(node.outputs[0], sink.inputs['Forces'])
        node.inputs['Magnitude'].sv_set([[.1], [.2], [.3]])
        node.process()
        self.assertEqual(len(node.outputs[0].sv_get()[0]), 3)

    def _load_example(self, path):
        self.assertTrue(path.is_file(), str(path))
        self.tree.nodes.clear()
        importer = JSONImporter.init_from_path(str(path))
        importer.import_into_tree(self.tree)
        self.assertFalse(importer.has_fails, importer.fail_massage)
        self.assertFalse(any(old_nodes.is_old(n) for n in self.tree.nodes))
        UpdateTree.reset_tree(self.tree)
        solve = pulga_physics_solver.pulga_system_init

        def short_simulation(parameters, gates, outputs, cache):
            # Check dynamic examples without running thousands of Python-only
            # obstacle queries in every dependency configuration. Equilibrium
            # keeps its saved iteration limit and convergence checks.
            parameters = list(parameters)
            parameters[1] = np.minimum(parameters[1], 32).tolist()
            return solve(parameters, gates, outputs, cache)

        with patch.object(pulga_physics_solver, 'pulga_system_init', short_simulation):
            list(UpdateTree.main_update(self.tree))
        self.assertFalse([(n.name, n.get('US_error')) for n in self.tree.nodes if n.get('US_error')])

    def test_examples_import_and_evaluate(self):
        folder = Path(sverchok.__file__).resolve().parent / 'json_examples' / 'Pulga physics'
        examples = sorted(folder.glob('*.json'))
        self.assertTrue(examples, 'No Pulga physics examples found')
        for path in examples:
            with self.subTest(example=path.name):
                self._load_example(path)
                solvers = [n for n in self.tree.nodes if n.bl_idname in (
                    'SvPulgaEquilibriumSolverNode', 'SvPulgaPhysicsSolverNode')]
                self.assertTrue(solvers, 'Example has no Pulga solver')
                for solver in solvers:
                    vertices = solver.outputs['Vertices'].sv_get()
                    self.assertTrue(len(vertices), 'Solver returned no objects')
                    # Dynamic examples can return multiple recorded states.
                    for obj in vertices:
                        coords = np.asarray(obj, dtype=float)
                        self.assertEqual(coords.ndim, 2)
                        self.assertEqual(coords.shape[1], 3)
                        self.assertGreater(len(coords), 0)
                        self.assertTrue(np.isfinite(coords).all())
                    if solver.bl_idname == 'SvPulgaEquilibriumSolverNode':
                        self.assertEqual(solver.outputs['Converged'].sv_get(), [[True]])
                        self.assertLessEqual(solver.outputs['Residual'].sv_get()[0][0], solver.tolerance)

    def test_examples_vertex_counts_and_change_resolution(self):
        folder = Path(sverchok.__file__).resolve().parent / 'json_examples' / 'Pulga physics'
        expected_count = {
            '01 hanging chain.json': 13,
            '02 four corner net.json': 100,
            '03 pin goals grid.json': 144,
            '04 Arranging circles in a circle.json': 100,
        }
        for name, count in expected_count.items():
            with self.subTest(example=name):
                path = folder / name
                self._load_example(path)
                solver = next(n for n in self.tree.nodes if n.bl_idname in (
                    'SvPulgaEquilibriumSolverNode', 'SvPulgaPhysicsSolverNode'))
                self.assertEqual(len(solver.outputs['Vertices'].sv_get()[0]), count)
                if solver.bl_idname == 'SvPulgaEquilibriumSolverNode':
                    tolerance = 1e-5 if path.name == '03 pin goals grid.json' else 1e-6
                    self.assertAlmostEqual(solver.tolerance, tolerance, delta=tolerance*1e-6)
                    self.assertEqual(solver.outputs['Converged'].sv_get(), [[True]])
                    self.assertLessEqual(solver.outputs['Residual'].sv_get()[0][0], solver.tolerance)
                if solver.bl_idname == 'SvPulgaEquilibriumSolverNode':
                    number = next(n for n in self.tree.nodes if n.bl_idname == 'SvNumberNode')
                    for resolution in (5, 9):
                        with self.subTest(resolution=resolution):
                            number.int_ = resolution
                            UpdateTree.reset_tree(self.tree)
                            list(UpdateTree.main_update(self.tree))
                            expected = resolution if path.name == '01 hanging chain.json' else resolution**2
                            self.assertEqual(len(solver.outputs['Vertices'].sv_get()[0]), expected)
                            self.assertEqual(solver.outputs['Converged'].sv_get(), [[True]])
                            self.assertLessEqual(solver.outputs['Residual'].sv_get()[0][0], solver.tolerance)

    def test_examples_category_discovered(self):
        from sverchok.ui import sv_examples_menu as menu
        self.assertIn('Pulga physics', [name for _, name in menu.example_categories_names()])
        root = next(key for key in menu._catalog.roots if key[0] == 'Sverchok')
        key = (root[0], root[1], ('Pulga physics',))
        self.assertIn(key, menu._catalog.folders)
        cls = menu.submenu_classes[key]
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(cls.bl_idname), cls)
