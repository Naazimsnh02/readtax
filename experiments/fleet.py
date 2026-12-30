"""What the read tax comes to on a worker: eight forks at once, each with reads of its own.

Three fleets from one point: reads that touch, the same reads with NO-TOUCH, and no reads. The
order turns with the seed, so that over the seeds each comes first, second and third as often.

Usage: fleet.py VALUE_SIZE SEED
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from statistics import mean

from common import PLAY, TRACE, reads, redis_point, report, trace, vx, zipf
from readtax.measure import forks, measure, mib

KEYS, FORKS, READS = 1_000_000, 8, 100_000
FLEETS = ["touch", "NO-TOUCH", "idle"]


def main(value_size, seed):
    point, about = redis_point(KEYS, value_size)
    weights = zipf(KEYS, 1.0, seed)
    drawn = [reads(READS, KEYS, 1000 * seed + number, weights) for number in range(FORKS)]
    rows = []
    for fleet in FLEETS[seed % 3:] + FLEETS[:seed % 3]:
        empty = vx.module("--held")["in_memory"]
        with forks(point, *[f"{fleet.lower()}-{number}" for number in range(FORKS)]) as machines:
            def play(number):
                if fleet == "idle":
                    return measure(machines[number], ["sleep", "2"])
                vx.put(machines[number], TRACE, trace(drawn[number], fleet == "NO-TOUCH"))
                return measure(machines[number], PLAY)

            with ThreadPoolExecutor(FORKS) as pool:
                told = list(pool.map(play, range(FORKS)))
            full = vx.module("--held")["in_memory"]
        rows.append({"fleet": fleet, "own MiB a fork": mean(mib(one["own after"]) for one in told),
                     "least": min(mib(one["own after"]) for one in told), "most": max(mib(one["own after"]) for one in told),
                     "grown by the command": mean(mib(one["net"]) for one in told),
                     "worker MiB a fork": (full - empty) / FORKS / (1 << 20),
                     "seconds": [one["seconds"] for one in told]})
        print(json.dumps(rows[-1]), flush=True)
    report(f"fleet-{value_size}-{seed}", ["fleet", "own MiB a fork", "least", "most", "grown by the command",
                                         "worker MiB a fork"], rows, seed=seed, forks=FORKS, reads=READS, pattern="zipf 1.0", **about)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
