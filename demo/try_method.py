"""Try the method: run one warehouse day under the built-in dispatcher and under ours, and compare.

  python demo/try_method.py                         asks what to run
  python demo/try_method.py --day 93 --floor spills --orders live
  python demo/try_method.py --all-methods           also runs the two intermediate methods

This calls the SAME function as the published benchmark (scripts/exp_m5_bench.py), so a day on the
default warehouse can be checked against the published data, and the program does that for you.
"""
import argparse
import csv
import multiprocessing as mp
import os
import random
import sys
import time

FROZEN = getattr(sys, "frozen", False)                 # True inside the packaged .exe
ROOT = sys._MEIPASS if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]

DEFAULT_WAREHOUSE = "large-8-6"
NAMES = {"fifo": "Built-in dispatcher (FIFO)", "rush": "Rush (value + urgency rule)",
         "champ": "Our planner, fixed settings", "mpc": "Our method (planner + self-tuner)"}
FLOORS = {"clean": ("no spills", "m5_bench.csv"),
          "spills": ("spills that clear on a timer", "m5_bench_disturb.csv"),
          "janitor": ("spills mopped by a human janitor", "m5_bench_disturb_janitor.csv")}
ORDERS = {"wave": ("all of the day's orders known at the start", "wave"),
          "live": ("orders arrive during the day", "stream")}


def run(job):
    """One method, one day. Top-level so worker processes can import it."""
    arm, regime, day, floor, warehouse = job
    import exp_m5_bench as bench
    bench.CONFIG = warehouse
    bench.DISTURB = floor != "clean"
    bench.JANITOR = floor == "janitor"
    return bench.one((arm, regime, day))


def published(floor, regime):
    """{(method, day): value} from the committed benchmark table."""
    with open(os.path.join(ROOT, "results", FLOORS[floor][1]), newline="") as fh:
        return {(r["arm"], int(r["seed"])): float(r["onv"])
                for r in csv.DictReader(fh) if r["regime"] == regime}


def choose(title, options):
    print("\n" + title)
    keys = list(options)
    for i, k in enumerate(keys, 1):
        print("  %d. %-8s %s" % (i, k, options[k][0]))
    while True:
        s = input("Choose 1-%d [1]: " % len(keys)).strip() or "1"
        if s.isdigit() and 1 <= int(s) <= len(keys):
            return keys[int(s) - 1]


def choose_day():
    while True:
        s = input("\nDay to run, 1-144 [random]: ").strip()
        if not s:
            return random.randint(1, 144)
        if s.isdigit() and 1 <= int(s) <= 144:
            return int(s)


def compare(day, floor, orders, warehouse, arms):
    regime = ORDERS[orders][1]
    print("\nWarehouse %s, day %d: %s; %s." % (warehouse, day, FLOORS[floor][0], ORDERS[orders][0]))
    print("Running %d methods on the identical day (usually under a minute)..." % len(arms), flush=True)
    t0 = time.time()
    with mp.Pool(min(len(arms), os.cpu_count() or 1)) as pool:
        rows = pool.map(run, [(a, regime, day, floor, warehouse) for a in arms], chunksize=1)
    base = rows[0]["onv"]
    print("\n%-36s %9s %9s %10s %9s" % ("method", "value", "vs FIFO", "delivered", "on time"))
    print("-" * 77)
    for r in rows:
        gain = "--" if r["arm"] == "fifo" or not base else "%+.1f%%" % (100 * (r["onv"] / base - 1))
        print("%-36s %9.1f %9s %10d %8.0f%%" % (NAMES[r["arm"]], r["onv"], gain, r["delivered"],
                                              100 * r["hit_rate"]))
    print("\nvalue = total worth of the orders finished before their deadline. Took %.0f s."
          % (time.time() - t0))
    if warehouse != DEFAULT_WAREHOUSE:
        return True
    pub = published(floor, regime)
    same = all(abs(pub[(r["arm"], day)] - r["onv"]) < 0.05 for r in rows)
    print("Matches the published data for this day: %s" % ("yes" if same else "NO"))
    days = sorted(d for a, d in pub if a == "mpc")
    f = sum(pub[("fifo", d)] for d in days)
    m = sum(pub[("mpc", d)] for d in days)
    print("One day is noisy. Over all %d published days here, our method earns %+.1f%% and wins %d."
          % (len(days), 100 * (m / f - 1), sum(pub[("mpc", d)] > pub[("fifo", d)] for d in days)))
    return same


def main():
    ap = argparse.ArgumentParser(description="Run one warehouse day: built-in dispatcher vs our method.")
    ap.add_argument("--day", type=int, choices=range(1, 145), metavar="1-144")
    ap.add_argument("--floor", choices=FLOORS, default="clean")
    ap.add_argument("--orders", choices=ORDERS, default="wave")
    ap.add_argument("--warehouse", default=DEFAULT_WAREHOUSE, metavar="SIZE-ROBOTS-PICKERS",
                    help="default %s; e.g. large-12-8, extralarge-16-9" % DEFAULT_WAREHOUSE)
    ap.add_argument("--all-methods", action="store_true", help="also run Rush and the untuned planner")
    args = ap.parse_args()
    arms = ["fifo", "rush", "champ", "mpc"] if args.all_methods else ["fifo", "mpc"]
    if len(sys.argv) > 1:
        day = args.day or random.randint(1, 144)
        return 0 if compare(day, args.floor, args.orders, args.warehouse, arms) else 1
    print("Warehouse robot planner: our method against the simulator's built-in dispatcher")
    try:
        while True:
            floor = choose("What is on the floor?", FLOORS)
            orders = choose("How do orders arrive?", ORDERS)
            compare(choose_day(), floor, orders, DEFAULT_WAREHOUSE, arms)
            if input("\nRun another day? [y/N]: ").strip().lower() != "y":
                return 0
    except (EOFError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
