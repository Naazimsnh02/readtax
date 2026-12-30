"""How much the read tax comes to on a larger database, and over several forks at once.

curve: one fork per number of random reads, with and without NO-TOUCH: predicted pages
       against the pages the module lists, and all the memory the fork took.
fleet: the same reads in FORKS forks at once: what the whole worker holds.

Usage: scale.py curve|fleet VALUE_SIZE [SEED]
"""
import json
import pathlib
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from readtax import lab, vx

KEYS, FORKS, FLEET_READS = 1_000_000, 8, 100_000
CURVE = [1_000, 10_000, 50_000, 200_000]
MIB = 1 << 20


def seconds(reads):
    return 3 + reads / 10_000


def curve(point, network, headers, digest, seed):
    scope = set(headers)

    def run(arm):
        reads, no_touch = arm
        machine = vx.fork(point, network, f"r{reads}-{'quiet' if no_touch else 'touch'}")
        before, after, answer = lab.measure(machine, seconds(reads), op="redis_get_random", reads=reads,
                                            keys=KEYS, seed=seed + reads, no_touch=no_touch)
        chance = random.Random(seed + reads)
        predicted = set() if no_touch else {headers[chance.randrange(KEYS)] for _ in range(reads)}
        moved = vx.ask(machine, op="redis_map", keys=KEYS, only_digest=True)["digest"] != digest
        new = len(after - before)
        row = {"reads": reads, "NO-TOUCH": no_touch, **lab.score(before, after, scope, predicted),
               "new MiB": round(new * 4096 / MIB, 2), "map moved": moved, "answer": answer,
               "other new pages": vx.ask(machine, op="kinds", pages=sorted(after - before - scope))}
        print(json.dumps(row), flush=True)
        vx.remove(machine)
        return row

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(run, [(reads, quiet) for reads in CURVE for quiet in (False, True)]))


def fleet(point, network, seed):
    rows = []
    for no_touch in (True, False):
        with ThreadPoolExecutor(4) as pool:
            empty = vx.held()["in_memory"]
            machines = list(pool.map(lambda n: vx.fork(point, network, f"f{n}-{no_touch}".lower()), range(FORKS)))
        with ThreadPoolExecutor(FORKS) as pool:
            looks = list(pool.map(lambda numbered: lab.measure(
                numbered[1], seconds(FLEET_READS) * 2, op="redis_get_random", reads=FLEET_READS, keys=KEYS,
                seed=seed + numbered[0], no_touch=no_touch), enumerate(machines)))
        added = vx.held()["in_memory"] - empty
        reading = sum(len(after - before) for before, after, _ in looks) * 4096
        rows.append({"NO-TOUCH": no_touch, "forks": FORKS, "reads each": FLEET_READS,
                     "worker MiB added": round(added / MIB, 1), "MiB added per fork": round(added / FORKS / MIB, 1),
                     "of which by reading": round(reading / FORKS / MIB, 1)})
        print(json.dumps(rows[-1]), flush=True)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(vx.remove, machines))
    return rows


def main(what, value_size, seed):
    network = vx.made("network", "create", "--name", "scale")
    machine, filled = lab.source(network, KEYS, value_size)
    point = vx.capture(machine, "scale-point")
    about = dict(seed=seed, keys=KEYS, value_size=value_size, **filled)
    if what == "fleet":
        rows = fleet(point, network, seed)
        columns = list(rows[0])
    else:
        mapper = vx.fork(point, network, "mapper")
        redis = vx.ask(mapper, op="redis_map", keys=KEYS)
        vx.remove(mapper)
        headers = redis["frames"]
        if None in headers:
            raise SystemExit("some value headers have no page behind them")
        about["header_pages"] = len(set(headers))
        rows = curve(point, network, headers, redis["digest"], seed)
        columns = ["reads", "NO-TOUCH", "predicted", "observed", "correct", "missed", "unexpected",
                   "all new pages", "new MiB", "map moved"]
    lab.report(f"{what}-{value_size}", columns, rows, **about)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1)
