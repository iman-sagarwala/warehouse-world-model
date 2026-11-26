# Sandbox

The one interactive page for this project: explore the warehouse floor, race the fixed controller
against the self-tuning one on the same day, and read every measured number.

## Run it

```sh
.venv/Scripts/python.exe sandbox/server.py      # opens http://127.0.0.1:8734/  (or double-click launch.bat)
```

The page is rebuilt from disk on every load, and its Race tab runs fresh races through the local
server. To record one race from the command line and open the result:

```sh
.venv/Scripts/python.exe sandbox/run_race.py --config large-12-8 --seed 91
```

## Files

| file | role |
|---|---|
| `template.html` | the page source (committed) |
| `sim_data.json` | floor layouts + MPC campaign summary substituted into the page (committed) |
| `server.py` | local app; `build_html()` is the single build used by everything |
| `run_race.py` | one race from the command line, then rebuild + open |
| `launch.bat` | Windows double-click launcher for `server.py` |
| `races.json` | race library written by races (gitignored, regenerable) |
| `sandbox.html` | built page, for publishing as a standalone file (gitignored, regenerable) |

The simulator and controllers it runs are in [`../wwm_sim/`](../wwm_sim/).
