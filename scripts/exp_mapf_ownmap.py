"""MAPF methods compared ON THE SHIPPED MAP, environment held fixed (2026-10-10; turns 2026-10-11).

The MovingAI multi-agent sweep could not be matched to this system: the benchmark instances differ
from this layout in agent density, path length, map size and corridor width at the same time, so no
single scalar makes them a proxy. Matching agent COUNT ran the warehouse map at 0.7% occupancy
against this layout's 6.14%; matching DENSITY still left path lengths several times longer.

This inverts the comparison. The map, the obstacle layout, the agent count and the start/goal
instances are all held identical -- the shipped grid, 25 x 16 with 172 pod cells and 228 traversable
cells -- and only the ROUTING METHOD varies. That is the comparison the paper needs, because it is
the only one in which a difference is attributable to the method.

Arms:
  snapshot   the shipped scheme: prioritised A* over a snapshot occupancy map (every other agent's
             current cell blocked, own goal left open), one committed step per tick, then the
             referee's iterated vertex guard with swaps forbidden
  spacetime  cooperative A* over (cell, time) from each agent's published path, with edge
             constraints and waiting as a legal action -- the representation underlying
             safe-interval planning, and the arm that was negative in-world (NOTES 2026-08-08)
  pibt       priority inheritance with backtracking (Okumura et al., IJCAI 2019)

TURN COSTS (TURNS=1, added 2026-10-11). The first run of this harness was TURN-FREE: a robot could
enter any of its four neighbours for one step. The shipped world is not like that -- warehouse.py's
Agent carries a heading and get_next_micro_action spends a whole step on Action.LEFT/RIGHT, so a
step either advances one cell IN THE FACING DIRECTION or completes a 90-degree turn. A sidestep
therefore costs turn + forward (+ turn back) in the world and one step in a turn-free harness.

That difference is not neutral between these arms. PIBT's entire mechanism is lateral displacement:
a blocked high-priority agent pushes a lower-priority one aside rather than waiting. A turn-free
cost model makes that push free, which flatters PIBT specifically, and PIBT swept the turn-free run
(100% success at every density up to 12.3%, zero stopped movers). TURNS=1 re-runs all three arms
under the world's actual cost model:

  * an agent whose chosen neighbour is not straight ahead spends the tick turning ONE notch toward
    it and holds its cell, so 180 degrees costs two ticks exactly as in the env
  * PIBT ranks candidates by distance-to-goal PLUS the cost of turning to face them, so it is given
    the turn-aware version of its own rule rather than being handicapped
  * critically, an agent asked to vacate for a higher-priority mover CANNOT vacate on a tick it
    spends turning, so priority inheritance fails where the blocker faces the wrong way and the
    mover must backtrack. That is the real cost of displacement, and the turn-free run cannot see it

Lower bounds are recomputed turn-aware under TURNS=1 (BFS over (cell, heading) with turns as unit
edges) so makespan and sum-of-costs ratios mean the same thing in both cost models.

Reported per (k, arm): success rate (every agent reaches its goal inside the step cap), makespan and
sum-of-costs as ratios to the lower bound, and the number of times a mover had to be stopped.

    KS=4,8,14,20,28,40,56 NINST=25 TURNS=1 python scripts/exp_mapf_ownmap.py
"""
from __future__ import annotations

import collections
import csv
import io
import os
import sys

import numpy as np
import pyastar2d

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

KS = [int(x) for x in os.environ.get("KS", "8,14,20,28").split(",")]
NINST = int(os.environ.get("NINST", "25"))
ARMS = os.environ.get("ARMS", "snapshot,spacetime,pibt").split(",")
CAP = int(os.environ.get("CAP", "500"))          # one episode's length, as the system runs it
ST_WINDOW = int(os.environ.get("ST_WINDOW", "16"))
TURNS = os.environ.get("TURNS") == "1"           # charge the env's turn cost (see docstring)
OUT = os.environ.get("OUT", os.path.join(ROOT, "results", "mapf", "mapf_ownmap.csv"))

# headings, in the order a right turn visits them
DIRS = [(-1, 0), (0, 1), (1, 0), (0, -1)]
_DIR_IX = {d: i for i, d in enumerate(DIRS)}


def heading(frm, to):
    """The heading that points from cell `frm` at its 4-neighbour `to`."""
    return _DIR_IX[(to[0] - frm[0], to[1] - frm[1])]


