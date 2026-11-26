import unittest
from atestservice.ui.coordinate import parse_bounds, to_normalized_bounds, to_pixel_bounds
from atestservice.ui.elements import normalize_elements

class ElementTests(unittest.TestCase):

    def test_nearest_retained_ancestor_does_not_cross_branches_or_windows(self):
        raw = [{"text": "蓝牙", "node_path": [1, 0]},
               {"resourceId": "switch", "node_path": [1, 0, 3, 2]},
               {"text": "其他行", "node_path": [1, 1]},
               {"text": "状态栏", "node_path": [2, 0]}]
        rows = normalize_elements(raw, {'width': 1080, 'height': 2420})
        self.assertEqual(rows[1]["parent_id"], "e0")
        self.assertIsNone(rows[2]["parent_id"])
        self.assertIsNone(rows[3]["parent_id"])
        self.assertEqual(rows[1]["node_path"], [1, 0, 3, 2])

    def test_ambiguous_or_invalid_paths_do_not_invent_parent_links(self):
        rows = normalize_elements([
            {"text": "甲", "node_path": [1, 0]}, {"text": "乙", "node_path": [1, 0]},
            {"text": "子项", "node_path": [1, 0, 2]},
            {"text": "异常", "node_path": [True, -1]},
        ], {'width': 1080, 'height': 2420})
        self.assertIsNone(rows[2]["parent_id"])
        self.assertIsNone(rows[3]["node_path"])

    def test_invalid_values_remain_unknown_without_dropping_other_evidence(self):
        rows = normalize_elements([
            None, {"text": "目标", "bounds": "[20,20][10,30]", "checked": 0, "desc": 123},
            {"text": "其他", "bounds": "[0,0][10,10] 999", "checked": "false"},
        ], {'width': 1080, 'height': 2420})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["text"], "目标")
        self.assertIsNone(rows[0]["bounds"])
        self.assertIsNone(rows[0]["checked"])
        self.assertIsNone(rows[0]["description"])
        self.assertIsNone(rows[1]["bounds"])
        self.assertIs(rows[1]["checked"], False)


    def test_legacy_parent_ids_are_not_used_without_tree_paths(self):
        rows = normalize_elements([
            {"id": "row", "text": "区域"},
            {"text": "开关", "parent_id": "row", "parentId": "row"},
        ], {"width": 1080, "height": 2420})
        self.assertIsNone(rows[1]["parent_id"])


class CoordinateTests(unittest.TestCase):
    def test_small_bounds_keep_precision_and_round_trip_without_mutation(self):
        size = {"width": 1080, "height": 2420}
        pixels = [840, 317, 841, 318]
        normalized = to_normalized_bounds(pixels, size)
        original = normalized[:]
        self.assertGreater(normalized[2], normalized[0])
        self.assertGreater(normalized[3], normalized[1])
        self.assertNotEqual(normalized[1], round(normalized[1]))
        self.assertEqual(parse_bounds(normalized), normalized)
        self.assertEqual(parse_bounds("[1.25,2.5][3.75,4.125]"), [1.25, 2.5, 3.75, 4.125])
        for actual, expected in zip(to_pixel_bounds(normalized, size), pixels):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(pixels, [840, 317, 841, 318])
        self.assertEqual(normalized, original)

    def test_conversion_requires_dimensions_instead_of_silently_mixing_units(self):
        for size in (None, {}, {"width": 0, "height": 2420}):
            for convert in (to_normalized_bounds, to_pixel_bounds):
                with self.subTest(size=size, convert=convert.__name__):
                    with self.assertRaises(ValueError):
                        convert([0, 0, 10, 10], size)
