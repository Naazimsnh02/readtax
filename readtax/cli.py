"""readtax: why is this fork's memory private?"""
import argparse
import json
import pathlib
import re
import sys

from readtax import redis, vx
from readtax.forecast import Forecast, by_page
from readtax.layout import Layout
from readtax.measure import SETTLE, forks, frames, look, measure, mib, owners

UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30}
OVER, WRONG = 3, 4


def size(text):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMG]?)(?:i?B)?", text.strip(), re.IGNORECASE)
    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is no size, such as 40MiB")
    return float(match[1]) * UNITS[match[2].upper()]


def count(text):
    if not text.isdecimal():
        raise argparse.ArgumentTypeError(f"{text!r} is no number of reads")
    return int(text)


def named(owner):
    return f"{owner['program']} ({owner['pid']})  {owner['what']}" if owner["pid"] else owner["what"]


def table(found, most):
    lines = [f"{mib(one['pages']):9.2f} MiB {one['pages']:8}  {named(one)}" for one in found[:most]]
    if rest := found[most:]:
        pages = sum(one["pages"] for one in rest)
        lines.append(f"{mib(pages):9.2f} MiB {pages:8}  {len(rest)} smaller")
    return "\n".join(lines)


def explain(options):
    told = look(options.machine)
    with vx.helper_in(options.machine):
        found = owners(options.machine, told["pages"], told["size"])
    answer = {"machine": options.machine, "size": told["size"], "held": told["held"], "put away": told["away"],
              "zero entries": told["zero"], "owners": found}
    print(f"{options.machine} has {mib(told['held'] + told['away']):.1f} MiB of its own, of {mib(told['size'] // 4096):.0f} MiB"
          f" ({mib(told['away']):.1f} MiB put away; {told['zero']} zero entries take no memory)\n"
          f"By what uses each page now, which need not be what wrote it:\n\n{table(found, options.most)}")
    return answer, 0


def forecast(options):
    with forks(options.point, "map", network=options.network) as (machine,):
        told = look(machine)
        weights = None
        if options.redis:
            keys, found = redis.headers(machine)
            names = {key: at for at, key in enumerate(keys)}
        else:
            lines = [line.split() for line in pathlib.Path(options.addresses).read_text().splitlines() if line.strip()]
            pids = [options.process] if options.process.isdigit() else vx.execute(machine, "pidof", options.process).split()
            if len(pids) != 1:
                raise vx.Failed(f"{options.process} runs as {', '.join(pids)}: give the pid the addresses are of")
            pid = pids[0]
            found = frames(machine, pid, [int(line[0], 16) for line in lines])
            weights = [float(line[1]) if len(line) > 1 else 1.0 for line in lines]
            names = {}
    if None in found:
        raise vx.Failed(f"{found.count(None)} of the addresses have no page behind them in the point")
    offsets = [Layout(told["size"]).offset(frame) for frame in found]
    touches, certain = options.touches, None
    if options.weights:
        given = dict(line.rsplit(None, 1) for line in pathlib.Path(options.weights).read_text().splitlines() if line.strip())
        if unknown := given.keys() - names.keys():
            raise vx.Failed(f"{len(unknown)} keys of {options.weights} are not in the point, such as {min(unknown)}")
        weights = [float(given.get(key, 0)) for key in keys]
    if options.trace:
        read = pathlib.Path(options.trace).read_text().split()
        touches, certain = len(read), {offsets[names[key]] for key in read if key in names}
    if touches is None:
        raise vx.Failed("say how many touches with --touches, or give the keys read with --trace")
    told = Forecast(options.point, told["size"], by_page(offsets, weights), touches, certain)
    told.write(options.out)
    mean, deviation = told.pages()
    print(f"{len(offsets)} objects have their headers on {len(told.rates)} pages ({mib(len(told.rates)):.1f} MiB, the most this can cost).\n"
          f"{touches} touches will make {mean:.0f}{'' if certain is not None else f' ± {3 * deviation:.0f}'} of them private: {mib(mean):.1f} MiB a fork, before replies and the like.\n"
          f"Written to {options.out}. Hold a run against it: readtax run {options.point} --forecast {options.out} -- COMMAND")
    return {"pages": mean, "deviation": deviation, "most": len(told.rates)}, 0


