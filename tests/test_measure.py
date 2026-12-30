import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from readtax import cli, measure


def told(pages, held=None, away=0, zero=0):
    return {"pages": set(pages), "held": len(pages) if held is None else held, "away": away, "zero": zero, "size": 1 << 30}


class Change(unittest.TestCase):
    def test_net_counts_memory_and_not_entries(self):
        change = measure.change(told({1, 2, 3}), told({2, 3, 4, 5}, held=2, away=1, zero=1))
        self.assertEqual((change["acquired"], change["released"], change["net"], change["zero entries"]), (2, 1, 0, 1))


class Run(unittest.TestCase):
    def ends(self, *words, net=2560):
        result = {"seconds": 1.0, "size": 1 << 30, "acquired": net, "released": 0, "net": net, "own after": 5000,
                  "idle": {"net": 3}, "owners": [], "first": set(), "acquired pages": set(range(net))}
        forks = lambda *_, **__: contextlib.nullcontext(["mch_a", "mch_b"])
        with mock.patch.object(cli, "forks", forks), mock.patch.object(cli, "measure", lambda *_: dict(result)), \
                contextlib.redirect_stdout(io.StringIO()):
            return cli.main(["run", "pnt_a", *words, "--", "true"])

    def test_a_budget_is_a_verdict(self):
        self.assertEqual(self.ends("--budget", "11MiB"), 0)
        self.assertEqual(self.ends("--budget", "9MiB"), cli.OVER)

    def test_a_command_keeps_its_own_dashes(self):
        with mock.patch.object(cli, "run", lambda options: (options.command, 0)) as _, \
                tempfile.TemporaryDirectory() as folder:
            out = f"{folder}/told"
            self.assertEqual(cli.main(["run", "pnt_a", "--json", out, "--", "npm", "run", "--", "x"]), 0)
            self.assertEqual(json.loads(pathlib.Path(out).read_text()), ["npm", "run", "--", "x"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["run", "pnt_a"])

    def test_sizes(self):
        self.assertEqual([cli.size(text) for text in ("4096", "1.5K", "40MiB", "2g")], [4096, 1536, 40 << 20, 2 << 30])
        with self.assertRaises(Exception):
            cli.size("forty")


if __name__ == "__main__":
    unittest.main()
