import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from agromega_parser_studio.editor import CatalogEditor  # noqa: E402
from agromega_parser_studio.ui import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, monkeypatch):
    from agromega_parser_studio.config import ConnectionProfile

    monkeypatch.setattr(
        "agromega_parser_studio.ui.ProfileStore",
        lambda: SimpleNamespace(
            load=lambda: [ConnectionProfile()],
            get_token=lambda _: "",
        ),
    )
    window = MainWindow()
    yield window
    window.close()


def drain(app, window):
    deadline = time.monotonic() + 3
    while window.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.001)
    app.processEvents()
    assert not window.busy


def source(**changes):
    return {
        "id": 7,
        "company_id": 4,
        "company_name": "Nursery",
        "category_id": 8,
        "category_slug": "apples",
        "url": "https://shop.example/apples",
        "source_type": "static",
        "active": True,
        "is_due": True,
        "parser_map": {"name": "//h2/text()"},
        "stored_parser_map": None,
        **changes,
    }


def test_source_editor_preserves_inherited_configuration_and_sends_only_changes(app):
    editor = CatalogEditor("source", source())
    assert editor.inherit.isChecked()
    assert not editor.config.isEnabled()
    editor.fields["active"].setChecked(False)
    editor._save()
    assert editor.payload == {"active": False}
    editor.inherit.setChecked(False)
    editor.config.setPlainText('{"name": "//h3/text()"}')
    editor._save()
    assert editor.payload["parser_map"] == {"name": "//h3/text()"}


def test_editor_can_explicitly_restore_inheritance(app):
    editor = CatalogEditor("source", source(stored_parser_map={"name": "//h2/text()"}))
    editor.inherit.setChecked(True)
    editor._save()
    assert editor.payload == {"parser_map": None}


def test_old_backend_cannot_accidentally_overwrite_inheritance(app):
    record = source()
    del record["stored_parser_map"]
    with pytest.raises(ValueError, match="Update"):
        CatalogEditor("source", record)


def test_new_source_is_inactive_and_requires_explicit_ownership(app):
    editor = CatalogEditor(
        "source", companies=[{"id": 4, "name": "Nursery"}], categories=[{"pk": 8, "value": "Apples"}]
    )
    assert not editor.fields["active"].isChecked()
    editor.fields["url"].setText("https://shop.example/apples")
    editor._save()
    assert editor.payload is None
    editor.fields["company_id"].setCurrentIndex(1)
    editor.fields["category_id"].setCurrentIndex(1)
    editor._save()
    assert editor.payload["active"] is False
    assert editor.payload["parser_map"] is None


def test_filtering_keeps_selected_identity_and_blocks_unsupported_runs(window):
    window.api = object()
    window.sources = [source(), source(id=9, source_type="browser", company_name="Other")]
    window._filter_sources()
    window.sources_table.selectRow(1)
    assert window.selected_source()["id"] == 9
    assert not window.preview_button.isEnabled()
    window.search_input.setText("other")
    assert window.selected_source()["id"] == 9
    window.search_input.setText("apples")
    window.sources_table.selectRow(0)
    assert window.preview_button.isEnabled()
    assert window.run_button.isEnabled()
    window.sources[0]["lease_active"] = True
    window._update_actions()
    assert not window.run_button.isEnabled()
    assert not window.edit_source.isEnabled()
    assert window.preview_button.isEnabled()


def test_finished_callback_can_chain_another_task(app, window):
    results = []

    def next_task(result):
        results.append(result)
        window._start_task(lambda: 2, results.append)

    window._start_task(lambda: 1, next_task)
    assert not window.connect_button.isEnabled()
    drain(app, window)
    assert results == [1, 2]
    assert window.connect_button.isEnabled()


def test_history_is_paged_for_selected_source(app, window):
    calls = []

    def load(**kwargs):
        calls.append(kwargs)
        return {
            "count": 201,
            "results": [{"id": 1, "name": "Apple"}],
            "next": "?page=2" if kwargs["page"] == 1 else None,
        }

    window.api = SimpleNamespace(list_products=load, list_attempts=load, list_price_history=load)
    window.sources = [source()]
    window._filter_sources()
    window.sources_table.selectRow(0)
    window.tabs.setCurrentWidget(window.history["Products"][0])
    drain(app, window)
    assert window.history["Products"][4].isEnabled()
    window.load_history("Products", 1)
    drain(app, window)
    assert calls == [{"source_id": 7, "page": 1}, {"source_id": 7, "page": 2}]
    assert not window.history["Products"][4].isEnabled()
    assert window.history["Products"][3].isEnabled()


def test_failed_save_retains_edits_and_allows_retry(app, window):
    def update(*_):
        raise RuntimeError("HTTP 409: Source is leased")

    window.api = SimpleNamespace(update_source=update)
    record = source()
    editor = CatalogEditor("source", record)
    editor.fields["url"].setText("https://shop.example/new")
    window._save_editor(editor, "source", record, {"url": "https://shop.example/new"})
    drain(app, window)
    assert "409" in editor.error.text()
    assert editor.fields["url"].text() == "https://shop.example/new"
    assert editor.isEnabled()
    assert not editor.saving


def test_location_lookup_selects_explicit_id(app):
    editor = CatalogEditor("company")
    assert editor.fields["location_id"].value() == 0
    editor.show_locations({"results": [{"pk": 123, "value": "Kyiv, Ukraine"}]})
    editor.locations.setCurrentIndex(1)
    assert editor.fields["location_id"].value() == 123
