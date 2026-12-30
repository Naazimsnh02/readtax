"""What one command makes a fork take of its own, page by page, beside a fork that does nothing.

A fork writes memory for a while after it starts, and so does everything done to look inside it.
The command is therefore handed to the fork at once and told to wait: by the time the first look
is taken, the cost of handing it over is already in it. The helper says when it starts and ends,
so a look taken at the wrong time is an error and never a number.
"""
import contextlib
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from readtax import vx
from readtax.layout import Layout, pages, runs

SETTLE = 25   # seconds: experiments/idle.py shows a fork is quiet after about 15
MARGIN = 4    # of those, how long before the start the first look is taken
PAGE = 4096
MIB = 1 << 20


def mib(count):
    return count * PAGE / MIB


def look(machine):
    told = vx.module(machine)
    return {**told, "pages": pages(told["runs"])}


def owners(machine, offsets, size):
    """What the guest uses each of these pages for now, most first."""
    layout = Layout(size)
    asked = "".join(f"{first} {count}\n" for first, count in runs({layout.frame(page) for page in offsets}))
    found = []
    for line in vx.execute(machine, vx.INSIDE, "who", input=asked).splitlines():
        count, kind, pid, program, what = line.split("\t", 4)
        found.append({"pages": int(count), "kind": kind, "pid": None if pid == "-" else int(pid),
                      "program": None if program == "-" else program, "what": what})
    if sum(one["pages"] for one in found) != len(offsets):
        raise vx.Failed("the guest told of another number of pages than it was asked about")
    return sorted(found, key=lambda one: -one["pages"])


def frames(machine, pid, addresses):
    said = vx.execute(machine, vx.INSIDE, "frames", str(pid), input="".join(f"{one:x}\n" for one in addresses))
    found = [None if line == "-" else int(line) for line in said.split()]
    if len(found) != len(addresses):
        raise vx.Failed(f"{len(addresses)} addresses were asked and {len(found)} answered")
    return found


def change(first, last):
    """From one look to the next. Net is what the worker's memory feels; the rest says why."""
    return {"acquired": len(last["pages"] - first["pages"]), "released": len(first["pages"] - last["pages"]),
            "net": last["held"] + last["away"] - first["held"] - first["away"],
            "own before": first["held"] + first["away"], "own after": last["held"] + last["away"],
            "put away": last["away"], "zero entries": last["zero"]}


class Waiting:
    """A command handed to a fork, waiting there for its start."""

    def __init__(self, machine, command, settle=SETTLE):
        self.machine, self.settle = machine, settle
        self.handed, self.dropped = time.monotonic(), threading.Event()
        self.process = subprocess.Popen(
            ["vx", "machine", "exec", machine, "--", vx.INSIDE, "hold", str(settle), *command],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)

    def first_look(self):
        if self.dropped.wait(max(0, self.handed + self.settle - MARGIN - time.monotonic())):
            raise vx.Failed("given up")
        first = look(self.machine)
        if time.monotonic() > self.handed + self.settle - 0.5:
            raise vx.Failed("the first look ended too close to the command's start: is the worker overloaded?")
        return first

    def ended(self, timeout):
        """The command's exit status and how long it ran, by the guest's own clock."""
        try:
            said, wrong = self.process.communicate(timeout=self.settle + timeout)
        except subprocess.TimeoutExpired:
            self.drop()
            raise vx.Failed(f"the command did not end within {timeout} s") from None
        lines = said.split("\n")
        if lines[0] != "start" or not lines[1].startswith("end "):
            raise vx.Failed(f"the command was not run: {wrong.strip()[-500:] or said[-500:]}")
        _, status, nanoseconds = lines[1].split()
        return int(status), int(nanoseconds) / 1e9

    def drop(self):
        self.dropped.set()
        self.process.kill()
        self.process.communicate()


def measure(machine, command, timeout=600, settle=SETTLE, idle=None):
    """Runs a command in a fork that has the helper; answers its page changes.

    `idle` is a second fork, looked at at the same two moments and left alone.
    """
    waiting = Waiting(machine, command, settle)
    twin = Waiting(idle, ["sleep", "86400"], settle) if idle else None
    try:
        with ThreadPoolExecutor(2) as pool:
            beside = pool.submit(twin.first_look) if twin else None
            try:
                first = waiting.first_look()
                idle_first = beside.result() if twin else None
            except BaseException:
                twin.drop() if twin else None   # or leaving the pool would wait for its look
                raise
        status, seconds = waiting.ended(timeout)
        last = look(machine)
        idle_last = look(idle) if twin else None
    finally:
        waiting.drop() if waiting.process.poll() is None else None
        twin.drop() if twin else None
    if status:
        raise vx.Failed(f"`{' '.join(command)[:120]}` ended with {status} in the fork: nothing is concluded from it")
    acquired = last["pages"] - first["pages"]
    return {"command": list(command), "seconds": seconds, "size": last["size"], **change(first, last),
            "idle": change(idle_first, idle_last) if twin else None,
            "owners": owners(machine, acquired, last["size"]), "first": first["pages"], "acquired pages": acquired}


@contextlib.contextmanager
def forks(point, *names, network=None, sends=False):
    """Several forks of a point at once, each with the helper in it."""
    made = [vx.Fork(point, name, network, sends) for name in names]
    with ThreadPoolExecutor(4) as pool:
        started = []
        try:
            for one in made:
                started.append(pool.submit(one.__enter__))
            for each in started:
                each.result()
            list(pool.map(lambda one: vx.put_helper(one.id), made))
            yield [one.id for one in made]
        finally:
            with vx.unbroken():
                for each in started:
                    each.exception()
                list(pool.map(vx.Fork.remove, made))
