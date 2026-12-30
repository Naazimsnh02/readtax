"""What a fork takes while nobody asks anything of it, and when it is quiet enough to measure."""
import time

from common import redis_point, report
from readtax.measure import forks, look, owners

EVERY, UNTIL = 3, 60


def main():
    point, about = redis_point(200_000, 20)
    with forks(point, "watched") as (fork,):
        start, looks = time.monotonic(), []
        while (now := time.monotonic() - start) < UNTIL:
            looks.append((now, look(fork)))
            time.sleep(EVERY)
        rows, seen = [], set()
        for now, told in looks:
            new = told["pages"] - seen
            used = owners(fork, new, told["size"]) if new else []
            rows.append({"second": round(now), "own": len(told["pages"]), "new": len(new), "gone": len(seen - told["pages"]),
                         "most of the new": "; ".join(f"{one['pages']} {one['program'] or ''} {one['what']}".replace("  ", " ") for one in used[:4])})
            seen |= told["pages"]
    report("idle", ["second", "own", "new", "gone", "most of the new"], rows, **about)


if __name__ == "__main__":
    main()
