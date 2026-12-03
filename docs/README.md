# ShopSense documentation

The [project README](../README.md) shows what ShopSense does. Everything else is here.

## Run it

| Guide | What is in it |
| --- | --- |
| [setup.md](setup.md) | Install, every setting, run everything, check your machine, troubleshooting |
| [api-setup.md](api-setup.md) | Every outside service: its key, limits, terms and fallback, and how AI calls are routed |
| [database.md](database.md) | The optional database, sign-in, its tables and security |
| [deploy.md](deploy.md) | The hosted copy on Render and Vercel, and its limits |
| [drills.md](drills.md) | Checking that the app keeps working when parts fail |

## Understand it

| Document | What is in it |
| --- | --- |
| [modules.md](modules.md) | Every module, its input and output, fallback, time limit and settings (generated from the code) |
| [frontend-api.md](frontend-api.md) | Every route the backend serves the web app |
| [api/presearch.md](api/presearch.md) | The routes before a search, with examples |
| [frontend-design.md](frontend-design.md) | The look of the web app and why |
| [design/ui/](design/ui/README.md) | Every screen at two widths, in light and dark |
| [decisions/](decisions/) | Recorded decisions, such as the frontend's stack |

## Proof

| Folder or document | What is in it |
| --- | --- |
| [evaluation/](evaluation/) | Measured results, from the first baselines to the [final report](evaluation/final-report.md) |
| [testing/](testing/) | Mutation testing and every coverage exclusion with its reason |
| [reviews/](reviews/) | The QA review of each sprint, with evidence |
| [frontend-quality-report.md](frontend-quality-report.md) | The web app's first quality report (Sprint 1) |

## Understanding the users

| Document | What is in it |
| --- | --- |
| [elicitation/](elicitation/) and [elicitation-kit.md](elicitation-kit.md) | Findings, and the survey, interview and observation templates |
| [usability-test.md](usability-test.md) | The usability test plan |

## Build on it

- [CONTRIBUTING.md](../CONTRIBUTING.md): how to build a story, the ten build rules, review and Definition of Done
- [frontend/README.md](../frontend/README.md): the web app
- [ml/README.md](../ml/README.md) and [ml/MODELS.md](../ml/MODELS.md): the machine learning work and its model cards
- [supabase/migrations/README.md](../supabase/migrations/README.md): adding a database change
- [backlog/stories.yaml](../backlog/stories.yaml): every user story and its acceptance criteria

## History

[sprint-1-kickoff.md](sprint-1-kickoff.md) and [ci-frontend-e2e-proposal.md](ci-frontend-e2e-proposal.md) are kept as
they were written.
