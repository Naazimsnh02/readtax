"""Forks made and removed by way of a stand-in for vx that keeps its machines in a folder."""
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

ROOT = pathlib.Path(__file__).parents[1]
VX = '''\
#!/usr/bin/env python3
import json, os, pathlib, sys, time, uuid
state, words = pathlib.Path(os.environ["STATE"]), sys.argv[1:]
with open(state / "log", "a") as log: print(*words, file=log)
if words[:2] == ["point", "get"]:
    print(json.dumps({"disks": [{"name": "boot", "disk": "dsk_0"}],
                      "shape": {"devices": [{"kind": "net", "net": {"name": "eth0", "network": "net_real"}}]}}))
elif words[1] in ("create", "copy"):
    one = f"{words[0]}-{uuid.uuid4().hex[:8]}"
    (state / one).write_text(words[2])   # a machine is told its boot disk first
    if words[0] == "machine": time.sleep(1)
    print(json.dumps({"id": one}))
elif words[1] == "wait" and os.environ.get("NEVER_RUNS") and words[0] == "machine":
    sys.exit("it did not start")
elif words[1] == "stop" and not (state / "stopped-once").exists():
    (state / "stopped-once").touch()
    sys.exit("try again")
elif words[1] == "remove":
    if "--disks" in words: (state / (state / words[2]).read_text()).unlink()
    (state / words[2]).unlink()
'''
USE = '''\
import sys, time
from readtax import vx
from readtax.measure import forks
vx.tidy_when_stopped()
with forks("pnt_1", "a", "b", **eval(sys.argv[1])):
    print("up", flush=True)
    time.sleep(float(sys.argv[2]))
'''


@unittest.skipIf(os.name == "nt", "signals and a stand-in for vx need a Unix")
class Forks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = pathlib.Path(folder.name) / "state"
        self.state.mkdir()
        (pathlib.Path(folder.name) / "vx").write_text(VX)
        (pathlib.Path(folder.name) / "vx").chmod(0o755)
        (pathlib.Path(folder.name) / "helper").touch()
        self.env = {**os.environ, "STATE": str(self.state), "PATH": f"{folder.name}:{os.environ['PATH']}",
                    "PYTHONPATH": str(ROOT), "READTAX_GUEST": str(pathlib.Path(folder.name) / "helper")}

    def start(self, seconds, options="{}", **env):
        return subprocess.Popen([sys.executable, "-c", textwrap.dedent(USE), options, str(seconds)], env={**self.env, **env},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

    def left(self):
        return sorted(one.name for one in self.state.iterdir() if one.name[:4] in ("mach", "disk", "netw"))

    def made(self):
        return [line for line in (self.state / "log").read_text().splitlines() if line.startswith("machine create")]

    def test_all_is_removed_though_a_stop_was_refused_once(self):
        process = self.start(0)
        _, wrong = process.communicate(timeout=30)
        self.assertEqual((process.returncode, self.left(), wrong), (0, [], ""))

    def test_a_signal_removes_them_whenever_it_comes(self):
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            for making in (True, False):
                with self.subTest(number=number, making=making):
                    (self.state / "log").unlink(missing_ok=True)
                    process = self.start(60)
                    if making:
                        while not (self.state / "log").exists() or not self.made():
                            time.sleep(0.02)
                    else:
                        process.stdout.readline()
                    os.killpg(process.pid, number)   # to the whole group, as a terminal does
                    process.communicate(timeout=30)
                    self.assertEqual((process.returncode, self.left()), (128 + number, []))

    def test_a_fork_that_does_not_start_is_removed_once(self):
        process = self.start(0, NEVER_RUNS="1")
        _, wrong = process.communicate(timeout=30)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.left(), [])
        self.assertNotIn("was not removed", wrong)

    def test_a_fork_is_alone_unless_told_otherwise(self):
        for options, real, shut in (("{}", False, True), ("{'network': 'net_mine'}", False, True), ("{'sends': True}", True, False)):
            with self.subTest(options):
                (self.state / "log").unlink(missing_ok=True)
                self.assertEqual(self.start(0, options).communicate(timeout=30)[1], "")
                self.assertEqual(self.left(), [])
                for line in self.made():
                    self.assertEqual(("eth0=net_real" in line, "eth0=none" in line), (real, shut))


if __name__ == "__main__":
    unittest.main()
