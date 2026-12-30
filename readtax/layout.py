"""Where a guest page lies in the machine's memory as virtax holds it.

The host module counts pages from the start of the machine's memory. The guest counts
physical pages, and its memory has a hole: on x86-64, what does not fit under 3 GiB goes on
at 4 GiB (worker/vmm/src/vm/arch/x86_64/layout.rs, `ram`).
"""
PAGE = 4096
LOW_END = 0xC000_0000 // PAGE
HIGH = (1 << 32) // PAGE


class Layout:
    def __init__(self, size):
        self.pages = size // PAGE

    def offset(self, frame):
        """The page of the machine's memory behind a guest page."""
        if frame < min(LOW_END, self.pages):
            return frame
        offset = frame - HIGH + LOW_END
        if LOW_END <= offset < self.pages:
            return offset
        raise ValueError(f"guest page {frame:#x} is not memory of a machine of {self.pages} pages")

    def frame(self, offset):
        """The guest page of a page of the machine's memory."""
        if not 0 <= offset < self.pages:
            raise ValueError(f"page {offset} is past the machine's {self.pages}")
        return offset if offset < LOW_END else offset - LOW_END + HIGH


def runs(pages):
    """Pages as (first, count) runs, in order."""
    found = []
    for page in sorted(pages):
        if found and page == found[-1][0] + found[-1][1]:
            found[-1][1] += 1
        else:
            found.append([page, 1])
    return [tuple(run) for run in found]


def pages(runs):
    return {page for first, count in runs for page in range(first, first + count)}
