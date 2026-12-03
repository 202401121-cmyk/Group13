#!/bin/bash
# DOC-14, second part: the remaining test layers and the local database on the same clean clone (no .env, no keys).
set -u
W=/c/mtv/docwork/14-guide
R=$W/run
C=$W/clean
export PYTHONUTF8=1
export PATH=/c/mtv/node24:$PATH
export HF_HUB_DISABLE_TELEMETRY=1
VPY=$C/backend/.venv/Scripts/python.exe
step() {
  local name=$1 shown=$2 dir=$3; shift 3
  local start end rc
  start=$(date +%s)
  (cd "$dir" && "$@") > "$R/$name.log" 2>&1
  rc=$?
  end=$(date +%s)
  printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$shown" "$rc" "$((end-start))" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
  echo "$name rc=$rc $((end-start))s"
}
step pytest-slow "pytest -m slow" "$C/backend" "$VPY" -m pytest -p no:cacheprovider -m slow --junitxml="$R/pytest-slow.xml"
step pytest-timing 'pytest -q -m "timing and not live"' "$C/backend" "$VPY" -m pytest -p no:cacheprovider -q -m "timing and not live" --junitxml="$R/pytest-timing.xml"
step parity "python -m scripts.export_parity_cases && git diff --exit-code -- ../frontend/src/test/fixtures/parity.json" "$C/backend" bash -c "'$VPY' -m scripts.export_parity_cases && git diff --exit-code -- ../frontend/src/test/fixtures/parity.json"
step gate "python -m evals.gate" "$C/backend" "$VPY" -m evals.gate
step thresholds "python -m evals.thresholds --check" "$C/backend" "$VPY" -m evals.thresholds --check
step ml-install 'pip install -e "backend[dev]" -r ml/requirements.txt' "$C" "$VPY" -m pip install -q -e "backend[dev]" -r ml/requirements.txt
step ml-tests "python -m pytest ml/tests -q" "$C" "$VPY" -m pytest -p no:cacheprovider ml/tests -q --junitxml="$R/ml-tests.xml"
step ml-labels "python ml/scripts/check_labels.py ml/labelling/pairs_template.csv ml/examples/pairs_labeller_a.csv ml/examples/pairs_labeller_b.csv" "$C" "$VPY" ml/scripts/check_labels.py ml/labelling/pairs_template.csv ml/examples/pairs_labeller_a.csv ml/examples/pairs_labeller_b.csv
step ml-kappa "python ml/scripts/kappa.py ml/examples/pairs_labeller_a.csv ml/examples/pairs_labeller_b.csv --min 0.8" "$C" "$VPY" ml/scripts/kappa.py ml/examples/pairs_labeller_a.csv ml/examples/pairs_labeller_b.csv --min 0.8
step nli-venv "python -m venv nli-venv" "$W" "$VPY" -m venv "$W/nli-venv"
NPY=$W/nli-venv/Scripts/python.exe
step nli-install "pip install -r requirements-dev.txt (in nli_service/)" "$C/nli_service" "$NPY" -m pip install -q -r requirements-dev.txt
step nli-tests "pytest -q --cov (in nli_service/)" "$C/nli_service" "$NPY" -m pytest -p no:cacheprovider -q --cov --cov-report=term-missing --junitxml="$R/nli-tests.xml"
step npm-build "npm run build" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run build"
step e2e "npm run test:e2e" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run test:e2e"
echo PART2-DONE
