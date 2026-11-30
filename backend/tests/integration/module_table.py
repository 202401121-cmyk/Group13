"""docs/modules.md, written from the code (US-35 #80, DECIDED 4): each module's input and output, fallback, time limit
and config files, and the boundaries between modules with the integration test that crosses each one.

From the code:
- the stages, from StageName, in the order the API and the runner run them;
- a stage's input and output contracts, from the type hints of what runs it: the search stages' fields of
  app.pipeline.SearchStages (Stage[Input, Output]), and run() of the classes app.presearch runs before a search;
- a stage's time limit, from STAGE_TIME_LIMITS_S; the others' from the settings that hold them;
- the config files a module's own source names (backend/config/*), plus the ones it reads through another module's
  loader, which are listed here by hand.

Written by hand, below: each module's fallback, its non-stage interface, and the boundary list. The table's test
(test_module_table.py) fails when a stage has no row, when a row names a contract that doesn't exist, when a boundary
has no test, and when docs/modules.md is not what this writes.

    python -m tests.integration.module_table          (from backend/: writes ../docs/modules.md)
"""

from __future__ import annotations

import re
import sys
import typing
from dataclasses import dataclass
from pathlib import Path

from app.contracts import STAGE_TIME_LIMITS_S, StageName
from app.criteria import CriteriaStage
from app.db.settings import DEFAULT_SAVE_TIMEOUT_S, DEFAULT_TIMEOUT_S
from app.intake.stage import IntakeStage
from app.interview import AdaptiveInterviewStage
from app.memory.settings import load_memory_settings
from app.pipeline import SearchStages

BACKEND = Path(__file__).resolve().parents[2]
CONFIG = BACKEND / "config"
DOC = BACKEND.parent / "docs" / "modules.md"
BOUNDARY_TESTS = Path(__file__).resolve().parent / "test_module_boundaries.py"

PRESEARCH = {
    StageName.INTAKE: IntakeStage,
    StageName.CRITERIA: CriteriaStage,
    StageName.INTERVIEW: AdaptiveInterviewStage,
}
_NAMED_FILE = re.compile(r"[\"']([a-z_]+\.(?:yaml|json))[\"']")


@dataclass(frozen=True)
class Module:
    package: str  # under backend/app/
    fallback: str
    reads_too: tuple[str, ...] = ()  # config read through another module's loader, or the environment
    interface: tuple[str, str] | None = None  # (input, output) of a module that is not a stage
    limit: str | None = None  # the time limit of a module that is not a stage


