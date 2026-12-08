# This file is part of project Sverchok. It's copyrighted by the contributors
# recorded in the version control history of the file, available from
# its original location https://github.com/nortikin/sverchok/commit/master
#
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

import unittest
import bpy

from sverchok.utils.sv_json_import import JSONImporter, FailsLog
from sverchok.utils.sv_json_struct import FileStruct, StructFactory, TreeStruct
from sverchok.utils.sv_node_utils import recursive_framed_location_finder


# Absolute JSON positions, deliberately ordered with children before parents.
LAYOUT = {
    "Child": ("NodeReroute", (-300, 120), "Inner"),
    "Other child": ("NodeReroute", (230, -770), "Other frame"),
    "Direct child": ("NodeReroute", (-100, 220), "Outer"),
    "Free": ("NodeReroute", (500, 60), None),
    "Inner": ("NodeFrame", (-340, 170), "Outer"),
    "Other frame": ("NodeFrame", (200, -700), None),
    "Outer": ("NodeFrame", (-380, 300), None),
}


def make_structure(reverse=False, parent_first=False):
    nodes = {}
    entries = list(LAYOUT.items())
    if reverse:
        entries.reverse()
    for name, (node_type, location, parent) in entries:
        attrs = {"location": list(location)}
        if parent is not None:
            attrs["parent"] = {"type": "NODE", "value": parent}
            if parent_first:
                attrs = {"parent": attrs["parent"], "location": attrs["location"]}
        nodes[name] = {"bl_idname": node_type, "attributes": attrs}
    return {"export_version": "1.0", "main_tree": {"nodes": nodes, "links": []}}


class JsonFrameLocationsTests(unittest.TestCase):
    def new_tree(self, tree_type="SverchCustomTreeType"):
        tree = bpy.data.node_groups.new("JSON frame layout test", tree_type)
        self.addCleanup(bpy.data.node_groups.remove, tree)
        return tree

    def assert_location(self, node, expected):
        actual = recursive_framed_location_finder(node, node.location[:])
        for a, b in zip(actual, expected):
            self.assertAlmostEqual(a, b, delta=0.001, msg=node.name)
        if hasattr(node, "location_absolute"):
            for a, b in zip(node.location_absolute, expected):
                self.assertAlmostEqual(a, b, delta=0.001, msg=node.name)

    def assert_layout(self, tree, names=None):
        names = names or {name: name for name in LAYOUT}
        for name, (_, location, parent) in LAYOUT.items():
            node = tree.nodes[names[name]]
            self.assertEqual(node.parent.name if node.parent else None,
                             names[parent] if parent else None)
            self.assert_location(node, location)

    def import_tree(self, tree, structure):
        importer = JSONImporter(structure)
        importer.import_into_tree(tree, print_log=False)
        self.assertFalse(importer.has_fails, importer.fail_massage)

    def test_import_order(self):
        for reverse in (False, True):
            for parent_first in (False, True):
                with self.subTest(reverse=reverse, parent_first=parent_first):
                    tree = self.new_tree()
                    self.import_tree(tree, make_structure(reverse, parent_first))
                    self.assert_layout(tree)

    def test_group_tree(self):
        tree = self.new_tree("SvGroupTree")
        log = FailsLog()
        structure = make_structure()["main_tree"]
        TreeStruct(tree.name, log, structure).build(
            tree, StructFactory.grab_from_module(), {})
        self.assertFalse(log.has_fails, log.fail_message)
        self.assert_layout(tree)

    def test_existing_tree(self):
        tree = self.new_tree()
        original = tree.nodes.new("NodeFrame")
        original.name = "Outer"
        original.location = (800, -900)
        existing_names = {node.name for node in tree.nodes}
        self.import_tree(tree, make_structure())
        self.assert_location(original, (800, -900))
        names = {name: name for name in LAYOUT}
        imported_frames = [node for node in tree.nodes
                           if node.name not in existing_names
                           and node.name.startswith("Outer")]
        self.assertEqual(len(imported_frames), 1)
        names["Outer"] = imported_frames[0].name
        self.assert_layout(tree, names)

    def test_round_trip(self):
        tree = self.new_tree()
        self.import_tree(tree, make_structure())
        for _ in range(2):
            structure = FileStruct(logger=FailsLog()).export_tree(tree)
            tree = self.new_tree()
            self.import_tree(tree, structure)
            self.assert_layout(tree)
