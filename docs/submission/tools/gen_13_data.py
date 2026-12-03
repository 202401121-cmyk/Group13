"""DOC-13: the data sheet. Every dataset the machine-learning components used or left out, with its licence, size,
who made its labels, what it was used for and why.

Reads ml/DATA.md (the public datasets' sizes and licences, the agreement run, the datasets left out), the label files
in ml/labelling/, the model and evaluation records that count each set, and the licence list inside the shipped
promotional model file (backend/config/promo_risk_model.json). Writes tables and values into
docs/submission/13-ml/generated/.

Run: python docs/submission/tools/gen_13_data.py [--out DIR]
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_13_util as u
import gen_helpers as gh

GENERATOR = "gen_13_data.py"
DATA = "ml/DATA.md"
LABEL_FILES = [
    "ml/labelling/agree-1.machine-a.csv",
    "ml/labelling/agree-1.machine-b.csv",
    "ml/labelling/solo-1.machine-a.csv",
    "ml/labelling/solo-2.machine-b.csv",
    "ml/labelling/solo-3.machine-a.csv",
    "ml/labelling/solo-4.machine-b.csv",
    "ml/labelling/solo-5.machine-a.csv",
]
LISTINGS = "ml/labelling/listings.csv"
REPLIES = "backend/tests/golden/interview/replies.json"
MATCHER = "ml/results/matcher_v1.json"
BASELINE = "ml/results/matching_baseline.json"
TRUST = "ml/results/trust_learned.json"
SIM = "backend/evals/results/interview-sim-smart.json"
TUNE = "backend/evals/results/interview-tune.json"
MEM_SIM = "backend/evals/results/memory-sim.json"
MEM_CHECK = "backend/evals/results/memory-model-check-avx2.json"
STABILITY = "backend/evals/results/us19-stability.json"
CITATION = "backend/evals/results/citation.json"
EVIDENCE = "backend/evals/results/citation-evidence.json"
EVIDENCE_2 = "backend/evals/results/citation-evidence-2.json"
PROMO = "ml/results/promo_risk.json"
PROMO_MODEL = "backend/config/promo_risk_model.json"
FINAL = "backend/evals/results/final_report.json"
UNCHECKED = "backend/evals/results/unchecked-tier.json"


def csv_rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def label_rows(files: dict[str, str]) -> list[list[object]]:
    """Each label file: who labelled it and its label mix."""
    rows: list[list[object]] = []
    for path, content in files.items():
        rows_in = csv_rows(content)
        mix = Counter(r["label"] for r in rows_in)
        labellers = ", ".join(sorted({r["labeller"] for r in rows_in}))
        rows.append(
            [
                gh.Raw(rf"\src{{{path.rsplit('/', 1)[1]}}}"),
                labellers,
                u.count(len(rows_in)),
                *(u.count(mix[k]) for k in ("same", "variant", "different", "unsure")),
            ]
        )
    return rows


def label_totals(files: dict[str, str]) -> tuple[int, int]:
    """Rows in all label files, and distinct pairs among them."""
    rows = [r for content in files.values() for r in csv_rows(content)]
    return len(rows), len({r["pair_id"] for r in rows})


def agreement_rows(data_md: str) -> list[list[object]]:
    return [list(r) for r in u.md_table(data_md, "| Date | Labellers | Pairs | Kappa")]


def public_cells(data_md: str) -> dict[str, list[str]]:
    """The public matching datasets' rows of DATA.md section 7, by name."""
    return {r[0]: r for r in u.md_table(data_md, "| Dataset | Publisher | Size | Licence")}


def promo_cells(data_md: str) -> dict[str, list[str]]:
    """The promotional data's rows of DATA.md section 10, by name."""
    return {r[0]: r for r in u.md_table(data_md, "| Dataset | Source (official) | Version")}


def model_licences(model: Any) -> dict[str, str]:
    """The licence the shipped model file names for each dataset it is made from, by the dataset's first word."""
    return {entry["dataset"].split(" ")[0]: entry["licence"] for entry in model["licences"]}


