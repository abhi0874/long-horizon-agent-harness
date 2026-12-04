# Horizon v1.1.1 review candidate

Slate & Ivory brings a slate navigation rail and action panels, an ivory workspace, and white reading surfaces to the existing local interface. The task list distinguishes pending, active, succeeded, failed and stopped tasks. The mobile composer reserves space for the review action while its fields scroll independently. Keyboard focus and the selected navigation destination have independent indicators.

The Python and frontend distributions carry version 1.1.1. The web contract remains at `/api/v1`. The screenshots use isolated browser-test catalogs. The 2036 history entry uses the memory fixture’s clock. The original Milestone 4 design plates and experimental records remain available for historical review. [Installation and operation](frontend.md) · [Screen gallery](ui-wireframes.md) · [Original review plates](images/horizon/)

## Local verification

The production export passed the five offline browser suites in Chromium and Firefox, including axe, responsive layout, keyboard focus and 44px target checks. Native Safari passed its core DOM workflow. At 320px and 390px the mobile composer scroll region ended above the review control, focused fields were visible, and the full target digest fit. The mobile composer and three running-workspace captures were refreshed for these corrections.

A manual VoiceOver retest was offered in an authenticated, isolated Safari Settings session. The exact spoken control names and roles remain unconfirmed for this candidate. The Safari DOM checks exercise navigation and the real session and approval flows. Physical mobile keyboards and device-specific zoom behavior remain unverified.

Local checks passed for the production build, generated API types, strict TypeScript, lint, 22 frontend tests, 401 Python tests at 83% coverage, 13 Docker integrations, 64 offline evaluations and 76 historical replays. The wheel and source distribution built offline and the installed wheel started in a separate environment.

## Empty-dashboard CI correction

The reviewed 239-file archive had SHA-256 `5b04dfe236324db3fa74bcd8aada96af96de0c7147ee3bdaf57bd5f382d34916`. Hosted Chromium read the Total runs card while it still showed a loading skeleton. The assertion waited for the independently fetched recent runs list. Holding the overview request open against a fresh local catalog reproduced the same blank result. The hosted job retained no browser trace or failure screenshot. [Failed assertion on Ubuntu](https://github.com/abhi0874/long-horizon-agent-harness/actions/runs/47322112444/attempts/1)

Three files differ from that archive. In `frontend/app/page.tsx`, the metrics now expose the same loading condition to assistive technology that draws their skeletons. In `frontend/tests/browser.mjs`, the test lets recent runs finish first, checks all four busy indicators, releases the real overview request, and checks the settled values. Empty counts display zero. Success rate displays a dash until there is a terminal run. The test also checks errors with and without a previous observation, and synchronizes the seeded count separately from the list. The third file is this release record.
