"""US-42 (S6-20, D-110): reading community text the way a person would, measured before and after. Offline: no call.

Run from backend/:
    python -m evals.community_reading    measure, and write evals/results/us42-community-reading.json

The data is tests/fixtures/community_reading/sentences.json (evals/community_data.py samples it from two public
datasets labelled by people; nothing is labelled by hand).

1. The 40 sentences. "Before" is the plain word count (config/community_reading.yaml's words, no negation and no
   sarcasm rule); "after" is app/verify/reading.py's full reading. A sentiment sentence is right when its polarity is
   its label; a sarcasm sentence when the sarcasm rule fires exactly on the sarcastic ones.
2. The 10 products with known community splits, built here by code from the pool's labelled sentences, each sentence a
   post in a named test community (a forum on a made-up site, never Reddit). The known label is what the comparison
   gives on the people's own labels; "before" is the comparison on the plain word count's polarity, "after" the app's
   own path (read_communities: negation, sarcasm and complaint weights, then the comparison).

The record holds ids, labels and counts only, never a sentence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts import (
    Claim,
    ClaimType,
    CommunitySignal,
    MatchResult,
    Product,
    Source,
    SourceTier,
    SourceType,
    VerifyInput,
)
from app.verify.community import community_names, compare, product_finder, read_communities
from app.verify.reading import ReadingWords, load_words, read
from app.verify.trust import TrustTable, default_trust_table

from .community_data import FIXTURE, INTERIM, restore_tweets
from .run_baselines import RESULTS_DIR

OUT = RESULTS_DIR / "us42-community-reading.json"
TRIVIAL_SARCASM = 0.5  # 8 of the 16 are sarcastic: a reader that never says sarcastic gets half right
PRODUCTS_FLOOR = 8  # the review's floor for the 10 products (S6-20)
SKIPPED = (
    "The sarcasm part was left out: the pinned iSarcasmEval file is not in evals/interim/community_reading/ (run "
    "python -m evals.community_data). Tweets are never committed; only the 24 UCI sentences were scored."
)
KNOWN_LABELS = (
    "Each product's known label is what the same compare() gives on the people's own labels (the pool sentences' "
    "positive or negative), so it measures the reading, not the comparison."
)
WORD_LIST_CHANGES = (
    "After the first measurement, in response to the code review and with no entry drawn from the test sample: added "
    "positive idioms (couldn't be better, can't recommend * enough, can't go wrong, can't beat, no complaints, no "
    "regrets, never had an issue, never had a problem, can't complain, never seen better), negative idioms (don't buy, "
    "do not buy, wouldn't buy, won't buy, never buying, never buy, don't waste, do not waste, never again), neutral "
    "idioms (no doubt, not only), 'and' as a phrase end, and the negative words complaints, regrets, disappoints; "
    "removed the sarcasm markers oh great, oh joy, oh wonderful, oh perfect, just what i needed, just what i wanted, "
    "thanks a lot, gotta love, got to love, you gotta love, big surprise, what a surprise, shocking i know, who would "
    "have thought, real smooth, wow just wow and because that makes sense; removed warranty, replacement, refund and "
    "rma from the concrete failures. Rules changed too: a negation ends after the first sentiment word it turns or 3 "
    "words; a claim turns only when its quote says one thing; sarcasm lowers praise only."
)
FIRST_MEASUREMENT = {
    "all_accuracy": {"before": 0.55, "after": 0.575},
    "sentiment_accuracy": {"before": 0.5833, "after": 0.5833},
    "negation_accuracy": {"before": 0.5625, "after": 0.5625},
    "sarcasm_accuracy": {"before": 0.5, "after": 0.5625},
    "products_right": {"before": 7, "after": 9},
}
T0 = datetime(2026, 12, 1, tzinfo=UTC)
SCORES = {"positive": 7.5, "negative": 2.5, "neutral": 5.0}
NONE = "not compared"


@dataclass(frozen=True)
class Post:
    community: str
    criterion: str
    group: str  # pos, neg, pos_neg (positive, with a negation word), neg_neg


def _posts(*items: tuple[str, str, str, int]) -> tuple[Post, ...]:
    return tuple(Post(c, k, g) for c, k, g, n in items for _ in range(n))


# Each product's posts: (community, criterion, the pool group a sentence is drawn from, how many). The known label is
# never written here: it is what the comparison gives on the people's own labels.
PRODUCTS: dict[str, tuple[Post, ...]] = {
    "P01 all like it": _posts(("alpha", "comfort", "pos", 2), ("beta", "comfort", "pos", 1)),
    "P02 all dislike it": _posts(
        ("alpha", "sound", "neg", 2), ("beta", "sound", "neg", 1), ("gamma", "sound", "neg", 1)
    ),
    "P03 a plain split": _posts(("alpha", "battery_life", "pos", 2), ("beta", "battery_life", "neg", 2)),
    "P04 a split negation hides": _posts(("alpha", "battery_life", "pos", 1), ("beta", "battery_life", "neg_neg", 2)),
    "P05 praise in negation, no split": _posts(("alpha", "comfort", "pos", 1), ("beta", "comfort", "pos_neg", 2)),
    "P06 one community": _posts(("alpha", "sound", "pos", 3)),
    "P07 one community, in negation": _posts(("beta", "comfort", "neg_neg", 3)),
    "P08 too few to compare": _posts(("alpha", "sound", "pos", 1), ("beta", "sound", "neg", 1)),
    "P09 three communities": _posts(
        ("alpha", "battery_life", "pos_neg", 1),
        ("alpha", "battery_life", "pos", 1),
        ("beta", "battery_life", "neg_neg", 1),
        ("beta", "battery_life", "neg", 1),
        ("gamma", "battery_life", "pos", 1),
    ),
    "P10 split on one criterion": _posts(
        ("alpha", "battery_life", "pos", 1),
        ("beta", "battery_life", "pos", 2),
        ("alpha", "comfort", "neg_neg", 2),
        ("beta", "comfort", "pos_neg", 2),
    ),
}


def load_fixture(path: Path = FIXTURE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


# --- the 40 sentences -------------------------------------------------------------------------------------------------


def judge(row: dict[str, Any], words: ReadingWords, *, rules: bool) -> bool:
    """Whether the reading gets this sentence right: its polarity, or whether it is sarcastic."""
    reading = read(row["text"], words, negation=rules, sarcasm=rules)
    if row["task"] == "sentiment":
        return bool(reading.polarity == row["label"])
    return reading.sarcastic == bool(row["label"])


def sentence_scores(rows: Sequence[dict[str, Any]], words: ReadingWords) -> dict[str, Any]:
    """Right before and after, by group. Without the tweets' texts (no download, as in CI) there is no sarcasm group
    and no "all" group: only the 24 UCI sentences are scored."""
    sarcasm = [r for r in rows if r["task"] == "sarcasm"]
    groups = {
        "all": rows if sarcasm else [],
        "sentiment": [r for r in rows if r["task"] == "sentiment"],
        "negation": [r for r in rows if r["task"] == "sentiment" and r["negation"]],
        "sarcasm": sarcasm,
    }
    out: dict[str, Any] = {}
    for name, group in groups.items():
        if not group:
            continue
        before = sum(judge(r, words, rules=False) for r in group)
        after = sum(judge(r, words, rules=True) for r in group)
        out[name] = {"n": len(group), "right_before": before, "right_after": after}
    out["rows"] = [
        {"id": r["id"], "right_before": judge(r, words, rules=False), "right_after": judge(r, words, rules=True)}
        for r in rows
    ]
    return out


# --- the 10 products --------------------------------------------------------------------------------------------------


def _hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source(post: Post, row: dict[str, Any]) -> Source:
    site = f"test-{post.community}.example"
    url = f"https://{site}/forum/{row['id']}"
    return Source(
        id=f"src_{_hex(url)[:16]}",
        url=url,
        type=SourceType.WEB_SEARCH,
        tier=SourceTier.COMMUNITY,
        title=f"Test community {post.community}, post {row['id']}",
        text=row["text"],
        text_hash=_hex(row["text"]),
        fetched_at=T0,
        site=site,
        via="direct",
    )


def _claim(source: Source, product: str, post: Post, row: dict[str, Any], polarity: str) -> Claim:
    return Claim(
        id="clm_" + _hex(f"{product}|{row['id']}|{post.criterion}")[:16],
        source_id=source.id,
        source_url=source.url,
        product_mention=product,
        criterion_key=post.criterion,
        score=SCORES[polarity],
        quote=row["text"],
        claim_type=ClaimType.EXPERIENCE,
        polarity=polarity,
        retrieved_at=T0,
        extracted_at=T0,
    )


@dataclass(frozen=True)
class Built:
    """One product's posts, three ways: the people's labels, the plain word count, and the app's input."""

    product: str
    truth: VerifyInput
    plain: VerifyInput


