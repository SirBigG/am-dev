# Scheduled browser parser jobs

Parser Studio now provides an optional command, separate from the desktop UI and Django runtime:

```sh
uv sync --extra browser --extra dev
.venv/bin/python -m agromega_parser_studio.browser_worker --job /absolute/path/job.json --force --dry-run --output preview.json
.venv/bin/python -m agromega_parser_studio.browser_worker --job /absolute/path/job.json --force
```

The worker uses the installed Google Chrome through Playwright's `chrome` channel. Each vendor gets a fresh isolated context; it never attaches to the operator's browser, copies browser cookies, or passes the AgroMega token into a vendor context. It waits for ordinary site JavaScript/catalog rendering without CAPTCHA solving or stealth options. A security challenge that does not complete normally fails the run.

The job names an existing Parser Studio keyring profile and exact base URL. Its source entries pin source ID, company ID, category ID, URL and SHA-256 of the qualified effective parser map. The API token stays in the OS keyring. The worker checks company/source activity, current configuration, due state and leases, and only processes explicitly pinned sources. `--source ID` restricts the existing job; it cannot add an unpinned source. `--force` is for an authorized one-time refresh, while scheduled jobs omit it.

Item-scoped XPath maps, same-origin pagination, page limits, duplicate identity checks and count/price expectations are applied before submission. Empty pages and truncated/looping/cross-origin pagination fail. Results include the actual parser map, use the existing server lease/results contract and idempotent result retries, and require source receipt/lease readback. A lost or 5xx result response is not overwritten by a failure receipt. A process lock prevents overlapping copies of the same job. Routine JSONL logs omit products and credentials; explicit preview output contains the inspected products.

## Ukrainian seller labels

A job may supply `name_overrides`, keyed by exact product URL. `require_name_override=true` stops the source on an unreviewed new designation instead of silently importing a Russian name or inventing a cultivar. Original source names remain in raw observations. Product URLs and server product IDs stay stable. These are reviewed seller-label translations, not assertions of registered cultivar identity.

BNP's language links call Google Translate; a separate native Ukrainian catalog was not found. Its 15 reviewed labels are translated in the local job. The source XPath still reads the original document so automatic translation never controls identity.

## Current local installation and evidence

On 2026-11-15 the bean job was installed as the user LaunchAgent `com.agromega.bean-browser-worker`, polling every 3600 seconds and respecting server due times. It contains only sources 134 (BNP, 10080 minutes) and 135 (GL Seeds, 1440 minutes). Configuration, lock and logs are under `~/Library/Application Support/AgroMega Parser Studio/browser-jobs/beans/`. The LaunchAgent is under `~/Library/LaunchAgents/`. It invokes the Studio virtual environment; keep the `browser` extra installed when refreshing that environment. The Mac must be awake with the user logged in and its keyring available.

A real forced run submitted 15 BNP catalog rows with Ukrainian labels and 18 GL Seeds priced rows. A launchd-owned invocation then exited 0 after authenticating and correctly skipping both sources because they had just been refreshed. This verifies scheduler invocation and keyring/API access; it does not claim that a later due-time run has already happened.

Sempochta source 138 was created and 60 available offers imported from an original Ukrainian browser DOM capture of all 175 rows. Its headless fresh context did not pass the automatic vendor verification, although the operator's ordinary browser did. It is deliberately excluded from this unattended job. A successful manual browser capture is not proof of unattended compatibility.

Validation: all 57 local Studio tests passed, including 13 worker tests with real Chrome JS rendering/pagination and API-boundary failure cases; Ruff passed. Exact content/API snapshots, parser previews, source attempts, scheduler status and rollback notes are retained in the `am-content/content_refresh_runs/20261115-browser-parser-automation/` run.

To stop the local schedule without deleting imported products:

```sh
launchctl bootout "gui/$(id -u)/com.agromega.bean-browser-worker"
```

Restart it with `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.agromega.bean-browser-worker.plist"`. Production source `active=false` independently suspends that source. A scheduled source marked inactive or leased is skipped. Neither action deletes products, price observations or matching decisions.
