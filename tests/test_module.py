import struct
import unittest
from unittest import mock

from readtax import module


class Abi(unittest.TestCase):
    def test_sizes_and_numbers_match_abi_zig(self):
        self.assertEqual((module.HOLDS.size, module.REGIONS.size, module.LISTED.size), (96, 40, 224))
        self.assertEqual(module.HOLDS_CALL, 0xC0607808)
        self.assertEqual(module.REGIONS_CALL, 0xC0287810)
        self.assertEqual(module.HELD_CALL, 0xC028780C)

    def test_runs_become_pages(self):
        self.assertEqual(module.pages([(3, 2), (9, 1)]), {3, 4, 9})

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

        with mock.patch.object(module, "fcntl", mock.Mock(ioctl=ioctl)):
            self.assertEqual(module.holds(0, "layer"), [(2, 1)])
        self.assertGreaterEqual(rooms[1], 200_000)


if __name__ == "__main__":
    unittest.main()