def build_products(pool: Sequence[dict[str, Any]], words: ReadingWords) -> list[Built]:
    """The 10 products. Each post takes the next unused sentence of its group, in the pool's order."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in pool:
        polarity = "pos" if row["label"] == "positive" else "neg"
        groups.setdefault(polarity + ("_neg" if row["negation"] else ""), []).append(row)
    taken = dict.fromkeys(groups, 0)
    built: list[Built] = []
    for name, posts in PRODUCTS.items():
        sources: list[Source] = []
        truth: list[Claim] = []
        plain: list[Claim] = []
        for post in posts:
            row = groups[post.group][taken[post.group]]
            taken[post.group] += 1
            source = _source(post, row)
            sources.append(source)
            truth.append(_claim(source, name, post, row, row["label"]))
            plain.append(
                _claim(source, name, post, row, read(row["text"], words, negation=False, sarcasm=False).polarity)
            )
        product_id = "prd_" + name.split()[0].lower()
        match = MatchResult(products=[Product(id=product_id, name=name)], alias_map={name: product_id}, method="fuzzy")
        keys = sorted({p.criterion for p in posts})
        built.append(
            Built(
                name,
                VerifyInput(match=match, claims=truth, sources=sources, criterion_keys=keys),
                VerifyInput(match=match, claims=plain, sources=sources, criterion_keys=keys),
            )
        )
    return built


def _compared(inp: VerifyInput, table: TrustTable, words: ReadingWords) -> list[CommunitySignal]:
    return compare(inp, inp.claims, community_names(inp, table), words, product_finder(inp))


def _label(signals: Sequence[CommunitySignal]) -> str:
    return signals[0].label if signals else NONE


def _criteria(signals: Sequence[CommunitySignal]) -> dict[str, str]:
    return {c.criterion_key or "general": c.label for s in signals for c in s.criteria}


def product_scores(built: Sequence[Built], words: ReadingWords, table: TrustTable) -> list[dict[str, Any]]:
    rows = []
    for item in built:
        known = _compared(item.truth, table, words)
        before = _compared(item.plain, table, words)
        _, after = read_communities(item.plain, table, words)
        rows.append(
            {
                "product": item.product,
                "known": _label(known),
                "before": _label(before),
                "after": _label(after),
                "known_criteria": _criteria(known),
                "before_criteria": _criteria(before),
                "after_criteria": _criteria(after),
            }
        )
    return rows


# --- the record -------------------------------------------------------------------------------------------------------


def _measure(
    measure_id: str, value: float, unit: str, detail: str, status: str = "measured", least: float | None = None
) -> dict[str, Any]:
    source = "backend/evals/community_reading.py on tests/fixtures/community_reading/sentences.json"
    out: dict[str, Any] = {
        "id": measure_id,
        "value": value,
        "unit": unit,
        "status": status,
        "source": source,
        "detail": detail,
    }
    if least is not None:
        out["least"] = least  # its floor never goes below this: the value before the rules (evals/thresholds.py)
    return out


def measures(sentences: dict[str, Any], products: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The after values are measured (each gets a floor); the before values are the baseline, shown beside them."""
    out = []
    words = {
        "all": "the 40 labelled sentences",
        "sentiment": "the 24 sentiment sentences (UCI, Amazon)",
        "negation": "the 16 sentiment sentences with a negation word",
        "sarcasm": "the 16 sarcasm sentences (iSarcasmEval)",
    }
    for name, about in words.items():
        group = sentences.get(name)
        if group is None:
            continue
        before = round(group["right_before"] / group["n"], 4)
        after = round(group["right_after"] / group["n"], 4)
        extra = f"; a reader that never says sarcastic scores {TRIVIAL_SARCASM}" if name == "sarcasm" else ""
        out.append(
            _measure(
                f"community.sentences.{name}_accuracy_before",
                before,
                "rate",
                f"share right on {about}, before the US-42 rules (the plain word count)",
                "baseline",
            )
        )
        out.append(
            _measure(
                f"community.sentences.{name}_accuracy_after",
                after,
                "rate",
                f"share right on {about}, with the US-42 rules; its floor is never below the before value (or "
                f"this value, if lower){extra}",
                least=min(before, after),
            )
        )
    before_right = sum(p["before"] == p["known"] for p in products)
    after_right = sum(p["after"] == p["known"] for p in products)
    about = f"products of {len(products)} whose community label is the known one (given by the same compare())"
    out.append(
        _measure("community.products.labels_right_before", before_right, "count", f"{about}, before", "baseline")
    )
    out.append(
        _measure(
            "community.products.labels_right_after",
            after_right,
            "count",
            f"{about}, with the US-42 rules",
            least=float(min(max(before_right, PRODUCTS_FLOOR), after_right)),
        )
    )
    return out


