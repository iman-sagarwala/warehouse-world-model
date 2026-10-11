#!/usr/bin/env bash
# The value/deadline decomposition ladder (2026-10-11): edd, greedyv, feas, valp, rushf.
# Writes into the SAME files as the Token Passing / Hungarian / ATC arms so every arm in the study
# is paired seed-for-seed on the corrected floor. See scripts/baselines_value.py for what each is.
set -u
cd "$(dirname "$0")/.."
PY=./.venv/Scripts/python.exe
R=results/mapd
L=results/mapd_logs
mkdir -p "$R" "$L"
export WWM_RETIRE_BAYS=1
S144=$(seq -s, 1 144)
A=edd,greedyv,feas,valp,rushf
log() { echo "[$(date '+%m-%d %H:%M')] $*" >> "$L/ladder.log"; }
step() {
  local name=$1; shift
  if grep -q "END   $name rc=0" "$L/ladder.log" 2>/dev/null; then log "SKIP  $name"; return; fi
  log "START $name"; "$@" > "$L/$name.log" 2>&1; log "END   $name rc=$?"
}
step ladder_clean   env BAYFLOOR=retired ARMS="$A" REGIMES=wave,stream M5SEEDS="$S144" \
      NPROC=8 OUT="$R/mapd_clean.csv"   "$PY" scripts/exp_m5_bench.py
step ladder_disturb env BAYFLOOR=retired DISTURB=1 ARMS="$A" REGIMES=wave,stream M5SEEDS="$S144" \
      NPROC=8 OUT="$R/mapd_disturb.csv" "$PY" scripts/exp_m5_bench.py
log "LADDER DONE"
