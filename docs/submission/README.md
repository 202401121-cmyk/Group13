# ShopSense submission documents

This folder holds every document ShopSense submits, written in LaTeX, and the shared set-up they all use: one style,
one build command and three checks. It was set up by DOC-00 (Palak Patel, 3 Dec 2026). Each document describes the
code at tag `sprint-6` (commit `8cb6d25`, `main` after PR #214) unless it says otherwise.

## 1. Folder layout

| Folder | What it holds | Owner (prompt pack) |
|---|---|---|
| `common/` | `shopsense.sty` (the style and macros), `glossary.tex`, `references.bib`, `sources/` (team files, verbatim) | DOC-00, Palak |
| `tools/` | `build.py`, `check_all.py`, `check_names.py`, `banned_words.py`, `gen_helpers.py`, `stories.py`, generators, tests, spelling files, the pinned Mermaid CLI | DOC-00, Palak; each document adds its own generators |
| `template/` | The smallest document that uses every shared part. Copy it to start a document | DOC-00, Palak |
| `01-requirements/` | Requirements specification | Jenish |
| `02-sprints/` | Sprint details, one chapter per sprint (`sprint-1.tex` to `sprint-6.tex`; `body.tex` inputs them in order with `\docinput`) | Manu, Vaishvi, Jenish, Harshkumar, Yashkumar, Rushiraj |
| `03-system-design/` | System design | Pal |
| `04-object-design/` | Object design | Jhanvi |
| `05-design/` | Design document: UML diagrams | Vaishvi |
| `06-unit-testing/` | Unit testing (white box) | Palak |
| `07-system-testing/` | System testing (black box and acceptance) | Manu |
| `08-gui-testing/` | GUI testing | Yashkumar |
| `09-mutation-testing/` | Mutation testing | Palak |
| `10-nfr-testing/` | Non-functional testing | Harshkumar |
| `11-not-completed/` | Requirements not completed | Om |
| `12-ui-ux/` | UI/UX design and wireframes | Yashkumar |
| `13-ml/` | Machine learning: evaluation report, model cards, data sheet | Rushiraj |
| `14-guide/` | Installation and user guide, and the source code package | Pal |
| `15-final-report/` | Final report, and the combined PDF of every document | Om |
| `build/` | Output only (git-ignored): a copy of each built PDF, `<folder>.pdf` | - |

DOC-00 itself is `common/`, `tools/` and `template/`; it has no `00-setup/` folder of its own.

The documents describe the code at `sprint-6` (commit `8cb6d25`). Code has moved on since, so the Docs workflow puts
everything outside this folder back to that commit before it runs the tools. Do the same before you rebuild locally.
The finished PDFs are in [`../final-submission/`](../final-submission/).

### One document's folder

```text
NN-name/
  main.tex                  thin wrapper: \documentclass, \usepackage{shopsense}, \setdoc{NN-name}, the title page,
                            contents, lists of figures and tables, \input{body}, glossary, references
  body.tex                  ALL the content, ending with \sourcessection and the Sources list
  generators.txt            the generators build.py runs, one per line (a script in tools/, then its arguments)
  generated/                .tex files the generators write: COMMITTED, so the PDF rebuilds without network
  diagrams/x.mmd            Mermaid sources; build.py draws diagrams/x.pdf beside each one (git-ignored)
  diagrams/names.txt        optional: code names the diagrams use, one per line
  source/                   saved evidence that is not in the repository, e.g. `gh run view` output
  glossary-additions.tex    optional: terms the shared glossary lacks (section 7)
  build/                    Tectonic's output (git-ignored)
```

`main.tex` stays thin so that DOC-15 can put every `body.tex` into one combined PDF. Anything a body needs from its
own folder goes through `\docinput{generated/x}` (for `\input`) or `\docfile{path}` (for any other path), never a
bare relative path: in the combined build the body is read from another folder.

## 2. Tools and versions

Each version was checked on its registry on 3 Dec 2026 and pinned.

| Tool | Version | Published | Where it is pinned | Checked on |
|---|---|---|---|---|
| Tectonic (LaTeX engine, XeTeX based) | 0.17.0 | 27 Jul 2026 (GitHub release `tectonic@0.17.0`) | `.github/workflows/docs.yml` (`TECTONIC_VERSION`, `TECTONIC_SHA256`) | GitHub releases API |
| Mermaid CLI, `@mermaid-js/mermaid-cli` | 12.2.0 (npm `latest`) | 2 Nov 2026 | `tools/mermaid/package.json` and `package-lock.json` (it brings Mermaid 12.4.1 and Puppeteer 25.19.0) | npm registry |
| codespell | 2.4.3 | 15 Jul 2026 | `tools/requirements.txt` | PyPI |
| PyYAML, pytest, pytest-cov, coverage | 6.0.4, 9.2.0, 7.1.0, 7.18.0 | | `tools/requirements.txt` | PyPI |
| ruff, mypy | 0.17.2, 2.4.0 (the backend's pins) | | `tools/requirements.txt` | `backend/pyproject.toml` |
| Python, Node | 3.11, 24 | | as the rest of CI | |

Tectonic's release files and their SHA-256 sums (from the GitHub release):

- Windows: `tectonic-0.17.0-x86_64-pc-windows-msvc.zip`, `f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f`
- Linux (CI): `tectonic-0.17.0-x86_64-unknown-linux-musl.tar.gz`, `8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7`

Tectonic downloads the TeX files it needs from its default bundle on first use and caches them. That bundle's LaTeX
is dated 2021-11-15 (LaTeX3 2022-02-24), so the style uses nothing newer. Tectonic runs BibTeX itself, but never
`makeindex`, so the glossary is sorted by TeX (`glossaries` with `\makenoidxglossaries`).

Fonts, all free and all in Tectonic's bundle, loaded by file name so every machine uses the same files:
Libertinus Serif for text (it has the rupee sign), Libertinus Sans for headings, DejaVu Sans Mono for code.

## 3. Setting up

Windows (Git Bash or cmd), from the repository root:

```bash
# Python tools, in a Python 3.11 virtual environment
python -m venv C:\mtv\docsvenv
C:\mtv\docsvenv\Scripts\python -m pip install -r docs/submission/tools/requirements.txt
# Mermaid CLI (it downloads a headless browser the first time)
cd docs/submission/tools/mermaid && npm ci
# Tectonic: unzip the Windows release file above (check its SHA-256) into C:\mtv\tools\tectonic\
```

Then tell the build where Tectonic and Node are, if they are not on `PATH`:

```bat
set TECTONIC=C:\mtv\tools\tectonic\tectonic.exe
set NODE_DIR=C:\mtv\node24
set PYTHONUTF8=1
```

Linux: the same, with the Linux release file of Tectonic (CI does exactly this).

On Windows, run Node tools from a path with an upper-case drive letter (`C:\...`); `build.py` runs the Mermaid CLI
through its `.cmd` shim with `cmd /d /c`.

## 4. Building

From the repository root:

```bash
python docs/submission/tools/build.py 01-requirements   # one document
python docs/submission/tools/build.py --all             # every folder with a main.tex
python docs/submission/tools/build.py --list            # what it can build
python docs/submission/tools/check_all.py 01-requirements                    # build + the three checks
python docs/submission/tools/check_all.py 13-ml --commit sprint-6             # --commit: the tag names are checked at
```

For each document, `build.py`:

1. runs the generators in `generators.txt` (from the repository root);
2. draws every `.mmd` under the folder to a PDF beside it (only when the PDF is missing or older);
3. builds `main.tex` with Tectonic into `<folder>/build/`, with `common/` on its search path, and copies the PDF to
   `docs/submission/build/<folder>.pdf`;
4. fails on any LaTeX error, undefined reference or citation, label defined twice, or overfull box over 5pt.

Flags: `--no-generators`, `--no-mermaid`, `--no-tex`, `--force` (draw every diagram again), `--pdf-name X.pdf` (also
copy the PDF to `docs/submission/X.pdf`).

`check_all.py` prints a summary with PASS or FAIL for build, check_names, banned_words and spelling, and the page
count. Every document runs it before its commit.

**Combined PDF (DOC-15).** A master `main.tex` uses `\documentclass[11pt,a4paper]{report}` and
`\usepackage[combined]{shopsense}`, and includes each document with `\includedoc{01-requirements}{Requirements
specification}`. That makes the document a chapter, points `\docroot` at its folder, and inputs its `body.tex`. Its
Sources section becomes a normal section. `build.py 15-final-report` first runs the generators and draws the diagrams
of every included document, then builds the master; `--pdf-name ShopSense_Final_Submission.pdf` names the output.
Each document's `glossary-additions.tex`, if any, must also be input in the master's preamble.

**Time.** The first build with an empty Tectonic cache downloads about 45 MB of TeX files one by one: the template
took 374 seconds on 3 Dec 2026 (Windows laptop, Tectonic 0.17.0, default bundle v33). Later builds of the template
take 5 to 7 seconds. The first Mermaid drawing also starts the headless browser, which takes some seconds more.

## 5. Adding a generated table or value

Every number in a document comes from a generator, never typed by hand (COMMON RULES 1).

1. Write `tools/gen_NN_<what>.py` (NN is your document's number). Read the source with `gen_helpers.read_data` or
   `stories.load()`, and write with `gen_helpers.write_table(...)` (a booktabs table; its caption ends with
   "Source: path") or `gen_helpers.write_values(...)` (numbers for sentences). Format numbers, percentages and dates
   with `format_number`, `format_percent`, `format_date`; text is escaped for you, and `Raw(...)` passes LaTeX
   through. `tools/gen_00_template.py` is the example.
2. Name each table label and value with your number first: `01:tab:fr-epic-1`, `01-fr-count`.
3. Add the script to your `generators.txt`.
4. In `body.tex`: `\docinput{generated/fr-epic-1}` for a table, and `\docinput{generated/values}` once, then
   `\val{01-fr-count}` in a sentence. An unknown value name stops the build.
5. Write `tools/tests/test_gen_NN_<what>.py`: 100% of lines and branches
   (`cd docs/submission/tools && python -m pytest`, which also gates the whole folder at 100%).
6. Commit the generated `.tex` files. CI fails when they differ from what the generators write.

Evidence that is not in the repository (for example `gh run view` output) is saved under your folder's `source/`
and read from there.

## 6. Adding a diagram

1. Write `diagrams/<name>.mmd` (Mermaid). Draw only what exists in the code at the commit the document describes.
2. List every code name it shows: `%% names: backend/app/pipeline.py LLMClient build_rubric` lines in the file, or
   `diagrams/names.txt`.
3. In `body.tex`: `\mermaidfigure[0.8\linewidth]{diagrams/<name>}{What it shows.}{NN:fig:<name>}` and refer to it
   with `Figure~\ref{NN:fig:<name>}`. The caption ends with the `.mmd` path by itself.
4. Never commit the rendered PDF: `build.py` draws it. `tools/mermaid/mermaid-config.json` sets the theme for all.

## 7. Macros and conventions

| Write | For |
|---|---|
| `\shopsense` | ShopSense |
| `\req{FR-01}`, `\usecase{UC-01}`, `\story{US-01}`, `\decision{D-01}`, `\tc{TC-001}` | IDs, in one style |
| `\src{backend/app/pipeline.py}` | a path in the repository (breaks across lines) |
| `\code{build_rubric}` | a code name: module, class, function, route, field. `check_names.py` checks each one |
| `\notmeasured{reason}` | anything not measured, always with the reason |
| `\val{NN-name}` | a generated value |
| `\rupee{}80,000` | the rupee sign |
| `\qty{5}{\second}`, `\num{12345}` | numbers with units (siunitx; British digit grouping) |
| `\gls{llm}` | a glossary term: spelled out at first use, listed in the glossary |
| `\cite{peeters2024wdcproducts}` | an external source from `common/references.bib` |
| `\begin{ssnote}[Title] ... \end{ssnote}` | a callout box |
| `\begin{lstlisting}[language=Python] ... \end{lstlisting}` | code, in the shared listing style |
| `\sstitlepage{title}{version}{date}{commit}{author}` | the title page; it also sets the page header |
| `\sourcessection` + `\begin{sourcelist}` | the Sources appendix (a plain section in the combined PDF) |

- **Labels** start with your document's number: `\label{01:sec:intro}`, so they stay unique in the combined PDF.
- **Commit:** state it on the title page as "tag sprint-6 (commit 8cb6d25)". A file about an earlier sprint names
  its own commit for the names check with a line `% names-commit: sprint-3` (`%% names-commit:` in a `.mmd`,
  `# names-commit:` in a `names.txt`).
- **Glossary:** use the shared keys in `common/glossary.tex`. A missing term goes in your folder's
  `glossary-additions.tex` (keys starting with your number, e.g. `01-stakeholder`), input in your `main.tex`
  preamble after `\usepackage{shopsense}`; report it to Palak for the shared glossary. Never edit `common/`.
- **Stories:** `tools/stories.py` loads `backlog/stories.yaml` once: `stories.load()` (or `load("sprint-3")` for a
  tag) gives every story's ID, title, requirement links, EPIC, priority, points, sprint, tier, criteria and front.
  `stories.yaml` has no owner or status field, so `owner` and `status` (and `evidence`) come from the status table in
  section 5 of `docs/reviews/sprint-6-check.md`, the Sprint 6 release check. EPIC names come from the header of
  `stories.yaml`.
- **Team sources:** `common/sources/team-roles.md` (roles) and `common/sources/decision-register.md` (D-01 to D-112)
  are the team's exports of 3 Dec 2026, copied verbatim. Do not edit them; cite them as sources.

## 8. The checks

| Check | Command (from the repository root) | Fails on |
|---|---|---|
| Code names | `python docs/submission/tools/check_names.py docs/submission/NN-name [--commit sprint-6]` | a `\code{}` name, `%% names:` entry or `names.txt` line not found in the code at the commit; a `\story{}` not in `stories.yaml` there; a `\decision{}` not in the register or the code. File and line of every miss |
| Banned words | `python docs/submission/tools/banned_words.py docs/submission/NN-name` | an AI tool's, coding assistant's or chat model's name (D-10; the list is `tools/banned_words.txt`, kept as hashes); an email address; a URL with a password; a string shaped like a key |
| Spelling | `python -m codespell_lib --config docs/submission/tools/codespell.cfg docs/submission/NN-name` | a known misspelling, or an American spelling from `tools/spelling-us-to-gb.txt` |

- The app's own AI services (Groq, Gemini, Mistral, OpenRouter, Cerebras) and their model ids pass the banned-words
  check. A false positive of the address or key checks goes, as the exact matched string, in
  `tools/banned_allow.txt` with its reason, or the line ends with a comment holding `banned-words: allow`. Neither
  ever lets a banned name through.
- Spelling: a real word codespell flags goes in `tools/spelling-words.txt` (lower case). Code names, paths, labels
  and LaTeX commands are not spell-checked. A proper name with American spelling can carry `codespell:ignore <word>`
  in a comment on its line.

## 9. CI

`.github/workflows/docs.yml` runs when `docs/submission/` (or the workflow) changes: it installs the pinned tools,
runs ruff, mypy and the tools' tests (100% of lines and branches), builds every document, checks that the committed
generated files are up to date, runs the three checks over `docs/submission/`, and uploads the PDFs as the
`submission-pdfs` artifact. It recreates the local tag `sprint-6` at `8cb6d25` when the clone lacks it.

## 10. The COMMON RULES, in short

1. **Accuracy.** Never invent a fact, number, name, date, ID or result. Numbers come from generators; every table and
   figure caption names its source path; every code name passes `check_names.py`; anything not measured is
   `\notmeasured{reason}`; where sources disagree, say so and name both.
2. **Completeness.** Cover every item in scope; end with a "Coverage of this document" table.
3. **Readability.** Plain English (about Grade 8), British spelling, short sentences; each section opens with one
   sentence saying what it covers; acronyms spelled out at first use and in the glossary; IDs as FR-01, NFR-01,
   DR-01, UC-01, US-01, TC-001, D-01; story text quoted verbatim from `backlog/stories.yaml`.
4. **LaTeX.** This style, these macros, glossary and bibliography; a title page (ShopSense, IT314 Group 13, title,
   version, date, commit, author), contents, lists of figures and tables, numbered sections, a Sources appendix,
   page numbers; zero errors, zero undefined references, no overfull box over 5pt.
5. **Diagrams.** Mermaid `.mmd` beside the `.tex`, drawn to PDF by the build, captioned, numbered, referenced; only
   what exists in the code.
6. **No AI tool named** as an author, helper or tool of the work (D-10). No secrets, keys, database URLs, email
   addresses or personal data. No Reddit or YouTube comment text (D-53, D-70).
7. **Checks before the commit:** `check_all.py` (build, names, banned words, spelling) and the generators' tests at
   100%. Report the page count.
8. **Work.** Change nothing outside your own folder and your own generators and tests in `tools/`. One commit as the
   owner, message starting `docs: `.
