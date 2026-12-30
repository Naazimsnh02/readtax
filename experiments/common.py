"""What the experiments share: the machines everything is forked from, workloads, and the report."""
import hashlib
import json
import pathlib
import platform
import random
import sys
import time

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from readtax import vx  # noqa: E402
from readtax.forecast import Forecast, by_page  # noqa: E402
from readtax.layout import Layout  # noqa: E402

REDIS = "docker.io/library/redis:7.2-alpine"
KEYS_1M = 1_000_000
OUT = ROOT / "results"


def source(name, image, memory, command, cpus=1):
    network = vx.made("network", "create", "--name", name)
    boot = vx.made("disk", "from-image", image, "--name", f"{name}-boot")
    vx.vx("disk", "wait", boot)
    machine = vx.made("machine", "create", boot, "--name", name, "--cpus", str(cpus), "--memory", memory,
                      "--net", f"eth0={network}", "--command", "sh", "--", "-c", command)
    vx.vx("machine", "wait", machine, "running")
    return machine


def key(number):
    return f"key:{number:012d}"


def redis_point(keys, value_size, memory="1G"):
    """A captured Redis that holds `keys` values of `value_size` bytes and has nothing left to do."""
    machine = source("redis", REDIS, memory, "exec redis-server --save '' --appendonly no --enable-debug-command local")
    vx.soon("machine", "exec", machine, "--", "redis-cli", "ping")
    fill = (f"awk 'BEGIN {{ for (n = 0; n < {keys}; n++) printf \"SET key:%012d %0{value_size}d\\r\\n\", n, n }}'"
            " | redis-cli --pipe && while redis-cli DEBUG HTSTATS 0 | grep -q 'rehashing target'; do sleep 1; done")
    vx.execute(machine, "sh", "-c", fill)
    stored = int(vx.execute(machine, "redis-cli", "DBSIZE").split()[-1])
    if stored != keys:
        raise vx.Failed(f"Redis holds {stored} of {keys} keys")
    memory = vx.execute(machine, "redis-cli", "INFO", "memory").split("used_memory:")[1].split()[0]
    time.sleep(5)
    return vx.capture(machine, "redis-ready"), {"keys": keys, "value size": value_size, "used_memory": int(memory)}


def zipf(keys, exponent, seed):
    """How often each key is read when the r-th most popular gets 1/r^exponent; which is which is by lot."""
    ranks = list(range(1, keys + 1))
    random.Random(seed).shuffle(ranks)
    return [rank ** -exponent for rank in ranks]


def reads(count, keys, seed, weights=None):
    chance = random.Random(seed)
    return chance.choices(range(keys), weights, k=count) if weights else [chance.randrange(keys) for _ in range(count)]


def trace(numbers, no_touch=False, prefix="key"):
    head = "CLIENT NO-TOUCH ON\r\n" if no_touch else ""
    return head + "".join(f"GET {prefix}:{number:012d}\r\n" for number in numbers)


TRACE = "/tmp/trace"
PLAY = ["sh", "-c", f"redis-cli --pipe < {TRACE}"]


def seal(forecast, name):
    """Writes a forecast before its run, and its hash to the log, so that it cannot be changed after."""
    OUT.mkdir(exist_ok=True)
    path = OUT / f"forecast-{name}.json"
    forecast.write(path)
    mean, deviation = forecast.pages()
    print(f"sealed {time.strftime('%H:%M:%S')} {path.name}: {mean:.1f} ± {deviation:.1f} pages,"
          f" sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}", flush=True)
    return Forecast.read(path)


def offsets(frames, size):
    if None in frames:
        raise vx.Failed("an object has no page behind it in the point")
    layout = Layout(size)
    return [layout.offset(frame) for frame in frames]


def row(told, **first):
    """A measurement as a row, without its page lists."""
    return {**first, **{name: value for name, value in told.items() if name not in ("first", "acquired pages", "command")}}


def report(name, columns, rows, **about):
    OUT.mkdir(exist_ok=True)
    about |= {"virtax": vx.run("vx", "version").split("\n")[0].strip(), "kernel": platform.release()}
    (OUT / f"{name}.json").write_text(json.dumps({"about": about, "rows": rows}, indent=1) + "\n")
    cell = lambda value: f"{value:.2f}" if isinstance(value, float) else str(value)
    lines = [f"### {name}", "", ", ".join(f"{k}: {v}" for k, v in about.items()), "",
             "| " + " | ".join(columns) + " |", "|" + " --- |" * len(columns)]
    lines += ["| " + " | ".join(cell(one.get(column, "")) for column in columns) + " |" for one in rows]
    (OUT / f"{name}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
