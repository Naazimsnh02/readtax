"""The two tests that decide whether Read Tax can work at all.

1. A fork writes known pages. Does the host module name exactly those pages?
2. A fork only answers Redis GETs. Do the pages named by the map become its own,
   and does CLIENT NO-TOUCH keep them shared?
"""
import json
import pathlib
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from readtax import vx
from readtax.module import pages

ROOT = pathlib.Path(__file__).parents[1]
KEYS, VALUE, READS, SETTLE = 200_000, 20, 1000, 5
START = ("while [ ! -f /go ]; do sleep 1; done; "
         "redis-server --save '' --appendonly no --enable-debug-command yes --daemonize yes; "
         "exec python3 /agent.py serve")


def source(network):
    boot = vx.made("disk", "from-image", "docker.io/library/redis:7.2-alpine", "--name", "source-boot")
    vx.run("vx", "disk", "wait", boot)
    machine = vx.made("machine", "create", boot, "--name", "source", "--cpus", "1", "--memory", "1G",
                      "--net", f"eth0={network}", "--", "sh", "-c", START)
    vx.run("vx", "machine", "wait", machine, "running")
    vx.retried("vx", "machine", "exec", machine, "--", "apk", "add", "--no-cache", "python3")
    vx.execute(machine, "sh", "-c", "cat > /agent.py && touch /go", input=(ROOT / "guest/agent.py").read_text())
    for _ in range(30):
        try:
            print("redis", vx.ask(machine, op="ping")["redis"], flush=True)
            break
        except RuntimeError as error:
            last = error
            time.sleep(2)
    else:
        raise last
    print("filled", vx.ask(machine, op="redis_fill", keys=KEYS, value_size=VALUE), flush=True)
    time.sleep(10)
    return machine


def main():
    network = vx.made("network", "create", "--name", "probe")
    point = vx.capture(source(network), "probe-point")

    mapper = vx.fork(point, network, "mapper")
    arena = vx.ask(mapper, op="arena_map")["frames"]
    redis = vx.ask(mapper, op="redis_map", keys=KEYS)
    vx.remove(mapper)
    if None in arena or None in redis["frames"]:
        raise SystemExit("some mapped addresses have no page behind them")

    headers = redis["frames"]
    by_address = sorted(range(KEYS), key=redis["addresses"].__getitem__)
    first_on_page = {}
    for key in by_address:
        first_on_page.setdefault(headers[key], key)
    print(f"{KEYS} value headers lie on {len(first_on_page)} pages", flush=True)
    chance = random.Random(1)
    packed = by_address[KEYS // 2:KEYS // 2 + READS]
    scattered = chance.sample(sorted(first_on_page.values()), READS)
    written = sorted(chance.sample(range(len(arena)), READS))
    arena_set, header_set = set(arena), set(headers)

    def touched(keys):
        return {headers[key] for key in keys}

    arms = [
        ("idle", None, arena_set | header_set, set()),
        ("arena write", dict(op="arena_write", pages=written), arena_set, {arena[page] for page in written}),
        ("arena read", dict(op="arena_read", pages=written), arena_set, set()),
        ("GET missing keys", dict(op="redis_get", keys=packed, prefix="gone"), header_set, set()),
        ("GET packed", dict(op="redis_get", keys=packed), header_set, touched(packed)),
        ("GET scattered", dict(op="redis_get", keys=scattered), header_set, touched(scattered)),
        ("GET scattered, NO-TOUCH", dict(op="redis_get", keys=scattered, no_touch=True), header_set, set()),
    ]

    def measure(numbered):
        number, (name, request, scope, predicted) = numbered
        machine = vx.fork(point, network, f"arm-{number}")
        time.sleep(SETTLE)
        first = vx.owned(machine)
        before = pages(first["runs"])
        answer = vx.ask(machine, **request) if request else time.sleep(2)
        last = vx.owned(machine)
        after = pages(last["runs"])
        moved = None
        if "arena" in name:
            moved = sum(a != b for a, b in zip(arena, vx.ask(machine, op="arena_map")["frames"]))
        elif request:
            moved = sum(a != b for a, b in zip(headers, vx.ask(machine, op="redis_map", keys=KEYS)["frames"]))
        observed = after & scope
        row = {
            "arm": name, "answer": answer, "predicted": len(predicted), "observed": len(observed),
            "correct": len(observed & predicted), "missed": len(predicted - observed),
            "unexpected": len(observed - predicted), "in scope before": len(before & scope),
            "all new pages": len(after - before), "own before": len(before), "own after": len(after),
            "module count": last["held"] + last["away"], "pages that moved": moved}
        print(json.dumps(row), flush=True)
        vx.remove(machine)
        return row

    # Pages are counted, not timed, and each fork has a layer of its own: they may run together.
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(measure, enumerate(arms)))

    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / "probe.json").write_text(json.dumps(results, indent=1))
    columns = ["arm", "predicted", "observed", "correct", "missed", "unexpected", "all new pages", "pages that moved"]
    table = ["| " + " | ".join(columns) + " |", "|" + " --- |" * len(columns)]
    table += ["| " + " | ".join(str(row[column]) for column in columns) + " |" for row in results]
    (out / "probe.md").write_text("\n".join(table) + "\n")
    print("\n".join(table))


if __name__ == "__main__":
    main()
