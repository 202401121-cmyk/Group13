# Frontend design (S6-26, US-33)

ShopSense's screens follow the look and motion of a reference site we studied on 2 December 2026: its colours, type
scale, spacing, layout patterns and step-by-step animations. We rebuilt everything in our own code with our own
words. Nothing was copied from the reference: no logo, image, illustration, icon, wording, code or downloaded file,
and its name appears nowhere in the app. This page records what we measured, the tokens we built from it and how each
of our pages maps to a pattern.

Screenshots of every page at 1440 px and 390 px are in [docs/design/ui/](design/ui/). The README there explains
each one.

## 1. What we measured

We read these values from the reference's computed styles in a desktop browser at 1440 px and 390 px.

### Colour

| Role | Reference | Ours (token) |
|---|---|---|
| Page canvas | `#FAFAFA` | `--background` `#FAFAFA` |
| Text | `#202020` | `--foreground` `#202020` |
| Secondary text | `#5A5A62` | `--muted-foreground` `#5A5A62` |
| Small capital labels | `#888E96` (3.3:1, below AA) | `--eyebrow` `#5A5C6E` (5.9:1; 5.4:1 on the hero wash) |
| Hairlines and frame | `#E2E8F0`, `#D9DAE5` | `--border`, `--frame` `#E2E8F0` |
| Links | `#0278D5` (4.4:1 on the canvas) | `--primary` `#0670C7` (4.85:1) |
| Brand accent (lines, dots, meters) | `#00ADE4` | `--glow` `#00ADE4`, never on text |
| Stat pill | `#00ADE4` at 12% | `--primary-soft` `#E3F5FC` |
| Solid button | `#000` / `#141414`, white text | `--cta` `#141414` |
| Done badge | `#448600` on `#F8FFEB`, edge `#C8EF8C` | `--success` `#3F7A00` on `#F5FDE6` |
| Running badge | amber `#CF8400` on `#FEF3E0` | `--running-foreground` `#8A5200` on `#FDF3E0` |
| Error | `#B91C1C` | `--destructive` `#B91C1C` |
| Hero wash | `linear-gradient(#E2EAF0, transparent)` | `--gradient-ambient` |
| Dark band and footer | `#14120B`, `#0B0D0F` | `--ink` `#14120B`; dark theme `--background` `#0B0D0F` |

The reference has no dark theme. Ours keeps one: it is built on the reference's footer colours, with a near-black
canvas `#0B0D0F` and lighter blues for links. Every pair of text and surface is at least 4.5:1, and every control's
edge at least 3:1, in both themes. `src/test/contrast.test.ts` checks this, including the labels on the hero wash at
its darkest (`--wash-top`), the step states and the solid button.

### Type

| Use | Reference | Ours |
|---|---|---|
| Display serif | "Stkbureauserif Book", 400, a commercial typeface | **Newsreader** 400 (Production Type, SIL OFL 1.1) |
| Body and UI | Geist 400/500 | Geist (Vercel, SIL OFL 1.1): the same family |
| Labels and code | Geist Mono 500, 12 px, +1 px tracking, capitals | Geist Mono (SIL OFL 1.1): the same family |
| Hero heading | 64 px / 70.4 px, −1.66 px | 44 → 64 px / 1.1, −0.026 em |
| Section heading | 40 px / 48 px, −0.4 px | 32 → 40 px / 1.2, −0.01 em |
| Small heading | 32 px | 28 → 32 px |
| Lead | 18–20 px, `#5A5A62` | 18–20 px, `--muted-foreground` |
| Body | 16 px; nav links 13.5 px / 500 | the same |

**Why not the reference's serif.** Its display face is a paid, licensed typeface. Serving a copy from our site would
break its licence, and the task also forbids downloaded files. We compared four open serifs at hero size against it:
Newsreader, Source Serif 4, Literata and Instrument Serif. Newsreader matched best in width, contrast and letter
shapes. Geist and Geist Mono are the reference's own body and mono families, so those match exactly.

All three families are served from our own `/assets`, as before (F-16). `scripts/subset_fonts.py` cuts the small
files. Newsreader's optical-size axis is kept from 18 to 72, which keeps its file at 23 KB. The home page downloads
about 50 KB of fonts, under the 60 KB budget.

### Space, layout and surfaces

- **Content width:** 1300 px, with 72 px side margins at desktop, 32 px at tablet and 20 px on a phone
  (`page-container`).
- **The frame:** each band sits between two vertical hairlines 18 px in from the window, with a hairline across its
  top (`section-frame`). Below 1024 px the side rules go.
- **Spacing:** steps of 4, 8, 12, 16, 24, 32, 40, 48, 64, 80 and 96 px. Bands use 64–96 px of vertical padding.
- **Corners:** 8 px on buttons and inputs, 6 px on badges and pills, 12 px on cards, 16 px on large panels
  (`--radius: 0.5rem`).
- **Borders and shadows:** 1 px hairlines. A card's only shadow is `0 8px 8px rgb(0 0 0 / 4%)`. Buttons are flat.
- **Navigation:** a full-width white bar 68 px tall with a bottom hairline. Links are 13.5 px, weight 500, grey. The
  right side holds sign-in, then an outline button and a solid near-black button.
