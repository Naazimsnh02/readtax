"""The few vx commands Read Tax needs."""
import json
import subprocess
import sys
import time


def run(*args, input=None, timeout=300):
    done = subprocess.run(args, input=input, capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f"{' '.join(args)[:200]} exited {done.returncode}: {done.stderr[-2000:]}{done.stdout[-500:]}")
    return done.stdout


def retried(*args, tries=30, **options):
    for left in range(tries - 1, -1, -1):
        try:
            return run(*args, **options)
        except RuntimeError:
            if not left:
                raise
            time.sleep(2)


def made(*args):
    end = args.index("--") if "--" in args else len(args)
    return json.loads(retried("vx", *args[:end], "--json", *args[end:]))["id"]


def execute(machine, *command, input=None):
    flags = ["--input"] if input is not None else []
    return run("vx", "machine", "exec", machine, *flags, "--", *command, input=input)


def ask(machine, **request):
    """One request to the agent inside the machine."""
    answer = json.loads(execute(machine, "python3", "/agent.py", "call", input=json.dumps(request)))
    if "error" in answer:
        raise RuntimeError(f"agent, {request['op']}: {answer['error']}")
    return answer


def capture(machine, name):
    point = made("machine", "capture", machine, "--name", name)
    run("vx", "point", "wait", point)
    return point


def fork(point, network, name):
    told = json.loads(run("vx", "point", "get", point, "--json"))
    boot = next(disk["disk"] for disk in told["disks"] if disk["name"] == "boot")
    copy = made("disk", "copy", boot, "--name", f"{name}-boot")
    run("vx", "disk", "wait", copy)
    machine = made("machine", "create", copy, "--point", point, "--name", name, "--net", f"eth0={network}")
    run("vx", "machine", "wait", machine, "running")
    retried("vx", "machine", "exec", machine, "--", "true")
    return machine


def remove(machine):
    try:
        run("vx", "machine", "stop", machine, "--wait")
        retried("vx", "machine", "remove", machine, "--disks", "all")
    except RuntimeError as error:
        print(f"warning: {machine} was not removed: {error}", file=sys.stderr)


def held():
    return json.loads(run("sudo", sys.executable, "-m", "readtax.module", "held"))


def owned(machine):
    """What the host module says this machine holds of its own."""
    return json.loads(run("sudo", sys.executable, "-m", "readtax.module", machine))