def dataset_rows(d: dict[str, Any]) -> list[list[object]]:
    """Every dataset used, in pipeline order of the components that use it."""
    pub = public_cells(d["data_md"])
    promo = promo_cells(d["data_md"])
    lic = model_licences(d["promo_model"])
    counts = d["matcher"]["data"]
    pairs = u.own_pairs(d["baseline"])
    rows_n, distinct = label_totals(d["labels"])
    sim = d["sim"]["summary"]["overall"]
    mem = d["mem_sim"]["settings"]
    cit = d["citation"]
    ev1, ev2 = d["evidence"], d["evidence_2"]
    pc = d["promo"]["splits"]["counts"]
    inputs = d["final"]["us51"]["inputs"]
    people = " and ".join(inputs["twenty"]["written_by"])
    wdc = pub["WDC Products"]
    abt = pub["Abt-Buy"]
    amz = pub["Amazon-Google Products"]
    ott = promo["Deceptive Opinion Spam Corpus"]
    pops = promo["POPS (Paraphrased OPinion Spam)"]
    wdc_tests = sum(1 for r in d["matcher"]["results"] if r["method"] == "matcher" and r["dataset"].startswith("wdc"))
    wdc_sets = len({r["subset"] for r in d["baseline"]["results"] if r["dataset"] == "wdc_products"})
    return [
        [
            "WDC Products",
            wdc[3],
            wdc[2],
            "The dataset's authors",
            f"Evaluation only: the fuzzy baseline's threshold choice (validation files) and {wdc_sets} test sets, "
            f"and the matcher's {wdc_tests} test sets; never trained on (D-54)",
            "US-15",
        ],
        [
            "Abt-Buy",
            u.first_match(u.LICENCE_RE, abt[3]),
            abt[2],
            "The dataset's authors",
            f"Matcher training ({u.count(counts['abt_buy']['train'])} pairs) and dev "
            f"({u.count(counts['abt_buy']['dev'])}); the fuzzy baseline's all-pairs test",
            "US-15",
        ],
        [
            "Amazon-Google",
            u.first_match(u.LICENCE_RE, amz[3]),
            amz[2],
            "The dataset's authors",
            f"Matcher training ({u.count(counts['amazon_google']['train'])} pairs) and dev "
            f"({u.count(counts['amazon_google']['dev'])}); the fuzzy baseline's all-pairs test",
            "US-15",
        ],
        [
            "Our own product pairs",
            "Our own labels; titles copied from public store and review pages (D-55)",
            f"{u.count(len(csv_rows(d['listings'])))} listings; {u.count(distinct)} pairs in {u.count(rows_n)} "
            f"rows; {u.count(pairs['usable'])} usable",
            "Machine A and Machine B, two machine labellers (D-55 as amended)",
            f"Matcher train {u.count(counts['own_pairs (machine labels)']['train'])}, dev "
            f"{u.count(counts['own_pairs (machine labels)']['dev'])}, test {u.count(pairs['test'])} (split by family)",
            "US-15",
        ],
        [
            "Seeded source conflicts",
            "Public product facts and links (no licence recorded)",
            f"{u.count(d['trust']['conflicts'])} conflicts, {u.count(d['trust']['claims'])} claims",
            "Known answers set from the maker's page or a lab, approved by a person",
            "Test only",
            "US-16",
        ],
        [
            "Simulated shoppers",
            "Made by code (no licence needed)",
            f"{u.count(sim['shoppers'])} a run; seeds {d['tune']['settings']['seed']} (tune) and "
            f"{d['sim']['settings']['seed']} (test)",
            "The simulator's hidden weights",
            "Tuning and test",
            "US-04",
        ],
        [
            "Seeded returning shoppers",
            "Made by code",
            f"{u.count(mem['shoppers'])} shoppers, seed {mem['seed']}",
            "The simulator's hidden weights",
            "Test",
            "US-06",
        ],
        [
            "Criteria sentences for the file choice",
            "Made by code from our own criteria",
            f"{u.count(d['mem_check']['sentences'])} sentences",
            "None needed (compared with the full model)",
            "Choosing the ONNX file",
            "US-06",
        ],
        [
            "Sample interview replies",
            "Made up for tests (no real shopper's words)",
            f"{u.count(len(d['replies']['samples']))} replies, "
            f"{u.count(len({s['type'] for s in d['replies']['samples']}))} types",
            "The type set when each sample was written",
            "Test of reply classification",
            "US-39",
        ],
        [
            "Decide briefs, and the close brief",
            "Made up by the team",
            f"{u.count(len(d['stability']['per_brief']))} briefs and the close brief",
            "Hand-written expectations",
            "Test (stability)",
            "US-19",
        ],
        [
            "Claim and evidence pairs",
            "Quotes from the recorded runs' public web pages; sentences written by people",
            f"{u.count(cit['tuning']['pairs'] + cit['test']['pairs'])} pairs: {u.count(cit['tuning']['pairs'])} tune, "
            f"{u.count(cit['test']['pairs'])} test",
            ", ".join(f"{k} ({v})" for k, v in sorted(cit["writers"].items())),
            "Threshold tuning and held-out test",
            "US-22",
        ],
        [
            "Evidence sheet 1",
            "Sentences the app wrote from public quotes",
            f"{u.count(ev1['sentences'])} sentences",
            ", ".join(f"{k} ({v})" for k, v in sorted(ev1["labelled_by"].items())),
            "Test of the on-by-default rule (D-91)",
            "US-22",
        ],
        [
            "Evidence sheet 2",
            "Sentences the app wrote, plus hand-written wrong ones",
            f"{u.count(ev2['sentences'])} sentences, {u.count(ev2['hand_written'])} hand-written",
            ev2["labelled_by"] + ", each alone, then agreed",
            "Test (floors in the quality gate)",
            "US-22",
        ],
        [
            "YouTube Spam Collection",
            lic["YouTube"],
            f"{u.count(pc['youtube_train']['comments'] + pc['youtube_held_out']['comments'])} comments",
            "The dataset's authors",
            "Training (videos 1 to 3) and the held-out test (videos 4 and 5); D-110's exception",
            "US-36",
        ],
        [
            "SMS Spam Collection",
            lic["SMS"],
            f"{u.count(sum(pc[k]['comments'] for k in ('sms_train', 'sms_val', 'sms_test')))} messages",
            "The dataset's authors",
            "Training; test as a stress set",
            "US-36",
        ],
        [
            "WikiSQE",
            lic["WikiSQE"],
            f"{u.count(sum(pc[k]['comments'] for k in ('wikisqe_train', 'wikisqe_val', 'wikisqe_test')))} sentences",
            "Wikipedia editors (the inline tags)",
            "Training; test as a stress set",
            "US-36",
        ],
        [
            "Ott's deceptive opinion spam",
            u.first_match(u.LICENCE_RE, ott[5]),
            f"{u.count(pc['ott_positive']['comments'])} hotel reviews used",
            "The dataset's authors",
            "Stress test only, never in the shipped weights",
            "US-36",
        ],
        [
            "POPS",
            u.first_match(u.LICENCE_RE, pops[5]),
            f"{u.count(pc['pops_vs_ott_truthful']['promotional'])} hotel reviews",
            "The dataset's authors",
            "Stress test only, never in the shipped weights",
            "US-36",
        ],
        [
            "The 20 briefs, paraphrase pairs and personas",
            "Written by the team",
            f"{u.count(len(inputs['twenty']['used']))} briefs, {u.count(len(inputs['paraphrases']['used']))} pairs, "
            f"{u.count(len(inputs['personas']['used']))} judged personas",
            people,
            "System-level test",
            "US-51",
        ],
        [
            "Recorded decide inputs",
            "Our own recorded searches (numbers and product names only)",
            f"{u.count(d['unchecked']['us51_totals']['before']['searches'])} US-51 searches, "
            f"{u.count(d['unchecked']['gate_totals']['before']['searches'])} gate runs",
            "None needed (decide run again)",
            "Test of the unchecked tier",
            "US-19, US-31",
        ],
    ]


