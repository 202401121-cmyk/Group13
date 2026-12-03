"""Turns the clean-clone run's logs (C:/mtv/docwork/14-guide/run) into the committed record source/clean-run.json."""
import json, re, sys
import xml.etree.ElementTree as E
from pathlib import Path

R = Path("C:/mtv/docwork/14-guide/run")
OUT = Path(sys.argv[1])
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def log(name: str) -> str:
    return ANSI.sub("", (R / f"{name}.log").read_text(encoding="utf-8", errors="replace"))


def last(name: str, pattern: str) -> str:
    hits = [l.strip() for l in log(name).splitlines() if re.search(pattern, l)]
    return hits[-1] if hits else ""


suite = E.parse(R / "pytest-fast.xml").getroot()
suite = suite if suite.tag == "testsuite" else suite[0]
tests, skipped = int(suite.get("tests")), int(suite.get("skipped"))
failures, errors = int(suite.get("failures")), int(suite.get("errors"))
npm_test = log("npm-test")
files = re.search(r"Test Files\s+(\d+) passed \((\d+)\)", npm_test)
vt = re.search(r"Tests\s+(\d+) passed \((\d+)\)", npm_test)
doctor = log("doctor").splitlines()
rows = [l for l in doctor if re.match(r"^\S.*\s(OK|WARN|FAIL)\s", l)]
counts = {s: sum(1 for l in rows if re.search(rf"\s{s}\s", l)) for s in ("OK", "WARN", "FAIL")}
title = re.search(r"<title>([^<]*)</title>", (R / "home.html").read_text(encoding="utf-8", errors="replace"))
results = {
    "clone": "cloned",
    "checkout": "HEAD is " + (R / "head.txt").read_text().strip()[:7],
    "venv": "made backend/.venv",
    "py-version": log("py-version").strip(),
    "pip-install": "installed",
    "ruff-check": last("ruff-check", r"checks passed"),
    "ruff-format": last("ruff-format", r"already formatted"),
    "mypy": last("mypy", r"^Success"),
    "pytest-fast": f"{tests - skipped} passed, {skipped} skipped, {failures} failed, {errors} errors",
    "contracts": "exported; git diff found no change",
    "api-health": (R / "health.json").read_text().strip(),
    "npm-ci": last("npm-ci", r"^added \d+ packages"),
    "npm-lint": "no problems",
    "npm-typecheck": "no errors",
    "npm-test": f"{files.group(1)} of {files.group(2)} test files and {vt.group(1)} of {vt.group(2)} tests passed",
    "mock-home": "HTTP 200, page title: " + title.group(1),
    "doctor": f"{counts['OK']} OK, {counts['WARN']} WARN, {counts['FAIL']} FAIL; " + doctor[-1].strip(),
}


def junit(name: str) -> dict[str, int]:
    s = E.parse(R / f"{name}.xml").getroot()
    s = s if s.tag == "testsuite" else s[0]
    n = {k: int(s.get(k)) for k in ("tests", "skipped", "failures", "errors")}
    return {"passed": n["tests"] - n["skipped"] - n["failures"] - n["errors"], "skipped": n["skipped"],
            "failed": n["failures"] + n["errors"]}


def counts_line(name: str) -> str:
    c = junit(name)
    return f"{c['passed']} passed, {c['skipped']} skipped, {c['failed']} failed"


def totals(name: str) -> str:
    hits = [l.strip() for l in log(name).splitlines() if re.match(r"^\s+\d+ (passed|failed|flaky|skipped|did not run)\b", l)]
    return ", ".join(re.sub(r"\s*\([\d.]+[ms]+\)$", "", h) for h in hits)


e2e_result, rerun_result, timing_result = totals("e2e"), totals("e2e-rerun"), totals("e2e-timing")
migrations = (R / "db-migrations-count.txt").read_text().strip()
health_db = (R / "health-db.json").read_text().strip()
layers = {}
for key, name in (("slow", "pytest-slow"), ("timing", "pytest-timing"), ("db", "pytest-db"),
                  ("ml-local", "ml-tests"), ("nli", "nli-tests")):
    for k, v in junit(name).items():
        layers[f"{key}-{k}"] = v
layers["e2e-result"] = e2e_result
layers["e2e-rerun-result"] = rerun_result
layers["e2e-timing-result"] = timing_result
layers["db-migrations"] = int(migrations)
layers["db-health"] = health_db
results.update({
    "pytest-slow": counts_line("pytest-slow"),
    "pytest-timing": counts_line("pytest-timing"),
    "parity": "exported; git diff found no change",
    "gate": last("gate", r"\S"),
    "thresholds": last("thresholds", r"\S"),
    "ml-install": "installed",
    "ml-tests": counts_line("ml-tests"),
    "ml-labels": last("ml-labels", r"\S"),
    "ml-kappa": last("ml-kappa", r"\S"),
    "nli-venv": "made a separate virtual environment",
    "nli-install": "installed",
    "nli-tests": counts_line("nli-tests"),
    "npm-build": last("npm-build", r"built in") or "built",
    "e2e": e2e_result,
    "e2e-rerun": rerun_result,
    "e2e-timing": timing_result,
    "db-start": "container started",
    "db-migrate": "failed: role anon does not exist (a plain database has no Supabase roles)",
    "db-health": "answered; this first response was not kept",
    "db-roles": "made the two roles",
    "db-migrate-2": f"ended without error; {migrations} migrations listed in the database",
    "db-health-2": health_db,
    "pytest-db": counts_line("pytest-db"),
    "exclusions": last("exclusions", r"\S"),
    "dev-script": "backend and frontend answered; health " + (R / "health-dev.json").read_text().strip(),
})
failed_results = {"parity": "failed", "e2e": e2e_result}
steps = []
for line in (R / "steps.tsv").read_text(encoding="utf-8").splitlines():
    name, shown, rc, secs, at = line.split("\t")
    result = results[name] if rc == "0" or name not in failed_results else failed_results[name]
    steps.append({"name": name, "command": re.sub(r"postgresql:[^\s\"']+", "<local database address>", shown), "exit_code": int(rc), "seconds": int(secs), "finished_utc": at,
                  "result": result})
record = {
    "what": "DOC-14: install and test steps on a clean clone of tag sprint-6, with no .env and no keys; the only database is a throwaway local one",
    "machine": "Windows 11 laptop, Git Bash; Python 3.11.15; Node " + next(l.split()[2] for l in rows if l.startswith("Node")),
    "commit": (R / "head.txt").read_text().strip(),
    "tracked_files_changed_after_run": len((R / "status-after-run.txt").read_text().splitlines()),
    "pytest": {"tests": tests, "passed": tests - skipped, "skipped": skipped, "failures": failures, "errors": errors,
               "seconds": float(suite.get("time"))},
    "doctor_rows": [re.sub(r"\s{2,}", " | ", l.strip()) for l in rows],
    "layers": layers,
    "steps": steps,
}
OUT.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print("wrote", OUT)
