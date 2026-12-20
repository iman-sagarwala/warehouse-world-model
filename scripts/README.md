# Experiments

Research scripts: the evidence behind the paper. To use the project, start with [`../demo/`](../demo/) or
[`../sandbox/`](../sandbox/); the method's source is in [`../wwm_sim/`](../wwm_sim/).

| files | what they are |
|---|---|
| `exp_m5_*.py` | the headline results: benchmark, forecasting, safety, path planning |
| `exp_*.py` | one experiment each; prints its own paired statistics |
| `baselines_*.py`, `marl_dispatch.py` | published rules and the learned dispatcher we compare against |
| `make_paper_figures.py`, `viz_*.py` | figures and animations |
| `verify_*.py`, `smoke_*.py` | correctness checks |
| `probe_*.py`, `analyze_*.py`, `oracle_*.py`, `diag_*.py` | one-off investigations, including dead ends |
| `run_*.sh`, `rerun_*.sh` | batch runners for the long jobs |
| `congestion_policies.py`, `sim_priority.py`, `sim_dashboard.py`, `m3_battery.py`, `m3_mpc.py`, `record_race.py` | aliases only; the source is in `../wwm_sim/planner/` |

Files stay in one flat folder because they import each other by name.
