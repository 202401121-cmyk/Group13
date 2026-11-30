"""The command-line search's own words and edges (US-52, US-32 R4): what it understood, its follow-up question, budgets
and money in Indian digit grouping, a stopped interview, the --claims view and the prices block. Made-up requests,
products and prices only; no real API is called."""

from __future__ import annotations

import io
import runpy
import sys
import warnings
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import app.cli as cli
import app.contracts as C
from app.contracts import Budget, Money
from app.contracts import examples as ex


def _intent(**changes: Any) -> C.Intent:
    return C.Intent.model_validate({**ex.intent().model_dump(), **changes})


def test_what_it_understood_names_the_use_the_must_haves_and_the_leave_outs() -> None:
    line = cli.describe(_intent(use_case="coding and college"))
    assert line == (
        "Laptop · use coding and college · budget up to ₹70,000 · 1 must-haves · excluding Zenith · region IN · "
        "detected by llm"
    )
    unknown = cli.describe(
        _intent(category=None, category_label=None, needs_clarification=True, clarification_question="Which one?")
    )
    assert unknown.startswith("Unknown product · ")


def test_a_second_unclear_reply_shows_example_requests() -> None:
    unclear = _intent(category=None, category_label=None, needs_clarification=True, show_example_requests=True)
    text = cli.clarification(unclear)
    assert text.startswith("I still can't tell what you're looking for. Try a request like:")
    assert text.count("\n  - ") == len(cli.EXAMPLE_REQUESTS)


def test_the_follow_up_question_lists_its_options_and_notes_the_budget() -> None:
    # Options with no question of their own: the plain question stands in
    unclear = _intent(clarification_options=["A laptop", "A tablet"], budget=Budget(max=Money(amount=40000)))
    text = cli.clarification(unclear)
    assert text.splitlines() == [
        "What kind of product are you looking for?",
        "  1. A laptop",
        "  2. A tablet",
        "(Noted: budget up to ₹40,000.)",
    ]


@pytest.mark.parametrize(
    ("budget", "said"),
    [
        (None, "no budget given"),
        (Budget(min=Money(amount=30000), max=Money(amount=50000)), "budget ₹30,000 to ₹50,000"),
        (Budget(max=Money(amount=50000)), "budget up to ₹50,000"),
        (Budget(min=Money(amount=30000)), "budget from ₹30,000"),
    ],
)
def test_each_budget_reads_in_plain_words(budget: Budget | None, said: str) -> None:
    assert cli.budget_text(budget) == said


@pytest.mark.parametrize(
    ("amount", "currency", "said"),
    [
        (999, "INR", "₹999"),
        (64990, "INR", "₹64,990"),
        (150000, "INR", "₹1,50,000"),
        (12345678, "INR", "₹1,23,45,678"),
        (64990.5, "INR", "₹64,990.50"),
        (64990.999, "INR", "₹64,991"),  # paise rounded first: never ₹64,990.00
        (0.996, "INR", "₹1"),
        (12.05, "INR", "₹12.05"),
        (800, "USD", "$800"),
        (1200, "EUR", "EUR 1,200"),
    ],
)
def test_money_is_written_in_indian_digit_grouping(amount: float, currency: str, said: str) -> None:
    assert cli.money(Money(amount=amount, currency=currency)) == said


def test_an_interview_that_never_finishes_stops_at_its_safety_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []

    def forever(turn: Any) -> Any:
        asked.append(turn)
        if len(asked) > cli.MAX_TURNS + 5:
            raise AssertionError("the interview loop has no safety limit")
        return C.InterviewStep.model_validate(
            {**_first_step().model_dump(), "kind": "question"}
        )  # always another question

    monkeypatch.setattr(cli, "interview_turn", forever)
    step = cli.run_interview(_first_step().state, interactive=False)
    assert step.kind == "question" and len(asked) == cli.MAX_TURNS + 1


