"""Guarded scheduled HTTP parser jobs using saved API profiles and pinned sources."""

import argparse
import json
import math
from pathlib import Path

from .api import ParserApiClient
from .browser_worker import checksum, job_lock, log_event, run_source, same_origin
from .config import ProfileStore
from .parser import StaticSourceRunner


class QualifiedStaticRunner:
    def __init__(self, runner=None):
        self.runner = runner or StaticSourceRunner()
        self.pages = []

    def preview(self, source, spec):
        if source.get("source_type") != "static" or spec.get("source_type") != "static":
            raise ValueError("Static worker requires an explicitly pinned static source.")
        products = self.runner.preview(source)
        if not spec.get("min_products", 1) <= len(products) <= spec.get("max_products", 500):
            raise ValueError("Product count outside the qualified range; blocked/empty snapshot refused.")
        for product in products:
            if not product.get("name") or not same_origin(source["url"], product.get("product_url", "")):
                raise ValueError("Missing name or product URL outside the source origin.")
            prices = [product.get(k) for k in ("price", "min_price", "max_price") if product.get(k) is not None]
            if any(not math.isfinite(v) or v <= 0 for v in prices):
                raise ValueError("Nonpositive or nonfinite price.")
            if spec.get("expect_prices") and not prices:
                raise ValueError("Orderable product has no price.")
            if product.get("currency") != "UAH":
                raise ValueError("Unexpected currency; operator review required.")
            product["description"] = product.get("description") or spec.get("description", "")
            product["raw"] = {**product.get("raw", {}), "job_sha256": checksum(spec)}
        return products


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.job.read_text())
    profiles = [p for p in ProfileStore().load() if p.name == config["profile"]]
    if len(profiles) != 1 or profiles[0].normalized_base_url != config["base_url"].rstrip("/") + "/":
        raise RuntimeError("Job profile/base URL does not identify exactly one saved connection.")
    token = ProfileStore.get_token(profiles[0])
    if not token:
        raise RuntimeError("Parser profile token is unavailable in the OS keyring.")
    specs = config["sources"]
    if not specs or any(s.get("source_type") != "static" for s in specs):
        raise ValueError("Only explicitly pinned static sources are accepted.")
    api = ParserApiClient(config["base_url"], token)
    failed, results = False, []
    with job_lock(config["lock_file"]):
        for spec in specs:
            try:
                result = run_source(api, QualifiedStaticRunner(), spec, force=args.force, dry_run=args.dry_run)
            except Exception as exc:
                failed = True
                result = {"source_id": spec["source_id"], "state": "error", "error_type": type(exc).__name__,
                          "http_status": getattr(exc, "status_code", None)}
            results.append(result)
            log_event(config["log_file"], {k: v for k, v in result.items() if k != "products"})
    if args.output:
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
