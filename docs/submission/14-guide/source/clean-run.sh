#!/bin/bash
# DOC-14: every install and test step that needs no secret and no live call, on a clean clone of tag sprint-6.
set -u
W=/c/mtv/docwork/14-guide
R=$W/run
C=$W/clean
PY311=${PY311:-python3.11}  # the run used a CPython 3.11.15 installed with uv; set PY311 to your 3.11
export PYTHONUTF8=1
export PATH=/c/mtv/node24:$PATH
: > $R/steps.tsv
step() {  # step <name> <documented command> <dir> <cmd...>
  local name=$1 shown=$2 dir=$3; shift 3
  local start end rc
  start=$(date +%s)
  (cd "$dir" && "$@") > "$R/$name.log" 2>&1
  rc=$?
  end=$(date +%s)
  printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$shown" "$rc" "$((end-start))" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
}
rm -rf "$C"
step clone "git clone https://github.com/202401121-cmyk/Group13.git" "$W" git -c core.autocrlf=false clone -q https://github.com/202401121-cmyk/Group13.git clean
step checkout "git checkout sprint-6" "$C" git -c advice.detachedHead=false checkout -q sprint-6
git -C "$C" rev-parse HEAD > $R/head.txt
git -C "$C" status --porcelain > $R/status-after-clone.txt
step venv "python -m venv .venv" "$C/backend" "$PY311" -m venv .venv
VPY=$C/backend/.venv/Scripts/python.exe
step py-version "python --version" "$C/backend" "$VPY" --version
step pip-install 'pip install -e ".[dev]"' "$C/backend" "$VPY" -m pip install -q -e ".[dev]"
step ruff-check "ruff check ." "$C/backend" "$VPY" -m ruff check .
step ruff-format "ruff format --check ." "$C/backend" "$VPY" -m ruff format --check .
step mypy "mypy app evals scripts" "$C/backend" "$VPY" -m mypy app evals scripts
step pytest-fast "pytest" "$C/backend" "$VPY" -m pytest -p no:cacheprovider --junitxml="$R/pytest-fast.xml"
step contracts "python -m scripts.export_contracts && git diff --exit-code -- ../shared/contracts" "$C/backend" bash -c "'$VPY' -m scripts.export_contracts && git diff --exit-code -- ../shared/contracts"
# The API, started with no .env: health must say the database is off.
(cd "$C/backend" && "$VPY" -m uvicorn app.main:app --port 8765 > "$R/uvicorn.log" 2>&1) &
UPID=$!
ok=1
for i in $(seq 1 60); do
  if curl -s -m 2 http://127.0.0.1:8765/api/health > "$R/health.json" 2>/dev/null && [ -s "$R/health.json" ]; then ok=0; break; fi
  sleep 1
done
printf '%s\t%s\t%s\t%s\t%s\n' "api-health" "uvicorn app.main:app --port 8000, then GET /api/health" "$ok" "$i" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
WP=$(cat /proc/$UPID/winpid 2>/dev/null); [ -n "$WP" ] && taskkill //PID "$WP" //T //F > /dev/null 2>&1; kill $UPID 2>/dev/null
# Frontend, through cmd with an upper-case drive letter (Windows: vitest and the build need it).
step npm-ci "npm ci" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd ci"
step npm-lint "npm run lint" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run lint"
step npm-typecheck "npm run typecheck" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run typecheck"
step npm-test "npm test" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd test"
# The frontend in mock mode (no .env.local): the home page must answer.
(cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run dev -- --port 3456 --strictPort" > "$R/vite-dev.log" 2>&1) &
FPID=$!
ok=1
for i in $(seq 1 120); do
  code=$(curl -s -m 5 -o "$R/home.html" -w '%{http_code}' http://localhost:3456/ 2>/dev/null)
  if [ "$code" = "200" ]; then ok=0; break; fi
  sleep 1
done
printf '%s\t%s\t%s\t%s\t%s\n' "mock-home" "npm run dev, then open http://localhost:3000" "$ok" "$i" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
WP=$(cat /proc/$FPID/winpid 2>/dev/null); [ -n "$WP" ] && taskkill //PID "$WP" //T //F > /dev/null 2>&1; kill $FPID 2>/dev/null
# The set-up check (no .env, so no keys and no database).
step doctor "python scripts/doctor.py" "$C" "$VPY" scripts/doctor.py
git -C "$C" status --porcelain > $R/status-after-run.txt
echo DONE >> $R/steps.tsv.done
