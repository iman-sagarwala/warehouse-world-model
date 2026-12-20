"""Which settings does the self-tuner really change, and why?

Watches the published `mpc` runs (spills + janitor, days 1-48, both order types) and logs every change it
tried to results/tuner_choices.csv. Listening only: each run is checked against its published row.
`setting` indexes m3_mpc.DEFAULT; `battery_risk_change` is the part of `score_change` owed to batteries.
"""
import csv
import multiprocessing as mp
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts"), os.path.join(ROOT, "demo")]
OUT = os.path.join(ROOT, "results", "tuner_choices.csv")
PUBLISHED = os.path.join(ROOT, "results", "m5_bench_disturb_janitor.csv")


def day(job):
    import exp_m5_bench as bench
    from recorder import Recorder
    bench.CONFIG, bench.DISTURB, bench.JANITOR = "large-8-6", True, True
    seed, regime = job
    log = []

    class Watch(Recorder):
        def tuned(self, t, cur, base, trials, best, parts):
            for s, v in trials:
                k = next(i for i, (a, b) in enumerate(zip(cur, s)) if a != b)
                risk = parts[cur]["battery penalty"] - parts[s]["battery penalty"]
                log.append([seed, regime, t, k, 1 if s[k] > cur[k] else -1, round(v - base, 4),
                            int(s == best), risk])
    return bench.one(("mpc", regime, seed), Watch(lambda kind, data: None)), log


if __name__ == "__main__":
    with open(PUBLISHED) as fh:
        pub = {(r["regime"], int(r["seed"])): float(r["onv"]) for r in csv.DictReader(fh) if r["arm"] == "mpc"}
    rows, off = [], 0
    with mp.Pool(int(os.environ.get("NPROC", "8"))) as pool:
        for row, log in pool.imap_unordered(day, [(s, g) for s in range(1, 49) for g in ("wave", "stream")]):
            off += abs(pub[(row["regime"], row["seed"])] - row["onv"]) > 1e-6
            rows += log
    with open(OUT, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow("seed regime step setting direction score_change adopted battery_risk_change".split())
        w.writerows(sorted(rows))
    print("%d changes tried, %d adopted; %d of 96 days differ from the published row"
          % (len(rows), sum(r[6] for r in rows), off))
