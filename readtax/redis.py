"""Where Redis keeps the header of each value, the 16 bytes a GET stamps with the time.

Needs Redis 7 with DEBUG allowed (`--enable-debug-command local`), and is asked in a fork that is
thrown away. Fork the point you would use anyway: the addresses are the point's.
"""
from readtax import vx
from readtax.measure import frames

KEYS, TOLD = f"/tmp/readtax-keys-{vx.MARK}", f"/tmp/readtax-told-{vx.MARK}"
SCAN = f"redis-cli --scan > {KEYS}"
ADDRESSES = f"""
set -e
sed 's/^/DEBUG OBJECT /' {KEYS} | redis-cli > {TOLD}
sed -n 's/^Value at:0x\\([0-9a-f]*\\) .*/\\1/p' {TOLD}
"""


def headers(machine, keys=None):
    """The keys, and the guest page of each value's header."""
    if keys:
        vx.put(machine, KEYS, "".join(f"{key}\n" for key in keys))
    else:
        vx.execute(machine, "sh", "-c", SCAN)
    addresses = [int(line, 16) for line in vx.execute(machine, "sh", "-c", ADDRESSES).split()]
    keys = keys or vx.execute(machine, "cat", KEYS).splitlines()
    if len(addresses) != len(keys):
        refused = vx.execute(machine, "sh", "-c", f"grep -v '^Value at' {TOLD} | head -n 1 || true").strip()
        raise vx.Failed(f"Redis told where {len(addresses)} of {len(keys)} values are: {refused or 'keys with spaces?'}")
    pid = vx.execute(machine, "pidof", "redis-server").split()[0]
    return keys, frames(machine, pid, addresses)
