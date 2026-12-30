"""Read-only view of which memory pages each machine owns, asked of virtax's host module.

Speaks ABI 2 of /dev/virtax-control, as worker/kernel/zig/abi.zig (GPL-2.0-only OR MIT)
defines it. Only the three looking calls are here. `written` is left out on purpose: it
clears marks that a live move depends on.

This file stands alone: Read Tax sends it to the worker and runs it there as root.
  module.py MACHINE_ID    one machine's own layer, page by page
  module.py --held        the module's totals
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
LOOKS = 5

HOLDS = struct.Struct("<64sQQQII")
REGIONS = struct.Struct("<QQQQQ")
LISTED = struct.Struct("<64s64s64sQQQII")
HELD = struct.Struct("<QQQQQ")
RUN = struct.Struct("<QQ")


def _readwrite(number, size):
    return (3 << 30) | (size << 16) | (ord("x") << 8) | number


HOLDS_CALL = _readwrite(8, HOLDS.size)
HELD_CALL = _readwrite(12, HELD.size)
REGIONS_CALL = _readwrite(16, REGIONS.size)


def _name(raw):
    return raw.split(b"\0", 1)[0].decode()


def open_control():
    try:
        with open(ABI) as file:
            abi = int(file.read())
    except FileNotFoundError:
        raise RuntimeError("virtax's host module is not loaded here: is this the machine's worker?") from None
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
    """The (first page, page count) runs a layer has an entry of its own for."""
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
        found = (RUN.unpack_from(buffer, at * RUN.size) for at in range(count))
        return [(start // PAGE, size // PAGE) for start, size in found]


def held(control):
    """All machines' memory this worker holds, in bytes; a layer that is shared counts once."""
    argument = bytearray(HELD.size)
    fcntl.ioctl(control, HELD_CALL, argument)
    in_memory, put_away, _, layers, count = HELD.unpack(argument)
    return {"in_memory": in_memory, "put_away": put_away, "layers": layers, "regions": count}


def _region(control, machine):
    mine = [one for one in regions(control) if one["memory"] == f"virtax-{machine}"]
    if not mine:
        raise RuntimeError(f"no memory of {machine} is on this worker: is it running, and here?")
    if len(mine) > 1:
        raise RuntimeError(f"{machine} has {len(mine)} regions: Read Tax reads machines that have not grown")
    return mine[0]


def of_machine(control, machine):
    """A machine's own layer: its entries page by page, and how many of them take memory.

    The module tells the counts and the pages in two calls, so a look only stands when the
    counts were the same before and after. An entry can also be an explicit zero page, which
    hides a page below and takes no memory of its own: `zero` counts those.
    """
    before = _region(control, machine)
    for _ in range(LOOKS):
        entries = holds(control, before["own"])
        after = _region(control, machine)
        steady = all(before[key] == after[key] for key in ("own", "held", "away"))
        zero = sum(count for _, count in entries) - after["held"] - after["away"]
        if steady and zero >= 0:
            return {**after, "zero": zero, "runs": entries}
        before = after
    raise RuntimeError(f"{machine} writes too fast to be looked at: {LOOKS} looks each changed under way")


if __name__ == "__main__":
    try:
        device = open_control()
        print(json.dumps(held(device) if sys.argv[1] == "--held" else of_machine(device, sys.argv[1])))
    except (RuntimeError, LookupError, OSError) as error:
        sys.exit(f"readtax: {error}")