- **Footer:** near-black, with column headings in mono capitals and grey links that turn white on hover.

### Motion

| Pattern | Reference timing | Ours |
|---|---|---|
| Easing | `cubic-bezier(.16, 1, .3, 1)` | `--ease-out`, the same curve |
| A line or card arriving | 0.3–0.55 s, staggered 130–650 ms | `step-in` 450 ms; `rise-in` 600 ms |
| Running step | a spinner turning every 0.9 s; a light sweeping the card's top edge every 1.8 s | `animate-spin`; `step-sweep` 1.8 s, linear |
| Text shimmer while thinking | background position, 1.5–1.8 s | not used: it changes how text is painted |
| Card hover | border colour and shadow, 0.3 s | `.interactive-card`: border and shadow, 250 ms |
| Accordion | max-height 0.3 s ease | native `<details>`, the chevron turns |
| Section reveal | opacity and 4–10 px rise, 0.4–0.5 s | a 10 px rise, 500 ms, with no fade (F-13) |
| Stat pill | still | still |

Two of our own rules are stricter than the reference:

- **Nothing that holds text fades (F-13).** Text at part opacity fails contrast while it is fading. So every entrance
  only moves, and only three old keyframes touch opacity: the typing cursor, and the status dot and the connecting
  line of the stage strip. `src/test/no-text-fades.test.ts` and `e2e/quality/first-frame.spec.ts` enforce this.
- **Motion animates `transform` only.** Every loop stops for reduced motion, and it runs only while it is on screen
  (`data-motion-loop`). Nothing blocks input.

## 2. Components

The tokens are CSS variables in one place, `src/styles.css`. Pages are built from these components:

| Component | File | Pattern |
|---|---|---|
| `pillButton` (primary, outline, ghost, link) | `components/shopsense/pill-button.ts` | solid near-black and outline buttons, 8 px corners, at least 44 px tall |
| `Badge` (eyebrow), `SectionHeading`, `Card`, `BrandMark` | `components/shopsense/ui.tsx` | the small capital label, the serif section heading, a card |
| `FramedSection`, `StatStrip`, `FeatureList`, `ChipRow`, `PromiseGrid`, `BadgeRow` | `components/shopsense/sections.tsx` | the frame, the stat strip, a feature list, chips, a bordered grid, check tiles |
| `StepCard`, `StateBadge` | `components/shopsense/live-panel.tsx` | the console panel's step cards and their state badges |
| `StepDemo` | `components/shopsense/StepDemo.tsx` | the home page's labelled illustration of a search: it runs once, in 4.4 s, then stays finished (WCAG 2.2.2) |
| `PageShell`, `Navbar`, `Footer`, `PageHero` | `components/shopsense/` | the navigation bar, the footer, a page's hero |
| `Notice`, `StatusBadge`, `Meter`, `ConfidenceIndicator`, `Disclosure` | `components/results/primitives.tsx` | notices, state labels, tile meters, accordions |

CSS utilities: `eyebrow`, `section-frame`, `page-container`, `stat-pill`, `band-ink`, `step-card`,
`animate-step-in`, `meter-fill` and `animate-tier-in`.

## 3. Pages and the pattern each one follows

Each page below calls a working backend. The redesign changes no API call, adapter, stream, auth, re-rank or parity
logic in `src/lib/`.

| Route | What it calls | Pattern |
|---|---|---|
| `/` | none until the request box hands over to `/research` | hero with the wash and the evidence picture; stat strip; feature rows with the live-panel illustration and the receipt; the promise grid with check tiles; the dark closing band with the request box |
| `/research` | `getRequestService()`: intake, what we understood | page hero; the request form and the understanding panel as framed cards |
| `/s/$sessionId/criteria`, `/criteria` | interview service: criteria, the rubric editor | framed cards, list rows with hairlines |
| `/s/$sessionId/questions` | interview service: the turns | a question card with answer buttons and an exact box, and the progress bar |
| `/s/$sessionId/brief` | interview service: the brief | brief sections as bordered rows; the start button |
| `/s/$sessionId/results`, while running | research service: the run and its event stream | the console panel: one step card per stage, from the stream's own events only, each running then done with the time we saw it take (only for a stage we saw start: after a reload, a stage already running gets no time); sources tick in as stat pills |
| `/s/$sessionId/results`, finished | research service: the result, evidence, re-rank, compare | result cards with tile meters that fill once on arrival; groups that slide in; the source drawer; notices |
| `/my-searches`, `/my-searches/$searchId` | auth and account services | a list with hairline rows; the saved result as above |
| `/account`, `/account/deleted` | auth, account and memory services | framed cards; the memory list; dialogs |
| `/sign-in` | auth service | a centred card on the wash |
| `/about`, `/features`, `/faq`, `/contact`, `/privacy` | none (information) | page hero; framed bands; the FAQ as a bordered accordion |
| not found, error | none | the lost page, restyled |

No page, feature or figure was invented. The home page's two pictures are labelled "Example result" and "Illustration
· not a live search", and the evidence picture now shows no figures. The stat strip's values come from the app's own
rules: the number of stages in `src/lib/results/progress.ts`, the 24-hour Reddit limit and the data-class routing
(decisions D-51 to D-53).
