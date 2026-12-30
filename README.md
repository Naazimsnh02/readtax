# Read Tax

**Forks share memory until they write. Many programs write when they only read. Read Tax finds
those writes on [virtax](https://virtax.dev), says what the written pages hold, and predicts how many
of them a number of reads will make.**

Redis normally stamps an access time in the header of each value it looks up. CPython writes a reference count
in nearly every object it uses. Forks start from a *point*, a machine captured while it ran. In a fork each such write makes a 4 KiB page
private, so a fork that was only *read* can end up with tens of MiB of its own.

![The memory of two forks after the same 10,000 reads](docs/pages.png)

| One fork | Private memory it grew by |
| --- | --- |
| Redis with a million small values, 100,000 Zipf reads | **40.9 MiB** |
| Redis, the same reads after `CLIENT NO-TOUCH ON` | **3.6 MiB** |
| CPython, reading 500,000 rows (a million objects) | **55.5 MiB** |
| CPython, the same after `gc.freeze()`, the usual advice | **55.6 MiB** |
| CPython, the 500,000 numbers in an `array` | **1.6 MiB** |

Redis: median of 6 fleets of 8 forks, 20-byte values. CPython: median of 3 runs. The picture is one run of
10,000 uniform reads. [All results](#results).

## What it does

```
readtax explain  MACHINE                     what are a running machine's own pages used for?
readtax forecast POINT --redis --touches N   how many pages will N reads make private?
readtax run      POINT --budget 20MiB -- CMD what did CMD cost a fork, did the forecast hold,
                                             and is it within budget? (exit status, for CI)
```

This is real output, from [`scripts/quickstart.sh`](scripts/quickstart.sh):

```
20000 touches will make 8506 ± 83 of them private: 33.2 MiB a fork, before replies and the like.
...
In 3.56 s the command made this fork's own memory grow by 42.8 MiB (+10953 pages, -0).
A fork left alone for as long grew by 0.1 MiB.
...
What the new pages are used for now:

    33.86 MiB     8667  redis-server (1)  [anonymous]
     6.35 MiB     1625  file cache
     ...
Forecast: 8506 header pages, between 8423 and 8590. Observed: 8478. It holds.
The other 2475 new pages hold no header: replies, tables, the kernel's own. They are not forecast.

Budget: 20.0 MiB a fork. OVER BUDGET.
```

`explain` and `run` work for any program. `forecast` needs to know where the objects are: it finds
them itself for Redis, and for any other program takes a list of addresses (`--addresses`), such
as [`experiments/catalogue.py`](experiments/catalogue.py) makes with `id()`.

## How to run it

You need a virtax worker (x86-64), `vx` signed in, and Python 3.10, `jq`, `make` and a C compiler with its library
(`build-essential` on Ubuntu). There is nothing to install from PyPI. Run it on the worker, where it reads virtax's host module
with `sudo`, which must not ask for a password, or set `READTAX_WORKER=user@worker` to have it do that over SSH, on the same terms.

```sh
git clone https://github.com/Naazimsnh02/readtax && cd readtax
bash scripts/quickstart.sh     # about 4 minutes: makes a Redis with a million keys, then all three commands
```

It leaves its machine, disk, network and point, all named `shop`, for you to try more on.

No worker? [`scripts/install-virtax.sh`](scripts/install-virtax.sh) makes a throwaway Ubuntu machine with KVM
into one. It changes SSH and firewall settings, so do not run it on a machine you care for. That is how
[CI](.github/workflows/test.yml) runs the quick start whenever the code changes, on GitHub's free runners.

`make test` runs the unit tests; those of the guest helper need root.

## How it works

1. **Which pages are private?** virtax's host module lists the pages each fork holds (`HOLDS`, `REGIONS`).
   [`module.py`](readtax/module.py) reads that list before and after the command, and again if it changed
   while being read.
2. **What are they?** A [static helper](guest/helper.c) is put in the fork. It looks up each page in the
   guest's own page tables and names the process and mapping, or the kernel's use.
3. **Where does a guest page lie?** Above 3 GiB a machine's memory has a hole, so a guest page number is not
   an offset. [`layout.py`](readtax/layout.py) allows for it.
4. **What would reads cost?** With `p` the chance that one read lands on a page, `n` reads make
   `Σ 1 − (1 − p)ⁿ` pages private. [`forecast.py`](readtax/forecast.py) gives that with a 3σ range.
5. **What is only noise?** A fork takes 6 to 7.5 MiB by itself when it starts, more if the machine it was captured from
   is larger. The command is sent into the fork at once but starts after 25 s, when that is over. `readtax run` also leaves a second fork idle beside it.

`forecast` and `run` work in throwaway forks and remove them, also after an error, Ctrl-C or a cancelled job. If one cannot
be removed they name it and end with an error; after `kill -9` look for machines, disks and networks named `readtax-`.
A fork may be a copy of a server that does real work, so each is alone on an empty network, with no way out. `--network` puts it on a
network you choose, and only `--sends` lets it out to the internet. `explain` puts its helper in the machine you name, in `/tmp`, and takes it out again.

## Results

The numbers below are computed from [`results/`](results) by `python3 experiments/summary.py results`.
virtax 0.1.27, Redis 7.2, Python 3.13.

### Is the page accounting right?

A [program](experiments/arena.c) writes to 1,000 known pages out of a large block of its memory. Of that block, virtax must list
exactly those as private.

| Machine | Runs | Written and listed | Missed | Listed and not written |
| --- | --- | --- | --- | --- |
| 1 GiB | 3 | 3,000 | 0 | 0 |
| 4 GiB | 3 | 3,000 | 0 | 0 |

Reading them instead makes none of them private, though the fork still grows by 0.3 to 2.5 MiB, mostly page tables
on the larger machine. On the 4 GiB machine, taking guest page numbers for offsets would have
missed 1,790 of the 3,000.

### Can the cost be predicted?

The forecast is made from the page map and the popularity of the keys. It is sealed, that is written and its hash logged,
*before* the reads are drawn with another seed. In Zipf reads the r-th most popular key is read in proportion to 1/r. One
million keys, 5 runs of each row.

| Value | Reads | Pattern | Forecast held | Header pages, median | Memory |
| --- | --- | --- | --- | --- | --- |
| 20 B | 1,000 | uniform | 5 of 5 | 955 | 5.3 MiB |
| 20 B | 10,000 | uniform | 5 of 5 | 6,238 | 26.1 MiB |
| 20 B | 100,000 | uniform | 5 of 5 | 9,765 | 41.8 MiB |
| 20 B | 1,000 | Zipf | 5 of 5 | 659 | 4.2 MiB |
| 20 B | 10,000 | Zipf | 5 of 5 | 4,108 | 17.9 MiB |
| 20 B | 100,000 | Zipf | 5 of 5 | 9,568 | 41.0 MiB |
| 200 B | 1,000 | uniform | 5 of 5 | 885 | 5.6 MiB |
| 200 B | 10,000 | uniform | 5 of 5 | 3,597 | 18.2 MiB |
| 200 B | 100,000 | uniform | 5 of 5 | 3,907 | 41.1 MiB |
| 200 B | 1,000 | Zipf | 5 of 5 | 619 | 4.8 MiB |
| 200 B | 10,000 | Zipf | 5 of 5 | 2,915 | 15.8 MiB |
| 200 B | 100,000 | Zipf | 5 of 5 | 3,907 | 41.1 MiB |

The forecast is of header pages. *Memory* is everything the fork grew by: with
larger values and many reads most of it is replies, which are not forecast.

Given the exact reads, the same map names the exact pages: in these 60 runs **no predicted page was missed**. In about half
of them one or two other header pages were written. For each point they are the same one or two every time, also with
NO-TOUCH and for keys that do not exist, so they are not stamps; it seems Redis keeps something else there that it writes.

At 100,000 reads nearly every header page is reached, so there the forecast is an easy one. The sealed forecasts are in
[`sealed.tar.xz`](results/sealed.tar.xz), with their hashes as [logged](results/sealed.txt) in the
[run](https://github.com/Naazimsnh02/readtax/actions/runs/52756499141).

### What does it come to on a worker?

Eight forks at once, each with 100,000 Zipf reads of its own. Median of 6 runs, MiB a fork; which
fleet goes first changes from run to run. Idle forks were not sent a list of reads, which itself takes 2 to 3 MiB.

| Value | Fleet | Grown by the reads | All its own memory |
| --- | --- | --- | --- |
| 20 B | reads | 40.9 | 50.8 |
| 20 B | reads, NO-TOUCH | 3.6 | 13.5 |
| 20 B | idle | 0.2 | 7.4 |
| 200 B | reads | 41.2 | 51.2 |
| 200 B | reads, NO-TOUCH | 26.3 | 36.1 |
| 200 B | idle | 0.2 | 7.3 |

With 200-byte values, NO-TOUCH saves the same thing, the stamps (15 MiB), but 26 MiB remain. Those are replies: this
client sends all its requests at once, and the answers pile up in Redis and, it seems, in the kernel's buffers. Asked one at a time, the same 100,000 NO-TOUCH
reads cost 2.0 MiB (3 of 3 runs, [`replies.py`](experiments/replies.py)). So measure with a client like your own.

### CPython

500,000 rows, each an object with a float: a million objects, predicted from their addresses and read twice. The second
pass finds the pages private already. 3 runs.

| Data | Pages predicted and private, a run | Missed | Grew by |
| --- | --- | --- | --- |
| objects | 13,784 | 0 | 55.5 MiB |
| objects, after `gc.freeze()` | 13,784 | 0 | 55.6 MiB |
| `array` of the same numbers | none predicted; 6 to 9 seen | 0 | 1.6 MiB |

`gc.freeze()` keeps the garbage collector from writing to objects. It does not stop reads from counting
references, and here those reach every page.

### Is it slower too?

Yes, the first time a page is reached. 10,000 uniform reads, 20 pairs of forks in random order, one fork at a time on
an AWS `m5zn.metal` rented for it, by the guest's clock. Median (range):

| Reads | First pass | Same reads again |
| --- | --- | --- |
| stamped | 108 ms (104 to 113) | 26 ms (25 to 30) |
| NO-TOUCH | 61 ms (59 to 68) | 26 ms (25 to 32) |

The stamps add 47 ms (median over the pairs of what the first pass takes beyond the second; 95% interval 46 to 50) while they make some 6,250 pages private, about 7.6 µs a page, and nothing once
they have. The rest of the first pass is paid either way; we take it to be the fork reaching memory for the first time. The
client sends its requests all at once. Spread over the reads it is 5 µs each, which a client that waits for every reply may
not notice.

CPython on the same server: the first pass over a million objects takes 127 ms, the second 13 ms, and
`gc.freeze()` does not help (131 ms). Over the `array` they take 8 and 6 ms. 3 runs, kept as
`metalpython-*.json`. On a virtual server, such as GitHub's
runners, private pages cost far more: there the first pass took 1.2 to 1.5 s.

## Limits

- **x86-64 only.** Machines that were grown while running are refused.
- **Names are what a page is used for now**, which need not be what wrote it.
- **Finding Redis's values needs `DEBUG OBJECT`**, so `forecast --redis` is for a copy in a lab. Start Redis with
  `--enable-debug-command local`. `explain` and `run` do not need it.
- **`NO-TOUCH` is not free.** Reads no longer count as use, so LRU and LFU eviction see those keys as idle. Leave it
  off if you rely on `maxmemory` eviction.
- **Less private memory does not by itself fit more forks.** By default virtax sets aside each machine's
  full memory. To use what is saved, a worker needs an `overcommit` above 1, for which virtax advises `put_away`.
- **The forecast needs the popularity of the keys** (`--weights` or `--trace`), or assumes that all are read alike.
- Only Redis 7.2 and Python 3.13 were measured, at one million values or objects.
- It reads virtax's module interface at version 2, and refuses any other.

## What is new

That reads can write is well known. [Redis's source](https://github.com/redis/redis/blob/7.2/src/db.c)
says so where it stamps values, [Python's manual](https://docs.python.org/3/library/gc.html#gc.freeze) offers
`gc.freeze()` for forks, and other entries measure related things on virtax: [vxpg](https://github.com/gifarz/vxpg) finds PostgreSQL's hint-bit
writes, removes them, and counts a fork's private pages by table from the same `HOLDS` list, [kiln](https://github.com/kabirrajsingh/kiln) compares forks of points with and without `VACUUM FREEZE`,
[vxlet](https://github.com/Manuel-dev01/vxlet) calls `gc.freeze()` before
it captures, [Rewind](https://github.com/BashaarJavaid/rewind) shows which pages an input wrote and whose they were, and
[awayctl](https://github.com/Alvinagustus/awayctl) shows how much of a machine is shared. What we did not find elsewhere:

- the pages that hold a program's object headers, predicted one by one and checked as a set, both ways;
- the number of those pages predicted from how popular each key is, sealed before the run, and held to a range;
- a budget of private memory for any command, with an exit status.

## Layout

`readtax/` is the tool (Python, standard library only), `guest/helper.c` what runs inside a fork,
`experiments/` one script for each table above, `results/` what they wrote.

MIT licence. Not affiliated with virtax. Built with AI help (Claude Code).
