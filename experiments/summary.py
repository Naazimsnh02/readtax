"""Every number the README states, worked out from the raw results and from nothing else.

Usage: summary.py FOLDER    (looks through it for the JSON the experiments wrote)
"""
import json
import pathlib
import sys
from collections import defaultdict
from statistics import median


def spread(values):
    return f"{median(values):.1f} ({min(values):.1f} to {max(values):.1f})"


def table(title, columns, rows):
    print(f"\n### {title}\n\n| " + " | ".join(columns) + " |\n|" + " --- |" * len(columns))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")


def grouped(found, kind, *names):
    groups = defaultdict(list)
    for about, row in found[kind]:
        groups[tuple(row[name] if name in row else about[name] for name in names)].append(row)
    return groups.items()


def main(folder):
    found, seen = defaultdict(list), set()
    for path in sorted(pathlib.Path(folder).rglob("*.json")):
        told = json.loads(path.read_text())
        if "rows" not in told:
            continue
        if path.name in seen:
            sys.exit(f"{path.name} is there twice: give a folder with one run of each")
        seen.add(path.name)
        found[path.name.split("-")[0].removesuffix(".json")] += [(told["about"], row) for row in told["rows"]]
    print(f"{len(seen)} result files")

    total = lambda rows, name: sum(row[name] for row in rows)
    exact = lambda rows: (len(rows), total(rows, "correct"), total(rows, "missed"), total(rows, "not foretold"))

    table("Known pages", ["memory GiB", "does", "runs", "correct", "missed", "not foretold", "missed if the hole is ignored", "net MiB"],
          [(*key, *exact(rows), total(rows, "missed if the hole is ignored"), spread([row["net"] / 256 for row in rows]))
           for key, rows in grouped(found, "control", "memory_gib", "does")])
    table("Redis, page by page and blind",
          ["value size", "pattern", "reads", "how", "runs", "correct", "missed", "not foretold", "blind held", "observed", "net MiB"],
          [(*key, *exact(rows), f"{sum(row['holds'] is True for row in rows)} of {len(rows)}" if key[3] == "touch" else "",
            spread([row["observed"] for row in rows]), spread([row["net"] / 256 for row in rows]))
           for key, rows in grouped(found, "blind", "value size", "pattern", "reads", "how")])
    played = [row for _, row in found["blind"] if row["how"] == "touch"]
    print(f"\n{sum(row['not foretold'] > 0 for row in played)} of {len(played)} runs with stamps had header pages not foretold")
    table("Eight forks at once, MiB a fork", ["value size", "fleet", "runs", "own", "grown by the command", "on the worker"],
          [(*key, len(rows), *(spread([row[name] for row in rows])
                               for name in ("own MiB a fork", "grown by the command", "worker MiB a fork")))
           for key, rows in grouped(found, "fleet", "value size", "fleet")])
    for title, kind in (("CPython", "python"), ("CPython on a server of its own", "metalpython")):
        table(title, ["data", "runs", "correct", "missed", "not foretold", "net MiB", "first pass ms", "second pass ms"],
              [(*key, *exact(rows), *(spread([row[name] for row in rows]) for name in ("net MiB", "first pass ms", "second pass ms")))
               for key, rows in grouped(found, kind, "data")])
    table("NO-TOUCH reads of 200-byte values", ["how", "runs", "net MiB"],
          [(*key, len(rows), spread([row["net MiB"] for row in rows])) for key, rows in grouped(found, "replies", "NO-TOUCH reads")])
    for about in {id(about): about for about, _ in found["latency"]}.values():
        pages = [median(row["pages in the first"] for _, row in found["latency"] if row["how"] == how) for how in ("touch", "NO-TOUCH")]
        print(f"\n{pages[0] - pages[1]:.0f} pages more in the stamped first pass, {about['median extra ms'] * 1000 / (pages[0] - pages[1]):.1f} µs each,"
              f" {about['median extra ms'] * 1000 / about['reads']:.1f} µs a read")
        print(f"\nStamped reads' first pass took {about['median extra ms']:.1f} ms more than unstamped ones', median of"
              f" {len(about['extra ms of each pair'])} pairs, 95% interval {about['95% interval ms']}")
    for name in ("first ms", "second ms"):
        table(f"Redis latency, {name}", ["how", "runs", "ms"],
              [(*key, len(rows), spread([row[name] for row in rows])) for key, rows in grouped(found, "latency", "how")])


if __name__ == "__main__":
    main(sys.argv[1])
