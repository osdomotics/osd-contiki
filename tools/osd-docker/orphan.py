#!/usr/bin/env python3
"""Orphan time of the leaf in a chaos.py run.

chaos.py's 'back' event is the FIRST answered ping after a reset; a node that
answers once and then drops out again (route lost) is counted as recovered.
This script instead counts the probe rounds in which the router answered but
the leaf did not, outside the reset windows (+ a grace period after each
release for the node and the chain to rebuild).

  orphan.py chaos.csv [--router c918] [--leaf c7d6] [--grace 90] [--min 120]
"""
import argparse
import csv
import time


def hm(t):
    return time.strftime("%H:%M:%S", time.localtime(t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--router", default="c918")
    ap.add_argument("--leaf", default="c7d6")
    ap.add_argument("--grace", type=int, default=90)
    ap.add_argument("--min", type=int, default=120, help="report runs of at least this many seconds")
    a = ap.parse_args()

    R = list(csv.DictReader(open(a.csv)))
    held, cur = [], {}
    for r in R:
        t = int(r["t"])
        if r["event"] == "down":
            cur[r["node"]] = t
        elif r["event"] == "up":
            held.append((cur.pop(r["node"]), t))
    skip = lambda t: any(x - 5 <= t <= y + a.grace for x, y in held)

    rounds = {}
    for r in R:
        if r["event"] == "probe":
            rounds.setdefault(int(r["t"]) // 15, {})[r["node"]] = int(r["value"])

    ok = orph = 0
    runs, st, last = [], None, None
    for k in sorted(rounds):
        d, t = rounds[k], k * 15
        valid = a.router in d and a.leaf in d and not skip(t) and d[a.router] == 1
        if valid:
            ok += 1
            if d[a.leaf] == 0:
                orph += 1
                st = st if st is not None else t
            elif st is not None:
                runs.append((st, t))
                st = None
        elif st is not None:
            runs.append((st, t))
            st = None
        last = t
    if st is not None:
        runs.append((st, last))
    long_runs = [(x, y - x) for x, y in runs if y - x >= a.min]
    print("%s: leaf unreachable while router answers: %d/%d rounds = %.1f %%; %d runs >= %d s: %s" % (
        a.csv, orph, ok, 100.0 * orph / max(1, ok), len(long_runs), a.min,
        ", ".join("%s %ds" % (hm(x), d) for x, d in long_runs) or "-"))


if __name__ == "__main__":
    main()
