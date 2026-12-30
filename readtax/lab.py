"""What every experiment shares: the Redis machine all forks come from, and one clean measurement."""
import json
import pathlib
import time

from readtax import vx
from readtax.module import pages

ROOT = pathlib.Path(__file__).parents[1]
IMAGE = "docker.io/library/redis:7.2-alpine"
START = ("while [ ! -f /go ]; do sleep 1; done; "
         "redis-server --save '' --appendonly no --enable-debug-command yes --daemonize yes; "
         "exec python3 /agent.py serve")
FIRE = 12     # seconds from delivering a request to running it
SETTLE = 6    # of those, seconds left for the delivery's own writes to end


def source(network, keys, value_size, memory="1G"):
    boot = vx.made("disk", "from-image", IMAGE, "--name", "source-boot")
    vx.run("vx", "disk", "wait", boot)
    machine = vx.made("machine", "create", boot, "--name", "source", "--cpus", "1", "--memory", memory,
                      "--net", f"eth0={network}", "--", "sh", "-c", START)
    vx.run("vx", "machine", "wait", machine, "running")
    vx.retried("vx", "machine", "exec", machine, "--", "apk", "add", "--no-cache", "python3")
    vx.execute(machine, "sh", "-c", "cat > /agent.py && touch /go", input=(ROOT / "guest/agent.py").read_text())
    for left in range(29, -1, -1):
        try:
            print("redis", vx.ask(machine, op="ping")["redis"], flush=True)
            break
        except RuntimeError:
            if not left:
                raise
            time.sleep(2)
    filled = vx.ask(machine, op="redis_fill", keys=keys, value_size=value_size)
    print("filled", filled, flush=True)
    return machine, filled


def measure(machine, seconds=2, **request):
    """Pages the machine owns before and after one request, with the delivery kept out.

    `seconds` is how long the request may take. A look that came too late, or a request
    that outlasted it, is an error and never a number.
    """
    if request:
        vx.ask(machine, after=FIRE, **request)
    delivered = time.monotonic()
    time.sleep(SETTLE)
    before = pages(vx.owned(machine)["runs"])
    if time.monotonic() - delivered > FIRE - 1:
        raise RuntimeError("the first look ended too close to the request")
    time.sleep(max(0, delivered + FIRE + seconds - time.monotonic()))
    looked = time.monotonic() - delivered
    last = vx.owned(machine)
    after = pages(last["runs"])
    if len(after) != last["held"] + last["away"]:
        raise RuntimeError("the module's page list and page count disagree")
    answer = vx.ask(machine, op="result") if request else {}
    if request and answer["ended"] > looked - 0.5:
        raise RuntimeError(f"the request took {answer['ended'] - FIRE:.1f} s, more than it was given")
    return before, after, answer


def score(before, after, scope, predicted):
    observed = after & scope
    return {"predicted": len(predicted), "observed": len(observed), "correct": len(observed & predicted),
            "missed": len(predicted - observed), "unexpected": len(observed - predicted),
            "all new pages": len(after - before), "own before": len(before), "own after": len(after)}


def report(name, columns, rows, **about):
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps({**about, "rows": rows}, indent=1))
    lines = [f"### {name}", "", json.dumps(about), "",
             "| " + " | ".join(columns) + " |", "|" + " --- |" * len(columns)]
    lines += ["| " + " | ".join(str(row.get(column, "")) for column in columns) + " |" for row in rows]
    (out / f"{name}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
