# SPDX-License-Identifier: GPL-3.0-or-later
"""Representative Bisect regression tests for Sverchok's regular CI.

The explicit selection reuses the standalone geometry tests. Discover this
module with the standard Blender test runner (pattern *_tests.py).
Run this file directly with Python to check just the geometry selection.
The full standalone suites, Blender validation and benchmarks are available
through the manual Bisect NumPy CI workflow.
"""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest

import numpy as np


CORE_TESTS = (
    'test_mesh_bisect_numpy.TestMeshBisect.test_split_both_sides_without_caps',
    'test_mesh_bisect_numpy.TestMeshBisect.test_keep_positive',
    'test_mesh_bisect_numpy.TestMeshBisect.test_keep_negative',
    'test_mesh_bisect_numpy.TestMeshBisect.test_fill_positive_and_volume',
    'test_mesh_bisect_numpy.TestMeshBisect.test_cut_only_both_clear',
    'test_mesh_bisect_numpy.TestMeshBisect.test_off_plane_noop',
    'test_mesh_bisect_numpy.TestMeshBisect.test_tolerance_grazing',
    'test_mesh_bisect_numpy.TestMeshBisect.test_edges_only_split',
    'test_mesh_bisect_numpy.TestMeshBisect.test_concave_ngon',
    'test_mesh_bisect_numpy.TestMeshBisect.test_empty',
    'test_mesh_bisect_split.TestSplit.test_cube_and_shared_intersections',
    'test_mesh_bisect_split.TestSplit.test_hollow_and_concave',
    'test_mesh_bisect_sequence.TestSequence.test_perpendicular_and_cumulative_caps',
    'test_mesh_bisect_sequence.TestSequence.test_between_parallel_reversed',
    'test_mesh_bisect_sequence.TestSequence.test_inverted_between_planes',
    'test_mesh_bisect_nested_caps.TestNestedCaps.test_torus_full_cut',
    'test_mesh_bisect_advanced_caps.TestAdvancedCaps.test_hollow_section_and_empty',
    'test_mesh_bisect_contours.TestContours.test_contour_local_topology',
    'test_mesh_bisect_contours.TestContours.test_hollow_surface_and_local_frame',
    'test_mesh_bisect_masks.TestMasks.test_cube_modes',
    'test_mesh_bisect_provenance.TestProvenance.test_cube_modes',
    'test_mesh_bisect_edge_origins.TestEdgeOrigins.test_explicit_reordered_duplicates_and_modes',
    'test_mesh_bisect_split_topology.TestSplitTopology.test_loose_edges_in_small_and_large_face_meshes',
    'test_mesh_bisect_prepared.TestPreparedBisect.test_multiple_planes_and_modes',
)


CORE_PATH = Path(__file__).resolve().parents[1] / 'utils' / 'mesh'


@contextmanager
def standalone_imports():
    # The standalone tests and lazy imports in the core need this path,
    # but must not change the import search order for other node tests.
    previous_path = sys.path[:]
    sys.path.insert(0, str(CORE_PATH))
    try:
        yield
    finally:
        sys.path[:] = previous_path


class CoreSuite(unittest.TestSuite):
    def run(self, result, debug=False):
        with standalone_imports():
            return super().run(result, debug)


def core_suite(loader):
    with standalone_imports():
        return CoreSuite(loader.loadTestsFromNames(CORE_TESTS))


def load_tests(loader, standard_tests, pattern):
    standard_tests.addTest(core_suite(loader))
    return standard_tests


@contextmanager
def node_tree(name):
    import bpy
    tree = bpy.data.node_groups.new(name, 'SverchCustomTreeType')
    try:
        yield tree
    finally:
        bpy.data.node_groups.remove(tree)


def evaluate(tree, nodes):
    from sverchok.core.update_system import SearchTree
    graph = SearchTree(tree)
    for node in graph.sort_nodes(nodes):
        graph.update_node(node, suppress=False)


