"""M5: the full benchmark table. Every controller, both regimes, the whole metric suite.

Arms (identical worlds, identical days, exogenous demand so every arm faces the same orders):
  fifo      the vendored FIFO heuristic (the simulator's own baseline)
  rush      RushValue: value priority + lateness-decay rush ordering (no Part A rollout)
  champ     the shipped champion stack, fixed constants (board rollout + battery management)
  mpc       champion + the forward-simulating tuner (self-tuning settings)
Regimes: wave (whole day visible at t=0) and stream (orders arrive live).

Metrics per run (the roadmap's §5 suite): on-time value, throughput (delivered), deadline hit
rate, tardiness mean + p95 over LATE tasks, energy per task, strandings, frozen, collisions.
Resumable: every finished run is appended to results/m5_bench.csv and skipped on restart.
"""
import csv
import os
import sys
import statistics as st
import multiprocessing as mp

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

STEPS = 500
# NB: the env var is M5SEEDS -- plain SEEDS is already claimed by m3_battery.py (it int()s it)
SEEDS = [int(x) for x in os.environ.get("M5SEEDS", ",".join(str(i) for i in range(1, 145))).split(",")]
ARMS = os.environ.get("ARMS", "fifo,rush,champ,mpc").split(",")
REGIMES = os.environ.get("REGIMES", "wave,stream").split(",")
CONFIG = os.environ.get("CONFIG", "large-8-6")
DISTURB = os.environ.get("DISTURB") == "1"      # spills on: the roadmap's head-to-head condition
JANITOR = os.environ.get("JANITOR") == "1"      # with DISTURB: a human cleaner mops spills (off = timed expiry)
# BAY FLOOR (2026-09-20). `legacy` = the floor every published number was measured on: setup_bays
# strips the pods from the charger bays and _recalc_grid puts them straight back, so the
# 2026-08-14 "charger cells have no shelf" rule is cosmetic. `retired` honours the strip via
# env._removed_shelf_ids. Kept as a switch so the fairness check and the rerun share one harness.
BAYFLOOR = os.environ.get("BAYFLOOR", "legacy")
assert BAYFLOOR in ("legacy", "retired"), BAYFLOOR
# FORESIGHT (2026-09-20). The value-of-perfect-demand-information arm, ported onto the corrected
# world. The original measurements (exp_true_vopi.py -3.4%, exp_foresight_window.py) ran 2026-08-01
# on the PRE-AUDIT map -- 31% storage, uniform values, no service time -- which is the world the
# paper says it excludes. Here the champ/mpc controllers' rollout is handed the GENUINE upcoming
# orders, W steps ahead: 0 = none (the control), 999 = everything to the rollout horizon. Running it
# through this harness means foresight is measured on exactly the code the headline is.
FORESIGHT = int(os.environ.get("FORESIGHT", "0"))
# SEQDEPTH (2026-10-09). The stage-6 ablation: how much of the champion's value comes from the
# rollout sequencer itself. SEQ_DEPTH=0 short-circuits the sequencer (congestion_policies 1577), so
# the arm is the champion funnel with stages 1-5 and 7 intact and stage 6 removed. The published
# -7.2% (t=-30.6) was measured on the PRE-AUDIT world and never reran; this is the corrected-floor
# measurement. Applies to `champ` ONLY: SEQ_DEPTH is tuner parameter 4 (m3_mpc.DEFAULT[4]=5), so on
# the `mpc` arm apply_setting would overwrite it at the first tune and the ablation would not hold.
SEQDEPTH = os.environ.get("SEQDEPTH")
# OUTSIDE BASELINES (2026-10-09). Token Passing and Hungarian assignment, so the benchmark compares
# against published task-assignment methods and not only against the simulator's FIFO and our own
# heuristics. They share FIFO's whole execution layer, so the arm difference is the assignment rule
# alone. See scripts/baselines_mapd.py.
from baselines_mapd import ARMS as BASELINES
from baselines_atc import ARMS as _ATC
from baselines_value import ARMS as _VAL
BASELINES = dict(BASELINES, **_ATC)   # ATC dispatching: the weighted-tardiness rule family
# VALUE/DEADLINE LADDER (2026-10-11). edd / greedyv / feas / valp / rushf: five rules that differ
# from each other in one idea apiece, so the value term, the deadline term and the makeable/doomed
# tier can be attributed separately. `greedyv` is the solely-value-based arm the study lacked.
# All five subclass FIFOController and override `_task_order` only. See scripts/baselines_value.py.
BASELINES = dict(BASELINES, **_VAL)

