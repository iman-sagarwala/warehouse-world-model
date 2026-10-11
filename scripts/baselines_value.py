"""The value/deadline decomposition of the project's own heuristic (2026-10-11).

The benchmark compared against FIFO, Token Passing, two Hungarians and two ATC variants, but it
never answered a simpler question: how much of `rush` is the VALUE term, how much is the DEADLINE
term, and how much is the makeable/doomed TIER that separates them? "Do we compare against any
solely value-based baseline" had no answer, because every value-aware arm in the study also used
deadlines and every deadline-aware arm also used values.

This is that ladder. Five arms, each differing from the next in ONE idea:

  edd      DEADLINE ONLY. Earliest due date, value-blind. The classical rule for a due-date
           objective, and the thing `rush` reduces to if you delete its value term.
  greedyv  VALUE ONLY. Highest value first, deadline-blind -- it never asks whether a task can
           still be delivered. The pure greedy-value rule, and the arm the study was missing.
  feas     DEADLINE + TIER. Moore-Hodgson-style shedding: a task that cannot be finished inside
           its deadline is demoted beneath every one that can, then earliest due date within the
           tiers. Value-blind.
  valp     VALUE + TIER. The same tier boundary, highest value first inside it. This is
           value x P(on-time) with a hard 0/1 probability.
  rushf    VALUE + TIER + LATE DECAY. `rush`'s own ordering: as `valp`, but the doomed tier is
           re-ranked by value decayed per step of projected lateness, so barely-late high-value
           work is rushed and hopeless work is skipped.

EXECUTION LAYER. All five subclass FIFOController and override `_task_order` and nothing else, so
routing, picker dispatch, mission sequencing and dock choice are identical across the ladder and to
`fifo`, `tp`, `hung` and the ATC arms. This matters: the versions of these rules that already exist
in sim_priority.py descend from PriorityController, which ALSO replaces picker dispatch (nearest
free picker to the most urgent waiting AGV). Reusing those classes would have confounded the
assignment rule with the picker rule, so the ladder is rebuilt on FIFO's layer instead.

That also makes `rushf` worth having on its own: the benchmark's `rush` arm is the full
RushValueController, picker dispatch included. `rushf` is rush's ORDERING alone, so

    rush - rushf  =  the contribution of rush's picker dispatch
    rushf - valp  =  the contribution of the late-decay rush term
    valp - feas   =  the contribution of the value term, given the tier
    valp - greedyv=  the contribution of the tier, given value
    feas - edd    =  the contribution of the tier, given deadlines

none of which has been measured before.

Like `fifo`, `rush` and the other baselines, these run with free energy (no battery constraint).
"""
from __future__ import annotations

from sim_dashboard import FIFOController

from baselines_mapd import _AdaptiveWindow     # the baselines' shared completion estimate


class EDDController(FIFOController):
    """Earliest due date, value-blind. Tasks with no deadline go last."""

    def _task_order(self):
        big = float("inf")
        return sorted(self.env.request_queue,
                      key=lambda s: (s.deadline is None,
                                     s.deadline if s.deadline is not None else big))


class GreedyValueController(FIFOController):
    """Highest value first, DEADLINE-BLIND -- the purely value-based rule.

    No feasibility test of any kind: a task worth 200 that expired forty steps ago outranks a task
    worth 199 that is still deliverable. This is the arm that isolates what the value signal buys
    on its own, and it is expected to be poor for exactly the reason the objective is a cliff.
    """

    def _task_order(self):
        return sorted(self.env.request_queue,
                      key=lambda s: -(1.0 if s.value is None else float(s.value)))


class FeasibleEDDController(_AdaptiveWindow, FIFOController):
    """Shed-then-EDD: projected-late tasks demoted below every makeable one. Value-blind."""

    def _task_order(self):
        now, w = self.timestep, self.window

        def key(s):
            if s.deadline is None:
                return (2, 0)
            return (1 if (s.deadline - now) < w else 0, s.deadline)
        return sorted(self.env.request_queue, key=key)


class ValueTierController(_AdaptiveWindow, FIFOController):
    """Shed-then-value: the same tier boundary, highest value first inside it."""

    def _task_order(self):
        now, w = self.timestep, self.window

        def key(s):
            if s.deadline is None:
                return (2, 0.0, 0)
            v = 1.0 if s.value is None else float(s.value)
            return (1 if (s.deadline - now) < w else 0, -v, s.deadline)
        return sorted(self.env.request_queue, key=key)


class RushOrderingController(_AdaptiveWindow, FIFOController):
    """`rush`'s ordering alone, on FIFO's execution layer. Constants match RushValueController."""

    DECAY_G = 0.98

    def _task_order(self):
        now, w = self.timestep, self.window

        def key(s):
            if s.deadline is None:
                return (2, 0.0, 0)
            v = 1.0 if s.value is None else float(s.value)
            proj_late = (now + w) - s.deadline
            if proj_late <= 0:
                return (0, -v, s.deadline)
            g = self.DECAY_G if s.hardness is None else s.hardness
            return (1, -(v * (g ** proj_late)), s.deadline)
        return sorted(self.env.request_queue, key=key)


ARMS = {"edd": EDDController,
        "greedyv": GreedyValueController,
        "feas": FeasibleEDDController,
        "valp": ValueTierController,
        "rushf": RushOrderingController}
