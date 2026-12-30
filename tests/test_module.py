import struct
import unittest
from unittest import mock

from readtax import module


class Module(unittest.TestCase):
    def test_sizes_and_numbers_match_abi_zig(self):
        self.assertEqual((module.HOLDS.size, module.REGIONS.size, module.LISTED.size, module.HELD.size), (96, 40, 224, 40))
        self.assertEqual((module.HOLDS_CALL, module.HELD_CALL, module.REGIONS_CALL), (0xC0607808, 0xC028780C, 0xC0287810))

    def test_a_layer_with_more_runs_than_room_is_asked_again(self):
        rooms = []

        def ioctl(_, call, argument):
            name, buffer, capacity, *_ = module.HOLDS.unpack(argument)
            rooms.append(capacity)
            enough = len(rooms) > 1
            argument[:] = module.HOLDS.pack(name, buffer, capacity, 1 if enough else 200_000, 0, 0)
            if not enough:
                raise OSError(module.errno.ENOSPC, "no room")
            module.ctypes.memmove(buffer, struct.pack("<QQ", 8192, 4096), 16)

        with mock.patch.object(module.fcntl, "ioctl", ioctl):
            self.assertEqual(module.holds(0, "layer"), [(2, 1)])
        self.assertGreaterEqual(rooms[1], 200_000)

    def of_machine(self, counts, entries):
        told = iter(counts)
        region = lambda *_: {"own": "mine", "size": 1 << 30, "held": (now := next(told))[0], "away": now[1]}
        with mock.patch.object(module, "_region", region), mock.patch.object(module, "holds", lambda *_: entries):
            return module.of_machine(0, "mch_a")

    def test_an_entry_that_takes_no_memory_is_counted_apart(self):
        self.assertEqual(self.of_machine([(5, 2)] * 2, [(0, 10)])["zero"], 3)

    def test_a_look_that_changed_under_way_is_taken_again(self):
        self.assertEqual(self.of_machine([(5, 0), (6, 0), (6, 0)], [(0, 6)])["held"], 6)

    def test_a_machine_that_never_holds_still_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "too fast"):
            self.of_machine([(count, 0) for count in range(9)], [(0, 9)])


if __name__ == "__main__":
    unittest.main()
