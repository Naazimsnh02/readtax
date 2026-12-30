"""Is the page accounting right? A program writes known pages; does virtax name exactly those?

Also on a machine of 4 GiB, whose memory has a hole: there a guest page number is not where the
page lies in the machine's memory, and taking it for that must fail.

Usage: control.py MEMORY_GIB [SEED]
"""
import random
import sys

from common import ROOT, offsets, report, row, source, vx
from readtax.measure import frames, look, measure, forks

PAGES = 1000


def main(gib, seed):
    arena_mib = 64 if gib < 4 else 1500
    machine = source("arena", "docker.io/library/alpine:3.22", f"{gib}G",
                     f"while [ ! -x /arena ]; do sleep 1; done; exec /arena serve {arena_mib}")
    vx.put(machine, "/arena", (ROOT / "build/arena").read_bytes(), "755")
    vx.soon("machine", "exec", machine, "--", "test", "-s", "/tmp/arena")
    point = vx.capture(machine, "arena-ready")
    vx.vx("machine", "stop", machine, "--force", "--wait")

    with forks(point, "map") as (mapper,):
        size = look(mapper)["size"]
        addresses = [int(line, 16) for line in vx.execute(mapper, "cat", "/tmp/arena").split()]
        guest = frames(mapper, vx.execute(mapper, "pidof", "arena").split()[0], addresses)
    held = offsets(guest, size)
    arena = set(held)
    picked = sorted(random.Random(seed).sample(range(len(held)), PAGES))
    rows = []
    for does, foretold in (("write", {held[page] for page in picked}), ("read", set())):
        with forks(point, does, "idle") as (fork, idle):
            vx.put(fork, "/tmp/list", "".join(f"{page}\n" for page in picked))
            told = measure(fork, ["/arena", does, "/tmp/list"], idle=idle)
        seen, naive = told["acquired pages"] & arena, {guest[page] for page in picked} if does == "write" else set()
        rows.append(row(told, does=does, **{
            "pages asked": PAGES, "foretold": len(foretold), "observed": len(seen), "correct": len(seen & foretold),
            "missed": len(foretold - seen), "not foretold": len(seen - foretold),
            "owned before": len(told["first"] & foretold), "above the hole": sum(guest[page] >= 1 << 20 for page in picked),
            "missed if the hole is ignored": len(naive - told["acquired pages"])}))
    report(f"control-{gib}g-{seed}", ["does", "foretold", "observed", "correct", "missed", "not foretold", "owned before",
                                      "above the hole", "missed if the hole is ignored"], rows, seed=seed, memory_gib=gib)
    if any(one["missed"] or one["not foretold"] for one in rows):
        sys.exit("the control failed: no other result stands")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1)
