# Try the method

A window with two copies of the same warehouse day: the simulator's built-in dispatcher (FIFO) on the left,
our method on the right. At every decision each method lists its options (which robot goes to which shelf, and
which robots are already moving), scores them one at a time on a leaderboard, and names the one it picks:

```text
Robot 5 is free. Where should it go?
Already moving: Robot 1 delivering, Robots 2 8 charging, Robots 3 4 returning a shelf
Option 1: Robot 5 → 133, Robot 1 → 123. Earns 78.9
Option 2: Robot 5 → 123, Robot 1 → 133. Earns 78.9
Go with option 1: tied on value, best deadline and worth
```

Only the first robot's move is carried out. The other moves are what the planner imagines happening next, and
it plans again whenever another robot is free.

Both sides use the same floor, orders, deadlines, spills, robots and pickers, and the same display. The main differences:

| | built-in dispatcher (FIFO) | our method |
|---|---|---|
| starts from | the next order in line | the robot that is free |
| ranks by | which robot is closest | value earned in imagined futures |
| adjusts itself | never | every 50 steps, and says why it changed a setting |
| battery | never runs out (an advantage) | drains, so robots must charge |

Our method also sends pickers where they help most, while the built-in one gives each picker a fixed zone.

What each setting means is explained in the [sandbox](../sandbox/), under "How it works".

**Windows, nothing to install:** download [`try_method.exe`](try_method.exe) and double-click it. It is
unsigned, so Windows may show a SmartScreen warning; to avoid that, run the same program from source:

```sh
.venv/Scripts/python.exe demo/try_method.py                                        # opens the window
.venv/Scripts/python.exe demo/try_method.py --day 93 --floor janitor --orders live  # already set up
.venv/Scripts/python.exe demo/try_method.py --text --day 80 --all-methods          # a results table instead
```

Choose the floor, how orders arrive and a day, then press **Start**. **Next decision** steps through one
choice at a time; **Speed** runs from slow enough to read to a whole day in under a minute.

| option | values |
|---|---|
| `--floor` | `clean`, `spills` (clear on a timer), `janitor` (a simulated human mops them) |
| `--orders` | `wave` (all known at the start), `live` (arrive during the day) |
| `--day` | 1-144, random if omitted |
| `--warehouse` | `large-8-6` by default; also e.g. `large-12-8`, `extralarge-16-9` |
| `--text` | print a table (from source only); add `--all-methods` for Rush and the untuned planner |

**Where the explanations come from.** `recorder.py` listens to the run and fills in short templates with
what the method used at that moment: path lengths, the robot moves and value in each imagined future, battery
levels. No language model writes them, and listening does not change the result.

It runs the same code as the published benchmark (`scripts/exp_m5_bench.py`), so a day
here gives the published result for that day. Single days vary, and our method does lose some of them; the
144-day average is shown at the end.

`build_exe.bat` rebuilds the `.exe`. Rebuild it after any change to `wwm_sim/` or the benchmark tables.
