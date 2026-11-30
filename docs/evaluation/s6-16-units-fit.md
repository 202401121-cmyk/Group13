# A claimed value is used only when its unit fits its criterion (S6-16: US-14, US-17)

**The finding (Sprint 5 review, observation 1):** the live best match, "acer aspire go 15", showed Battery Life "2 years",
marked verified, from a Reddit post. That reads like a warranty, not hours of use per charge. It was the only scored
criterion, so it alone ranked the laptop first.

## What changed

- **Each measured criterion states the units it accepts** (`backend/config/criterion_units.yaml`):
  - its units, the first being the one its range is in;
  - a believable range;
  - what it means, in a few public words.
  - A set (a category or family) can measure it differently. For example, a smartwatch's battery life is in days,
    0.5 to 60.
- **Which row a criterion takes** (`app/decide/units.py`, `criterion_units`):
  - a generated criterion takes the row of the fixed criterion it stands for, found as its direction is found;
  - a key that ends in a unit ("ram_gb") accepts that unit's kind;
  - a criterion with no row, such as an opinion, takes any value, as before.
- **Extraction checks each claimed value** (`app/extract/parsing.py`), for both extract and enrich's fact look-ups.
  - **Kept:** when its unit, or one its value states, is accepted and the value is inside the range.
  - **Moved:** to the one other criterion of the search whose units it fits and whose name the quote says. For
    example, "10 years warranty" given as a capacity goes to `warranty_length`.
  - **Dropped otherwise,** with a count in the log, never the page's words.
  - A value with no unit we know ("2 full days", "₹/year"), or with no single number, is kept: nothing says it is the
    wrong kind.
  - A hard rule's or spec key that ends in a unit ("battery_mah", "ram_gb") is judged by that unit's kind, so a
    battery's capacity is never read as hours. A price never is: `rupee_price` reads "25k" and "1.2 lakh" its own way.
  - Some categories measure a battery life their own way: an analog watch in years (a cell), a toothbrush in days or
    weeks, a smartwatch from 0.2 days (10 hours with GPS).
  - The new unit names (years, months, decibels, atmospheres, tons) are read for this check only. Rules, verify and the
    browser's re-filter read units exactly as before.
  - Units convert only within one kind. "2 days" is 48 hours and allowed, but years, months, decibels and tons convert
    to nothing, so years are never hours.
- **The extraction prompt** names each measured criterion's units, from config only (public text):
  "battery_life: How many hours it runs on one charge during real work, ... (h, min or days)". The system prompt adds
  "Only in its line's units."
  - **The meaning** goes on the line too where there is room: "power: ... (W or kW: how much power it draws)".
  - **The room:** a line may reach 142 characters, the longest line before this change. A prompt of ten such lines
    must still fit Groq with a capped page whole (`tests/unit/llm/test_data_block.py`), and the meaning on every line
    did not fit. So 60 lines carry their units and 2 their meaning too. Each definition already says what the
    criterion means ("on one charge").
  - The Reddit token budget still holds the same number of threads.
- **The criteria step** keeps a generated criterion's unit only when code knows it and the criterion accepts it;
  otherwise it is left out, with the key in the log.

## Golden cases (`backend/tests/golden/extract/cases/`)

| Case | Claimed for | Outcome |
|---|---|---|
| "comes with 2 years of warranty" | battery life, laptop | dropped |
| "a 2-year battery lifespan" | battery life, laptop | dropped |
| "lasts 2 days between charges" | battery life, laptop | kept (48 hours) |
| "ran for 10 hours" | battery life, laptop | kept |
| "up to 18 hrs" | battery life, laptop | kept |
| "a 15.6 inch screen" | weight, laptop | dropped |
| "8 GB of 3200 MHz memory" (a Reddit thread) | RAM (`ram_gb`), laptop | dropped |
| "10 years warranty on the compressor" | capacity, refrigerator | moved to `warranty_length` |

## Replay of the five recorded runs

`python -m evals.units_replay --write`. Record: `backend/evals/results/s6-16-units-replay.json`.

| Recording | Claimed values, before → after | Values changed | Top picks, before → after |
|---|---|---|---|
| Air fryer | 12 → 12 | none | same |
| Earbuds | 1 → 1 | none | same |
| Laptop | 37 → 37 | none | same |
| Smartwatch | 19 → 19 | none | same |
| Smartphone | 47 → 44 | 3 | vivo T5x, POCO X8 Power 5G, REDMI Note 15 SE 5G → Motorola Edge 60 Fusion, OnePlus N6 5G, vivo T4 5G |

- **Smartphone:**
  - **What went:** three battery capacities, "7000 mAh", "6000 mAh" and "7200 mAh", given as battery life, which our
    definition says is hours of use on one charge.
  - **The result:** Motorola Edge 70 Fusion's battery life is now "over 9 hours", from another source. Samsung Galaxy
    F70 Pro 5G and vivo T5x have none. vivo T5x had ranked first on its 7200 mAh.
- **The quality gate's measures are unchanged:** survival 0.9922, 136 claims kept. On the smartphone pages, three
  claims the per-page limit used to cut are kept in place of the three dropped ones.

## Open

- **Battery capacity:** a phone's battery capacity (mAh) is no longer read as its battery life. A
  `battery_capacity` criterion, or an mAh row, would be a team decision for decide (Om) and criteria.

## Records rebuilt from the recordings

Two committed records are built from the same recordings, so the smartphone change reaches them too. Each was
regenerated by its own script:

- `backend/evals/results/unchecked-tier.json` (`python -m evals.unchecked_tier`): the smartphone leader is now
  Motorola Edge 60 Fusion. Nothing else changed.
- `frontend/src/test/fixtures/parity.json` (`python -m scripts.export_parity_cases`): the browser's re-rank cases. The
  frontend parity test passes on them (110 tests).
