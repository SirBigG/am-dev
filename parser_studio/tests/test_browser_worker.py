import json
from types import SimpleNamespace

import pytest

from agromega_parser_studio.api import ParserApiError
from agromega_parser_studio.browser_worker import BrowserSourceRunner, checksum, run_source

MAP = {"item": "//article", "name": ".//h2", "price": ".//b", "product_url": ".//a/@href",
       "next_page": "//a[@rel='next']/@href", "max_pages": 2}
SOURCE = {"id": 134, "company_id": 69, "category_id": 2462, "url": "https://vendor.example/catalog",
          "source_type": "browser", "parser_map": MAP, "active": True, "lease_active": False, "is_due": True}
SPEC = {"source_id": 134, "company_id": 69, "category_id": 2462, "url": SOURCE["url"],
        "parser_map_sha256": checksum(MAP), "expect_prices": True, "min_products": 1, "max_products": 5}
ARTICLE = '<article><h2>Квасоля Мавка 20 г</h2><b>12,50 грн</b><a href="/mavka">Open</a></article>'


@pytest.fixture(scope="module")
def chrome():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome", headless=True)
        yield browser
        browser.close()


class RoutedBrowser:
    def __init__(self, browser, pages):
        self.browser, self.pages, self.contexts = browser, pages, []

    def new_context(self, **kwargs):
        assert "extra_http_headers" not in kwargs  # API credentials must never reach a vendor.
        context = self.browser.new_context(**kwargs)
        context.route("https://vendor.example/**", lambda route: route.fulfill(
            status=200, content_type="text/html", body=self.pages[route.request.url]))
        self.contexts.append(context)
        return context


def test_real_browser_executes_js_and_paginates_without_leaking_api_headers(chrome):
    script = "setTimeout(() => document.body.innerHTML = " + json.dumps(ARTICLE) + ", 30)"
    routed = RoutedBrowser(chrome, {SOURCE["url"]: '<body><script>' + script + '</script></body>'})
    runner = BrowserSourceRunner(routed, timeout=3000)
    product, = runner.preview(SOURCE, SPEC)
    assert product["name"] == "Квасоля Мавка 20 г" and product["price"] == 12.5
    assert product["product_url"] == "https://vendor.example/mavka"
    assert product["raw"]["source_name"] == product["name"]
    assert not routed.contexts[0].pages  # closed even after actual browser rendering


def test_real_browser_follows_all_pages_and_preserves_price_pairing(chrome):
    second = ARTICLE.replace("Мавка", "Пантера").replace("/mavka", "/pantera").replace("12,50", "18,75")
    pages = {SOURCE["url"]: ARTICLE + '<a rel="next" href="/page2">Next</a>',
             "https://vendor.example/page2": second}
    runner = BrowserSourceRunner(RoutedBrowser(chrome, pages), timeout=3000)
    products = runner.preview(SOURCE, SPEC)
    assert [(p["name"], p["price"]) for p in products] == [("Квасоля Мавка 20 г", 12.5),
                                                           ("Квасоля Пантера 20 г", 18.75)]
    assert len(runner.pages) == 2


@pytest.mark.parametrize("next_url", ["https://other.example/page2", SOURCE["url"]])
def test_real_browser_rejects_cross_origin_or_loop_and_closes_context(chrome, next_url):
    routed = RoutedBrowser(chrome, {SOURCE["url"]: ARTICLE + f'<a rel="next" href="{next_url}">Next</a>'})
    with pytest.raises(ValueError, match="loop or cross-origin"):
        BrowserSourceRunner(routed, timeout=3000).preview(SOURCE, SPEC)
    assert not routed.contexts[0].pages


def test_real_browser_never_accepts_a_truncated_catalog(chrome):
    source = {**SOURCE, "parser_map": {**MAP, "max_pages": 1}}
    routed = RoutedBrowser(chrome, {SOURCE["url"]: ARTICLE + '<a rel="next" href="/page2">Next</a>'})
    with pytest.raises(ValueError, match="page limit"):
        BrowserSourceRunner(routed).preview(source, SPEC)


def test_ukrainian_override_keeps_original_name_and_unknown_names_fail(chrome):
    routed = RoutedBrowser(chrome, {SOURCE["url"]: ARTICLE})
    spec = {**SPEC, "require_name_override": True,
            "name_overrides": {"https://vendor.example/mavka": "Квасоля «Мавка»"}}
    row, = BrowserSourceRunner(routed).preview(SOURCE, spec)
    assert row["name"] == "Квасоля «Мавка»" and row["raw"]["source_name"] == "Квасоля Мавка 20 г"
    with pytest.raises(ValueError, match="Ukrainian name review"):
        BrowserSourceRunner(routed).preview(SOURCE, {**spec, "name_overrides": {}})


class FakeApi:
    def __init__(self, error=None):
        self.source = dict(SOURCE)
        self.error, self.leases, self.failures, self.submissions = error, [], [], []

    def source_detail(self, source_id):
        assert source_id == 134
        return dict(self.source)

    def company_detail(self, company_id):
        assert company_id == 69
        return {"id": 69, "active": True}

    def lease(self, source_id, **kwargs):
        self.leases.append((source_id, kwargs))
        return {"lease_token": "test-lease"}

    def submit_results(self, *args):
        self.submissions.append(args)
        if self.error:
            raise self.error
        self.source.update(last_product_count=1, last_success_at="2026-11-15T15:00:00Z")
        return {"count": 1}

    def submit_failure(self, *args):
        self.failures.append(args)


def test_due_policy_and_source_identity_guard_happen_before_lease():
    api = FakeApi()
    api.source["is_due"] = False
    runner = SimpleNamespace(preview=lambda *_: pytest.fail("not due"))
    assert run_source(api, runner, SPEC)["state"] == "skipped"
    api.source["url"] = "https://vendor.example/another-category"
    with pytest.raises(ValueError, match="identity"):
        run_source(api, runner, SPEC, force=True)
    assert api.leases == []


def test_changed_parser_map_is_never_submitted():
    api = FakeApi()
    api.source["parser_map"] = {**MAP, "name": ".//wrong"}
    with pytest.raises(ValueError, match="configuration"):
        run_source(api, None, SPEC)
    assert not api.leases


@pytest.mark.parametrize("error,failures", [(ParserApiError("lost response"), 0),
                                          (ParserApiError("rejected", status_code=400), 1),
                                          (ParserApiError("maybe saved", status_code=503), 0)])
def test_ambiguous_result_is_never_overwritten_by_failure(error, failures):
    api = FakeApi(error)
    runner = SimpleNamespace(preview=lambda *_: [{"name": "Mavka"}], pages=[])
    with pytest.raises(ParserApiError):
        run_source(api, runner, SPEC)
    assert len(api.failures) == failures


def test_parse_failure_is_recorded_and_success_is_read_back():
    api = FakeApi()
    def fail(*_):
        raise ValueError("blocked")
    with pytest.raises(ValueError):
        run_source(api, SimpleNamespace(preview=fail), SPEC)
    assert len(api.failures) == 1 and not api.submissions
    row = {"name": "Mavka", "price": 12.5, "min_price": None, "max_price": None}
    result = run_source(FakeApi(), SimpleNamespace(preview=lambda *_: [row], pages=[]), SPEC)
    assert result["state"] == "success" and result["priced"] == 1 and result["receipt"] == {"count": 1}
