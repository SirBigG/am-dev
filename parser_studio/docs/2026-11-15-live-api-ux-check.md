# Live API and native UX check — 2026-11-15

Target: `https://agromega.in.ua/`, using the existing Studio profile and OS-keyring token. Native PySide6 application on macOS; no demonstration data or offscreen rendering in this check.

## Verified

| Surface | Observed result |
| --- | --- |
| Connect and catalog | 133 sources, 64 companies; cursor loading includes source IDs above 100 |
| Categories | Full taxonomy returned 202 entries |
| Edit source | Live source #1 populated company/category, schedule, version and explicit parser-map override; `stored_parser_map` is deployed |
| Edit company | Live company #59 populated name, website, slug and location |
| New source | Starts inactive, requires explicit ownership/URL, inherits company map by default; missing fields produce inline feedback |
| New company | Form opens; live location prefix lookup for `Київ` returns eight matches; selecting a match fills its location ID |
| Attempts | Source #1: six records |
| Products | Source #1: 139 records |
| Prices | Source #1: 459 records; Next moved from page 1 to page 2 |
| Source search | `agrico` narrows the catalog to source #127 |
| Local JSON preview | Source #127 returned 12 products, no duplicate merges, null price fields; UI explicitly reports no data submitted |
| Management metadata | Authenticated OPTIONS returned HTTP 200 for company/source collection and detail URLs. Collections advertise POST, details PUT/PATCH; authorized POST/PUT metadata is present for the saved token |

No POST, PUT, PATCH, DELETE, lease, result or failure requests were sent to production during this check. Form cancel/validation and local preview were exercised; successful writes, write-time conflicts and server validation were not tested against live data. OPTIONS metadata is evidence of deployed routes and authorization checks, not proof that a particular write payload will succeed.

## UX findings and fixes

macOS QFormLayout kept URL and text inputs at a narrow native size hint, leaving substantial blank space. The source JSON editor also wrapped long XPath selectors excessively. Forms now grow fields across their available width; dialogs are wider; JSON uses a fixed-width font and horizontal scrolling. Missing-field messages identify the fields to complete. Reopened the actual application and visually verified the wider company and source forms. All 36 automated tests and Ruff passed after the changes.

The workflow is usable for trusted technical operators. Remaining UX opportunities: searchable company/category selectors, company-list search, a guided selector editor instead of raw JSON, and a permanent macOS app launcher. Native QA used a temporary `.app` wrapper around the existing virtual-environment entrypoint; no packaging or dependency changes were introduced.

Studio was left open, connected to production, displaying the 12-product Agrico local preview. No live records were created or changed.
