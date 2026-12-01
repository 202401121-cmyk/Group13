"""A tiny made-up raw tree in the five US-36 datasets' formats, for the promo tests (S6-17). Never dataset text.

Promotional lines ask for subscriptions, links or prizes; genuine ones talk about a product. Each set has a few of
each, so a model can be fitted and scored in well under a second.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

PROMO = (
    "Subscribe to my channel for free gift cards http://example.com/free",
    "check out my channel please, subscribe and win a prize",
    "WIN CASH NOW call 0800 to claim your prize",
    "Visit my page for the best price on phones www.example.com/deal now",
    "Use my promo code SAVE20 for a discount, link in bio",
    "Free followers here, click the link http://example.org/x",
    "Amazing deals today only, grab yours before they are gone",
    "Huge sale on gadgets today only, grab yours fast",
)
GENUINE = (
    "This song reminds me of summer with my friends.",
    "The battery on my laptop lasts about seven hours.",
    "I love the chorus, it is so catchy and fun.",
    "Watched this with my sister, still a great video.",
    "The keyboard feels soft but I got used to it.",
    "Honestly the best part is the dancing in the middle.",
)
AUTHOR = "Made Up Person"  # must never reach anything the loaders return


_POOL = (
    "amber basil cobalt dune ember fjord grove harbor indigo juniper kettle lantern maple nectar orbit pepper quartz "
    "raven saffron tundra umber velvet willow xenon yonder zephyr acorn birch canyon delta"
)


def _varied(text: str, i: int) -> str:
    """The text with made-up words around it, so the copies of one line are not near-duplicates of each other."""
    rng = random.Random(i)
    pool = _POOL.split()
    return " ".join([*rng.sample(pool, 6), text, *rng.sample(pool, 6)])


def _rows(video: int) -> list[dict[str, str]]:
    rows = []
    for i, text in enumerate(PROMO):
        rows.append(
            {"COMMENT_ID": f"p{video}{i}", "AUTHOR": AUTHOR, "DATE": "", "CONTENT": f"{text} v{video}", "CLASS": "1"}
        )
    for i, text in enumerate(GENUINE):
        rows.append(
            {"COMMENT_ID": f"g{video}{i}", "AUTHOR": AUTHOR, "DATE": "", "CONTENT": f"{text} v{video}", "CLASS": "0"}
        )
    return rows


def write_raw(root: Path) -> Path:
    """The tree under root/raw, as ml/scripts/fetch_promo_data.py leaves it."""
    import pyarrow as pa  # type: ignore[import-untyped]  # no type hints
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    raw = root / "raw"
    youtube = raw / "youtube_spam" / "youtube"
    youtube.mkdir(parents=True)
    for number, name in enumerate(("Psy", "KatyPerry", "LMFAO", "Eminem", "Shakira"), start=1):
        with (youtube / f"Youtube0{number}-{name}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, ["COMMENT_ID", "AUTHOR", "DATE", "CONTENT", "CLASS"], lineterminator="\n")
            writer.writeheader()
            writer.writerows(_rows(number))
    sms = raw / "sms_spam" / "sms"
    sms.mkdir(parents=True)
    lines = [f"spam\t{_varied(t, i)}" for i in range(4) for t in PROMO]
    lines += [f"ham\t{_varied(t, i)}" for i in range(4) for t in GENUINE]
    (sms / "SMSSpamCollection").write_text("\n".join(lines) + "\nnot a row\n", encoding="utf-8")
    wiki = raw / "wikisqe"
    wiki.mkdir(parents=True)
    tagged = [_varied("The company is a world-leading provider of award-winning solutions.", i) for i in range(40)]
    pq.write_table(pa.table({"text": tagged[:30]}), wiki / "promotion.parquet")
    pq.write_table(pa.table({"text": tagged[30:39]}), wiki / "peacock_term.parquet")
    pq.write_table(pa.table({"text": tagged[39:]}), wiki / "marketing_material.parquet")
    plain = [_varied("The river flows north through the valley.", i + 100) for i in range(80)]
    pq.write_table(
        pa.table({"text": plain[:40] + tagged[:2], "label": [0.0] * 40 + [1.0] * 2}), wiki / "all_val.parquet"
    )
    pq.write_table(pa.table({"text": plain[40:], "label": [0.0] * 40}), wiki / "all_test.parquet")
    ott = raw / "ott_op_spam" / "op_spam_v1.4" / "op_spam_v1.4" / "positive_polarity"
    for kind, texts in (("deceptive_from_MTurk", PROMO), ("truthful_from_TripAdvisor", GENUINE)):
        folder = ott / kind / "fold1"
        folder.mkdir(parents=True)
        for i, text in enumerate(texts):
            (folder / f"x_hotel_{i}.txt").write_text(f"Hotel review: {text}", encoding="utf-8")
    pops = raw / "pops" / "pops_v1.0" / "paraphrased-opinion-spam-abc" / "POPS_v1.0" / "positive" / "fold1"
    pops.mkdir(parents=True)
    for i, text in enumerate(PROMO):
        (pops / f"d_hotel_{i}.txt").write_text(f"Paraphrased: {text}", encoding="utf-8")
    return raw
