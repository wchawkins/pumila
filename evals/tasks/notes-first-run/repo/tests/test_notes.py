import unittest

import notes


class NotesTest(unittest.TestCase):
    def test_add_takes_tags_from_the_words(self):
        items = []
        self.assertEqual(notes.add(items, ["buy", "milk", "#shop"]), 1)
        self.assertEqual(items[0], {"id": 1, "text": "buy milk", "tags": ["shop"]})

    def test_matching_by_tag(self):
        items = [{"id": 1, "text": "a", "tags": ["x"]}, {"id": 2, "text": "b", "tags": []}]
        self.assertEqual([n["id"] for n in notes.matching(items, "x")], [1])
        self.assertEqual(len(notes.matching(items)), 2)


if __name__ == "__main__":
    unittest.main()
