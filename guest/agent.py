"""Runs inside the machine: a test arena, a Redis client, and the address-to-page map.

`serve` keeps the arena and answers on a unix socket; `call` sends it one request from stdin.
"""
import json
import mmap
import os
import re
import socket
import struct
import subprocess
import sys
import ctypes

PAGE = 4096
SOCKET = "/run/readtax.sock"
PRESENT = 1 << 63
FRAME = (1 << 55) - 1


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
        self_redis = Redis()
        self_redis.many([("SET", f"key:{n:07}", f"{n:0{value_size}}"[:value_size]) for n in range(keys)])
        return {"keys": int(self_redis.many([("DBSIZE",)])[0])}

    def redis_map(self, keys):
        """The page that holds each value object's header, where Redis keeps its access time."""
        answers = Redis().many([("DEBUG", "OBJECT", f"key:{n:07}") for n in range(keys)])
        addresses = [int(re.search(rb"at:0x([0-9a-f]+)", answer)[1], 16) for answer in answers]
        pid = subprocess.run(["pidof", "redis-server"], capture_output=True, text=True, check=True).stdout.split()[0]
        return {"addresses": addresses, "frames": frames(pid, addresses)}

    def redis_get(self, keys, prefix="key", no_touch=False):
        redis = Redis()
        if no_touch:
            redis.many([("CLIENT", "NO-TOUCH", "ON")])
        answers = redis.many([("GET", f"{prefix}:{n:07}") for n in keys])
        return {"asked": len(answers), "found": sum(answer is not None for answer in answers)}

    def ping(self):
        return {"redis": Redis().many([("INFO", "server")])[0].decode().split("redis_version:")[1].split()[0]}


def serve():
    agent = Agent()
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(SOCKET)
    listener.listen()
    while True:
        peer, _ = listener.accept()
        with peer, peer.makefile("rwb") as file:
            try:
                request = json.loads(file.readline())
                answer = getattr(agent, request.pop("op"))(**request)
            except Exception as error:
                answer = {"error": f"{type(error).__name__}: {error}"}
            file.write(json.dumps(answer).encode() + b"\n")


def call():
    with socket.socket(socket.AF_UNIX) as peer:
        peer.connect(SOCKET)
        peer.sendall(sys.stdin.read().encode() + b"\n")
        with peer.makefile("r") as file:
            sys.stdout.write(file.readline())


if __name__ == "__main__":
    {"serve": serve, "call": call}[sys.argv[1]]()
