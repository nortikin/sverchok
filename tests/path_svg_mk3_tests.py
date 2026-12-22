# SPDX-License-Identifier: GPL-3.0-or-later
from types import SimpleNamespace
from xml.etree import ElementTree

import numpy as np

from sverchok import old_nodes
from sverchok.core.socket_data import sv_set_socket
from sverchok.ui.nodes_replacement import deep_copy_property_group
from sverchok.utils.curve import SvCurve, SvLine
from sverchok.utils.curve.bezier import SvBezierCurve
from sverchok.utils.testing import EmptyTreeTestCase


class SampledCurve(SvCurve):
    def get_u_bounds(self):
        return 0.0, 1.0

    def evaluate_array(self, ts):
        return np.stack((ts, ts**2, np.zeros_like(ts)), axis=1)


class PathSvgTests(EmptyTreeTestCase):
    def setUp(self):
        super().setUp()
        self.tree.sv_process = False
        self.node = self.tree.nodes.new('SvSvgPathNodeMk3')
        self.sink = self.tree.nodes.new('SvSvgGroupNode')
        self.tree.links.new(self.node.outputs[0], self.sink.inputs['SVG Objects'])
        self.document = SimpleNamespace(height=100, scale=1)

    def connect(self, input_name, data, source_id, output_name):
        source = self.tree.nodes.new(source_id)
        socket = self.node.inputs[input_name]
        self.tree.links.new(source.outputs[output_name], socket)
        sv_set_socket(socket, data)

    def vertices(self):
        verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        self.connect('Vertices', [verts] * 3, 'SvNGonNode', 'Vertices')

    def svg_paths(self):
        self.node.process()
        shapes = self.node.outputs[0].sv_get(deepcopy=False)
        return [[path.attrib['d'] for path in
                 ElementTree.fromstring(shape.draw(self.document)).iter('path')]
                for shape in shapes]

    def closed(self):
        return [[d.endswith(' Z') for d in group] for group in self.svg_paths()]

    def test_unlinked_default_and_toggle(self):
        self.vertices()
        self.assertEqual(self.node.inputs['Cyclic'].prop_name, 'cyclic')
        self.assertFalse(self.node.cyclic)
        self.assertEqual(self.closed(), [[False]] * 3)
        self.node.cyclic = True
        self.assertEqual(self.closed(), [[True]] * 3)

    def test_linear_and_user_per_path_repeat_last(self):
        self.vertices()
        self.connect('Cyclic', [[1, 0]], 'SvNumberNode', 'Float')
        self.assertEqual(self.closed(), [[True], [False], [False]])
        self.node.mode = 'USER'
        self.node.path_commands = 'C'
        paths = self.svg_paths()
        self.assertTrue(all(' C ' in group[0] for group in paths))
        self.assertEqual(self.closed(), [[True], [False], [False]])

    def test_flat_curve_list_line_bezier_sampled(self):
        self.node.mode = 'CURVE'
        line = SvLine.from_two_points((0, 0, 0), (1, 0, 0))
        bezier = SvBezierCurve.from_control_points([(0, 0, 0), (1, 0, 0), (1, 1, 0), (2, 1, 0)])
        self.connect('Curve', [line, bezier, SampledCurve()], 'SvExLineCurveNode', 'Curve')
        self.connect('Cyclic', [[True, False, True]], 'SvNumberNode', 'Float')
        paths = self.svg_paths()
        self.assertEqual(len(paths), 1)
        self.assertIn(' C ', paths[0][1])
        self.assertEqual(self.closed(), [[True, False, True]])

    def test_grouped_curves(self):
        self.node.mode = 'CURVE'
        curve = SvLine.from_two_points((0, 0, 0), (1, 1, 0))
        self.connect('Curve', [[curve, curve], [curve, curve]], 'SvExLineCurveNode', 'Curve')
        self.connect('Cyclic', [[False, True], [True]], 'SvNumberNode', 'Float')
        self.assertEqual(self.closed(), [[False, True], [True, True]])

    def test_legacy_replacement_copies_cyclic_and_settings(self):
        for old_id in ('SvSvgPathNode', 'SvSvgPathNodeMk2'):
            old_nodes.register_old(old_id)
            old = self.tree.nodes.new(old_id)
            self.assertEqual(old.replacement_nodes[0][0], 'SvSvgPathNodeMk3')
            for cyclic in (False, True):
                with self.subTest(old_id=old_id, cyclic=cyclic):
                    old.cyclic = cyclic
                    old.mode = 'USER'
                    old.path_commands = 'C'
                    if old_id == 'SvSvgPathNodeMk2':
                        old.curve_samples = 42
                    deep_copy_property_group(old, self.node)
                    self.node.migrate_from(old)
                    self.assertEqual(self.node.cyclic, cyclic)
                    self.assertEqual(self.node.inputs['Cyclic'].sv_get(), [[cyclic]])
                    self.assertEqual(self.node.mode, 'USER')
                    self.assertEqual(self.node.path_commands, 'C')
                    if old_id == 'SvSvgPathNodeMk2':
                        self.assertEqual(self.node.curve_samples, 42)
