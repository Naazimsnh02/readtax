"""How many pages a number of touches will make private, before any of them happens.

Each touch picks one object, and writes the page its header lies on. A page stays shared only if
every touch misses it. With p the chance that a touch lands on a page, and n touches:

    expected pages = sum over pages of 1 - (1 - p)^n

The spread is that of the occupancy problem: pages that are hit leave fewer touches for others,
so the variance is under that of independent pages, by this for each two pages i and j:

    (1 - p_i)^n (1 - p_j)^n - (1 - p_i - p_j)^n

With r = p / (1 - p) that is -(1 - p_i)^n (1 - p_j)^n * sum over k >= 1 of C(n, k) (-r_i r_j)^k, and
each term of it, taken over all pairs, needs only two sums over the pages.
"""
import json
import math
import pathlib

SIGMAS = 3
NEVER = 1e-15   # a chance too small to matter
ROUNDING = 1e-4   # pages: what is lost in adding up must not widen a range by a whole page

EXTRA = 3   # pages: Redis writes to one or two header pages for reasons of its own (experiments/blind.py)


def expected(rates, touches):
    """Mean and standard deviation of the number of pages touched."""
    mean = spread = 0.0
    terms, ratios = [], []
    for rate in rates:
        missed = math.exp(touches * math.log1p(-rate)) if rate < 1 else float(touches == 0)
        mean += 1 - missed
        spread += missed * (1 - missed)
        if missed > NEVER and rate < 1:   # a page that is sure to be hit pulls on no other
            terms.append(missed)
            ratios.append(rate / (1 - rate))
    most = max(ratios, default=0.0) ** 2
    for k in range(1, touches + 1):
        step = math.sqrt((touches - k + 1) / k)
        terms = [term * ratio * step for term, ratio in zip(terms, ratios)]
        pairs = math.fsum(terms) ** 2 - math.fsum(term * term for term in terms)
        spread += -pairs if k % 2 else pairs
        if pairs < NEVER and (touches - k) * most < k + 1:   # from here on each term is less than the one before
            break
    return mean, math.sqrt(max(0.0, spread))


def by_page(offsets, weights=None):
    """The chance that one touch lands on each page. No weights: every object is as likely."""
    weights = weights or [1.0] * len(offsets)
    if len(weights) != len(offsets) or any(weight < 0 for weight in weights) or not sum(weights):
        raise ValueError("every object needs a weight of zero or more, and one more than zero")
    total, pages = sum(weights), {}
    for page, weight in zip(offsets, weights):
        pages[page] = pages.get(page, 0.0) + weight / total
    return pages


class Forecast:
    """What was foretold, as a file written before the run it is held against.

    `rates` has every page that holds an object's header, with the chance of each touch to hit it.
    `exact` says the touches themselves were known: then `certain` names the very pages.
    """

    def __init__(self, point, size, rates, touches, certain=None):
        self.point, self.size, self.rates, self.touches = point, size, rates, touches
        self.certain = None if certain is None else set(certain)

    def pages(self, already=frozenset()):
        """Mean and deviation, leaving out pages the fork owned before it began."""
        if self.certain is not None:
            return float(len(self.certain - already)), 0.0
        return expected([rate for page, rate in self.rates.items() if page not in already], self.touches)

    def held_against(self, before, acquired):
        """How the forecast did. Only pages that hold a header are judged; the rest is counted apart."""
        scope = set(self.rates)
        seen = acquired & scope
        mean, deviation = self.pages(before)
        told = {"header pages": len(scope), "owned before": len(before & scope), "forecast": round(mean, 1),
                "low": math.floor(mean - SIGMAS * deviation + ROUNDING), "high": math.ceil(mean + SIGMAS * deviation - ROUNDING),
                "observed": len(seen), "outside the headers": len(acquired - scope)}
        told["holds"] = told["low"] <= told["observed"] <= told["high"]
        if self.certain is not None:
            foretold = self.certain - before
            told |= {"correct": len(seen & foretold), "missed": len(foretold - seen),
                     "unexpected": len(seen - foretold),
                     "unexpected pages": sorted(seen - foretold)[:20], "holds": foretold <= seen and len(seen - foretold) <= EXTRA}
        return told

    def write(self, path):
        pathlib.Path(path).write_text(json.dumps({
            "point": self.point, "size": self.size, "touches": self.touches,
            "certain": None if self.certain is None else sorted(self.certain),
            "rates": sorted(self.rates.items())}))

    @classmethod
    def read(cls, path):
        told = json.loads(pathlib.Path(path).read_text())
        return cls(told["point"], told["size"], {int(page): rate for page, rate in told["rates"]},
                   told["touches"], told["certain"])
