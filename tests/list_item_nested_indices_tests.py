import numpy as np

from sverchok.utils.testing import SverchokTestCase


class ListItemNestedIndicesTests(SverchokTestCase):
    def check_selection(self, data, indexes, item, other, level=2):
        with self.temporary_node_tree("ListItemNestedIndicesTest") as tree:
            node = tree.nodes.new("SvListItemNode")
            if level == 1:
                selection = node.level_one_indexes(indexes)
                actual_item = node.apply_index_tree(data, selection, node.get_items)
                actual_other = node.apply_index_tree(data, selection, node.get_other)
            else:
                actual_item = node.get_(data, level - 1, indexes, node.get_items)
                actual_other = node.get_(data, level - 1, indexes, node.get_other)
            self.assertEqual(actual_item, item)
            self.assertEqual(actual_other, other)

    def test_legacy_flat_groups(self):
        self.check_selection([[10, 20, 30]], [[2, 0, 0, -1, 99]],
                             [[30, 10, 10, 30]], [[20]])

    def test_legacy_repeat_last_data(self):
        self.check_selection([[10, 20, 30]], [[0], [1, 2]],
                             [[10], [20, 30]], [[20, 30], [10]])

    def test_legacy_repeat_last_index(self):
        self.check_selection([[10, 20], [30, 40]], [[1]],
                             [[20], [40]], [[10], [30]])

    def test_mixed_tree(self):
        self.check_selection([[10, 20, 30, 40, 50]], [1, [0, 2], [[3, 4]]],
                             [20, [10, 30], [[40, 50]]],
                             [[10, 30, 40, 50], [20, 40, 50], [[10, 20, 30]]])

    def test_nested_groups_with_matching(self):
        self.check_selection([[10, 20, 30], [40, 50, 60]],
                             [[[0], [2]], [[1]]],
                             [[[10], [30]], [[50]]],
                             [[[20, 30], [10, 20]], [[40, 60]]])

    def test_empty_and_invalid_branches(self):
        self.check_selection([[10, 20]], [-1, [], [99], 99],
                             [20, [], [], []],
                             [[10], [10, 20], [10, 20], [10, 20]])

    def test_flat_unwrapped(self):
        self.check_selection([[10, 20, 30]], [2, 0],
                             [30, 10], [20])

    def test_level_one(self):
        self.check_selection([10, 20, 30], [[2], [0]], [30], [10, 20], level=1)
        self.check_selection([10, 20, 30], [1, [0, 2]], [20, [10, 30]],
                             [[10, 30], [20]], level=1)

    def test_level_three(self):
        self.check_selection([[[10, 20, 30]], [[40, 50, 60]]], [1, [0, 2]],
                             [[20, [10, 30]], [50, [40, 60]]],
                             [[[10, 30], [20]], [[40, 60], [50]]], level=3)

    def test_numpy_data(self):
        with self.temporary_node_tree("ListItemNestedNumpyTest") as tree:
            node = tree.nodes.new("SvListItemNode")
            data = [np.array([10, 20, 30])]
            indexes = [1, np.array([0, 2])]
            item = node.get_(data, 1, indexes, node.get_items)
            other = node.get_(data, 1, indexes, node.get_other)
            self.assertEqual(item[0], 20)
            np.testing.assert_array_equal(item[1], [10, 30])
            np.testing.assert_array_equal(other[0], [10, 30])
            np.testing.assert_array_equal(other[1], [20])
