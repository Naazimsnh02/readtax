"""The two tests that decide whether Read Tax can work at all.

1. A fork writes known pages. Does the host module name exactly those pages?
2. A fork only answers Redis GETs. Do the pages named by the map become its own,
   and does CLIENT NO-TOUCH keep them shared?

Usage: probe.py [SEED]
"""
import json
import pathlib
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from readtax import lab, vx

KEYS, VALUE, READS = 200_000, 20, 1000


def main(seed):
    network = vx.made("network", "create", "--name", "probe")
    machine, filled = lab.source(network, KEYS, VALUE)
    point = vx.capture(machine, "probe-point")

    mapper = vx.fork(point, network, "mapper")
    arena = vx.ask(mapper, op="arena_map")["frames"]
    redis = vx.ask(mapper, op="redis_map", keys=KEYS)
    vx.remove(mapper)
    headers = redis["frames"]
    if None in arena or None in headers:
        raise SystemExit("some mapped addresses have no page behind them")

    by_address = sorted(range(KEYS), key=redis["addresses"].__getitem__)
    first_on_page = {}
    for key in by_address:
        first_on_page.setdefault(headers[key], key)
    chance = random.Random(seed)
    start = chance.randrange(KEYS - READS)
    packed = by_address[start:start + READS]
    scattered = chance.sample(sorted(first_on_page.values()), READS)
    written = sorted(chance.sample(range(len(arena)), READS))
    arena_set, header_set = set(arena), set(headers)

    def touched(keys):
        return {headers[key] for key in keys}

    arms = [
        ("idle", {}, arena_set | header_set, set()),
        ("arena write", dict(op="arena_write", pages=written), arena_set, {arena[page] for page in written}),
        ("arena read", dict(op="arena_read", pages=written), arena_set, set()),
        ("GET missing keys", dict(op="redis_get", keys=packed, prefix="gone"), header_set, set()),
        ("GET packed", dict(op="redis_get", keys=packed), header_set, touched(packed)),
        ("GET scattered", dict(op="redis_get", keys=scattered), header_set, touched(scattered)),
        ("GET scattered, NO-TOUCH", dict(op="redis_get", keys=scattered, no_touch=True), header_set, set()),
    ]

    def run(numbered):
        number, (name, request, scope, predicted) = numbered
        machine = vx.fork(point, network, f"arm-{number}")
        before, after, answer = lab.measure(machine, **request)
        moved = None
        if "arena" in name:
            moved = vx.ask(machine, op="arena_map")["frames"] != arena
        elif request:
            moved = vx.ask(machine, op="redis_map", keys=KEYS, only_digest=True)["digest"] != redis["digest"]
        row = {"arm": name, **lab.score(before, after, scope, predicted), "map moved": moved, "answer": answer}
        print(json.dumps(row), flush=True)
        vx.remove(machine)
        return row

    # Pages are counted, not timed, and each fork has a layer of its own: they may run together.
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, enumerate(arms)))
    lab.report("probe", ["arm", "predicted", "observed", "correct", "missed", "unexpected", "all new pages",
                         "map moved"], rows, seed=seed, keys=KEYS, value_size=VALUE, header_pages=len(header_set), **filled)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