def _first_step() -> C.InterviewStep:
    from app.presearch import interview_turn

    state = C.InterviewState(session_id=ex.SESSION_ID, intent=ex.intent(), criteria=ex.criteria())
    return interview_turn(C.InterviewTurn(state=state))


def test_an_interview_that_does_not_finish_searches_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    unfinished = C.InterviewStep.model_validate({**_first_step().model_dump(), "rubric": None})
    monkeypatch.setattr(cli, "run_interview", lambda state, interactive: unfinished)
    assert cli.main(["--no-db", "best laptop for coding under 70k"]) == 1
    assert "The interview did not finish, so there is nothing to search yet." in capsys.readouterr().out


def test_a_plain_text_stdout_is_left_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert cli.main(["--no-db", "best laptop for coding under 70k"]) == 0
    assert "₹70,000" in out.getvalue()  # a StringIO holds any character: nothing to reconfigure


def test_a_source_is_named_only_for_a_product_the_result_holds() -> None:
    assert cli.top_sources(ex.search_result(), "prd_not_in_this_result") == []


def test_the_prices_block_says_out_of_stock_and_leaves_a_fresh_price_alone() -> None:
    result = ex.search_result()
    assert result.commerce is not None and result.decision is not None
    first = result.decision.ranked[0].product_id
    offer = next(o for o in result.commerce.offers if o.product_id == first)
    fresh = C.Offer.model_validate(
        {**offer.model_dump(), "availability": "out_of_stock", "as_of": datetime.now(UTC) - timedelta(hours=1)}
    )
    commerce = C.CommerceResult.model_validate({**result.commerce.model_dump(), "offers": [fresh.model_dump()]})
    shown = C.SearchResult.model_validate({**result.model_dump(), "commerce": commerce.model_dump()})
    names = {p.product.id: p.product.name for p in shown.products}
    line = next(x for x in cli.prices_lines(shown, names) if x.startswith(f"  - {names[first]}:"))
    assert "out of stock" in line and "may have changed" not in line


def test_a_result_with_no_coverage_note_prints_none() -> None:
    data = ex.search_result().model_dump()
    data["stage_reports"] = [{**r, "status": "ok", "fallback_reason": None} for r in data["stage_reports"]]
    result = C.SearchResult.model_validate({**data, "coverage_note": None, "partial": False})
    assert "Coverage note:" not in cli.render(result)


def test_run_as_a_module_it_asks_for_its_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["app.cli"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # runpy: the module is already imported
        with pytest.raises(SystemExit) as stopped:
            runpy.run_module("app.cli", run_name="__main__")
    assert stopped.value.code == 2  # argparse: the request is required, so nothing is searched


def test_the_claims_view_keeps_the_fallbacks_products_and_passes_the_rest_through() -> None:
    class Inner:
        name = C.StageName.MATCH
        is_placeholder = False
        method_note = "the inner stage's own attribute"

        def run(self, inp: Any, ctx: Any) -> Any:
            return ex.match()

        def fallback(self, inp: Any, ctx: Any, error: Exception) -> Any:
            return ex.match()

    wrapped = cli._SeesCounts(Inner())  # type: ignore[arg-type]
    inp = C.MatchInput(mentions=[], recommender_counts=[])
    ctx = C.StageContext(search_id="srch_clifallback01")
    assert wrapped.fallback(inp, ctx, RuntimeError("made up")) == ex.match() == wrapped.matched
    assert wrapped.counts is None and wrapped.names == []  # the runner gave it no counts: none are made up
    assert wrapped.method_note == "the inner stage's own attribute"


def test_the_match_view_names_the_products_it_kept_apart() -> None:
    matched = C.MatchResult.model_validate({**ex.match().model_dump(), "unmatched": ["Nova Book", "Nova 14"]})
    assert cli.match_block(["Nova Book", "Nova 14"], matched).endswith("Kept apart, unsure: Nova Book, Nova 14")
