# Mutation testing (S6-6): how to run it locally

What it covers, and the scores, are in [mutation-report.md](mutation-report.md). The nightly workflow runs the same
commands. The tools' versions are pinned in `backend/pyproject.toml` (mutmut 3.9.0) and `frontend/package.json`
(Stryker 10.1.1).

```bash
# Backend, from backend/ (config: [tool.mutmut] in pyproject.toml)
pip install -e ".[dev]"
rm -rf mutants                   # a fresh run: mutmut keeps earlier results for code that hasn't changed
mutmut run                       # on Windows it starts a process a mutant (slower); --max-children N sets how many
mutmut results                   # the survivors
mutmut show <mutant name>        # one mutant's change

# Frontend, from frontend/ (config: stryker.config.json)
npm ci
npx stryker run                  # results in frontend/reports/mutation/
git status src/                  # it mutates the files in place: after a stopped run, check that none is left changed

# The report, from backend/, after both
python -m scripts.mutation_report --mutmut-seconds <s> --stryker-seconds <s>
python -m scripts.mutation_report --first-run      # only to start a new baseline of survivors
```