def turn_cost(a, b):
    """Ticks to rotate from heading a to heading b: 0 ahead, 1 either side, 2 behind."""
    k = abs(a - b) % 4
    return min(k, 4 - k)


def turn_toward(a, b):
    """One notch of rotation from a toward b, the short way round."""
    if a == b:
        return a
    return (a + 1) % 4 if (b - a) % 4 <= 2 else (a - 1) % 4


def shipped_grid():
    """The traversable mask of the shipped map: True where a robot may stand."""
    os.environ["WWM_RETIRE_BAYS"] = "1"
    from record_race import build
    from wwm_sim.warehouse import CollisionLayers as CL
    env, _ = build("large-8-6", 1, stream=True)
    h, w = env.grid_size
    pods = (env.grid[CL.SHELVES] != 0)
    return ~pods, env


def bfs(grid, goal):
    """Turn-free 4-connected distance to `goal`. The single-agent optimum under TURNS=0."""
    h, w = grid.shape
    d = np.full((h, w), -1, dtype=np.int32)
    d[goal] = 0
    q = collections.deque([goal])
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and grid[ny, nx] and d[ny, nx] < 0:
                d[ny, nx] = d[y, x] + 1
                q.append((ny, nx))
    return d


def bfs_turning(grid, goal):
    """Turn-aware distance: d[y, x, f] = ticks for a robot at (y,x) facing f to stand on `goal`.

    Every edge costs one tick -- a forward step into the facing cell, or a 90-degree turn in place
    -- so plain BFS is exact. Expanded backwards from every heading at the goal.
    """
    h, w = grid.shape
    d = np.full((h, w, 4), -1, dtype=np.int32)
    q = collections.deque()
    for f in range(4):
        d[goal[0], goal[1], f] = 0
        q.append((goal[0], goal[1], f))
    while q:
        y, x, f = q.popleft()
        base = d[y, x, f] + 1
        for nf in ((f - 1) % 4, (f + 1) % 4):          # the reverse of a turn is a turn
            if d[y, x, nf] < 0:
                d[y, x, nf] = base
                q.append((y, x, nf))
        dy, dx = DIRS[f]                               # the reverse of a forward step
        py, px = y - dy, x - dx
        if 0 <= py < h and 0 <= px < w and grid[py, px] and d[py, px, f] < 0:
            d[py, px, f] = base
            q.append((py, px, f))
    return d


def make_instance(grid, k, rng, dcache, tcache, drng):
    """k distinct reachable (start, goal) pairs plus an initial heading per agent.

    `drng` is a SEPARATE stream for the headings, so adding them does not perturb the start/goal
    draw: TURNS=0 reproduces the 2026-10-10 numbers exactly, and TURNS=1 runs the same instances.
    """
    free = [(int(y), int(x)) for y, x in zip(*np.where(grid))]
    for _ in range(200):
        pick = rng.choice(len(free), size=2 * k, replace=False)
        starts = [free[i] for i in pick[:k]]
        goals = [free[i] for i in pick[k:]]
        dirs = [int(v) for v in drng.randint(0, 4, size=k)]
        lbs = []
        ok = True
        for s, g, f in zip(starts, goals, dirs):
            if g not in dcache:
                dcache[g] = bfs(grid, g)
            if int(dcache[g][s]) <= 0:                 # unreachable, or start == goal
                ok = False
                break
            if TURNS:
                if g not in tcache:
                    tcache[g] = bfs_turning(grid, g)
                lbs.append(int(tcache[g][s[0], s[1], f]))
            else:
                lbs.append(int(dcache[g][s]))
        if ok:
            return list(zip(starts, goals)), lbs, dirs
    return None, None, None


def step_snapshot(base, pos, goal, i, n):
    g = base.copy()
    for j in range(n):
        if j != i:
            g[pos[j]] = np.inf
    g[goal[i]] = 1.0
    g[pos[i]] = 1.0
    p = pyastar2d.astar_path(g, pos[i], goal[i], allow_diagonal=False)
    return (int(p[1][0]), int(p[1][1])) if p is not None and len(p) > 1 else pos[i]


