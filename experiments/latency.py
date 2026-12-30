"""Does the first write to a shared page slow a read down, and by how much?

One fork at a time and nothing beside it. Each plays the same reads twice: the first pass copies
pages, the second finds them private. The same with NO-TOUCH, where neither pass copies any. What
the first pass costs over the second, less the same for NO-TOUCH, is the copying's own cost.
The order of each pair is by lot. Meant for a server that is not itself a virtual machine.

Usage: latency.py PAIRS SEED
"""
import json
import random
import sys
from statistics import median

from common import KEYS_1M, PLAY, TRACE, reads, redis_point, report, trace, vx
from readtax.measure import forks, measure

READS = 10_000


def interval(values, seed, rounds=10_000):
    """The middle 95% of the medians of samples drawn from these values."""
    chance = random.Random(seed)
    medians = sorted(median(chance.choices(values, k=len(values))) for _ in range(rounds))
    return medians[int(rounds * 0.025)], medians[int(rounds * 0.975)]


def main(pairs, seed):
    point, about = redis_point(KEYS_1M, 20)
    chance, rows, extra = random.Random(seed), [], []
    for pair in range(pairs):
        drawn = reads(READS, KEYS_1M, 1000 * seed + pair)
        cost = {}
        for how in chance.sample(["touch", "NO-TOUCH"], 2):
            with forks(point, f"pair-{pair}") as (fork,):
                vx.put(fork, TRACE, trace(drawn, how == "NO-TOUCH"))
                first = measure(fork, PLAY)
                second = measure(fork, PLAY, settle=6)
            cost[how] = first["seconds"] - second["seconds"]
            rows.append({"pair": pair, "how": how, "first ms": first["seconds"] * 1e3, "second ms": second["seconds"] * 1e3,
                         "pages in the first": first["acquired"], "pages in the second": second["acquired"]})
            print(json.dumps(rows[-1]), flush=True)
        extra.append((cost["touch"] - cost["NO-TOUCH"]) * 1e3)
    low, high = interval(extra, seed)
    report(f"latency-{seed}", ["pair", "how", "first ms", "second ms", "pages in the first", "pages in the second"], rows,
           reads=READS, **{"median extra ms": round(median(extra), 3), "95% interval ms": [round(low, 3), round(high, 3)],
                           "extra ms of each pair": [round(one, 3) for one in extra]}, **about)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
