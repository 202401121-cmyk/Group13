# Screens after the S6-26 redesign

Every screen at 1440 px and 390 px wide, in light and dark. Each file is named `<screen>-<width>-<theme>.webp`. The 1440 px
shots are saved at half size to keep the repository small.

To take them again, from `frontend/`, with the app built and served in mock mode:

```bash
SCREENS_DIR=../docs/design/ui-raw npx playwright test e2e/design --project=chromium
```

The spec writes JPEGs. These files were converted to WebP (quality 60) afterwards.

The reference patterns are described in [docs/frontend-design.md](../../frontend-design.md), section 1. We keep no
screenshots of the reference site here: its pages, images and wording are its own. Each note below names the pattern
a screen follows and what was checked against it.

| Screen | Pattern it follows | Note |
|---|---|---|
| `home` | hero with wash; stat strip; framed feature rows with a live panel; bordered promise grid with check tiles; dark closing band | The headline is set in the serif at 64 px with −0.026 em tracking. The stat values come from the app's own rules. Both pictures are labelled as examples. |
| `request` | page hero, a large bordered card for the form | The field has 12 px corners and a blue focus ring. The example chips have 8 px corners. |
| `understood` | a framed card with hairline rows and small capital labels | Edit buttons stay 44 px tall. |
| `criteria` | a framed card with hairline rows | |
| `questions` | a question card, outline answer buttons, a thin progress track | The chosen answer is solid near-black with a check, so it isn't shown by colour alone. |
| `brief` | bordered sections, hairline rows, the solid start button | Each slider keeps its number box. |
| `research-progress` | the console panel: one step card per stage, running then done | Only stages the stream sent change state. A time shows only for a stage the screen saw start, and sources tick in as pills. |
| `results`, `results-rerank` | result cards with tile meters; groups that slide in; bordered notices | The score meter fills once. The "Change what matters" panel is a raised card. |
| `results-disputed`, `results-couldnt-check`, `results-empty` | the same cards and notices | Each state keeps its word as well as its colour. |
| `results-gone`, `not-found` | the lost page under the 68 px bar | |
| `about`, `features` | page hero; framed bands; bordered grids | |
| `faq` | the bordered accordion | The rows have a top hairline and generous padding, and the chevron turns. |
| `contact`, `privacy` | page hero; bordered grid; hairline sections | |
| `sign-in` | a centred bordered card on the wash | |
| `account`, `my-searches` | page header with a small capital label; framed cards; hairline lists | |
| `saved-search` | the results layout under a bordered "Saved…" card, then the share panel | The share panel is a bordered card with 8 px controls. It is hidden when printed. |
| `shared` | the results layout with a bordered note that the results are read-only | Same container and headings as a saved search. |
