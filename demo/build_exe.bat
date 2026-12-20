@echo off
rem Builds demo\try_method.exe: one file that runs without Python installed.
cd /d "%~dp0.."
.venv\Scripts\python.exe -m pip install --quiet pyinstaller || exit /b 1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name try_method ^
  --distpath demo --workpath demo\build --specpath demo\build ^
  --paths "%CD%" --paths "%CD%\scripts" --paths "%CD%\demo" ^
  --hidden-import exp_m5_bench --hidden-import record_race --hidden-import m3_mpc ^
  --hidden-import window --hidden-import recorder --hidden-import sim_dashboard --hidden-import sim_priority --hidden-import congestion_policies ^
  --collect-submodules wwm_sim ^
  --add-data "%CD%\wwm_sim\planner\m3_battery.py;wwm_sim\planner" ^
  --add-data "%CD%\results\m5_bench.csv;results" ^
  --add-data "%CD%\results\m5_bench_disturb.csv;results" ^
  --add-data "%CD%\results\m5_bench_disturb_janitor.csv;results" ^
  --exclude-module torch --exclude-module pandas --exclude-module sklearn --exclude-module lightgbm ^
  --exclude-module scipy --exclude-module matplotlib --exclude-module PIL ^
  --exclude-module pytest --exclude-module IPython --exclude-module tarware ^
  demo\try_method.py || exit /b 1
echo Built demo\try_method.exe
