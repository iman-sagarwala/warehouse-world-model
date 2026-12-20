# Warehouse World Model

**An event-driven, interpretable decision-layer world model for deadline-and-value multi-robot
warehousing.** For each free robot the planner enumerates candidate plans, simulates each one
forward under the fleet's own physics, and commits only the first move — re-planning at every
decision point. The dynamics are *written down* rather than learned (AlphaZero/MPC sense, not
Dreamer), so learning is reserved for what the rules cannot supply.

Against TA-RWARE's own dispatcher, on 144 paired days per regime — the shipped system, rules plus
the self-tuner:

| | wave days | live-stream days |
|---|---|---|
| clean floor | **+21.7%** (t = 9.3) | **+48.8%** (t = 12.2) |
| spills that clear on a timer | **+31.6%** (t = 10.9) | **+65.4%** (t = 13.0) |
| spills mopped by a simulated human janitor | **+23.4%** (t = 9.7) | **+49.7%** (t = 12.1) |

Pooled over all six cells the margin is **+36.3%** (498.0 → 678.7 on-time value per day, ahead on 763 of
864 paired days).

…while paying an energy cost the baselines skip, at **zero** strandings across 2,300+ runs and
**zero** measured collisions (vertex and swap) over ~96,000 robot-steps per controller.

The project's second half is a set of **negative** results obtained by a value-of-perfect-information
discipline: hand a candidate predictor the true future *before* building it. Six channels came back
null or negative. **Ten mechanisms shipped; twenty-two were measured and cut** against a bar fixed in
advance — see [`docs/ABLATION.md`](docs/ABLATION.md).

## Start here

