"""Writes source/ci-sprint-6.json: the CI and Merge e2e runs on commit 8cb6d25, from `gh run view` JSON and logs."""
import json, re, sys
from pathlib import Path

W = Path("C:/mtv/docwork/14-guide")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# (job, pattern) for the summary lines kept from each job's log.
WANT = [
    ("frontend", r"Test Files\s+\d+ passed"), ("frontend", r"Tests\s+\d+ passed"),
    ("backend", r"Success: no issues found in 265 source files"),
    ("backend: citation service", r"Success: no issues found in 3 source files"), ("backend", r"Required test coverage of 100"),
    ("backend", r"Coverage gates passed"), ("backend: citation service", r"Required test coverage of 90"),
    ("ml", r"\d+ passed, \d+ skipped in"), ("ml", r"Required test coverage of 100%"),
    ("merge-e2e", r"^\s*\d+ passed \("),
]
lines = []
for f in ("ci-log.txt", "e2e-log.txt"):
    for raw in (W / f).read_text(encoding="utf-8", errors="replace").splitlines():
        parts = raw.split("\t")
        if len(parts) < 3:
            continue
        job, text = parts[0], ANSI.sub("", parts[2]).split("Z ", 1)[-1].strip()
        for j, pat in WANT:
            if j.split(":")[0] == job and re.search(pat, text):
                lines.append({"job": j, "line": text})
runs = []
for rid in (46985233791, 46985233743):
    d = json.loads((W / f"run-{rid}.json").read_text(encoding="utf-8"))
    runs.append({
        "workflow": d["workflowName"], "run_id": d["databaseId"], "event": d["event"], "head_sha": d["headSha"],
        "conclusion": d["conclusion"], "created_at": d["createdAt"],
        "jobs": [{"name": j["name"], "conclusion": j["conclusion"], "started_at": j["startedAt"],
                  "completed_at": j["completedAt"],
                  "steps": [{"name": s["name"], "conclusion": s["conclusion"]} for s in j["steps"]]}
                 for j in d["jobs"]],
    })
out = {"repo": "202401121-cmyk/Group13", "how": "gh run view <id> --json ... and gh run view <id> --log, 3 Dec 2026",
       "runs": runs, "summary_lines": lines}
Path(sys.argv[1]).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
print(len(lines), "lines")
