"""The guest helper, run here on this kernel. Needs root, as page numbers are hidden otherwise."""
import ctypes
import mmap
import os
import pathlib
import subprocess
import unittest

HELPER = pathlib.Path(__file__).parents[1] / "build" / "readtax-guest"


def ask(*words, input=""):
    return subprocess.run([HELPER, *words], input=input, capture_output=True, text=True)


@unittest.skipUnless(HELPER.exists() and os.geteuid() == 0, "needs root and `make`")
class Helper(unittest.TestCase):
    def setUp(self):
        self.memory = mmap.mmap(-1, 300 * 4096, mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
        for at in range(0, 200 * 4096, 4096):
            self.memory[at] = 1
        self.at = ctypes.addressof(ctypes.c_char.from_buffer(self.memory))

    def frames(self):
        said = ask("frames", str(os.getpid()), input="".join(f"{self.at + page * 4096:x}\n" for page in range(300)))
        self.assertEqual(said.returncode, 0, said.stderr)
        return said.stdout.split()

    def test_written_pages_have_frames_and_others_none(self):
        frames = self.frames()
        self.assertEqual(len(set(frames[:200])), 200)
        self.assertEqual(set(frames[200:]), {"-"})

    def test_who_names_this_program_and_counts_every_page_once(self):
        frames = self.frames()[:200]
        lines = [line.split("\t") for line in ask("who", input="".join(f"{one} 1\n" for one in frames)).stdout.splitlines()]
        self.assertEqual([(int(line[0]), line[1], int(line[2]), line[4]) for line in lines],
                         [(200, "process", os.getpid(), "[anonymous]")])

    def test_hold_tells_start_status_and_time(self):
        start, end = ask("hold", "0", "sh", "-c", "echo hidden; sleep 0.1; exit 3").stdout.splitlines()
        self.assertEqual((start, end.split()[:2]), ("start", ["end", "3"]))
        self.assertGreater(int(end.split()[2]), 90_000_000)
        self.assertIn("end 127", ask("hold", "0", "no-such-command").stdout)


if __name__ == "__main__":
    unittest.main()
