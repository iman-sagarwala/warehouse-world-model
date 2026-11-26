"""Alias: the source moved to wwm_sim/planner/sim_dashboard.py (see wwm_sim/planner/__init__.py)."""
import runpy
import sys

if __name__ == "__main__":
    runpy.run_module("wwm_sim.planner.sim_dashboard", run_name="__main__", alter_sys=True)
else:
    from wwm_sim.planner import sim_dashboard as _m
    sys.modules[__name__] = _m