def run(options):
    foretold = Forecast.read(options.forecast) if options.forecast else None
    if foretold and foretold.point != options.point:
        raise vx.Failed(f"{options.forecast} is of point {foretold.point}")
    with forks(options.point, "run", "idle", network=options.network, sends=options.sends) as (machine, idle):
        for given in options.put:
            path, _, local = given.partition("=")
            vx.put(machine, path, pathlib.Path(local).read_bytes())
        told = measure(machine, options.command, options.timeout, options.settle, idle)
    before, acquired = told.pop("first"), told.pop("acquired pages")
    own = told["own after"]
    print(f"In {told['seconds']:.2f} s the command made this fork's own memory grow by {mib(told['net']):.1f} MiB "
          f"(+{told['acquired']} pages, -{told['released']}).\n"
          f"A fork left alone for as long grew by {mib(told['idle']['net']):.1f} MiB.\n"
          f"The fork now has {mib(own):.1f} MiB of its own: {1024 / mib(own):.1f} of them to a GiB, beside the point they share.\n\n"
          f"What the new pages are used for now:\n\n{table(told['owners'], options.most)}")
    code = 0
    if foretold:
        told["forecast"] = held = foretold.held_against(before, acquired)
        print(f"\nForecast: {held['forecast']:.0f} header pages, between {held['low']} and {held['high']}. "
              f"Observed: {held['observed']}. {'It holds.' if held['holds'] else 'IT DOES NOT HOLD.'}")
        if "missed" in held:
            print(f"Page by page: {held['correct']} right, {held['missed']} missed, {held['unexpected']} not predicted.")
        print(f"The other {held['outside the headers']} new pages hold no header: replies, tables, the kernel's own. They are not forecast.")
        code = 0 if held["holds"] else WRONG
    if options.budget is not None:
        told["budget"] = options.budget
        over = told["net"] * 4096 > options.budget
        print(f"\nBudget: {options.budget / (1 << 20):.1f} MiB a fork. {'OVER BUDGET.' if over else 'Within it.'}")
        code = OVER if over else code
    return told, code


def main(words=None):
    parser = argparse.ArgumentParser(prog="readtax", description="Why is this fork's memory private?",
                                     epilog=f"Ends with {OVER} when over budget, {WRONG} when only a forecast did not hold.")
    commands = parser.add_subparsers(dest="action", required=True, metavar="COMMAND")

    def command(name, does, about):
        one = commands.add_parser(name, help=about, description=about)
        one.set_defaults(does=does)
        one.add_argument("--json", metavar="FILE", help="also write the answer here")
        one.add_argument("--most", type=int, default=12, help="how many lines of owners to print")
        return one

    one = command("explain", explain, "say what a running machine's own pages are used for")
    one.add_argument("machine")

    one = command("run", run, "run a command in a fresh fork and say what it made private")
    one.add_argument("point")
    one.add_argument("--budget", type=size, metavar="SIZE", help="fail if the fork grows by more, such as 40MiB")
    one.add_argument("--forecast", metavar="FILE", help="hold the run against a forecast made before")
    one.add_argument("--put", action="append", default=[], metavar="PATH=FILE", help="a file the command needs")
    one.add_argument("--timeout", type=float, default=600, metavar="SECONDS")
    one.add_argument("--settle", type=int, default=SETTLE, metavar="SECONDS", help="how long a new fork is left alone first")
    one.add_argument("--sends", action="store_true", help="put the forks on the point's own network and let them send; else each is alone on one")
    one.add_argument("--network", help="put the forks on this network, with no way out to the internet")
    one.usage = "readtax run [options] POINT -- COMMAND ..."

    one = command("forecast", forecast, "predict how many pages a number of reads will make private")
    one.add_argument("point")
    which = one.add_mutually_exclusive_group(required=True)
    which.add_argument("--redis", action="store_true", help="the headers of a Redis's values")
    which.add_argument("--addresses", metavar="FILE", help="hex addresses of objects' headers, a weight after each if wanted")
    one.add_argument("--process", help="with --addresses: the program they are in, by name or pid")
    one.add_argument("--touches", type=count, metavar="N", help="how many reads")
    one.add_argument("--weights", metavar="FILE", help="with --redis: a key and how often it is read, one to a line")
    one.add_argument("--trace", metavar="FILE", help="with --redis: the very keys read, in place of --touches")
    one.add_argument("--network")
    one.add_argument("--out", default="forecast.json", metavar="FILE")

    # Cut here and not by argparse, which before Python 3.12 drops a second `--`, one of the command's own.
    words = list(sys.argv[1:] if words is None else words)
    cut = words.index("--") if "--" in words else len(words)
    options = parser.parse_args(words[:cut])
    options.command = words[cut + 1:]
    if (options.action == "run") != bool(options.command):
        parser.error("run needs a command after --, and nothing else takes one")
    if options.action == "forecast":
        if options.addresses and not options.process:
            parser.error("--addresses needs --process")
        if options.addresses and (options.weights or options.trace):
            parser.error("--weights and --trace go with --redis")
    vx.tidy_when_stopped()
    try:
        answer, code = options.does(options)
    except (vx.Failed, ValueError, OSError) as error:
        print(f"readtax: {error}", file=sys.stderr)
        return 1
    if options.json:
        pathlib.Path(options.json).write_text(json.dumps(answer, indent=1) + "\n")
    return code or bool(vx.left)