# MARL (2026-10-09). The learned dispatcher as a benchmark arm, so it runs the same grid as every
# other arm instead of only wave/clean. It was trained on seeds 1-96 (marl_dispatch.TRAIN_SEEDS),
# so ONLY seeds 97-144 are valid for it -- running it on 1-144 would score it on its own training
# data. It was also trained on wave/clean only, so the stream and disturbance cells are
# out-of-distribution for it; that is informative, not a defect, but it must be said.
MARL_MODEL = os.environ.get("MARL_MODEL", "results/marl_policy.pt")


def _attach_marl(ctrl):
    """Plug the trained scorer into the funnel's winner-pick, greedy (no sampling)."""
    import numpy as np
    import torch
    from marl_dispatch import make_net, vec
    net = make_net()
    net.load_state_dict(torch.load(MARL_MODEL))
    net.eval()

    def pick(self, scored):
        X = np.stack([vec(c[4]) for c in scored])
        with torch.no_grad():
            logits = net(torch.from_numpy(X)).squeeze(-1).numpy()
        return scored[int(np.argmax(logits))]
    # class-level, matching marl_dispatch: each worker is its own process, so this cannot leak
    type(ctrl)._pick_winner = pick


class _ForesightMixin:
    """Hands the rollout the TRUE upcoming orders in (now, min(horizon, now + W)] instead of []."""
    FORESIGHT_W = 0

    def _future_arrivals(self, now, horizon):
        dm = getattr(self.env, "demand_model", None)
        if self.FORESIGHT_W <= 0 or dm is None:
            return super()._future_arrivals(now, horizon)
        from congestion_policies import _FakeOrder
        cut = horizon if self.FORESIGHT_W >= 999 else min(horizon, now + self.FORESIGHT_W)
        return [(t_, _FakeOrder(s.x, s.y, v, dl, -1000 - i))
                for i, (t_, s, v, dl) in enumerate(dm.future_arrivals(now, cut))]
OUT = os.environ.get("OUT", "results/m5_bench.csv")
# `collisions` is MEASURED here (same-type agents sharing a cell after a step). It used to read
# env._collisions, an attribute that never existed, so every row silently recorded 0 (NOTES
# 2026-08-24). `referee_saves` counts the collisions the referee's final vertex guard prevented
# (warehouse.py, 2026-09-21); a row with 0 saves is bit-identical to a pre-guard run.
FIELDS = ["arm", "regime", "seed", "onv", "delivered", "hit_rate", "tard_mean", "tard_p95",
          "energy_per_task", "stranded", "frozen", "collisions", "referee_saves"]