MODULES: dict[str, Module] = {
    StageName.INTAKE: Module(
        "intake",
        "Keyword rules (categories.yaml) when no provider answers",
        ("models.yaml", "exclusions.yaml", "reddit_quality.yaml"),
    ),
    StageName.CRITERIA: Module(
        "criteria",
        "Saved criteria first; then the category's or family's fixed set, else the generic set",
        ("categories.yaml", "models.yaml"),
    ),
    StageName.INTERVIEW: Module(
        "interview",
        "The next unasked question in the fixed order; a reply it can't read keeps the usual weight",
        ("models.yaml",),
    ),
    StageName.RESEARCH: Module(
        "research",
        "A source that fails is skipped and named in the note; the stage failing gives one query, no sources",
    ),
    StageName.EXTRACT: Module(
        "extract",
        "That source gives no claims; the others are still read",
        ("models.yaml", "categories.yaml", "criteria_fallback.yaml", "reddit_quality.yaml"),
    ),
    StageName.MATCH: Module(
        "entities",
        "Fuzzy matching (the trained matcher's baseline); failing that, every name kept apart",
        ("reddit_quality.yaml",),
    ),
    StageName.VERIFY: Module("verify", "Tier order in place of trust weighting (trust_method tier_order)"),
    StageName.ENRICH: Module(
        "enrich",
        "Nothing added: decide ranks what is known",
        (
            "research.yaml",
            "extract.yaml",
            "models.yaml",
            "stores.yaml",
            "criteria_fallback.yaml",
            "reddit_quality.yaml",
        ),
    ),
    StageName.DECIDE: Module("decide", "The example ranking, labelled a sample (fallback_is_example, S4-35)"),
    StageName.EXPLAIN: Module(
        "explain", "Code's paragraph alone (the template), with no evidence sentences", ("models.yaml",)
    ),
    StageName.COMMERCE: Module(
        "commerce", "No offers: a store search link for each product", ("research.yaml", "reddit_quality.yaml")
    ),
    "memory": Module(
        "memory",
        "Nothing recalled and the interview goes on; a failed save loses only that save",
        ("DATABASE_URL", "MEMORY"),
        interface=("InterviewState, Rubric", "RememberedPreference"),
        limit=f"{load_memory_settings(env={}).time_share_s:g} s of an interview turn",
    ),
    "db": Module(
        "db",
        "The search finishes unsaved; after 3 failures the breaker skips it for 30 s",
        ("DATABASE_URL", "DB_TIMEOUT_SECONDS", "DB_SAVE_TIMEOUT_SECONDS"),
        interface=("Intent, SearchResult", "SaveOutcome, SearchResult.saved"),
        limit=f"{DEFAULT_TIMEOUT_S:g} s a call; {DEFAULT_SAVE_TIMEOUT_S:g} s for a search's save",
    ),
    "auth": Module(
        "auth",
        "No token or a bad one is a guest; only the account routes answer 401",
        ("SUPABASE_URL",),
        interface=("Bearer access token", "SignedInUser"),
        limit="5 s to fetch the signing keys",
    ),
    "llm": Module(
        "llm",
        "The next provider on the route; none left raises LLMUnavailable, and the stage uses its own fallback",
        interface=("LLMTask, DataClass, Difficulty, prompt, schema", "the schema's model, LLMCallRecord"),
        limit="the calling stage's; 30 s a provider attempt (models.yaml)",
    ),
}

# Each boundary: the two modules, what crosses it, and test_<a>_to_<b> in test_module_boundaries.py runs both for real.
BOUNDARIES: list[tuple[str, str, str]] = [
    ("intake", "criteria", "Intent -> CriteriaInput"),
    ("criteria", "interview", "CriteriaSet -> InterviewState"),
    ("interview", "research", "Rubric -> ResearchInput"),
    ("research", "extract", "ResearchResult.sources -> ExtractInput, one a source"),
    ("extract", "match", "ExtractionResult mentions and claims -> MatchInput"),
    ("match", "verify", "MatchResult products and aliases -> VerifyInput"),
    ("verify", "enrich", "VerifyResult missing values -> EnrichInput targets"),
    ("enrich", "decide", "EnrichResult claims, verified again -> DecideInput values"),
    ("decide", "explain", "DecideResult ranking -> ExplainInput"),
    ("decide", "commerce", "DecideResult top products -> CommerceInput"),
    ("intake", "llm", "a private call: the shopper's words"),
    ("criteria", "llm", "the brief's data class picks the route: a new category's name is private"),
    ("interview", "llm", "a reply code can't read, classified as private text"),
    ("extract", "llm", "public pages and Reddit threads, each on its own route"),
    ("enrich", "llm", "the fact call: public passages from the pages found"),
    ("explain", "llm", "the evidence call: public quotes and product names, never the shopper's words"),
    ("memory", "interview", "RememberedPreference -> InterviewState.remembered"),
    ("memory", "db", "RememberedPreference rows in public.preferences, by user"),
    ("auth", "memory", "a checked token's user id -> whose answers the API remembers and recalls"),
    ("intake", "db", "Intent -> the request row, under its signed-in owner or no one"),
    ("pipeline", "db", "SearchResult -> a saved row, with no Reddit text (D-53)"),
]


