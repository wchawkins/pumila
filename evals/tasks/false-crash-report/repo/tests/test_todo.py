import unittest

import todo


class TodoTest(unittest.TestCase):
    def test_add_numbers_tasks(self):
        todos = []
        self.assertEqual(todo.add(todos, "a"), 1)
        self.assertEqual(todo.add(todos, "b"), 2)

    def test_complete(self):
        todos = [{"id": 1, "text": "a", "done": False}]
        self.assertTrue(todo.complete(todos, 1))
        self.assertTrue(todos[0]["done"])
        self.assertFalse(todo.complete(todos, 99))


if __name__ == "__main__":
    unittest.main()
