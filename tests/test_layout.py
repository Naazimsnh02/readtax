import unittest

from readtax.layout import Layout, pages, runs

GIB = (1 << 30) // 4096


class TheHole(unittest.TestCase):
    def test_a_small_machine_has_none(self):
        self.assertEqual(Layout(1 << 30).offset(GIB - 1), GIB - 1)
        with self.assertRaises(ValueError):
            Layout(1 << 30).offset(GIB)

    def test_memory_past_three_gib_goes_on_at_four(self):
        layout = Layout(4 << 30)
        self.assertEqual(layout.offset(3 * GIB - 1), 3 * GIB - 1)
        self.assertEqual(layout.offset(4 * GIB), 3 * GIB)
        self.assertEqual(layout.offset(5 * GIB - 1), 4 * GIB - 1)
        for hole in (3 * GIB, 4 * GIB - 1, 5 * GIB):
            with self.assertRaises(ValueError):
                layout.offset(hole)

    def test_there_and_back(self):
        layout = Layout(6 << 30)
        for page in (0, 3 * GIB - 1, 3 * GIB, 6 * GIB - 1):
            self.assertEqual(layout.offset(layout.frame(page)), page)

    def test_runs(self):
        self.assertEqual(runs({9, 3, 4}), [(3, 2), (9, 1)])
        self.assertEqual(pages([(3, 2), (9, 1)]), {3, 4, 9})


if __name__ == "__main__":
    unittest.main()
