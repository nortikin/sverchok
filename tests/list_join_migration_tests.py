# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for replacing List Join nodes with dynamic inputs."""

import unittest
from contextlib import contextmanager

import bpy
from sverchok.core.update_system import prepare_input_data


class IdentityMapping:
    def get_new_input_name(self, name):
        return name

    def get_new_output_name(self, name):
        return name


@contextmanager
def node_tree():
    tree = bpy.data.node_groups.new('List Join migration test', 'SverchCustomTreeType')
    try:
        yield tree
    finally:
        bpy.data.node_groups.remove(tree)


def read_result(tree, node, receiver):
    for link in tree.links:
        if link.to_node == node:
            link.from_node.process()
            prepare_input_data([link.from_socket], [link.to_socket])
    node.process()
    prepare_input_data([node.outputs[0]], [receiver.inputs[0]])
    return receiver.inputs[0].sv_get()


class ListJoinMigrationTests(unittest.TestCase):
    def test_dynamic_input_links_and_output_are_preserved(self):
        for linked_indices in ((), (0,), (0, 1, 2), (3, 0), (2,)):
            with self.subTest(linked_indices=linked_indices), node_tree() as tree:
                with tree.init_tree():
                    old = tree.nodes.new('ListJoinNode')
                    receiver = tree.nodes.new('ListJoinNode')
                    if linked_indices:
                        # Keep a free socket after the last occupied row, as sv_update does.
                        for index in range(1, max(linked_indices) + 2):
                            old.inputs.new(old.multi_socket_type, old.base_name + str(index))
                    expected = {}
                    for index in linked_indices:
                        source = tree.nodes.new('SvNumberNode')
                        source.float_ = index + 10
                        tree.links.new(source.outputs[0], old.inputs[index])
                        expected[old.inputs[index].name] = source.name
                    tree.links.new(old.outputs[0], receiver.inputs[0])
                    expected_result = read_result(tree, old, receiver) if linked_indices else None
                    replacement = tree.nodes.new('ListJoinNode')
                    replacement.migrate_links_from(old, IdentityMapping())
                    tree.nodes.remove(old)

                actual = {link.to_socket.name: link.from_node.name for link in tree.links
                          if link.to_node == replacement}
                self.assertEqual(actual, expected)
                self.assertTrue(any(link.from_node == replacement and link.to_node == receiver
                                    for link in tree.links))
                replacement.sv_update()
                self.assertFalse(replacement.inputs[-1].is_linked)
                if linked_indices:
                    self.assertEqual(len(replacement.inputs), max(linked_indices) + 2)
                    self.assertEqual(read_result(tree, replacement, receiver), expected_result)
                else:
                    self.assertEqual(len(replacement.inputs), 1)