def one(job, watch=None):
    """One day, one arm. `watch` (demo/recorder.py) only listens: None and a watcher give identical rows."""
    arm, regime, seed = job
    import numpy as np
    from record_race import build
    import m3_mpc as M
    os.environ["M3SPC"] = "1500"
    stream = (regime == "stream")
    env, ctrl = build(CONFIG, seed, stream=stream,     # champion stack + battery + bays
                      retire_bays=(BAYFLOOR == "retired"))
    bat = getattr(ctrl, "battery", None)
    if DISTURB:
        # the roadmap's head-to-head condition: "target +10% UNDER DISTURBANCES". Same spill
        # physics as M2 (multi-cell events, stuck-until-cleaned) + the shipped belief map, so
        # every arm sees identical hazards on identical days.
        from wwm_sim.rumor_map import BetaRumorMap
        env.disturb_rate = 0.02
        env._disturb_rng = np.random.RandomState(4000 + seed)
        env.disturb_dur = (150, 400)
        env.disturb_event_cells = (1, 3)
        env.debris_hold_steps = -1
        env.use_belief_routing = True
        env.rumor_map = BetaRumorMap(env.grid_size)
        env.b_hard = 0.5
        env.los_sensing = True
        if JANITOR:
            # the shipped earned-amnesty cleaner (M2 coda): a human janitor summoned by sightings
            # mops each spill, instead of spills expiring on their own after disturb_dur steps.
            env.janitor = True

    if arm in ("fifo", "rush") or arm in BASELINES:
        # baselines run on the SAME world; swap the decision layer only
        from sim_dashboard import FIFOController
        from sim_priority import RushValueController
        if arm in BASELINES:
            ctrl = BASELINES[arm](env)
        else:
            ctrl = FIFOController(env) if arm == "fifo" else RushValueController(env)
        bat = None
    elif arm == "mpc":
        M.apply_setting(ctrl, M.DEFAULT)
    elif arm == "marl":
        _attach_marl(ctrl)
    if FORESIGHT and arm in ("champ", "mpc"):
        # a runtime subclass, not a patched method: the tuner deep-copies ctrl every 50 steps, and a
        # class survives deepcopy where an instance-bound method would not
        _base = type(ctrl)
        ctrl.__class__ = type("Foresight" + _base.__name__, (_ForesightMixin, _base),
                              {"FORESIGHT_W": FORESIGHT})
    if SEQDEPTH is not None and arm == "champ":
        # class attribute, not instance: same deepcopy-survival reason as the foresight mixin
        _b = type(ctrl)
        ctrl.__class__ = type("Seq%s%s" % (SEQDEPTH, _b.__name__), (_b,),
                              {"SEQ_DEPTH": int(SEQDEPTH)})

    cur = M.DEFAULT
    stats = {mv: [0, 0.0] for mv in M.moves_for(env)}
    dm = env.demand_model
    onv = 0.0
    delivered = 0
    lateness = []
    n_orders_done = 0
    hist = []                     # (pos, carrying) per agent, last 100 steps -> FROZEN audit
    collisions = 0                # same-type co-location, measured every step
    if watch is not None:
        watch.start(env, ctrl, arm)
    for t in range(STEPS):
        if stream:
            dm.step(env, t)
        if arm == "mpc" and t > 0 and t % 50 == 0:
            parts = {} if watch is not None else None      # setting -> what made up its score
            def imagine(s):
                return M.rollout_score(env, ctrl, s, t, 100,
                                       None if parts is None else parts.setdefault(s, {}))
            base = imagine(cur)
            best_s, best = base, cur
            trials = []
            for mv in M.ucb_pick(stats):
                s_ = M.apply_move(cur, mv)
                if s_ == cur:
                    continue
                sc = imagine(s_)
                trials.append((s_, sc))
                n_, mean = stats[mv]
                stats[mv] = [n_ + 1, mean + (sc - base - mean) / (n_ + 1)]
                if sc > best_s:
                    best_s, best = sc, s_
            if watch is not None:
                watch.tuned(t, cur, base, trials, best, parts)
            if best != cur:
                cur = best
                M.apply_setting(ctrl, cur)
        env.step(ctrl.act())
        for o in getattr(env, "fulfilled_this_step", []):
            n_orders_done += 1
            if o.deadline is not None:
                late = (t + 1) - o.deadline
                if late <= 0:
                    onv += o.value
                else:
                    lateness.append(late)
        delivered += len(getattr(env, "deliveries_this_step", []))
        if watch is not None:
            watch.step(t)
        _occ = set()
        for _a in env.agents:     # an AGV and a picker sharing a cell is the rendezvous, and legal
            _k = ((_a.x, _a.y), _a.type)
            if _k in _occ:
                collisions += 1
            _occ.add(_k)
        if t >= STEPS - 100:      # frozen audit window: carrying a pod and never moving
            hist.append([((a.x, a.y), getattr(a, "carrying_shelf", None) is not None)
                         for a in env.agents])
    n_agv = sum(1 for a in env.agents if a.type.name == "AGV")
    if bat is not None:
        lvls = [bat.level.get(a.id, 1.0) for a in env.agents]
        stranded = sum(1 for a in env.agents if bat.level.get(a.id, 1.0) <= 0.02)
        energy = (n_agv * 1.0 - sum(lvls[:n_agv])) / max(1, n_orders_done)
    else:
        stranded, energy = 0, float("nan")
    frozen = 0                    # AUDIT definition: held a pod AND never moved for 100 steps
    if len(hist) >= 100:
        for i in range(len(env.agents)):
            if all(h[i][1] for h in hist) and len({h[i][0] for h in hist}) == 1:
                frozen += 1
    hit = (n_orders_done - len(lateness)) / max(1, n_orders_done)
    return dict(arm=arm, regime=regime, seed=seed, onv=round(onv, 1), delivered=delivered,
                hit_rate=round(hit, 4),
                tard_mean=round(sum(lateness) / len(lateness), 2) if lateness else 0.0,
                tard_p95=(sorted(lateness)[int(0.95 * (len(lateness) - 1))] if lateness else 0),
                energy_per_task=(round(energy, 5) if energy == energy else ""),
                stranded=stranded, frozen=frozen,
                collisions=collisions, referee_saves=int(getattr(env, "_vertex_guard_hits", 0)))


