"""Machines, points and disks, by way of the vx command line; the host module, by way of sudo or SSH."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).parent
HELPER = pathlib.Path(os.environ.get("READTAX_GUEST", HERE.parent / "build" / "readtax-guest"))
INSIDE = "/tmp/readtax-guest"


class Failed(RuntimeError):
    pass


def run(*words, input=None, timeout=600):
    done = subprocess.run(words, input=input, capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip())[-1500:]
        raise Failed(f"`{' '.join(words)[:160]}` ended with {done.returncode}: {said}")
    return done.stdout


def vx(*words, **options):
    return run("vx", *words, **options)


def soon(*words, seconds=60, **options):
    """A vx command that may be refused for a moment, as a capture or a disk just let go can be."""
    until = time.monotonic() + seconds
    while True:
        try:
            return vx(*words, **options)
        except Failed:
            if time.monotonic() > until:
                raise
            time.sleep(1)


def made(*words):
    """Makes one thing and answers its id. Asked once only: a second try could make a second one."""
    end = words.index("--") if "--" in words else len(words)
    return json.loads(vx(*words[:end], "--json", *words[end:]))["id"]


def execute(machine, *command, input=None, timeout=600):
    return vx("machine", "exec", machine, *(["--input"] if input is not None else []), "--", *command,
              input=input, timeout=timeout)


def put(machine, path, content, mode="644"):
    with tempfile.NamedTemporaryFile(delete=False) as file:
        file.write(content if isinstance(content, bytes) else content.encode())
    try:
        vx("machine", "fs", "write", machine, path, "--input", file.name, "--mode", mode)
    finally:
        os.unlink(file.name)


def put_helper(machine):
    if not HELPER.exists():
        raise Failed(f"{HELPER} is not built: run `make` in Read Tax's directory first")
    put(machine, INSIDE, HELPER.read_bytes(), "755")


def capture(machine, name):
    point = json.loads(soon("machine", "capture", machine, "--name", name, "--json"))["id"]
    vx("point", "wait", point)
    return point


class Fork:
    """A machine made from a point for as long as the `with` lasts, then removed with its disks.

    It is a copy of a machine that may do real work, so nothing it sends gets out unless asked.
    """

    def __init__(self, point, name="fork", network=None, sends=False):
        self.point, self.name, self.network, self.sends = point, f"readtax-{name}-{os.getpid()}", network, sends
        self.id, self.disks = None, []

    def __enter__(self):
        try:
            told = json.loads(vx("point", "get", self.point, "--json"))
            words = []
            for disk in told["disks"]:
                copy = made("disk", "copy", disk["disk"], "--name", f"{self.name}-{disk['name']}")
                self.disks.append(copy)
                vx("disk", "wait", copy)
                if disk["name"] == "boot":
                    boot = copy
                else:
                    words += ["--block", f"{disk['name']}={copy}"]
            for device in told["shape"]["devices"]:
                if device["kind"] == "net":
                    net = {**device, **device.get("net", {})}
                    words += ["--net", f"{net['name']}={self.network or net['network']}"]
                    words += [] if self.sends else ["--egress", f"{net['name']}=none"]
            self.id = made("machine", "create", boot, "--point", self.point, "--name", self.name, *words)
            vx("machine", "wait", self.id, "running")
            self.started = time.monotonic()
            return self
        except BaseException:
            self.remove()
            raise

    def __exit__(self, *_):
        self.remove()

    def remove(self):
        left = []
        if self.id:
            try:
                vx("machine", "stop", self.id, "--force", "--wait")
                soon("machine", "remove", self.id, "--disks", "all")
                return
            except Failed as error:
                left.append(f"machine {self.id} ({error})")
        for disk in self.disks:
            try:
                soon("disk", "remove", disk, seconds=10)
            except Failed as error:
                left.append(f"disk {disk} ({error})")
        if left:
            print("readtax: not removed: " + "; ".join(left), file=sys.stderr)


def module(*words):
    """Asks the host module on the worker: this host, or the one READTAX_WORKER names for SSH."""
    worker = os.environ.get("READTAX_WORKER")
    if worker:
        said = run("ssh", "-o", "BatchMode=yes", worker, "sudo", "-n", "python3", "-I", "-", *words,
                   input=(HERE / "module.py").read_text())
    else:
        said = run("sudo", "-n", sys.executable, "-I", str(HERE / "module.py"), *words)
    return json.loads(said)
