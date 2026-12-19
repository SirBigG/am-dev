"""Bounded, profile-authenticated browser parser jobs; no Django/database access."""

import argparse
import fcntl
import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from .api import ParserApiError
from .config import ProfileStore
from .parser import deduplicate_products, document_base_url, max_pages, next_page_url, parse_html


def checksum(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def same_origin(left, right):
    a, b = urlparse(left), urlparse(right)
    return a.scheme == b.scheme == "https" and a.netloc == b.netloc and not b.username and not b.password


def validate_spec(source, company, spec):
    expected = {"id": spec["source_id"], "company_id": spec["company_id"], "category_id": spec["category_id"],
                "url": spec["url"], "source_type": "browser"}
    if any(source.get(key) != value for key, value in expected.items()):
        raise ValueError("Source identity differs from the pinned job; operator review required.")
    if not company.get("active") or company.get("id") != spec["company_id"]:
        raise ValueError("Pinned company is inactive or differs from the job.")
    if not same_origin(spec["url"], spec["url"]):
        raise ValueError("Job URL must be HTTPS without embedded credentials.")
    if checksum(source.get("parser_map") or {}) != spec["parser_map_sha256"]:
        raise ValueError("Parser configuration differs from the qualified job.")


class BrowserSourceRunner:
    """The optional browser instance is injected, keeping tests independent of installed browsers."""

    def __init__(self, browser, timeout=30000):
        self.browser = browser
        self.timeout = timeout
        self.pages = []

    def preview(self, source, spec):
        if source.get("source_type") != "browser":
            raise ValueError("Browser worker only accepts browser sources.")
        config = source.get("parser_map") or {}
        if not config.get("item"):
            raise ValueError("Browser source requires an item XPath.")
        context = self.browser.new_context(locale="uk-UA", ignore_https_errors=False)
        page = context.new_page()
        visited, products = set(), []
        self.pages = []
        current = source["url"]
        try:
            for index in range(max_pages(config)):
                if current in visited or not same_origin(source["url"], current):
                    raise ValueError("Pagination loop or cross-origin page URL.")
                visited.add(current)
                response = page.goto(current, wait_until="domcontentloaded", timeout=self.timeout)
                if response is None or response.status >= 400 or not same_origin(source["url"], page.url):
                    raise ValueError("Vendor browser navigation failed or redirected outside the source origin.")
                page.locator("xpath=" + config["item"]).first.wait_for(state="attached", timeout=self.timeout)
                content = page.content()
                base = document_base_url(content, page.url, config)
                from urllib.parse import urljoin

                rows = parse_html(content, config)
                if not rows:
                    raise ValueError("No products on a catalog page; refusing an empty/blocked snapshot.")
                for raw in rows:
                    if not raw.get("name"):
                        raise ValueError("Selected product has no name.")
                    link = urljoin(base, raw.get("product_url") or raw.get("link") or "")
                    if not same_origin(source["url"], link):
                        raise ValueError("Product URL is absent or outside the source origin.")
                    original_name = raw["name"]
                    overrides = spec.get("name_overrides", {})
                    if spec.get("require_name_override") and link not in overrides:
                        raise ValueError("New seller designation requires Ukrainian name review.")
                    name = overrides.get(link, original_name)
                    description = raw.get("description") or spec.get("description", "")
                    if spec.get("description_suffix"):
                        description = " ".join([description, spec["description_suffix"]]).strip()
                    prices = {k: raw.get(k) for k in ("price", "min_price", "max_price")}
                    if any(v is not None and v <= 0 for v in prices.values()):
                        raise ValueError("Nonpositive price selected; inspect availability and price XPath.")
                    if spec.get("expect_prices") and not any(v is not None for v in prices.values()):
                        raise ValueError("Orderable product has no price.")
                    products.append({"name": name, "description": description, "product_url": link, **prices,
                                     "currency": raw.get("currency") or "UAH",
                                     "raw_price": str(raw.get("raw_price") or raw.get("price") or ""),
                                     "raw": {**raw, "source_name": original_name, "job_sha256": checksum(spec)}})
                self.pages.append({"url": page.url, "http": response.status, "selected_count": len(rows)})
                following = next_page_url(content, page.url, config)
                if not following:
                    break
                if index + 1 == max_pages(config):
                    raise ValueError("Pagination exceeds the qualified page limit.")
                current = following
        finally:
            context.close()
        products = deduplicate_products(products)
        if not spec.get("min_products", 1) <= len(products) <= spec.get("max_products", 500):
            raise ValueError("Product count is outside the qualified range.")
        return products


def log_event(path, event):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"at": datetime.now(UTC).isoformat(), **event}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    print(json.dumps(event, ensure_ascii=False), flush=True)


