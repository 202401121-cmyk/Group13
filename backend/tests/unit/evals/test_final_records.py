"""S6-11's committed records and report: within their shares, free of text, and the report rebuilt from them as is."""

from __future__ import annotations

import json
from typing import Any

from evals import final_report, final_study, live_briefs
from evals.us51_inputs import read_all, read_every_persona
from evals.us51_live import FINAL_PER_SEARCH, FINAL_RECORD, LIVE_RECORD, load_record


def _study() -> dict[str, Any]:
    return final_study.load_record(final_study.STUDY_OUT)


def test_every_committed_brief_ran_once_within_its_share_and_holds_no_text() -> None:
    record = _study()
    assert sorted(record["briefs"]) == sorted(b.id for b in read_all().briefs)  # b01 to b20, each once
    assert record["budget"]["per_brief"] == final_study.PER_BRIEF and record["budget"]["cache"] == "cold"
    for brief in record["briefs"].values():
        assert all(brief["calls"][s] <= final_study.PER_BRIEF[s] for s in brief["calls"]), brief["id"]
        assert brief["cache"] == "cold"
        assert final_study.free_text(brief, live_briefs.text_in) == [], brief["id"]
    assert sum(b["calls"]["serper"] for b in record["briefs"].values()) == record["calls_used"]["serper"]


def test_every_committed_us51_search_stayed_within_the_final_share() -> None:
    record = load_record(FINAL_RECORD)
    assert record["budget"]["per_search"] == FINAL_PER_SEARCH
    searches = [record["personas"], *(o for sides in record["pairs"].values() for o in sides.values())]
    assert len(searches) == 21  # the personas' brief, and both sides of p01 to p10
    for outcome in searches:
        assert all(outcome["calls"][s] <= FINAL_PER_SEARCH[s] for s in FINAL_PER_SEARCH)
    assert record["calls_used"]["llm"] <= record["budget"]["llm_in_all"]


def test_the_committed_report_is_what_the_committed_records_give() -> None:
    """Nothing in the report is typed by hand: rebuilt from the records, with the decide commit it names, it is the
    same, byte for byte."""
    committed = json.loads(final_report.FINAL_JSON.read_text(encoding="utf-8"))
    _, every, _ = read_every_persona()
    data = final_report.build(
        load_record(FINAL_RECORD),
        load_record(LIVE_RECORD),
        _study(),
        read_all(),
        every,
        decided_with=committed["decided_with"],
    )
    assert json.loads(json.dumps(data, ensure_ascii=False)) == committed
    assert final_report.markdown(data) == final_report.FINAL_MD.read_text(encoding="utf-8")
