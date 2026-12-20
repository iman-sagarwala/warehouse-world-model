"""Listens to one benchmark run and lists, for each decision, the options and which robot does what.

It never decides anything. Every line is filled in from the numbers the method itself used at that
moment (path lengths, imagined values, battery levels); nothing is guessed afterwards and no language
model is involved. The run with a Recorder gives exactly the same result as the run without one.
"""

SETTINGS = ["battery caution", "picker recharge level", "robots charging at once",
            "favoring quick pickups", "look-ahead depth", "urgency weight", "reroute patience",
            "spill belief cutoff", "spill memory"]


class _Silent:
    """What a Recorder becomes inside the planner's imagined futures: those are not real decisions."""
    on = False

    def __deepcopy__(self, memo):
        return self


SILENT = _Silent()


def num(v):
    return "%d" % round(v)


def _fifo_mixin(base):
    class WatchedFIFO(base):
        def _assign_tasks(self):
            rec = self._rec
            if not rec.on:
                return super()._assign_tasks()
            env, real, seen = self.env, self.env.find_path, []

            def listening(start, goal, agent, **kw):
                path = real(start, goal, agent, **kw)
                seen.append((goal, agent, len(path)))
                return path
            before, moving = dict(self.assigned_items), rec.moving(self, None)
            env.find_path = listening
            try:
                super()._assign_tasks()
            finally:
                del env.find_path
            for agv, sid in self.assigned_items.items():
                if agv in before:
                    continue
                m = self.assigned_agvs[agv]
                spot = (m.location_y, m.location_x)
                rec.fifo_choice(agv, sid, [(a, n) for g, a, n in seen if tuple(g) == spot], moving)
                moving += "%s%s \u2192 %d" % (", " if moving else "", rec.names[agv.id], sid)
    return WatchedFIFO


def _planner_mixin(base):
    class WatchedPlanner(base):
        def _sim_core(self, pins, *args, **kw):
            if self._rec.on and kw.get("trace") is None:
                kw["trace"] = self._trace = []         # the simulator fills in who does what, in order
            return super()._sim_core(pins, *args, **kw)

        def _simulate_branch(self, tup):
            v = super()._simulate_branch(tup)
            if self._rec.on:
                self._futures.append((tup, v, self._trace))
            return v

        def _pick_winner(self, scored):
            self._futures = []
            win = super()._pick_winner(scored)
            if self._rec.on:
                self._rec.planner_choice(self, self._cur_agv, scored, self._futures, win)
            return win

        def _send(self, robot, d, target):
            out = super()._send(robot, d, target)
            if self._rec.on:
                self._rec.charge(self, robot, target)
            return out
    return WatchedPlanner


