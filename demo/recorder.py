"""Listens to one benchmark run and explains each decision in plain language.

It never decides anything. Every sentence is filled in from the numbers the method itself used at that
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


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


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
            before = dict(self.assigned_items)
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
                rec.fifo_choice(agv, sid, [(a, n) for g, a, n in seen if tuple(g) == spot])
    return WatchedFIFO


def _planner_mixin(base):
    class WatchedPlanner(base):
        def _simulate_branch(self, tup):
            v = super()._simulate_branch(tup)
            if self._rec.on:
                self._futures.append((tup, v))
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

    def tuned(self, t, cur, base, trials, best, best_value):
        def change(s):
            for name, a, b in zip(SETTINGS, cur, s):
                if a != b:
                    return "%s %g to %g" % (name, round(a, 3), round(b, 3))
            return "no change"
        opts = [("keep settings", base, best == cur)] + [(change(s), v, s == best) for s, v in trials]
        if best == cur:
            text = ("I replayed the next 100 steps under %s. None beat what I already do, so I keep my "
                    "settings." % plural(len(trials), "small change"))
            head = "Self-check: keep settings"
        else:
            text = ("I imagined the next 100 steps with my current settings and with %s. Changing %s "
                    "scored best, so I switch to it." % (plural(len(trials), "small change"), change(best)))
            head = "Self-check: adjust settings"
        self.thoughts.append(dict(kind="tune", head=head, text=text,
                                  title="Imagined score of each setting", unit="", options=opts))

    def step(self, t):
        env, ctrl = self.env, self.ctrl
        self._outcomes(t)
        rm = getattr(env, "rumor_map", None)
        spills = set(getattr(env, "disturbed", None) or ())
        known = {c for c in spills if rm is None or rm.alpha[c[0], c[1]] > 1.05}
        fresh = known - self.known
        if fresh:
            self.thoughts.append(dict(kind="note", head="Spill spotted", spots=[(x, y) for y, x in fresh],
                                      text="A robot has just seen a new spill (%s). The fleet now knows "
                                           "to route around it." % plural(len(fresh), "cell")))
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
                text = "%s delivered shelf %d after its deadline: no value." % (who, sid)
            else:
                text = "%s delivered shelf %d on time: +%s value." % (who, sid, num(won))
                if late:
                    text += " %s on it came too late." % plural(len(late), "other order")
            self.thoughts.append(dict(kind="good" if good else "bad", head="", text=text))

    # ---- the built-in dispatcher ------------------------------------------------------------
    def fifo_choice(self, agv, sid, dists):
        shelf = next(s for s in self.env.request_queue if s.id == sid)
        who = self.names[agv.id]
        mine = next((n for a, n in dists if a is agv), 0)
        text = "Shelf %d is the next order in the queue, so I handle it now. " % sid
        if len(dists) > 1:
            text += "Of %d free robots, %s has the shortest path (%s)." % (len(dists), who, plural(mine, "step"))
        else:
            text += "%s is the only free robot (%s away)." % (who, plural(mine, "step"))
        text += " I don't look at its value (%s) or its deadline%s." % (
            num(shelf.value or 1), "" if shelf.deadline is None else " (%s)" % self._due(shelf))
        self.thoughts.append(dict(
            kind="pick", head="%s takes shelf %d" % (who, sid), text=text, robot=self.env.agents.index(agv),
            target=(shelf.x, shelf.y), others=[], title="Steps from each free robot", unit="step",
            options=[(self.names[a.id], n, a is agv) for a, n in sorted(dists, key=lambda d: d[1])[:6]]))

    def _due(self, shelf):
        left = shelf.deadline - self.now
        return "due in %s" % plural(left, "step") if left >= 0 else "already %s late" % plural(-left, "step")

    # ---- our planner ------------------------------------------------------------------------
    def planner_choice(self, ctrl, agv, scored, futures, win):
        shelf, feat = win[1], win[4]
        who, sid = self.names[agv.id], shelf.id
        waiting = len(self.env.request_queue) - len(set(ctrl.assigned_items.values())
                                                    & {s.id for s in self.env.request_queue})
        text = "%s waiting. " % plural(waiting, "order")
        options = []
        if futures:
            span = min(self.now + ctrl.SEQ_DEPTH * ctrl.TASK_SPAN, 500) - self.now
            best = next(v for tup, v in futures if tup is win)
            ties = sum(1 for tup, v in futures if v == best) - 1
            text += ("I shortlisted %d for %s and imagined the whole fleet's next %d steps after each. "
                     "Starting with shelf %d earns %.1f" % (len(futures), who, span, sid, best))
            if ties:
                text += (", tied with %s. Among equals I keep the one ranked highest by deadline and value."
                         % plural(ties, "other"))
            else:
                text += ", the most of any."
            near = min(futures, key=lambda f: f[0][4]["my_arrival"])
            if near[0] is not win and near[1] < best and near[0][4]["my_arrival"] < feat["my_arrival"]:
                text += " Shelf %d is closer, but leads to only %.1f." % (near[0][1].id, near[1])
            rank = sorted(futures, key=lambda f: (f[0] is not win, -f[1]))[:6]
            options = [("shelf %d" % tup[1].id, v, tup is win) for tup, v in rank]
        else:
            text += "Shelf %d is the only one %s can do now, so there is nothing to compare." % (sid, who)
        if shelf.deadline is not None:
            slack = feat["dl_slack"] - feat["pred_finish"]
            text += " Worth %s, %s; I expect delivery in about %d steps%s." % (
                num(feat["value"]), self._due(shelf), round(feat["pred_finish"]),
                "" if slack >= 0 else ", which is too late for its full value")
        self.thoughts.append(dict(
            kind="pick", head="%s takes shelf %d" % (who, sid), text=text, robot=self.env.agents.index(agv),
            target=(shelf.x, shelf.y), title="Value earned in each imagined future", unit="",
            others=[(tup[1].x, tup[1].y) for tup, _ in futures if tup is not win], options=options))

    def charge(self, ctrl, robot, target):
        who, lvl = self.names[robot.id], ctrl.battery.level.get(robot.id, 1.0)
        if lvl <= self.charging.get(robot.id, -1) + 0.05:
            return                                  # same trip, re-issued: already explained
        self.charging[robot.id] = lvl
        if who.startswith("Picker"):
            why = "That is under the level where pickers recharge."
        elif {s.id for s in self.env.request_queue} <= set(ctrl.assigned_items.values()):
            why = "Nothing is waiting, so this is a good moment to top up."
        else:
            why = "That is not enough to safely finish a waiting order and still reach a charger."
        self.thoughts.append(dict(kind="charge", head="%s goes to charge" % who,
                                  text="%s's battery is at %d%%. %s It charges to %d%%."
                                       % (who, round(100 * lvl), why, round(100 * target))))