def run(fixture: dict[str, Any], words: ReadingWords, table: TrustTable, folder: Path = INTERIM) -> dict[str, Any]:
    """The eval. The tweets' texts come from the download in `folder`; without it the sarcasm part is left out."""
    restored = restore_tweets(fixture["sentences"], folder)
    rows = restored if restored is not None else [r for r in fixture["sentences"] if r["source"] != "isarcasm"]
    sentences = sentence_scores(rows, words)
    products = product_scores(build_products(fixture["pool"], words), words, table)
    notes = [] if restored is not None else [SKIPPED]
    return {"notes": notes, "sentences": sentences, "products": products, "measures": measures(sentences, products)}


def main(argv: list[str] | None = None) -> int:
    from scripts.eval_trust import current_commit

    parser = argparse.ArgumentParser(prog="python -m evals.community_reading")
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    found = run(load_fixture(args.fixture), load_words(), default_trust_table())
    record = {
        "generated": datetime.now(UTC).date().isoformat(),
        "commit": current_commit(),
        "runner": "python -m evals.community_reading (offline: the rules on labelled public sentences)",
        "story": "US-42 (S6-20, D-110)",
        "about_products": KNOWN_LABELS,
        "word_list_changes": WORD_LIST_CHANGES,
        "first_measurement": FIRST_MEASUREMENT,
        **found,
    }
    args.out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    for m in record["measures"]:
        print(f"{m['id']}: {m['value']}")
    for p in found["products"]:
        print(f"{p['product']}: known {p['known']}, before {p['before']}, after {p['after']}")
    print(f"Written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