def step_spacetime(base, pos, goal, i, n, paths, t):
    """Cooperative A*: other agents' PUBLISHED future cells are blocked at the arrival time.

    Approximated the way the env's opt-in reservation mode does -- a cell is blocked only while
    another agent is predicted to be standing in it within ST_WINDOW, rather than for all time.
    """
    g = base.copy()
    for j in range(n):
        if j == i:
            continue
        pj = paths[j]
        for dt in range(min(ST_WINDOW, len(pj))):
            g[pj[dt]] = np.inf
    g[goal[i]] = 1.0
    g[pos[i]] = 1.0
    p = pyastar2d.astar_path(g, pos[i], goal[i], allow_diagonal=False)
    return (int(p[1][0]), int(p[1][1])) if p is not None and len(p) > 1 else pos[i]


def pibt_step(grid, pos, goal, dcache, prio, occupied_now, face=None):
    """One PIBT timestep (Okumura et al., IJCAI 2019): priority inheritance with backtracking.

    Agents decide in descending priority. An agent takes the neighbouring cell that most reduces
    its distance to goal; if that cell holds a lower-priority agent which has not yet decided, that
    agent INHERITS the mover's priority and is required to vacate -- recursively. If it cannot, the
    mover BACKTRACKS and tries its next-best cell. The recursion is what distinguishes PIBT from
    plain prioritised planning: a blocked high-priority agent pushes others aside instead of
    waiting, which is why no agent waits forever on a graph where every adjacent pair lies on a
    cycle of length >= 3.

    NOTE on this layout: that graph condition does NOT hold here. One-cell lanes and in-rack
    rendezvous cells are dead ends, so PIBT's reachability guarantee lapses on exactly the cells
    where congestion happens. The arm is run anyway because it is the canonical fast MAPF method
    and the comparison is the point; the caveat belongs with the result.

    With `face` supplied (TURNS=1), candidates are ranked by distance-to-goal PLUS the cost of
    turning to face them, and a chosen cell that is not straight ahead is reached by spending this
    tick turning while HOLDING the current cell. An agent mid-turn therefore cannot vacate for a
    mover, so inheritance fails and the mover backtracks -- the real price of displacement.

    Returns (next_cells, next_headings); next_headings is None when `face` is None.
    """
    h, w = grid.shape
    n = len(pos)
    nxt = [None] * n
    nface = list(face) if face is not None else None
    reserved = {}

    def cands(i, forbid):
        y, x = pos[i]
        opts = [(y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1), (y, x)]
        opts = [c for c in opts
                if 0 <= c[0] < h and 0 <= c[1] < w and grid[c] and c != forbid]
        d = dcache[goal[i]]

        def cost(c):
            base = int(d[c]) if d[c] >= 0 else 10 ** 6
            if face is None or c == pos[i]:
                return base
            return base + turn_cost(face[i], heading(pos[i], c))
        return sorted(opts, key=cost)

    def decide(i, forbid):
        """Sets nxt[i]; returns True iff agent i VACATES its current cell this tick."""
        for c in cands(i, forbid):
            if c in reserved:                    # includes the mover's claim on a blocker's cell,
                continue                         # so a blocker keeps trying its worse options
            if c == pos[i]:                      # staying put: decided, but not a vacate
                nxt[i] = pos[i]
                reserved[pos[i]] = i
                return False
            if face is not None and face[i] != heading(pos[i], c):
                # must turn first: spend the tick rotating one notch and hold the cell
                nface[i] = turn_toward(face[i], heading(pos[i], c))
                nxt[i] = pos[i]
                reserved.setdefault(pos[i], i)
                return False
            reserved[c] = i
            nxt[i] = c
            j = occupied_now.get(c)
            if j is not None and j != i and nxt[j] is None:
                # c is held by an undecided agent: it inherits priority and must vacate
                if not decide(j, pos[i]):
                    del reserved[c]
                    nxt[i] = None
                    continue
            return True
        nxt[i] = pos[i]
        reserved.setdefault(pos[i], i)
        return False

    for i in sorted(range(n), key=lambda i: -prio[i]):
        if nxt[i] is None:
            decide(i, None)
    return nxt, nface


