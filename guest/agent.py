"""Runs inside the machine: a test arena, a Redis client, and the address-to-page map.

`serve` keeps the arena and answers on a unix socket; `call` sends it one request from stdin.
"""
import json
import hashlib
import mmap
import os
import random
import re
import socket
import struct
import subprocess
import sys
import ctypes
import time

PAGE = 4096
SOCKET = "/run/readtax.sock"
PRESENT = 1 << 63
FRAME = (1 << 55) - 1
# Bits of /proc/kpageflags, the most telling first (Documentation/admin-guide/mm/pagemap.rst).
KINDS = [("free", 10), ("page table", 26), ("slab", 7), ("program memory", 12), ("file cache", 5)]


def frames(pid, addresses):
    """Guest page number behind each virtual address, or None where nothing is mapped."""
    found = {}
    with open(f"/proc/{pid}/pagemap", "rb", buffering=0) as file:
        for page in sorted({address // PAGE for address in addresses}):
            entry, = struct.unpack("<Q", os.pread(file.fileno(), 8, page * 8))
            frame = entry & FRAME
            if entry & PRESENT and not frame:
                raise RuntimeError("pagemap hides page numbers: CAP_SYS_ADMIN is missing")
            found[page] = frame if entry & PRESENT else None
    return [found[address // PAGE] for address in addresses]


class Redis:
    def __init__(self):
        self.socket = socket.create_connection(("127.0.0.1", 6379))
        self.file = self.socket.makefile("rb")

    def send(self, commands):
        self.socket.sendall(b"".join(
            b"*%d\r\n" % len(command) + b"".join(b"$%d\r\n%s\r\n" % (len(word), word) for word in command)
            for command in ([str(word).encode() for word in command] for command in commands)))

    def reply(self):
        line = self.file.readline().rstrip()
        kind, rest = line[:1], line[1:]
        if kind == b"-":
            raise RuntimeError(rest.decode())
        if kind == b"$":
            return None if rest == b"-1" else self.file.read(int(rest) + 2)[:-2]
        return rest

    def many(self, commands, batch=100):
        answers = []
        for at in range(0, len(commands), batch):
            part = commands[at:at + batch]
            self.send(part)
            answers += [self.reply() for _ in part]
        return answers


class Agent:
    def __init__(self, megabytes=64):
        self.arena = mmap.mmap(-1, megabytes << 20, mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
        for at in range(0, len(self.arena), PAGE):
            self.arena[at:at + PAGE] = os.urandom(PAGE)
        self.base = ctypes.addressof(ctypes.c_char.from_buffer(self.arena))

    def arena_map(self):
        return {"frames": frames("self", range(self.base, self.base + len(self.arena), PAGE))}

    def arena_write(self, pages):
        for page in pages:
            self.arena[page * PAGE + 123] ^= 0xFF
        return {"done": len(pages)}

    def arena_read(self, pages):
        return {"done": len(pages), "sum": sum(self.arena[page * PAGE + 123] for page in pages)}

    def redis_fill(self, keys, value_size):
        redis = Redis()
        for at in range(0, keys, 10_000):
            redis.many([("SET", f"key:{n:07}", f"{n:0{value_size}}"[:value_size])
                        for n in range(at, min(at + 10_000, keys))])
        # A table still being rehashed is written by reads for a reason of its own.
        while b"rehashing target" in redis.many([("DEBUG", "HTSTATS", "0")])[0]:
            time.sleep(1)
        memory = redis.many([("INFO", "memory")])[0].decode()
        return {"stored": int(redis.many([("DBSIZE",)])[0]),
                "used_memory": int(memory.split("used_memory:")[1].split()[0])}

    def redis_map(self, keys, only_digest=False):
        """The page that holds each value object's header, where Redis keeps its access time."""
        redis, addresses = Redis(), []
        for at in range(0, keys, 10_000):
            answers = redis.many([("DEBUG", "OBJECT", f"key:{n:07}") for n in range(at, min(at + 10_000, keys))])
            addresses += [int(re.search(rb"at:0x([0-9a-f]+)", answer)[1], 16) for answer in answers]
        pid = subprocess.run(["pidof", "redis-server"], capture_output=True, text=True, check=True).stdout.split()[0]
        found = frames(pid, addresses)
        digest = hashlib.sha256(json.dumps(found).encode()).hexdigest()
        return {"digest": digest} if only_digest else {"addresses": addresses, "frames": found, "digest": digest}

    def redis_get(self, keys, prefix="key", no_touch=False):
        redis = Redis()
        if no_touch:
            redis.many([("CLIENT", "NO-TOUCH", "ON")])
        answers = redis.many([("GET", f"{prefix}:{n:07}") for n in keys])
        return {"asked": len(answers), "found": sum(answer is not None for answer in answers)}

    def redis_get_random(self, reads, keys, seed, no_touch=False):
        """Uniform random reads, kept to a few pages of its own: nothing read is held on to."""
        redis, chance, found = Redis(), random.Random(seed), 0
        if no_touch:
            redis.many([("CLIENT", "NO-TOUCH", "ON")])
        for at in range(0, reads, 100):
            part = [("GET", f"key:{chance.randrange(keys):07}") for _ in range(min(100, reads - at))]
            found += sum(answer is not None for answer in redis.many(part))
        return {"asked": reads, "found": found}

    def kinds(self, pages):
        """What the guest kernel uses each of these pages for now."""
        counts = {}
        with open("/proc/kpageflags", "rb", buffering=0) as file:
            for page in pages:
                flags, = struct.unpack("<Q", os.pread(file.fileno(), 8, page * 8))
                kind = next((name for name, bit in KINDS if flags >> bit & 1), "other kernel")
                counts[kind] = counts.get(kind, 0) + 1
        return counts

    def ping(self):
        return {"redis": Redis().many([("INFO", "server")])[0].decode().split("redis_version:")[1].split()[0]}


def run_later(agent, request):
    """Runs a request some seconds after it was delivered, so that what delivering it
    writes to memory is over before the measuring starts."""
    armed = time.monotonic()
    time.sleep(request.pop("after"))
    try:
        answer = getattr(agent, request.pop("op"))(**request)
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"}
    return {**answer, "ended": time.monotonic() - armed}


def serve():
    agent = Agent()
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(SOCKET)
    listener.listen()
    kept = None
    while True:
        peer, _ = listener.accept()
        later = None
        with peer, peer.makefile("rwb") as file:
            try:
                request = json.loads(file.readline())
                if request["op"] == "result":
                    answer = kept
                elif "after" in request:
                    later, answer = request, {"armed": True}
                else:
                    answer = getattr(agent, request.pop("op"))(**request)
            except Exception as error:
                answer = {"error": f"{type(error).__name__}: {error}"}
            file.write(json.dumps(answer).encode() + b"\n")
        if later:
            kept = run_later(agent, later)


def call():
    with socket.socket(socket.AF_UNIX) as peer:
        peer.connect(SOCKET)
        peer.sendall(sys.stdin.read().encode() + b"\n")
        with peer.makefile("r") as file:
            sys.stdout.write(file.readline())


if __name__ == "__main__":
    {"serve": serve, "call": call}[sys.argv[1]]()
