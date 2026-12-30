"""The pages of two forks that were asked the same 10,000 reads, for docs/pages.png to be drawn from.

Usage: picture.py SEED
"""
import json
import sys

from common import KEYS_1M, OUT, PLAY, TRACE, key, offsets, reads, redis_point, trace, vx
from readtax import redis
from readtax.layout import runs
from readtax.measure import forks, look, measure

READS = 10_000


def main(seed):
    point, about = redis_point(KEYS_1M, 20)
    with forks(point, "map") as (mapper,):
        size = look(mapper)["size"]
        _, frames = redis.headers(mapper, [key(number) for number in range(KEYS_1M)])
    drawn = reads(READS, KEYS_1M, 1000 * seed)
    told = {"size": size, "reads": READS, "seed": seed, **about, "headers": runs(set(offsets(frames, size)))}
    for how in ("touch", "NO-TOUCH"):
        with forks(point, "picture") as (fork,):
            vx.put(fork, TRACE, trace(drawn, how == "NO-TOUCH"))
            found = measure(fork, PLAY)
        told[how] = {"net": found["net"], "acquired": runs(found["acquired pages"]), "before": runs(found["first"])}
    OUT.mkdir(exist_ok=True)
    (OUT / f"picture-{seed}.json").write_text(json.dumps(told) + "\n")
    print({how: told[how]["net"] for how in ("touch", "NO-TOUCH")})


if __name__ == "__main__":
    main(int(sys.argv[1]))