def run(grid, inst, arm, cap, dirs0):
    base = np.where(grid, 1.0, np.inf).astype(np.float32)
    n = len(inst)
    pos = [a[0] for a in inst]
    goal = [a[1] for a in inst]
    face = list(dirs0) if TURNS else None
    arrive = [None] * n
    stops = 0
    # PIBT priority: steps spent not yet at goal, so a starved agent outranks everyone. The unique
    # index breaks ties, which is what keeps the ordering stable within a step.
    prio = [i / float(n) for i in range(n)]
    for t in range(1, cap + 1):
        if arm == "pibt":
            for i in range(n):
                prio[i] = 0.0 if pos[i] == goal[i] else prio[i] + 1.0
            occ = {c: i for i, c in enumerate(pos)}
            want, nface = pibt_step(grid, pos, goal, DCACHE, prio, occ, face)
            pos = want
            if nface is not None:
                face = nface
            for i in range(n):
                if pos[i] == goal[i] and arrive[i] is None:
                    arrive[i] = t
            if all(a is not None for a in arrive):
                break
            continue
        if arm == "spacetime":
            # each agent publishes its intended path, then everyone plans against those
            paths = []
            for i in range(n):
                g = base.copy()
                g[goal[i]] = 1.0
                p = pyastar2d.astar_path(g, pos[i], goal[i], allow_diagonal=False)
                paths.append([(int(c[0]), int(c[1])) for c in p] if p is not None else [pos[i]])
        want = list(pos)
        for i in range(n):
            if pos[i] == goal[i]:
                if arrive[i] is None:
                    arrive[i] = t - 1
                continue
            want[i] = (step_spacetime(base, pos, goal, i, n, paths, t) if arm == "spacetime"
                       else step_snapshot(base, pos, goal, i, n))
        if TURNS:
            # a committed cell that is not straight ahead costs this tick as a turn, cell held
            for i in range(n):
                if want[i] == pos[i]:
                    continue
                h_ = heading(pos[i], want[i])
                if face[i] != h_:
                    face[i] = turn_toward(face[i], h_)
                    want[i] = pos[i]
        stuck = True
        while stuck:
            stuck = False
            owner = {}
            for i in sorted(range(n), key=lambda i: (want[i] != pos[i], i)):
                if want[i] not in owner:
                    owner[want[i]] = i
                elif want[i] != pos[i]:
                    want[i] = pos[i]
                    stops += 1
                    stuck = True
            for i in range(n):
                for j in range(i + 1, n):
                    if want[i] == pos[j] and want[j] == pos[i] and want[i] != pos[i]:
                        want[j] = pos[j]
                        stops += 1
                        stuck = True
        pos = want
        for i in range(n):
            if pos[i] == goal[i] and arrive[i] is None:
                arrive[i] = t
        if all(a is not None for a in arrive):
            break
    if not all(a is not None for a in arrive):
        return False, None, None, stops
    return True, max(arrive), sum(arrive), stops


DCACHE = {}
TCACHE = {}


def main():
    grid, env = shipped_grid()
    h, w = grid.shape
    free = int(grid.sum())
    print("shipped map %dx%d, %d traversable cells (%d pod cells); turn costs %s"
          % (h, w, free, h * w - free, "ON" if TURNS else "OFF"), flush=True)
    rows = []
    for k in KS:
        rng = np.random.RandomState(20261010)
        drng = np.random.RandomState(31337)        # headings only; see make_instance
        insts = []
        for _ in range(NINST):
            inst, lbs, dirs = make_instance(grid, k, rng, DCACHE, TCACHE, drng)
            if inst:
                insts.append((inst, lbs, dirs))
        for arm in ARMS:
            res = [run(grid, inst, arm, CAP, dirs) for inst, _, dirs in insts]
            good = [(r, lbs) for r, (_, lbs, _) in zip(res, insts) if r[0]]
            row = dict(k=k, density=round(100.0 * k / free, 2), arm=arm, turns=int(TURNS),
                       instances=len(res),
                       success=round(sum(1 for r in res if r[0]) / len(res), 4),
                       makespan_ratio=(round(sum(r[1] / max(lbs) for r, lbs in good) / len(good), 4)
                                       if good else ""),
                       soc_ratio=(round(sum(r[2] / sum(lbs) for r, lbs in good) / len(good), 4)
                                  if good else ""),
                       stops=sum(r[3] for r in res))
            rows.append(row)
            print("k=%-3d (%4.1f%% density)  %-10s success %5.1f%%  makespan %sx  SOC %sx  stops %d"
                  % (k, row["density"], arm, 100 * row["success"], row["makespan_ratio"],
                     row["soc_ratio"], row["stops"]), flush=True)
    with io.open(OUT, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    print("\nwrote", OUT)
    print("Environment identical across arms: same map, same obstacles, same start/goal instances,")
    print("same initial headings. Only the routing method differs.")


if __name__ == "__main__":
    main()
