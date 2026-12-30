import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from readtax import cli, measure, redis, vx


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


class Guest(unittest.TestCase):
    """What is done to the files of a machine that goes on running."""

    def explain(self, fail=None):
        """The files of a guest that has some with our old names, and what explain ended with."""
        files = {"/tmp/readtax-guest": "not ours", "/tmp/readtax-keys": "not ours"}

        def fake(*words, **_):
            _, _, verb, _, path = words[:5]
            if verb == "write":
                files[path] = "half" if fail in ("write", "both") else "helper"
            if verb == fail or fail == "both":
                raise vx.Failed("refused")
            if verb == "remove":
                del files[path]

        with tempfile.NamedTemporaryFile() as helper, mock.patch.object(vx, "HELPER", pathlib.Path(helper.name)), \
                mock.patch.object(vx, "vx", fake), mock.patch.object(vx, "left", []), \
                mock.patch.object(cli, "look", lambda _: told({1})), mock.patch.object(cli, "owners", lambda *_: []), \
                mock.patch.object(vx, "tidy_when_stopped"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as wrong:
            code = cli.main(["explain", "mch_a"])
        return files, code, wrong.getvalue()

    def test_explain_takes_out_its_helper_and_no_other_file(self):
        for fail, code in ((None, 0), ("write", 1)):
            with self.subTest(fail=fail):
                files, ended, _ = self.explain(fail)
                self.assertEqual((sorted(files), ended), (["/tmp/readtax-guest", "/tmp/readtax-keys"], code))

    def test_a_helper_that_stays_is_named(self):
        for fail in ("remove", "both"):
            with self.subTest(fail=fail):
                _, code, wrong = self.explain(fail)
                self.assertEqual(code, 1)
                self.assertIn(vx.INSIDE, wrong)

    def test_redis_is_always_asked_for_its_keys(self):
        asked = []

        def execute(_, *words, **__):
            asked.append(words)
            return "10\n20\n" if words[-1] == redis.ADDRESSES else "a\nb\n" if words[0] == "cat" else "7\n"

        with mock.patch.object(vx, "execute", execute), mock.patch.object(redis, "frames", lambda *_: [1, 2]):
            self.assertEqual(redis.headers("mch_a"), (["a", "b"], [1, 2]))
        self.assertEqual(asked[0], ("sh", "-c", redis.SCAN))
        self.assertIn(vx.MARK, redis.KEYS)


if __name__ == "__main__":
    unittest.main()
