"""Can the cost be foretold from how often keys are read, without knowing which reads will come?

The forecast is made from the page map and the popularity of the keys, sealed, and only then is a
workload drawn, with a seed of its own. The same reads are also foretold page by page, which
checks the map; and played with CLIENT NO-TOUCH, and against keys that do not exist.

Usage: blind.py VALUE_SIZE SEED
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from common import (PLAY, TRACE, Forecast, by_page, key, offsets, reads, redis_point, report, row, seal, trace, vx, zipf)
from readtax import redis
from readtax.measure import forks, look, measure

KEYS = 1_000_000


def main(value_size, seed):
    point, about = redis_point(KEYS, value_size)
    with forks(point, "map") as (mapper,):
        size = look(mapper)["size"]
        _, frames = redis.headers(mapper, [key(number) for number in range(KEYS)])
    held = offsets(frames, size)
    popular = {"uniform": None, "zipf 1.0": zipf(KEYS, 1.0, seed)}
    rates = {name: by_page(held, weights) for name, weights in popular.items()}

    arms = [(pattern, count, "touch") for pattern in popular for count in (1_000, 10_000, 100_000)]
    arms += [("zipf 1.0", 10_000, "NO-TOUCH"), ("zipf 1.0", 10_000, "missing keys")]
    sealed = {arm: seal(Forecast(point, size, rates[arm[0]], arm[1]), f"{value_size}-{seed}-{arm[0].split()[0]}-{arm[1]}")
              for arm in arms if arm[2] == "touch"}

    def play(numbered):
        number, (pattern, count, how) = numbered
        drawn = reads(count, KEYS, 1000 * seed + number, popular[pattern])
        exact = Forecast(point, size, rates[pattern], count, {held[one] for one in drawn} if how == "touch" else ())
        with forks(point, f"play-{number}") as (fork,):
            vx.put(fork, TRACE, trace(drawn, how == "NO-TOUCH", "gone" if how == "missing keys" else "key"))
            told = measure(fork, PLAY)
            hits = int(vx.execute(fork, "redis-cli", "INFO", "stats").split("keyspace_hits:")[1].split()[0])
        if hits != (0 if how == "missing keys" else count):
            raise vx.Failed(f"Redis found {hits} of {count} keys")
        page_by_page = exact.held_against(told["first"], told["acquired pages"])
        blind = sealed[pattern, count, how].held_against(told["first"], told["acquired pages"]) if how == "touch" else {}
        found = row(told, pattern=pattern, reads=count, how=how, **{
            "forecast": blind.get("forecast", ""), "range": f"{blind['low']} to {blind['high']}" if blind else "",
            "observed": page_by_page["observed"], "holds": blind.get("holds", ""), "correct": page_by_page["correct"],
            "missed": page_by_page["missed"], "not foretold": page_by_page["unexpected"],
            "not foretold pages": page_by_page["unexpected pages"],
            "owned before": page_by_page["owned before"], "blind": blind})
        print(json.dumps(found), flush=True)
        return found

    # Pages are counted, not timed, and every fork has a layer of its own: they may run together.
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(play, enumerate(arms)))
    report(f"blind-{value_size}-{seed}", ["pattern", "reads", "how", "forecast", "range", "observed", "holds", "correct",
                                         "missed", "not foretold", "owned before", "net"], rows,
           seed=seed, **{"header pages": len(set(held))}, **about)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
