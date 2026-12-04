# Horizon v1.1.1 review candidate

Slate & Ivory brings a slate navigation rail and action panels, an ivory workspace, and white reading surfaces to the existing local interface. The task list distinguishes pending, active, succeeded, failed and stopped tasks. The mobile composer reserves space for the review action while its fields scroll independently. Keyboard focus and the selected navigation destination have independent indicators.

The Python and frontend distributions carry version 1.1.1. The web contract remains at `/api/v1`. The screenshots use isolated browser-test catalogs. The 2036 history entry uses the memory fixture’s clock. The original Milestone 4 design plates and experimental records remain available for historical review. [Installation and operation](frontend.md) · [Screen gallery](ui-wireframes.md) · [Original review plates](images/horizon/)

## Local verification

The production export passed the five offline browser suites in Chromium and Firefox, including axe, responsive layout, keyboard focus and 44px target checks. Native Safari passed its core DOM workflow. At 320px and 390px the mobile composer scroll region ended above the review control, focused fields were visible, and the full target digest fit. The mobile composer and three running-workspace captures were refreshed for these corrections.

A manual VoiceOver retest was offered in an authenticated, isolated Safari Settings session. The exact spoken control names and roles remain unconfirmed for this candidate. The Safari DOM checks exercise navigation and the real session and approval flows. Physical mobile keyboards and device-specific zoom behavior remain unverified.

Local checks passed for the production build, generated API types, strict TypeScript, lint, 22 frontend tests, 401 Python tests at 83% coverage, 13 Docker integrations, 64 offline evaluations and 76 historical replays. The wheel and source distribution built offline and the installed wheel started in a separate environment.