def load_done():
    done = set()
    if os.path.exists(OUT):
        with open(OUT) as fh:
            for r in csv.DictReader(fh):
                done.add((r["arm"], r["regime"], int(r["seed"])))
    return done


if __name__ == "__main__":
    done = load_done()
    jobs = [(a, g, s) for a in ARMS for g in REGIMES for s in SEEDS if (a, g, s) not in done]
    print("M5 bench: %d runs to do (%d already on disk) -> %s" % (len(jobs), len(done), OUT),
          flush=True)
    new = not os.path.exists(OUT)
    with open(OUT, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        with mp.Pool(int(os.environ.get("NPROC", "8"))) as pool:
            for k, row in enumerate(pool.imap_unordered(one, jobs, chunksize=1), 1):
                w.writerow(row)
                fh.flush()
                if k % 25 == 0:
                    print("  %d/%d" % (k, len(jobs)), flush=True)
    # ---- summary table ----
    rows = list(csv.DictReader(open(OUT)))
    print("\nNOTE: fifo/rush run WITHOUT battery physics (free energy) -- an advantage to the"
          "\n      baselines; champ/mpc pay the full charging cost, so beating them is conservative.")
    print("\n%-7s %-7s %8s %8s %8s %9s %9s %8s %8s"
          % ("regime", "arm", "value", "deliv", "hit%", "tardMean", "tardP95", "strand", "frozen"))
    for g in REGIMES:
        base = {}
        for a in ARMS:
            rs = [r for r in rows if r["arm"] == a and r["regime"] == g]
            if not rs:
                continue
            n = len(rs)
            val = sum(float(r["onv"]) for r in rs) / n
            base.setdefault("champ", None)
            print("%-7s %-7s %8.1f %8.1f %7.1f%% %9.1f %9.1f %8d %8d"
                  % (g, a, val,
                     sum(float(r["delivered"]) for r in rs) / n,
                     100 * sum(float(r["hit_rate"]) for r in rs) / n,
                     sum(float(r["tard_mean"]) for r in rs) / n,
                     sum(float(r["tard_p95"]) for r in rs) / n,
                     sum(int(r["stranded"]) for r in rs),
                     sum(int(r["frozen"]) for r in rs)))
        # paired deltas vs champ
        ch = {int(r["seed"]): float(r["onv"]) for r in rows
              if r["arm"] == "champ" and r["regime"] == g}
        for a in ARMS:
            if a == "champ":
                continue
            d = [float(r["onv"]) - ch[int(r["seed"])] for r in rows
                 if r["arm"] == a and r["regime"] == g and int(r["seed"]) in ch]
            if len(d) > 2:
                m = sum(d) / len(d)
                sd = st.pstdev(d) * (len(d) / (len(d) - 1)) ** 0.5
                print("   %-6s vs champ: %+8.2f  (%+.1f%%)  t=%+.2f  n=%d"
                      % (a, m, 100 * m / (sum(ch.values()) / len(ch)),
                         m / (sd / len(d) ** 0.5) if sd else 0.0, len(d)))
