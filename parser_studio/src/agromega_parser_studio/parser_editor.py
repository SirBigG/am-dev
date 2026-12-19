"""Guided parser-map editing with lossless advanced configuration support."""

import json

from lxml import etree, html
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QWidget,
)


class SearchableComboBox(QComboBox):
    """Completion never treats arbitrary typed text as the previously selected ID."""

    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumContentsLength(20)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.lineEdit().setPlaceholderText("Type to search, then select a match…")
        self.lineEdit().setClearButtonEnabled(True)
        self.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchContains)
        self.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self.lineEdit().textChanged.connect(self._show_matches)

    def _show_matches(self, text):
        completer = self.completer()
        completer.setCompletionPrefix(text)
        if self.lineEdit().hasFocus() and self.selected_id() is None and text.strip() and completer.completionCount():
            completer.complete()
        else:
            completer.popup().hide()

    def selected_id(self):
        index = self.currentIndex()
        if index < 0 or self.currentText() != self.itemText(index):
            return None
        return self.itemData(index)


class ParserMapEditor(QTabWidget):
    SELECTORS = {
        "item": ("Product container", "//article — leave empty for legacy global lists"),
        "name": ("Product name", ".//h2/text() or ./Title/text() for JSON"),
        "link": ("Product link", ".//a/@href or ./Url/text()"),
        "description": ("Description", ".//p/text() (optional)"),
        "price": ("Price", ".//span[@class='price']/text()"),
        "min_price": ("Minimum price", "Optional XPath"),
        "max_price": ("Maximum price", "Optional XPath"),
        "currency": ("Currency", "Optional XPath; defaults to UAH"),
        "raw_price": ("Original price text", "Optional XPath"),
        "next_page": ("Next-page link", "//a[@rel='next']/@href (optional)"),
    }

    def __init__(self, config):
        super().__init__()
        self.loading = False
        self.mapping = config
        self.inputs = {}
        guide = QWidget()
        form = QFormLayout(guide)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        help_text = QLabel(
            "1. Choose a product container. 2. Add field selectors relative to it. "
            "3. Set prices and pagination. Preview before saving.\n"
            "HTML and JSON feeds both use XPath. Leave optional fields empty. "
            "JSON array example: /json/Products/item, then ./Title/text()."
        )
        help_text.setWordWrap(True)
        form.addRow(help_text)
        for key, (label, example) in self.SELECTORS.items():
            if key == "price":
                self.catalog_only = QCheckBox("Catalog without prices")
                self.catalog_only.toggled.connect(self._catalog_toggled)
                form.addRow("Price collection", self.catalog_only)
            widget = QLineEdit()
            widget.setPlaceholderText(example)
            widget.setToolTip(example)
            widget.setClearButtonEnabled(True)
            widget.textChanged.connect(lambda value, k=key: self._change(k, value or None))
            self.inputs[key] = widget
            form.addRow(label, widget)
        self.page_limit = QSpinBox()
        self.page_limit.setRange(0, 50)
        self.page_limit.setSpecialValueText("Automatic (1 page, or 10 with pagination)")
        self.page_limit.valueChanged.connect(lambda value: self._change("max_pages", value or None))
        form.addRow("Maximum pages", self.page_limit)
        self.encoding = QLineEdit()
        self.encoding.setPlaceholderText("Automatic; e.g. utf-8 or windows-1251")
        self.encoding.textChanged.connect(lambda value: self._change("encoding", value or None))
        form.addRow("Page encoding", self.encoding)
        self.complete = QCheckBox("This parser covers the complete catalog")
        self.complete.setToolTip(
            "Only enable after verifying every product and page. Missing products may be aged out."
        )
        self.complete.toggled.connect(lambda value: self._change("snapshot_complete", value))
        form.addRow("Snapshot coverage", self.complete)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(guide)
        self.addTab(scroll, "Guided setup")
        self.raw = QPlainTextEdit(json.dumps(config, ensure_ascii=False, indent=2))
        self.raw.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.raw.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.addTab(self.raw, "Advanced JSON")
        self.raw.textChanged.connect(self._raw_changed)
        self.setMinimumHeight(260)
        self._load_fields()

    def _load_fields(self):
        self.loading = True
        mapping = self.mapping or {}
        for key, widget in self.inputs.items():
            widget.setText(str(mapping.get(key, "")))
        self.encoding.setText(str(mapping.get("encoding", "")))
        self.page_limit.setValue(mapping.get("max_pages", 0))
        self.complete.setChecked(mapping.get("snapshot_complete", False))
        catalog = bool(mapping) and not any(mapping.get(k) for k in ("price", "min_price", "max_price"))
        self.catalog_only.setChecked(catalog)
        for key in ("price", "min_price", "max_price", "raw_price", "currency"):
            self.inputs[key].setEnabled(not catalog)
        self.loading = False

    def _change(self, key, value):
        if self.loading:
            return
        mapping = dict(self.mapping or {})
        if value is None:
            mapping.pop(key, None)
        else:
            mapping[key] = value
        self.mapping = mapping
        self.loading = True
        self.raw.setPlainText(json.dumps(mapping, ensure_ascii=False, indent=2))
        self.loading = False

    def _catalog_toggled(self, checked):
        if self.loading:
            return
        if checked:
            for key in ("price", "min_price", "max_price", "raw_price", "currency"):
                self._change(key, None)
        self._load_fields()
        # An empty map must still allow the operator to choose a price mode.
        self.loading = True
        self.catalog_only.setChecked(checked)
        for key in ("price", "min_price", "max_price", "raw_price", "currency"):
            self.inputs[key].setEnabled(not checked)
        self.loading = False

    def _raw_changed(self):
        if self.loading:
            return
        try:
            value = json.loads(self.raw.toPlainText())
            self.validate(value)
        except (ValueError, TypeError):
            self.setTabEnabled(0, False)
            return
        self.mapping = value
        self.setTabEnabled(0, True)
        self._load_fields()

    @staticmethod
    def validate(mapping):
        if mapping is None:
            return
        if not isinstance(mapping, dict):
            raise ValueError("Parser map must be a JSON object or null.")
        for key, value in mapping.items():
            if key == "snapshot_complete":
                if type(value) is not bool:
                    raise ValueError("Snapshot coverage must be a boolean.")
            elif key == "max_pages":
                if type(value) is not int or not 1 <= value <= 50:
                    raise ValueError("Maximum pages must be between 1 and 50.")
            elif key == "encoding":
                try:
                    if not isinstance(value, str) or not value:
                        raise ValueError
                    html.HTMLParser(encoding=value)
                except (LookupError, ValueError) as exc:
                    raise ValueError("Unsupported page encoding.") from exc
            else:
                try:
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError
                    etree.XPath(value)
                except (ValueError, etree.XPathError) as exc:
                    raise ValueError(f"Invalid XPath for {key}.") from exc

    def value(self, *, validate=True):
        value = json.loads(self.raw.toPlainText())
        if validate:
            self.validate(value)
        return value
