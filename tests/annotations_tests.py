"""
Properties added to classes in ways that changed with Python 3.14 (PEP 649, lazily created
__annotations__) must all still reach Blender: the declared ones and the generated ones.
"""
import bpy

from sverchok.utils.testing import SverchokTestCase


def registered_props(rna_struct):
    return set(rna_struct.properties.keys())


class AnnotationsReachBlenderTest(SverchokTestCase):

    def setUp(self):
        self.tree = bpy.data.node_groups.new("annotations_test", "SverchCustomTreeType")

    def tearDown(self):
        bpy.data.node_groups.remove(self.tree)

    def test_switch_mk2_declared_and_generated(self):
        props = registered_props(self.tree.nodes.new('SvSwitchNodeMK2').bl_rna)
        for name in ('switch_state', 'socket_number', 'A_0', 'B_0', 'A_9', 'B_9'):
            self.assertIn(name, props)

    def test_mix_inputs_declared_and_generated(self):
        props = registered_props(self.tree.nodes.new('SvMixInputsNode').bl_rna)
        for name in ('factor', 'mirror', 'float_a', 'float_b', 'vector_a', 'vector_b'):
            self.assertIn(name, props)

    def test_link_search_operator_declared_and_generated(self):
        props = registered_props(bpy.ops.node.sv_socket_link_search.get_rna_type())
        for name in ('session', 'choice', 'source_node', 'source_index', 'automatic'):
            self.assertIn(name, props)

    def test_extended_blender_nodes_get_node_id(self):
        # extend_blender_class adds BaseNode's n_id to Blender's own nodes
        for idname in ('NodeReroute', 'NodeFrame', 'NodeGroupInput', 'NodeGroupOutput'):
            with self.subTest(node=idname):
                self.assertIn('n_id', registered_props(getattr(bpy.types, idname).bl_rna))

    def test_collection_item_properties_are_found(self):
        # collection items are PropertyGroup instances; their annotations are read from the class
        from sverchok.utils.handle_blender_data import BPYProperty
        node = self.tree.nodes.new('SvListLevelsNodeMK3')
        node.levels_config.add()
        names = {prop.name for prop in BPYProperty(node, 'levels_config').collection_to_list()[0]}
        self.assertTrue({'flatten', 'wrap', 'description'} <= names)

