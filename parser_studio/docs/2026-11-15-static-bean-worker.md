# Daily HTTP bean sources — 2026-11-15

Agrosam company74/source139 and Vladis company75/source140 qualified using ordinary HTTP, without a CAPTCHA during qualification. Six orderable bean records each; unrelated peanut product excluded. Names retain packaging. Agrosam uses current prices excluding strikethrough prices. Vladis conservatively uses minimum prices because configurable products can combine pack sizes. Company descriptions are brief Ukrainian prose with no contacts, addresses or links. GL Seeds70, New Seeds71 and Sadyba72 descriptions cleaned and read back without changing other company fields.

## Runtime

Separate local LaunchAgent `com.agromega.bean-static-worker` polls every3600seconds; source interval1440minutes determines when each source runs. Runtime Python is this project's `.venv/bin/python`, module `agromega_parser_studio.static_worker`. Saved profile `Local AgroMega`, production base `https://agromega.in.ua/`; token stays in OS Keychain. Config, lock and JSONL events: `~/Library/Application Support/AgroMega Parser Studio/browser-jobs/bean-static/`. Plist: `~/Library/LaunchAgents/com.agromega.bean-static-worker.plist`.

The user must be logged in, Mac awake, network and Keychain available. This is a local job, not a deployed server cron. Existing BNP/GL browser job remains separate. Cancelled Sempochta is excluded. Vendor protection/layout changes can fail future runs and require requalification.

## Guards and limits

Explicit static source type, pinned ownership/category/URL/parser-map hash, active/due/lease checks, process lock, minimum/maximum counts, product URL origin, positive finite UAH prices, API idempotent submission and receipt/readback. An empty challenge page cannot be a successful snapshot. No CAPTCHA solving or browser session import. `snapshot_complete=false` deliberately avoids deactivating old records on partial observations; updates do not certify stock for old missing items. Max one catalog page qualified per source; requalify selectors/pagination if catalogs expand. Do not force ambiguous cultivar matches. Olga and JaguarF1 unsupported associations removed; offers preserved.

## Evidence

First forced actual API run accepted6+6 records, created6+6 price-history rows, released leases and read back counts. Launchd-owned invocation exited0 and correctly skipped both newly refreshed sources. Entire Studio suite67passed; focused static suite10passed after formatting; Ruff passed. Production public company pages74/75 and revised pages70/71/72 returned200.

Run artifacts: `/Users/andriihots/Documents/am-content/content_refresh_runs/20261115-bean-sellers-static/`, including qualified payloads, creation receipts, first-run.json, public snapshots and readbacks. No credentials saved in artifacts. Initial source POST returned400 for string max_pages; existing company receipt was reused, config corrected to integer, inventories checked before retry, no duplicate created.

Stop: `launchctl bootout gui/$(id -u)/com.agromega.bean-static-worker`. Restart: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agromega.bean-static-worker.plist`. Inspect: `launchctl print gui/$(id -u)/com.agromega.bean-static-worker` and events.jsonl. Do not change pinned IDs/maps without requalification. No commit, push or server deployment performed.
