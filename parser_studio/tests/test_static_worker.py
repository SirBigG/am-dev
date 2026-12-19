from types import SimpleNamespace

import pytest

from agromega_parser_studio.browser_worker import checksum, run_source, validate_spec
from agromega_parser_studio.parser import StaticSourceRunner
from agromega_parser_studio.static_worker import QualifiedStaticRunner

MAP = {"item": "//article[@class='instock']", "name": ".//h2", "price": ".//ins/b | .//b[not(ancestor::del) and not(ancestor::ins)]", "product_url": ".//a/@href", "encoding": "utf-8"}
SOURCE = {"id": 139, "company_id": 74, "category_id": 2462, "source_type": "static",
          "url": "https://vendor.example/catalog", "parser_map": MAP, "active": True,
          "lease_active": False, "is_due": True}
SPEC = {"source_id": 139, "company_id": 74, "category_id": 2462, "source_type": "static",
        "url": SOURCE["url"], "parser_map_sha256": checksum(MAP), "expect_prices": True,
        "min_products": 1, "max_products": 10, "description": "Насіння квасолі."}


def test_actual_parser_preserves_packaging_sale_price_and_filters_unavailable():
    markup = '<article class="instock"><h2>Квасоля Мавка 20 г</h2><a href="/mavka"></a><del><b>50</b></del><ins><b>36,50 грн</b></ins></article><article class="outofstock"><h2>Інша 40 г</h2><b>10</b></article>'
    session = SimpleNamespace(get=lambda *a, **kw: SimpleNamespace(content=markup.encode(), raise_for_status=lambda: None))
    product, = QualifiedStaticRunner(StaticSourceRunner(session=session)).preview(SOURCE, SPEC)
    assert (product["name"], product["price"], product["product_url"]) == ("Квасоля Мавка 20 г", 36.5, "https://vendor.example/mavka")
    assert product["description"] == SPEC["description"]
    assert product["raw"]["job_sha256"] == checksum(SPEC)


@pytest.mark.parametrize("change", [{"price": 0}, {"price": float("nan")}, {"price": None}, {"currency": "USD"}, {"product_url": "https://elsewhere.example/p"}, {"name": ""}])
def test_invalid_snapshot_is_rejected(change):
    row = {"name": "Квасоля", "price": 12, "currency": "UAH", "product_url": "https://vendor.example/p", **change}
    with pytest.raises(ValueError):
        QualifiedStaticRunner(SimpleNamespace(preview=lambda _: [row])).preview(SOURCE, SPEC)


def test_challenge_page_is_not_an_empty_success():
    with pytest.raises(ValueError, match="blocked/empty"):
        QualifiedStaticRunner(SimpleNamespace(preview=lambda _: [])).preview(SOURCE, SPEC)


def test_minimum_price_retains_semantics():
    row = {"name": "Пайк 5000/100000 насінин", "price": None, "min_price": 747, "currency": "UAH", "product_url": "https://vendor.example/p"}
    actual, = QualifiedStaticRunner(SimpleNamespace(preview=lambda _: [row])).preview(SOURCE, SPEC)
    assert actual["price"] is None and actual["min_price"] == 747


def test_static_identity_is_explicit_and_checked_before_lease():
    validate_spec(SOURCE, {"id": 74, "active": True}, SPEC)
    api = SimpleNamespace(source_detail=lambda _: SOURCE, company_detail=lambda _: {"id": 74, "active": True},
                          lease=lambda *a, **kw: pytest.fail("must not lease"))
    with pytest.raises(ValueError, match="identity"):
        run_source(api, None, {**SPEC, "source_type": "browser"})
    with pytest.raises(ValueError, match="explicitly pinned"):
        QualifiedStaticRunner().preview(SOURCE, {k: v for k, v in SPEC.items() if k != "source_type"})