@contextmanager
def job_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("The same browser job is already running.") from exc
        yield


def run_source(api, runner, spec, *, force=False, dry_run=False):
    source = api.source_detail(spec["source_id"])
    validate_spec(source, api.company_detail(spec["company_id"]), spec)
    if not source["active"] or source["lease_active"] or (not force and not source["is_due"]):
        return {"source_id": source["id"], "state": "skipped", "reason": "inactive, leased, or not due"}
    if dry_run:
        products = runner.preview(source, spec)
        return {"source_id": source["id"], "state": "preview", "products": products, "pages": runner.pages}
    lease = api.lease(source["id"], force=force)
    submitted = False
    try:
        current = api.source_detail(source["id"])
        validate_spec(current, api.company_detail(spec["company_id"]), spec)
        products = runner.preview(current, spec)
        submitted = True
        receipt = api.submit_results(source["id"], lease["lease_token"], products, current)
    except Exception as exc:
        # A lost POST response may already be committed. Never overwrite that result with a failure.
        known_rejection = isinstance(exc, ParserApiError) and exc.status_code is not None and exc.status_code < 500
        if not submitted or known_rejection:
            api.submit_failure(source["id"], lease["lease_token"], type(exc).__name__ + ": browser job failed", source)
        raise
    after = api.source_detail(source["id"])
    if after["lease_active"] or receipt.get("count") != len(products) or after["last_product_count"] != len(products):
        raise RuntimeError("Accepted result needs operator readback review.")
    return {"source_id": source["id"], "state": "success", "count": len(products), "receipt": receipt,
            "priced": sum(any(p[k] is not None for k in ("price", "min_price", "max_price")) for p in products),
            "pages": runner.pages, "last_success_at": after["last_success_at"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--force", action="store_true", help="Run selected sources before their due time.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--source", type=int, action="append", help="Restrict this job to specified pinned source IDs.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.job.read_text())
    profiles = [p for p in ProfileStore().load() if p.name == config["profile"]]
    if len(profiles) != 1 or profiles[0].normalized_base_url != config["base_url"].rstrip("/") + "/":
        raise RuntimeError("Job profile/base URL does not identify exactly one saved connection.")
    token = ProfileStore.get_token(profiles[0])
    if not token:
        raise RuntimeError("Parser profile token is unavailable in the OS keyring.")
    from .api import ParserApiClient

    api = ParserApiClient(config["base_url"], token)
    specs = config["sources"]
    if args.source:
        if not set(args.source).issubset({s["source_id"] for s in specs}):
            raise RuntimeError("Requested source is outside the pinned job.")
        specs = [s for s in specs if s["source_id"] in args.source]
    failed, results = False, []
    from playwright.sync_api import sync_playwright

    with job_lock(config["lock_file"]), sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            for spec in specs:
                try:
                    result = run_source(api, BrowserSourceRunner(browser), spec, force=args.force, dry_run=args.dry_run)
                except Exception as exc:
                    failed = True
                    result = {"source_id": spec["source_id"], "state": "error", "error_type": type(exc).__name__,
                              "http_status": getattr(exc, "status_code", None)}
                results.append(result)
                # Products are retained in an explicitly requested preview artifact, not routine logs.
                log_event(config["log_file"], {k: v for k, v in result.items() if k != "products"})
        finally:
            browser.close()
    if args.output:
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