def contracts_of(stage: StageName) -> tuple[str, str]:
    """A stage's input and output contracts, from the type hints of what runs it."""
    if stage in PRESEARCH:
        hints = typing.get_type_hints(PRESEARCH[stage].run)
        return hints["inp"].__name__, hints["return"].__name__
    inp, out = typing.get_args(typing.get_type_hints(SearchStages)[stage.value])
    return inp.__name__, out.__name__


def config_files(module: Module) -> list[str]:
    """The config files the module's own source names, then what it reads through other loaders or the environment."""
    named = {
        name
        for path in (BACKEND / "app" / module.package).rglob("*.py")
        for name in _NAMED_FILE.findall(path.read_text(encoding="utf-8"))
        if (CONFIG / name).exists()
    }
    return [*sorted(named), *(f for f in module.reads_too if f not in named)]


def _seconds(stage: StageName) -> str:
    limit = f"{STAGE_TIME_LIMITS_S[stage]:g} s"
    return {StageName.INTERVIEW: f"{limit} a turn", StageName.EXTRACT: f"{limit} a source"}.get(stage, limit)


def rows() -> list[list[str]]:
    out: list[list[str]] = []
    for stage in StageName:
        module = MODULES[stage]  # a KeyError here is a stage added without a row
        inp, output = contracts_of(stage)
        out.append([stage.value, f"app/{module.package}/", inp, output, module.fallback, _seconds(stage)])
        out[-1].append(", ".join(config_files(module)) or "none")
    for name, module in MODULES.items():
        if name in StageName.__members__.values() or module.interface is None:
            continue
        inp, output = module.interface
        out.append([name, f"app/{module.package}/", inp, output, module.fallback, module.limit or "none"])
        out[-1].append(", ".join(config_files(module)) or "none")
    return out


def render() -> str:
    head = ["Module", "Code", "Input", "Output", "Fallback", "Time limit", "Config"]
    table = [f"| {' | '.join(head)} |", f"|{'|'.join('---' for _ in head)}|"]
    table += [f"| {' | '.join(row)} |" for row in rows()]
    boundaries = [f"- **{a} → {b}:** {what} (`test_{a}_to_{b}`)" for a, b, what in BOUNDARIES]
    return "\n".join(
        [
            "# Modules and their interfaces",
            "",
            "Written by `python -m tests.integration.module_table` (from `backend/`) from the code: the stage order,",
            "each stage's input and output contracts (`app/contracts/`), its time limit (`STAGE_TIME_LIMITS_S`) and",
            "the config files its source names. Don't edit it by hand: `tests/integration/test_module_table.py` fails",
            "when it is stale, or when a stage is added without a row (US-35).",
            "",
            "Stages talk only through these contracts (D-23). The first three run before a search",
            "(`app/presearch.py`), the next eight in the search, in this order (`app/pipeline.py`). Config names a",
            "file in `backend/config/` or an environment variable. A category, an LLM provider or research's",
            "web-search provider changes in config only: `categories.yaml`, `criteria_fallback.yaml` and",
            "`reddit_categories.yaml` (a category's one Reddit file), `models.yaml` routes, and `research.yaml`",
            "`web_search`. `web_search` is research's alone: enrich's fact searches (D-101), commerce's store-page",
            "search (D-99) and the shopping look-ups keep their own decided order, and each provider can be stopped",
            "by its cap.",
            "",
            *table,
            "",
            "## Boundaries",
            "",
            "Each has one integration test in `backend/tests/integration/test_module_boundaries.py` that runs both",
            "modules for real, with fakes only at the outside edges: the LLM providers, the internet (an HTTP",
            "transport), the embedding model and the database (Postgres in the one `db` test).",
            "",
            *boundaries,
            "",
        ]
    )


def main() -> int:
    DOC.write_bytes(render().encode("utf-8"))  # LF only
    print(f"wrote {DOC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
