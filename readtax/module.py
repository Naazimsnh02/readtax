"""Read-only view of which memory pages each machine owns, asked of virtax's host module.

Speaks ABI 2 of /dev/virtax-control, as worker/kernel/zig/abi.zig (GPL-2.0-only OR MIT)
defines it. Only the three looking calls are here. `written` is left out on purpose: it
clears marks that a live move depends on.

Run as root on the worker:  python3 -m readtax.module MACHINE_ID   (or `held` for its totals)
"""
import ctypes
import errno
import fcntl
import json
import os
import struct
import sys

PAGE = 4096
CONTROL = "/dev/virtax-control"
ABI = "/sys/module/virtax_host/parameters/abi"
NO_SUCH_LAYER = 1

HOLDS = struct.Struct("<64sQQQII")
REGIONS = struct.Struct("<QQQQQ")
LISTED = struct.Struct("<64s64s64sQQQII")
HELD = struct.Struct("<QQQQQ")
RUN = struct.Struct("<QQ")


def _readwrite(number, size):
    return (3 << 30) | (size << 16) | (ord("x") << 8) | number


HOLDS_CALL = _readwrite(8, HOLDS.size)
REGIONS_CALL = _readwrite(16, REGIONS.size)
HELD_CALL = _readwrite(12, HELD.size)


def _name(raw):
    return raw.split(b"\0", 1)[0].decode()


def open_control():
    with open(ABI) as file:
        abi = int(file.read())
    if abi != 2:
        raise RuntimeError(f"the host module speaks ABI {abi}; Read Tax knows 2")
    return os.open(CONTROL, os.O_RDWR | os.O_CLOEXEC)


def regions(control):
    capacity, found = 4096, []
    buffer = ctypes.create_string_buffer(LISTED.size * capacity)
    while True:
        argument = bytearray(REGIONS.pack(ctypes.addressof(buffer), capacity, len(found), 0, 0))
        fcntl.ioctl(control, REGIONS_CALL, argument)
        *_, count, total = REGIONS.unpack(argument)
        for at in range(count):
            region, own, memory, size, held, away, _, _ = LISTED.unpack_from(buffer, at * LISTED.size)
            found.append({"region": _name(region), "own": _name(own), "memory": _name(memory),
                          "size": size, "held": held, "away": away})
        if count == 0 or len(found) >= total:
            return found


def holds(control, layer):
    """The (first page, page count) runs a layer holds of its own."""
    capacity = 65536
    while True:
        buffer = ctypes.create_string_buffer(RUN.size * capacity)
        argument = bytearray(HOLDS.pack(layer.encode(), ctypes.addressof(buffer), capacity, 0, 0, 0))
        try:
            fcntl.ioctl(control, HOLDS_CALL, argument)
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            capacity = max(capacity * 2, HOLDS.unpack(argument)[3] + 4096)
            continue
        _, _, _, count, failure, _ = HOLDS.unpack(argument)
        if failure == NO_SUCH_LAYER:
            raise LookupError(f"the module has no layer {layer}")
        if failure:
            raise RuntimeError(f"holds {layer}: failure {failure}")
        runs = (RUN.unpack_from(buffer, at * RUN.size) for at in range(count))
        return [(start // PAGE, size // PAGE) for start, size in runs]


def held(control):
    """Every machine's memory this worker holds, in bytes; shared layers count once."""
    argument = bytearray(HELD.size)
    fcntl.ioctl(control, HELD_CALL, argument)
    in_memory, put_away, _, layers, regions_held = HELD.unpack(argument)
    return {"in_memory": in_memory, "put_away": put_away, "layers": layers, "regions": regions_held}


def of_machine(control, machine):
    mine = [one for one in regions(control) if one["memory"] == f"virtax-{machine}"]
    if len(mine) != 1:
        raise RuntimeError(f"{machine} has {len(mine)} regions here; Read Tax reads machines with one")
    return {**mine[0], "runs": holds(control, mine[0]["own"])}


def pages(runs):
    return {page for start, count in runs for page in range(start, start + count)}


if __name__ == "__main__":
    device = open_control()
    print(json.dumps(held(device) if sys.argv[1] == "held" else of_machine(device, sys.argv[1])))
