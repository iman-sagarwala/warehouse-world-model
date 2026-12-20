# Try the method

A window with two copies of the same warehouse day: the simulator's built-in dispatcher (FIFO) on the left,
our method on the right. As each one decides, it explains itself in a running commentary, and the options it
compared are charted underneath.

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

**Where the explanations come from.** `recorder.py` listens to the run and fills in sentence templates with
the numbers the method used at that moment: path lengths, the value earned in each imagined future, battery
levels. No language model writes them, and listening does not change the result.

It runs the same code as the published benchmark (`scripts/exp_m5_bench.py`), so a day
here gives the published result for that day. Single days vary, and our method does lose some of them; the
144-day average is shown at the end.

`build_exe.bat` rebuilds the `.exe`. Rebuild it after any change to `wwm_sim/` or the benchmark tables.
