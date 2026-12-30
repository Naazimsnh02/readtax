"""The same tax in CPython: to use an object is to write its reference count.

Foretold page by page from the objects' addresses, then read once and once more. gc.freeze() is
often given as the cure for forked Python; it keeps the collector away from the objects, and is
tried here against plain reads. An array holds its numbers in place, with no count to write.

Usage: cpython.py SEED
"""
import sys

from common import ROOT, Forecast, by_page, offsets, report, row, seal, source, vx
from readtax.measure import forks, frames, look, measure

ARMS = [("objects", 8001, "objects"), ("objects after gc.freeze()", 8002, "objects"), ("array", 8001, "array")]


def main(seed):
    machine = source("python", "docker.io/library/python:3.13-alpine", "1G",
                     "while [ ! -s /catalogue.py ]; do sleep 1; done; sleep 1; "
                     "python3 /catalogue.py 8002 freeze & exec python3 /catalogue.py 8001 plain")
    vx.put(machine, "/catalogue.py", (ROOT / "experiments/catalogue.py").read_text())
    for port in (8001, 8002):
        vx.soon("machine", "exec", machine, "--", "wget", "-qO-", f"http://127.0.0.1:{port}/array/1", seconds=120)
    version = vx.execute(machine, "python3", "-VV").strip()
    point = vx.capture(machine, "python-ready")
    vx.vx("machine", "stop", machine, "--force", "--wait")

    foretold = {}
    with forks(point, "map") as (mapper,):
        size = look(mapper)["size"]
        for port in (8001, 8002):
            pid = vx.execute(mapper, "sh", "-c", f"grep -l 'catalogue.py.{port}' /proc/[0-9]*/cmdline | grep -v self"
                             " | while read f; do d=${f%/cmdline}; [ \"$(cat $d/comm)\" = python3 ] && echo ${d#/proc/}; done").split()[-1]
            addresses = [int(one, 16) for one in vx.execute(mapper, "cat", f"/tmp/addresses-{port}").split()]
            held = offsets(frames(mapper, pid, addresses), size)
            foretold[port] = by_page(held), set(held), len(held)

    rows = []
    arms = ARMS[seed % 3:] + ARMS[:seed % 3]
    for name, port, kind in arms:
        rates, every, objects = foretold[port]
        forecast = seal(Forecast(point, size, rates, objects, every if kind == "objects" else ()), f"python-{seed}-{name.split('(')[0].replace(' ', '-')}")
        with forks(point, "read", "idle") as (fork, idle):
            told = measure(fork, ["sh", "-c", f"wget -qO- http://127.0.0.1:{port}/{kind}/2 > /tmp/took"], idle=idle)
            _, first, second = vx.execute(fork, "cat", "/tmp/took").split()
        held = forecast.held_against(told["first"], told["acquired pages"])
        rows.append(row(told, **{"data": name, "foretold": int(held["forecast"]), "observed": held["observed"], "correct": held["correct"],
                                 "missed": held["missed"], "not foretold": held["unexpected"], "owned before": held["owned before"],
                                 "net MiB": told["net"] * 4096 / (1 << 20), "idle MiB": told["idle"]["net"] * 4096 / (1 << 20),
                                 "first pass ms": int(first) / 1e6, "second pass ms": int(second) / 1e6}))
    report(f"python-{seed}", ["data", "foretold", "observed", "correct", "missed", "not foretold", "owned before", "net MiB",
                              "idle MiB", "first pass ms", "second pass ms"], rows, seed=seed, python=version, objects=1_000_000)


if __name__ == "__main__":
    main(int(sys.argv[1]))