def excluded_rows(data_md: str, baseline: Any) -> list[list[object]]:
    """Datasets and parts left out: DATA.md section 10's list, then the matching data's exclusions."""
    rows: list[list[object]] = []
    for item in u.bullets(data_md, "**Not used, and why.**"):
        name, reason = item.split(": ", 1)
        rows.append([name, reason[:1].upper() + reason[1:], "US-36"])
    pairs = u.own_pairs(baseline)
    rows += [
        ["WDC Products' training files", "No licence, and the benchmark asks never to train on it (D-54)", "US-15"],
        [
            "WDC Products' multi-class files and its full corpus",
            "Not downloaded: only the pair-wise files are used (ml/DATA.md, section 7.1)",
            "US-15",
        ],
        [
            "Our own pairs labelled unsure",
            f"{u.count(pairs['dropped']['unsure'])} pairs: the titles cannot settle them",
            "US-15",
        ],
        [
            "Our own pairs across the family split",
            f"{u.count(pairs['left_out_across_the_split'])} pairs whose two families fall on different sides",
            "US-15",
        ],
        ["Reddit text, for every component", "Never used to train any component (D-53)", "All"],
    ]
    return rows


def values(d: dict[str, Any]) -> dict[str, object]:
    rows_n, distinct = label_totals(d["labels"])
    pairs = u.own_pairs(d["baseline"])
    return {
        "13-d-label-rows": rows_n,
        "13-d-label-pairs": distinct,
        "13-d-label-files": len(d["labels"]),
        "13-d-listings": len(csv_rows(d["listings"])),
        "13-d-listings-nolink": sum(1 for r in csv_rows(d["listings"]) if not r["url"]),
        "13-d-usable": pairs["usable"],
        "13-d-datasets": len(dataset_rows(d)),
        "13-d-excluded": len(excluded_rows(d["data_md"], d["baseline"])),
    }


