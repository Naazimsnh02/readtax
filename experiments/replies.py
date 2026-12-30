"""What do unstamped reads of larger values still cost? Replies that wait for their reader, or not?

The same NO-TOUCH reads three ways: all sent at once, so that replies pile up; one at a time, each
reply read before the next request; and all at once for keys that do not exist, whose replies are short.

Usage: replies.py SEED
"""
import sys

from common import KEYS_1M, PLAY, TRACE, reads, redis_point, report, row, trace, vx, zipf
from readtax.measure import forks, measure, mib

READS = 100_000


def main(seed):
    point, about = redis_point(KEYS_1M, 200)
    drawn = reads(READS, KEYS_1M, 1000 * seed, zipf(KEYS_1M, 1.0, seed))
    one_by_one = ["sh", "-c", f"redis-cli < {TRACE} > /dev/null"]
    rows = []
    for how, prefix, command in (("all at once", "key", PLAY), ("one at a time", "key", one_by_one),
                                 ("all at once, missing keys", "gone", PLAY)):
        with forks(point, "replies") as (fork,):
            asked = trace(drawn, True, prefix)
            vx.put(fork, TRACE, asked.replace("\r", "") if command is one_by_one else asked)
            told = measure(fork, command)
            hits = int(vx.execute(fork, "redis-cli", "INFO", "stats").split("keyspace_hits:")[1].split()[0])
        if hits != (READS if prefix == "key" else 0):
            raise vx.Failed(f"Redis found {hits} keys")
        rows.append(row(told, **{"NO-TOUCH reads": how, "net MiB": mib(told["net"])}))
    report(f"replies-{seed}", ["NO-TOUCH reads", "net MiB", "seconds"], rows, seed=seed, reads=READS, **about)


if __name__ == "__main__":
    main(int(sys.argv[1]))