class Recorder:
    """emit(kind, payload) receives ("start", layout) once, then ("frame", state) for every step."""
    on = True

    def __init__(self, emit):
        self.emit, self.thoughts = emit, []
        self.value, self.delivered, self.late, self.now = 0.0, 0, 0, 0
        self.known, self.charging = set(), {}

    def __deepcopy__(self, memo):
        return SILENT

    # ---- called by the benchmark loop -------------------------------------------------------
    def start(self, env, ctrl, arm):
        self.env, self.ctrl, self.arm = env, ctrl, arm
        ctrl._rec = self
        base = type(ctrl)
        ctrl.__class__ = (_planner_mixin if arm in ("champ", "mpc") else _fifo_mixin)(base)
        self.names, k, p = {}, 0, 0
        for a in env.agents:
            if a.type.name == "PICKER":
                p += 1
                self.names[a.id] = "Picker %d" % p
            else:
                k += 1
                self.names[a.id] = "Robot %d" % k
        self.emit("start", dict(
            W=env.grid_size[1], H=env.grid_size[0], goals=[tuple(g) for g in env.goals],
            bays=sorted(tuple(b) for b in env._charger_bays),
            racks=sorted((x, y) for (y, x) in env.action_id_to_coords_map.values()
                         if (x, y) not in {tuple(g) for g in env.goals}),
            names=[self.names[a.id] for a in env.agents]))

    def tuned(self, t, cur, base, trials, best, parts):
        def change(s):
            for name, a, b in zip(SETTINGS, cur, s):
                if a != b:
                    return "%s %g \u2192 %g" % (name, round(a, 3), round(b, 3))
            return "no change"
        opts = [("keep settings", base, best == cur)] + [(change(s), v, s == best) for s, v in trials]
        if best != cur and dict(trials)[best] - base < 1e-9:
            why = ": a tie, ahead only by rounding"
        elif best != cur:
            why = " because " + self.reason(parts[cur], parts[best])
        elif all(abs(v - base) < 1e-9 for _, v in trials):
            why = ": no change made any difference"
        else:
            why = ": no change scored higher"
        self.decide("tune", "Should I change my own settings?", opts, "scores %.1f",
                    "on-time value over 100 steps, minus battery risk", why=why)

    @staticmethod
    def reason(old, new):
        """Why one imagined future beat another: exactly the pieces of the score that differ."""
        old, new = dict(old), dict(new)
        risk = old.pop("battery penalty") - new.pop("battery penalty")
        worth = sum(new.values()) - sum(old.values())
        ids = sorted(set(old) | set(new))
        gain = [i for i in ids if new.get(i, 0) > old.get(i, 0) + 1e-9]
        lose = [i for i in ids if new.get(i, 0) < old.get(i, 0) - 1e-9]

        def shelves(ids):
            more = len(ids) - 3
            return "shel%s %s%s" % ("f" if len(ids) == 1 else "ves", ", ".join(map(str, ids[:3])),
                                    " and %d more" % more if more > 0 else "")
        out = []
        if gain:
            out.append("%s would now be on time" % shelves(gain))
        if lose:
            out.append("%s would not" % shelves(lose) if gain else "%s would miss out" % shelves(lose))
        if gain or lose:
            out[-1] += " (%+.1f value)" % worth
        if abs(risk) > 1e-9:
            out.append("battery risk is %s (%+d)" % ("lower" if risk > 0 else "higher", risk))
        return ", ".join(out)

    def step(self, t):
        env, ctrl = self.env, self.ctrl
        self._outcomes(t)
        rm = getattr(env, "rumor_map", None)
        spills = set(getattr(env, "disturbed", None) or ())
        known = {c for c in spills if rm is None or rm.alpha[c[0], c[1]] > 1.05}
        fresh = known - self.known
        if fresh:
            self.thoughts.append(dict(kind="note", head="Spill spotted", spots=[(x, y) for y, x in fresh],
                                      text="All robots now go around it."))
        self.known = known
        jan = getattr(env, "_jan", None)
        bat = getattr(ctrl, "battery", None) if self.arm in ("champ", "mpc") else None
        carried = {a.carrying_shelf.id for a in env.agents if getattr(a, "carrying_shelf", None)}
        wanted = {s.id: s for s in env.request_queue}
        goals = []
        for a in env.agents:
            m = ctrl.assigned_agvs.get(a) or ctrl.assigned_pickers.get(a)
            goals.append((m.location_x, m.location_y, m.mission_type.name) if m else None)
        self.emit("frame", dict(
            t=t + 1, pos=[(a.x, a.y) for a in env.agents], goals=goals,
            carry=[getattr(a, "carrying_shelf", None) is not None for a in env.agents],
            battery=[bat.level.get(a.id, 1.0) for a in env.agents] if bat else None,
            pods=[(s.x, s.y) for s in env.shelfs if s.id not in carried],
            wanted=[(s.x, s.y) for i, s in wanted.items() if i not in carried],
            spills=[(x, y, (y, x) in known) for y, x in spills],
            janitor=(jan["x"], jan["y"], jan["clean_left"] > 0) if jan else None,
            value=self.value, delivered=self.delivered, late=self.late, thoughts=self.thoughts))
        self.thoughts, self.now = [], t + 1

    # ---- what happened ----------------------------------------------------------------------
    def _outcomes(self, t):
        env, by_shelf = self.env, {}
        for o in getattr(env, "fulfilled_this_step", []):
            by_shelf.setdefault(o.shelf.id, []).append(o)
        agent_of = {sid: aid for sid, aid in getattr(env, "deliveries_this_step", [])}
        self.delivered += len(getattr(env, "deliveries_this_step", []))
        for sid, orders in by_shelf.items():
            good = [o for o in orders if o.deadline is not None and t + 1 <= o.deadline]
            late = [o for o in orders if o.deadline is not None and t + 1 > o.deadline]
            won = sum(o.value for o in good)
            self.value += won
            self.late += len(late)
            who = self.names.get(agent_of.get(sid), "A robot")
            if late and not good:
                text = "%s delivered shelf %d late: +0" % (who, sid)
            else:
                text = "%s delivered shelf %d on time: +%s" % (who, sid, num(won))
            self.thoughts.append(dict(kind="good" if good else "bad", head="", text=text))

    # ---- decisions: the options, best first, then the ranking -------------------------------
    def decide(self, kind, head, options, unit, title, moving="", why="", **extra):
        """options: (plan, score, chosen) in the order the method looked at them."""
        rank = sorted(options, key=lambda o: (not o[2], -o[1] if kind != "fifo" else o[1]))
        lines = [("Already moving: " + moving, "old")] if moving else []
        if len(rank) == 1:
            lines.append(("Only option: " + rank[0][0], "win"))
        else:
            for i, (plan, score, _) in enumerate(rank[:3], 1):
                lines.append(("Option %d: %s. %s" % (i, plan, (unit % score).capitalize()),
                              "win" if i == 1 else "plain"))
            if len(rank) > 3:
                lines.append(("...and %d more, ranked lower" % (len(rank) - 3), "old"))
            lines.append(("Go with option 1" + why, "win"))
        bars = [(o[0].split(", ")[0], o[1], rank.index(o)) for o in options]
        self.thoughts.append(dict(extra, kind="pick" if kind == "fifo" else kind, head=head, lines=lines,
                                  title=title, unit=unit, bars=bars if len(rank) > 1 else []))

    def moving(self, ctrl, but):
        """What every other robot is already doing."""
        out, groups = [], {}
        for a in ctrl.agvs:
            m = ctrl.assigned_agvs.get(a)
            if a is but or m is None:
                continue
            n, job = self.names[a.id].split()[1], m.mission_type.name
            if job == "PICKING":
                out.append("Robot %s \u2192 %s" % (n, ctrl.assigned_items.get(a)))
            else:
                groups.setdefault({"CHARGING": "charging", "DELIVERING": "delivering"}.get(job, "returning a shelf"),
                                  []).append(n)
        return ", ".join(out + ["Robot%s %s %s" % ("s"[len(ns) == 1:], " ".join(ns), job)
                                for job, ns in groups.items()])

    def fifo_choice(self, agv, sid, dists, moving):
        m = self.ctrl.assigned_agvs[agv]
        best = min(n for _, n in dists)
        tied = sum(1 for _, n in dists if n == best) > 1
        rank = sorted(dists, key=lambda d: (d[0] is not agv, d[1]))
        self.decide("fifo", "Shelf %d is next in line. Who goes?" % sid,
                    [("%s \u2192 %d" % (self.names[a.id], sid), n, a is agv) for a, n in dists],
                    "%d steps", "distance, shortest first", moving,
                    why=": tied for closest, first in the list" if tied else ": closest",
                    links=[(self.env.agents.index(a), (m.location_x, m.location_y)) for a, _ in rank[:3]])

    def planner_choice(self, ctrl, agv, scored, futures, win):
        me, mine = self.names[agv.id], self.env.agents.index(agv)

        def plan(tup, trace):
            """Who goes where in this imagined future: each robot's next shelf."""
            stops = {agv.id: tup[1].id}
            for _, sid, _, owner in trace[1:]:         # trace[0] is the first move; owner -1 is this robot
                stops.setdefault(agv.id if owner == -1 else owner, sid)
            out = ["%s \u2192 %d" % (self.names[i], sid) for i, sid in stops.items()]
            return ", ".join(out[:4]) + (" (+%d more)" % (len(out) - 4) if len(out) > 4 else "")
        span = min(self.now + ctrl.SEQ_DEPTH * ctrl.TASK_SPAN, 500) - self.now
        if futures:
            options = [(plan(tup, tr), v, tup is win) for tup, v, tr in futures]
            best = max(v for _, v, _ in futures)
            tied = sum(1 for _, v, _ in futures if v == best) > 1
            rank = sorted(futures, key=lambda f: (f[0] is not win, -f[1]))
        else:
            options, tied, rank = [("%s \u2192 %d" % (me, win[1].id), 0, True)], False, [(win, 0, [])]
        self.decide("pick", "%s is free. Where should it go?" % me, options, "earns %.1f",
                    "value over the next %d steps" % span,
                    self.moving(ctrl, agv),
                    why=": tied on value, best deadline and worth" if tied else ": earns the most",
                    links=[(mine, (f[0][1].x, f[0][1].y)) for f in rank[:3]])

    def charge(self, ctrl, robot, target):
        who, lvl = self.names[robot.id], ctrl.battery.level.get(robot.id, 1.0)
        if lvl <= self.charging.get(robot.id, -1) + 0.05:
            return                                  # same trip, re-issued: already explained
        self.charging[robot.id] = lvl
        if who.startswith("Picker"):
            why = "battery low"
        elif {s.id for s in self.env.request_queue} <= set(ctrl.assigned_items.values()):
            why = "nothing waiting, so top up"
        else:
            why = "not enough battery for any waiting job"
        self.thoughts.append(dict(kind="charge", head="%s \u2192 charger" % who, bars=[],
                                  lines=[("Battery %d%%: %s" % (round(100 * lvl), why), "plain")]))
