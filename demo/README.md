# Try the method

Runs one warehouse day twice, once under the simulator's built-in dispatcher (FIFO) and once under our
method, with identical orders and hazards, and prints the comparison.

**Windows, nothing to install:** download [`try_method.exe`](try_method.exe) and double-click it. It asks
three questions and takes under a minute per day. It is unsigned, so Windows may show a SmartScreen
warning; to avoid that, run the same program from source:

```sh
.venv/Scripts/python.exe demo/try_method.py                                  # asks what to run
.venv/Scripts/python.exe demo/try_method.py --day 93 --floor janitor --orders live
.venv/Scripts/python.exe demo/try_method.py --day 80 --all-methods           # adds Rush and the untuned planner
```

| option | values |
|---|---|
| `--floor` | `clean`, `spills` (clear on a timer), `janitor` (a simulated human mops them) |
| `--orders` | `wave` (all known at the start), `live` (arrive during the day) |
| `--day` | 1-144, random if omitted |
| `--warehouse` | `large-8-6` by default; also e.g. `large-12-8`, `extralarge-16-9` |

It calls the same function as the published benchmark (`scripts/exp_m5_bench.py`) and reports whether the
day matches the published data. Single days vary, and our method does lose some of them; the 144-day
average is printed underneath.

`build_exe.bat` rebuilds the `.exe`. Rebuild it after any change to `wwm_sim/` or the benchmark tables.