class BisectNodeTests(unittest.TestCase):
    def test_connected_legacy_replacement(self):
        from sverchok import old_nodes
        from sverchok.ui.nodes_replacement import deep_copy_property_group

        self.assertTrue(old_nodes.is_old('SvBisectNode'))
        self.assertFalse(old_nodes.is_old('SvBisectNodeMK2'))

        class IdentityMapping:
            def get_new_input_name(self, name):
                return name

            def get_new_output_name(self, name):
                return name

        with node_tree('Bisect connected replacement test') as tree:
            with tree.init_tree():
                box = tree.nodes.new('SvBoxNodeMk2')
                box.Size = 2.
                matrix = tree.nodes.new('SvMatrixInNodeMK4')
                matrix.location_ = (0, 0, .137)
                original = tree.nodes.new('SvBisectNode')
                original.inner = original.fill = True
                original.threshold = .00002
                viewer = tree.nodes.new('SvViewerDrawMk4')
                tree.links.new(box.outputs['Vers'], original.inputs['vertices'])
                tree.links.new(box.outputs['Pols'], original.inputs['edg_pol'])
                tree.links.new(matrix.outputs['Matrices'], original.inputs['cut_matrix'])
                for out, inp in (('vertices', 'Vertices'), ('edges', 'Edges'),
                                 ('polygons', 'Polygons')):
                    tree.links.new(original.outputs[out], viewer.inputs[inp])

            def output():
                evaluate(tree, list(tree.nodes))
                return tuple([list(map(list, group)) for group in viewer.inputs[name].sv_get()]
                             for name in ('Vertices', 'Edges', 'Polygons'))

            expected = output()
            self.assertEqual(len(expected[0]), 1)
            self.assertEqual(len(expected[2][0]), 6)
            with tree.init_tree():
                replacement = tree.nodes.new('SvBisectNodeMK2')
                deep_copy_property_group(original, replacement)
                replacement.migrate_props_pre_relink(original)
                replacement.migrate_links_from(original, IdentityMapping())
                replacement.migrate_from(original)
                tree.nodes.remove(original)
            self.assertEqual(replacement.input_mode, 'LEGACY')
            self.assertEqual(replacement.implementation, 'BMESH')
            self.assertTrue(replacement.inner and replacement.fill)
            self.assertTrue(np.isclose(replacement.threshold, .00002))
            self.assertEqual(len(tree.links), 6)
            self.assertEqual(output(), expected)

    def test_plane_inputs_and_optional_topology(self):
        with node_tree('Bisect linked input test') as tree:
            with tree.init_tree():
                box = tree.nodes.new('SvBoxNodeMk2')
                box.Size = 2.
                matrix = tree.nodes.new('SvMatrixInNodeMK4')
                matrix.location_ = (0, 0, .5)
                node = tree.nodes.new('SvBisectNodeMK2')
                self.assertEqual(node.implementation, 'NUMPY')
                self.assertEqual(node.input_mode, 'SEPARATE')
                node.list_match = 'SHORT'
                node.inner = node.fill = True
                sink = tree.nodes.new('SvViewerDrawMk4')
                tree.links.new(box.outputs['Vers'], node.inputs['vertices'])
                tree.links.new(box.outputs['Pols'], node.inputs['polygons'])
                tree.links.new(matrix.outputs['Matrices'], node.inputs['cut_matrix'])
                tree.links.new(node.outputs['vertices'], sink.inputs['Vertices'])
                tree.links.new(node.outputs['polygons'], sink.inputs['Polygons'])

            def check(z):
                evaluate(tree, [box, matrix, node])
                vertices = node.outputs['vertices'].sv_get()
                polygons = node.outputs['polygons'].sv_get()
                self.assertEqual(len(vertices), 1)
                self.assertEqual(len(vertices[0]), 8)
                self.assertEqual(len(polygons[0]), 6)
                self.assertTrue(np.isclose(np.min(np.asarray(vertices[0])[:, 2]), z))

            for engine in ('NUMPY', 'BMESH'):
                with self.subTest(engine=engine):
                    node.implementation = engine
                    node.plane_mode = 'MATRIX'
                    check(.5)
                    node.plane_mode = 'POINT_NORMAL'
                    node.plane_point = (0, 0, 0)
                    node.plane_normal = (0, 0, 2)
                    self.assertTrue(node.inputs['cut_matrix'].is_linked)
                    self.assertFalse(node.inputs['Threshold'].hide)
                    check(0)
            tree.links.new(box.outputs['Edgs'], node.inputs['edges'])
            check(0)
            links = len(tree.links)
            node.input_mode = 'LEGACY'
            node.input_mode = 'SEPARATE'
            self.assertEqual(len(tree.links), links)

    def test_contour_visibility_and_flatten(self):
        from sverchok.nodes.modifier_make.bisect_mk2 import METADATA_OUTPUTS, PlaneCut
        # The same two disconnected cubes used by the full Blender validator.
        vertices = [(-1,-1,-1), (1,-1,-1), (1,1,-1), (-1,1,-1),
                    (-1,-1,1), (1,-1,1), (1,1,1), (-1,1,1)]
        faces = [[0,3,2,1], [4,5,6,7], [0,1,5,4],
                 [1,2,6,5], [2,3,7,6], [3,0,4,7]]
        double_v = vertices + [(x+4,y,z) for x,y,z in vertices]
        double_f = faces + [[i+8 for i in f] for f in faces]

        with node_tree('Bisect contour socket test') as tree:
            node = tree.nodes.new('SvBisectNodeMK2')
            self.assertTrue(all(node.outputs[name].hide for name in METADATA_OUTPUTS))
            node.show_contours = True
            self.assertFalse(node.outputs['Contour Edges'].hide)
            self.assertTrue(node.outputs['Contour Polygons'].hide)
            node.fill = True
            self.assertFalse(node.outputs['Contour Polygons'].hide)
            node.inner = node.outer = True
            node.correct_output = 'FLAT'
            edge_sink = tree.nodes.new('ListLengthNode')
            poly_sink = tree.nodes.new('ListLengthNode')
            tree.links.new(node.outputs['Contour Edges'], edge_sink.inputs['Data'])
            tree.links.new(node.outputs['Contour Polygons'], poly_sink.inputs['Data'])
            params = [[double_v], [[]], [double_f],
                      [[PlaneCut((0,0,0), (0,0,1), 1e-5)]]]

            def contours():
                result = node.process_data(params)
                return tuple(result[node.outputs.find(name)] for name in (
                    'Section Contours', 'Section Contours 2D', 'Section Closed',
                    'Contour Edges', 'Contour Polygons'))

            node.flatten_contours = False
            nested = contours()
            self.assertEqual([len(path) for path in nested[0][0]], [4,4])
            node.flatten_contours = True
            flat = contours()
            self.assertEqual(flat, tuple(group[0] for group in nested))
            self.assertEqual(flat[2], [True,True])
            self.assertEqual(flat[3], [[[0,1],[1,2],[2,3],[3,0]]]*2)
            self.assertEqual(flat[4], [[[0,1,2,3]]]*2)
            node.fill = False
            self.assertEqual(contours()[4], [])
            self.assertTrue(node.outputs['Contour Polygons'].is_linked)
            tree.nodes.remove(poly_sink)
            node.sv_update()
            self.assertTrue(node.outputs['Contour Polygons'].hide)

    def test_json_roundtrip(self):
        from sverchok.utils.sv_json_export import JSONExporter
        from sverchok.utils.sv_json_import import JSONImporter

        with node_tree('Bisect roundtrip source') as tree:
            tree.sv_process = False
            node = tree.nodes.new('SvBisectNodeMK2')
            source = tree.nodes.new('GenVectorsNode')
            sink = tree.nodes.new('ListLengthNode')
            legacy = tree.nodes.new('SvBisectNode')
            node.plane_mode = 'POINT_NORMAL'
            node.operation = 'BETWEEN'
            node.invert = node.fill = node.show_contours = node.flatten_contours = True
            node.cap_mode = 'TRIANGLES'
            tree.links.new(source.outputs['Vectors'], node.inputs['Point'])
            tree.links.new(node.outputs['Contour Polygons'], sink.inputs['Data'])
            exported = JSONExporter.get_tree_structure(tree)
            with node_tree('Bisect roundtrip destination') as restored:
                restored.sv_process = False
                importer = JSONImporter(exported)
                importer.import_into_tree(restored)
                self.assertFalse(importer.has_fails, importer.fail_massage)
                copied = restored.nodes[node.name]
                self.assertEqual(restored.nodes[legacy.name].bl_idname, 'SvBisectNode')
                for attr in ('implementation', 'input_mode', 'plane_mode',
                             'operation', 'invert', 'fill', 'show_contours',
                             'flatten_contours', 'cap_mode'):
                    self.assertEqual(getattr(copied, attr), getattr(node, attr))
                self.assertTrue(copied.inputs['Point'].is_linked)
                self.assertTrue(copied.outputs['Contour Polygons'].is_linked)
                self.assertFalse(copied.outputs['Contour Polygons'].hide)


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(core_suite(unittest.defaultTestLoader))
    sys.exit(not result.wasSuccessful())
