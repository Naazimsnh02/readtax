"""Machines, points and disks, by way of the vx command line; the host module, by way of sudo or SSH."""
import contextlib
import json
import os
import pathlib
import secrets
import signal
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).parent
HELPER = pathlib.Path(os.environ.get("READTAX_GUEST", HERE.parent / "build" / "readtax-guest"))
MARK = secrets.token_hex(8)   # in the name of every file put in a guest: no file there is taken for ours
INSIDE = f"/tmp/readtax-guest-{MARK}"
left = []   # what could not be removed


class Failed(RuntimeError):
    pass


_removing = 0


def _stop(number, _):
    if _removing:
        print("readtax: removing the forks first", file=sys.stderr)
    else:
        raise SystemExit(128 + number)


def tidy_when_stopped():
    """Ctrl-C, a cancelled job and a lost terminal end readtax by way of its clean-up."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stop)


@contextlib.contextmanager
def unbroken():
    global _removing
    _removing += 1
    try:
        yield
    finally:
        _removing -= 1


def run(*words, input=None, timeout=600):
    # A session of its own: Ctrl-C must not end a command that is just making something.
    try:
        done = subprocess.run(words, input=input, capture_output=True, text=True, timeout=timeout, start_new_session=True)
    except subprocess.TimeoutExpired:
        raise Failed(f"`{' '.join(words)[:160]}` did not end within {timeout} s") from None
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


@contextlib.contextmanager
def helper_in(machine):
    """The helper in a machine that goes on running, for as long as the `with` lasts."""
    there = False
    try:
        put_helper(machine)
        there = True
        yield
    finally:
        with unbroken():
            try:
                vx("machine", "fs", "remove", machine, INSIDE)
            except Failed as error:
                if there:   # else it may never have come to be
                    left.append(INSIDE)
                    print(f"readtax: {INSIDE} was not removed from {machine}: {error}", file=sys.stderr)


def capture(machine, name):
    point = json.loads(soon("machine", "capture", machine, "--name", name, "--json"))["id"]
    vx("point", "wait", point)
    return point


class Fork:
    """A machine made from a point for as long as the `with` lasts, then removed with its disks.

    It is a copy of a machine that may do real work. Unless told otherwise it is therefore alone on
    a network made for it, with no way out: no egress rule keeps machines of one network apart.
    """

    def __init__(self, point, name="fork", network=None, sends=False):
        self.point, self.name, self.network, self.sends = point, f"readtax-{name}-{os.getpid()}", network, sends
        self.id, self.disks, self.alone = None, [], None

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
                    if not (self.network or self.sends or self.alone):
                        self.alone = made("network", "create", "--name", self.name)
                    words += ["--net", f"{net['name']}={self.network or self.alone or net['network']}"]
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
        """Removes whatever was made. What cannot be is named, and makes readtax end with an error."""
        def gone(kind, name, *words, seconds=20):
            try:
                soon(kind, *words, seconds=seconds)
                return True
            except Failed as error:
                left.append(name)
                print(f"readtax: {kind} {name} was not removed: {error}", file=sys.stderr)
                return False

        machine, disks, alone = self.id, self.disks, self.alone
        self.id, self.disks, self.alone = None, [], None
        if machine:
            if gone("machine", machine, "stop", machine, "--force", "--wait") and \
                    gone("machine", machine, "remove", machine, "--disks", "all", seconds=60):
                disks = []
        for disk in disks:
            gone("disk", disk, "remove", disk)
        if alone:
            gone("network", alone, "remove", alone)


def module(*words):
    """Asks the host module on the worker: this host, or the one READTAX_WORKER names for SSH."""
    worker = os.environ.get("READTAX_WORKER")
    if worker:
        said = run("ssh", "-o", "BatchMode=yes", worker, "sudo", "-n", "python3", "-I", "-", *words,
                   input=(HERE / "module.py").read_text())
    else:
        said = run("sudo", "-n", sys.executable, "-I", str(HERE / "module.py"), *words)
    return json.loads(said)