def read_all(root: Path) -> dict[str, Any]:
    return {
        "data_md": u.text(DATA, root),
        "labels": {p: u.text(p, root) for p in LABEL_FILES},
        "listings": u.text(LISTINGS, root),
        "replies": u.load(REPLIES, root),
        "matcher": u.load(MATCHER, root),
        "baseline": u.load(BASELINE, root),
        "trust": u.load(TRUST, root),
        "sim": u.load(SIM, root),
        "tune": u.load(TUNE, root),
        "mem_sim": u.load(MEM_SIM, root),
        "mem_check": u.load(MEM_CHECK, root),
        "stability": u.load(STABILITY, root),
        "citation": u.load(CITATION, root),
        "evidence": u.load(EVIDENCE, root),
        "evidence_2": u.load(EVIDENCE_2, root),
        "promo": u.load(PROMO, root),
        "promo_model": u.load(PROMO_MODEL, root),
        "final": u.load(FINAL, root),
        "unchecked": u.load(UNCHECKED, root),
    }


SOURCES = [
    DATA,
    LISTINGS,
    REPLIES,
    MATCHER,
    BASELINE,
    TRUST,
    SIM,
    TUNE,
    MEM_SIM,
    MEM_CHECK,
    STABILITY,
    CITATION,
    EVIDENCE,
    EVIDENCE_2,
    PROMO,
    PROMO_MODEL,
    FINAL,
    UNCHECKED,
]


def generate(out: Path, root: Path = u.ROOT) -> list[Path]:
    d = read_all(root)
    g = GENERATOR
    return [
        u.write_table(
            out / "datasets.tex",
            ["Dataset", "Licence", "Size as used", "Labels made by", "Use", "Story"],
            dataset_rows(d),
            caption="Every dataset the machine-learning components used.",
            source=SOURCES,
            label="13:tab:datasets",
            colspec="L{2.2cm} L{2.4cm} L{2.6cm} L{2.6cm} L{3.4cm} L{1.0cm}",
            long=True,
            generator=g,
        ),
        u.write_table(
            out / "excluded.tex",
            ["Left out", "Why", "Story"],
            excluded_rows(d["data_md"], d["baseline"]),
            caption="Datasets and parts of datasets left out, and why.",
            source=[DATA, BASELINE],
            label="13:tab:excluded",
            colspec="L{4.4cm} L{9.0cm} L{1.0cm}",
            generator=g,
        ),
        u.write_table(
            out / "label-files.tex",
            ["File", "Labeller", "Rows", "Same", "Variant", "Different", "Unsure"],
            label_rows(d["labels"]),
            caption="Our own product pairs: each label file and its label mix.",
            source=LABEL_FILES,
            label="13:tab:label-files",
            colspec="l l r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "agreement.tex",
            ["Date", "Labellers", "Pairs", "Kappa (four-class)", "Decision"],
            agreement_rows(d["data_md"]),
            caption="The agreement run that let solo labelling start.",
            source=DATA,
            label="13:tab:agreement",
            colspec="L{1.6cm} L{2.6cm} L{1.6cm} L{2.6cm} L{5.4cm}",
            generator=g,
        ),
        gh.write_values(out / "values-data.tex", values(d), source=[*LABEL_FILES, *SOURCES], generator=g),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=u.OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
