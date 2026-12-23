from unittest.mock import Mock

from mathutils import Matrix
from sverchok.utils.testing import EmptyTreeTestCase


OPTIONS = ('use_flatten', 'use_simplify', 'use_flatten_topology', 'use_graft',
           'use_graft_2', 'use_unwrap', 'use_wrap')


class SocketMenuOptionsTests(EmptyTreeTestCase):
    def setUp(self):
        super().setUp()
        self.node = self.tree.nodes.new('SvNumberNode')
        self.socket = self.node.outputs[0]

    def test_draw_and_forget(self):
        socket = self.socket
        self.assertTrue(all(map(socket.is_menu_option_valid, OPTIONS)))
        socket.sv_set([[5]])
        layout = Mock()
        columns = [Mock() for _ in OPTIONS]
        layout.column.side_effect = columns
        socket.draw_menu_items(None, layout)
        enabled = {col.prop.call_args.args[1]: col.enabled for col in columns}
        self.assertEqual(enabled, {opt: opt != 'use_flatten_topology' for opt in OPTIONS})
        socket.use_flatten = True
        socket.sv_set([[5]])
        self.assertFalse(socket.is_menu_option_valid('use_unwrap'))
        self.assertTrue(socket.is_menu_option_valid('use_flatten'))
        self.assertTrue(socket.is_menu_option_valid('use_simplify'))
        socket.sv_forget()
        self.assertTrue(all(map(socket.is_menu_option_valid, OPTIONS)))

    def test_predictions_match_processing(self):
        for data in ([[5]], [5], [], [[1], [2]], [['a', 'b']], [[[0, 1], [1, 2]]]):
            for option in OPTIONS:
                with self.subTest(data=data, option=option):
                    self.socket.sv_set(data)
                    predicted = self.socket.is_menu_option_valid(option)
                    setattr(self.socket, option, True)
                    try:
                        self.socket.sv_set(data)
                    except Exception:
                        succeeded = False
                    else:
                        succeeded = True
                    finally:
                        setattr(self.socket, option, False)
                    self.assertEqual(predicted, succeeded)

    def test_error_recovery(self):
        self.socket.use_unwrap = True
        with self.assertRaises(Exception):
            self.socket.sv_set([[1], [2]])
        self.assertTrue(self.socket.is_menu_option_valid('use_unwrap'))
        self.assertTrue(self.socket.is_menu_option_valid('use_wrap'))
        self.assertFalse(self.socket.is_menu_option_valid('use_flatten_topology'))
        self.socket.use_wrap = True
        self.socket.sv_set([[1], [2]])
        self.assertFalse(self.socket.is_menu_option_valid('use_unwrap'))

    def test_vertices_and_matrices(self):
        vertices = self.node.outputs.new('SvVerticesSocket', 'Vertices')
        data = [[(0., 0., 0.), (1., 0., 0.)]]
        vertices.sv_set(data)
        for option in ('use_simplify', 'use_flatten_topology', 'use_graft', 'use_unwrap', 'use_wrap'):
            self.assertTrue(vertices.is_menu_option_valid(option), option)
        vertices.use_simplify = True
        vertices.sv_set(data)
        self.assertFalse(vertices.is_menu_option_valid('use_unwrap'))
        matrices = self.node.outputs.new('SvMatrixSocket', 'Matrices')
        for count in (1, 2):
            matrices.sv_set([Matrix()] * count)
            self.assertEqual(matrices.is_menu_option_valid('use_unwrap'), count == 1)
