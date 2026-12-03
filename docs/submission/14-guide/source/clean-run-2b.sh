#!/bin/bash
W=/c/mtv/docwork/14-guide
R=$W/run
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
step e2e-rerun "npm run test:e2e -- (the two failed tests) --project=chromium --workers=1" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run test:e2e -- e2e/quality/account.spec.ts:324 e2e/quality/first-frame.spec.ts:222 --project=chromium --workers=1"
step e2e-timing "npm run test:e2e -- --project=timing --no-deps" "$W" cmd //d //c "C:\mtv\docwork\14-guide\fe.cmd run test:e2e -- --project=timing --no-deps"
bash $W/clean-run-3.sh