| | where | what it is |
|---|---|---|
| **Try it** | [`demo/`](https://github.com/iman-sagarwala/warehouse-world-model/tree/main/demo) | `try_method.exe`: watch our method and the built-in dispatcher run the same day side by side, each listing and ranking its options as it decides. No install (Windows) |
| **Sandbox** | [`sandbox/`](https://github.com/iman-sagarwala/warehouse-world-model/tree/main/sandbox) | the interactive page: explore the floor, watch two controllers race, read every measured number |
| **Source code** | [`wwm_sim/`](https://github.com/iman-sagarwala/warehouse-world-model/tree/main/wwm_sim) | the simulator, and the planner that runs on it (`wwm_sim/planner/`) |

After *Install*, from source:

```sh
.venv/Scripts/python.exe demo/try_method.py      # both methods side by side, explaining themselves
.venv/Scripts/python.exe sandbox/server.py       # the sandbox at http://127.0.0.1:8734/
```

Also: the paper draft [`docs/PAPER_DRAFT.md`](docs/PAPER_DRAFT.md), and the running log
[`docs/NOTES.md`](docs/NOTES.md) — every experiment, including the ones that failed.

---

## Install

Needed only to run from source. Developed on Python 3.9, Windows; pyastar2d needs a C++ compiler.

```sh
python -m venv .venv
git clone https://github.com/raulsteleac/pyastar2d_TARWARE.git
git -C pyastar2d_TARWARE checkout ff9257d
git -C pyastar2d_TARWARE apply ../third_party/pyastar2d-local.patch
.venv/Scripts/python.exe -m pip install -e ./pyastar2d_TARWARE     # inner-loop A*
.venv/Scripts/python.exe -m pip install -e .                       # wwm_sim (ours) and its dependencies
```

That is enough for the demo, the sandbox and the benchmark. The experiments that use the original
TA-RWARE also need it restored (see [`third_party/README.md`](third_party/README.md)); figures need
matplotlib, the cut learned heads lightgbm / pandas / scikit-learn, and `scripts/marl_dispatch.py` torch.

## Two simulators

- **`task-assignment-robotic-warehouse/`** — vendored TA-RWARE, left **untouched**. It supplies the
  FIFO dispatcher we benchmark against and the layout/task-rate machinery. Only two packaging fixes
  were made to its `pyproject.toml` so `pip install -e .` succeeds.
- **`wwm_sim/`** — our editable fork, created as a verbatim copy (`tarware` → `wwm_sim`, FIFO parity
  verified) and then extended with the rulebook: battery, deadlines and values, exogenous demand,
  disturbances, partial observability, and the belief map. The rollout engine reuses its rule
  functions on *believed* state.

**The world constants are the result.** §3 of the paper reports a realism audit that reconciled two
contradictory clocks, corrected storage density 31% → 55%, added per-operation service times, and made
demand exogenous. It cut measured throughput by 66% — every pre-audit number in this repo's history
was measured on a world three times too productive, and results dated before 2026-08-06 must not be
cited.

## Reproducing the results

```sh
# head-to-head vs TA-RWARE's dispatcher (1,152 runs, hours). Finished runs are read from the OUT file, so
# give a new one to re-measure. DISTURB=1 adds spills; DISTURB=1 JANITOR=1 adds the human cleaner too.
# The published tables are results/m5_bench.csv, m5_bench_disturb.csv and m5_bench_disturb_janitor.csv.
OUT=results/my_bench.csv .venv/Scripts/python.exe scripts/exp_m5_bench.py

# the belief map graded as a probabilistic forecaster (Brier / PR / reliability / latency)
.venv/Scripts/python.exe scripts/exp_m5_brier.py

# safety metrics, measured rather than assumed
.venv/Scripts/python.exe scripts/exp_m5_safety.py

# inner-loop path planner against 1,800 MovingAI MAPF scenarios
.venv/Scripts/python.exe scripts/exp_m5_mapf.py

# the learned opponent: policy-gradient dispatcher, same candidates and features
.venv/Scripts/python.exe scripts/marl_dispatch.py

# every figure in the paper
.venv/Scripts/python.exe scripts/make_paper_figures.py
```

Every `scripts/exp_*.py` is one experiment and prints its own paired statistics. The standing method
rules — 120-seed minimum, two instruments (t and sign), one mechanism at a time, **≥3% or cut**,
validate in the deployment regime — are listed at the end of `docs/TODO.md`.

## Sandbox

Everything for the sandbox is in [`sandbox/`](sandbox/) — see [`sandbox/README.md`](sandbox/README.md).

```sh
.venv/Scripts/python.exe sandbox/server.py      # serves the sandbox at :8734 and runs races on demand
.venv/Scripts/python.exe sandbox/run_race.py    # one fresh race, then rebuild + open the page
```

## Repository layout

| path | what |
|---|---|
| `wwm_sim/` | **source**: our simulator — warehouse, battery, deadlines, values, demand, disturbances, rumour map |
| `wwm_sim/planner/` | **source**: the controllers (`congestion_policies.py`, incl. the champion stack), the dispatch funnel (`sim_priority.py`), the FIFO baseline wrapper (`sim_dashboard.py`), the self-tuner (`m3_mpc.py`, `m3_battery.py`) and the race recorder (`record_race.py`) |
| `demo/` | **try it**: one day, our method vs the built-in dispatcher, as an `.exe` or from source |
| `sandbox/` | **the sandbox**: `template.html` + `sim_data.json` → one page; `server.py` serves it and runs races |
| `scripts/` | the experiments behind every number in the paper, indexed in [`scripts/README.md`](scripts/README.md) |
| `results/` | the published benchmark tables and figures |
| `scripts/make_paper_figures.py` | regenerates the paper's figure set from current data |
| `docs/PAPER_DRAFT.md` | the paper |
| `docs/ABLATION.md` | the pre-registered keep/cut ledger |
| `docs/NOTES.md` | the running log — the primary record, including dead ends |
| `docs/ROADMAP.md`, `docs/TODO.md` | milestones with their done-when conditions |
| `data/mapf/` | MovingAI benchmark maps and scenarios |
| `data/instacart/` | hour-of-day × department shares, for the demand-drift calibration |
| `docs/planning/` | the original project plan and Part A–D specs (.docx) |

## Known open items

- **One live-stream day wedges two carriers.** The structural diagnosis (no spare storage) was tested
  and is wrong: supplying slack relocates the wedge to a different seed rather than closing it. The
  audit did find a real bug — the occupancy grid was rebuilt every step, silently restoring pods that
  had been stripped from the charging bays, so a documented world rule had never executed — but
  correcting it hands the vendored baseline a 39-point loss it has no way to avoid, which would
  inflate our margin. Documented, not shipped; see §5.27. The wedge's actual mechanism is unknown.
- **Threshold oscillation** is worth ~7% on stress days, with no forecast involved, and is measured
  but not yet part of the tuner's move set (§5.25).
- **The swap family has not been ported to stock TA-RWARE**, so §5.13's dispatch rules have no
  external-validity check yet.
- **Idle-picker yield** is the last untested liveness rule, and is deliberately deferred: it is the
  first rule that would have to *synthesise* a move rather than gate one, and the residual it targets
  is one 92-step wait per 144 episodes.

## Licence

MIT — see [`LICENSE`](LICENSE), which also records the two vendored MIT projects (TA-RWARE,
pyastar2d) and the terms of the MovingAI and Instacart data.
