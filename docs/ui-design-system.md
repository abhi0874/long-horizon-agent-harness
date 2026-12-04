# Horizon · design system

## Slate & Ivory refinement

An ivory workspace frames white reading surfaces. Deep slate anchors navigation and the action panels for creating and reviewing a run. Keep chart axes, table headings and secondary metadata quiet so that measured values, pending decisions and selected rows are easy to find. The rising half-disc mark, locally bundled Geist and Lucide icons carry across the screens.

| Surface or role | CSS token | Value |
| --- | --- | --- |
| Navigation and dark action panels | `--rail`, `--panel-dark` | `#202C38`, `#263543` |
| Workspace and content cards | `--canvas`, `--white` | `#F6F4EE`, `#FFFFFF` |
| Primary and secondary text | `--ink`, `--muted` | `#202B36`, `#56636C` |
| Separators and keyboard focus on light surfaces | `--border`, `--focus` | `#D9DDD9`, `#315E80` |
| Informational and success accents | `--blue`, `--sage` | `#DFEBF2`, `#E2EBE1` |
| Memory and attention accents | `--lavender`, `--cream` | `#E8E4F0`, `#F2EAD6` |

Give every status a text label. Reserve monospace for code, hashes and other exact identifiers. Preserve a visible focus ring on both surface tones, at least 44 × 44 CSS pixels for controls and label-backed checkbox targets, and the operating system’s reduced-motion preference. The compact layout reserves a separate bottom strip for the composer action. [Browser verification and captures](frontend.md)

## Typography and controls

The selected rail destination has an inset edge. Hover highlights other destinations, and keyboard focus adds a separate outline. Completed tasks use a checkmark, active tasks a dotted circle and pending tasks an empty circle. Every task also carries its recorded status as text.

Geist variable locally bundled with its OFL notice, Geist/system monospace fallback for hashes and code. Use tabular figures for budgets. Desktop title 32/38 semibold, card title 18/24 semibold, major metric 32/38, body 15/23, labels 13/19, metadata 12/18. Limit reading lines to 72 characters. Spacing uses 4, 8, 12, 16, 24, 32 and 48px. Cards use 20px radius (16px on narrow screens), controls 10px, canvas 24px. Hairlines distinguish sections. Reserve a subtle shadow for floating menus. Outline Lucide icons are 18–20px at 1.75px stroke. Pair semantic states with a label and icon. Light is the release theme. High contrast, forced colors and OS motion preferences take precedence. Secondary dark theme is deferred.

### Composition and components

At 1280px use a 204px expandable rail (72px collapsed), 32px canvas padding and a 12-column grid with 16px gaps. At 768–1099px use the collapsed rail, 24px padding and a six-column grid. Below 768px use a labeled menu button, focus-trapped navigation drawer, one column, 16px padding and full-width bottom action bars that reserve scroll space. Keep goal, approval payload, cancellation and error recovery reachable at 320 CSS pixels and 200% zoom. Only code, wide native tables and timelines may scroll within labeled regions.

| Component | Anatomy and behavior |
| --- | --- |
| Shell | Wordmark, active destination with pale background/inverted icon, labeled rail toggle, settings anchored below navigation. In collapsed state every icon has an accessible name and tooltip. Recent run selections are scoped by run. |
| Metric / chart | Title, large value, unit/denominator, measurement interval. Unavailable values use “Unavailable”. Suppress lines through missing samples; one sample is a dot. Recharts provides keyboard-accessible table toggle and UTC time labels. |
| Buttons and inputs | Customize shadcn Button, Input, Select, Switch, Tabs, Sheet, Dialog and Tooltip. Main action uses dark ink on blue or white on slate. Use visible labels, field help and inline errors linked by aria-describedby. Keep Save distinct from Execute. |
| Approval | Cream surface with task, tool, exact changes, full digest details, expected state and budget. Review full sensitive action before enabling grant. Separate Approve and Deny, default focus on review text. Stale revision disables both until refreshed. |
| Resource rows | Icon, primary text, secondary provenance and right-aligned status or measured value. Show full hash on explicit expansion. Long strings wrap without displacing actions. Code uses horizontal scrolling. |
| Palette | Cmd/Ctrl+K opens a labeled dialog with combobox and listbox. Arrows select, Enter navigates, Esc returns focus. Available commands mirror navigation and current scope; sensitive commands open review screens. |
| Feedback | Shape-matched skeletons with aria-busy and no invented numbers. Empty collections explain the cause and one next action. Errors show a safe reason and retry only for reads. Busy workers, stale snapshots, offline providers and session expiry get distinct messages. |

Use short color transitions for interactive feedback. Disable nonessential animation and skeleton shimmer under reduced motion. Tooltips open on focus and hover, close on Esc and duplicate no essential information. Include a skip link, logical headings, visible focus on slate, ivory and tinted surfaces, 44px targets and live announcements for pauses/completion only. Keep screen reader users in control of timeline announcements. Verify WCAG AA text contrast (4.5:1 normal, 3:1 large), 3:1 control/focus boundaries, keyboard order, color independence and mobile zoom against every component state. [Acceptance tests](milestone-4-plan.md)
