"""What a fork takes while nobody asks anything of it: when, and which pages."""
import pathlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from readtax import lab, vx
from readtax.module import pages

EVERY, UNTIL = 3, 75


def main():
    network = vx.made("network", "create", "--name", "idle")
    machine, filled = lab.source(network, 200_000, 20)
    point = vx.capture(machine, "idle-point")

    def watch(number):
        fork = vx.fork(point, network, f"idle-{number}")
        start, rows, seen, fresh = time.monotonic(), [], set(), []
        while (now := time.monotonic() - start) < UNTIL:
            own = pages(vx.owned(fork)["runs"])
            fresh.append((round(now), own - seen))
            rows.append({"fork": number, "second": round(now), "own": len(own), "new": len(own - seen),
                         "gone": len(seen - own)})
            seen |= own
            time.sleep(EVERY)
        for row, (_, new) in zip(rows, fresh):
            row["now used for"] = vx.ask(fork, op="kinds", pages=sorted(new)) if new else {}
        vx.remove(fork)
        return rows

    with ThreadPoolExecutor(2) as pool:
        rows = [row for rows in pool.map(watch, range(2)) for row in rows]
    lab.report("idle", ["fork", "second", "own", "new", "gone", "now used for"], rows, **filled)


if __name__ == "__main__":
    main()
