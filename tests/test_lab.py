import ast
import pathlib
import tempfile
import unittest
from unittest import mock

from readtax import lab


class Lab(unittest.TestCase):
    def test_score_counts_only_the_pages_in_scope(self):
        row = lab.score(before={1}, after={1, 2, 3, 90}, scope={1, 2, 3, 4}, predicted={2, 4})
        self.assertEqual([row[k] for k in ("predicted", "observed", "correct", "missed", "unexpected",
                                           "all new pages")], [2, 3, 1, 1, 2, 3])

    def test_a_report_takes_what_the_experiments_tell_it(self):
        filled = {"stored": 5, "used_memory": 9}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(lab, "ROOT", pathlib.Path(root)):
            lab.report("x", ["a"], [{"a": 1}], keys=5, seed=1, value_size=2, header_pages=1, **filled)
            self.assertIn("| 1 |", (pathlib.Path(root) / "results/x.md").read_text())

    def test_the_agent_fills_no_name_an_experiment_uses(self):
        agent = ast.parse((pathlib.Path(__file__).parents[1] / "guest/agent.py").read_text())
        fill = next(n for n in ast.walk(agent) if isinstance(n, ast.FunctionDef) and n.name == "redis_fill")
        told = {k.value for n in ast.walk(fill) if isinstance(n, ast.Return) for k in n.value.keys}
        self.assertFalse(told & {"keys", "seed", "value_size", "header_pages", "name", "columns", "rows"})


if __name__ == "__main__":
    unittest.main()
