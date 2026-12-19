"""API-only catalog forms. Never send read projections back as write payloads."""

import json

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)


class CatalogEditor(QDialog):
    def __init__(self, kind, record=None, *, companies=(), categories=(), parent=None):
        super().__init__(parent)
        self.kind = kind
        self.record = record
        self.fields = {}
        self.original = {}
        self.payload = None
        self.setWindowTitle(f"{'Edit' if record else 'New'} {kind}")
        self.resize(660, 650)
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Changes are saved through the API. Model permissions are required. "
            "Leased sources cannot be edited. New sources start inactive; preview before enabling."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        layout.addLayout(form)
        data = record or {}

        def text(key, label, default=""):
            widget = QLineEdit(str(data.get(key) or default))
            self.fields[key] = widget
            form.addRow(label, widget)

        def number(key, label, default, minimum=1):
            widget = QSpinBox()
            widget.setRange(minimum, 2147483647)
            widget.setValue(data.get(key, default))
            self.fields[key] = widget
            form.addRow(label, widget)

        def choice(key, label, values, default=None):
            widget = QComboBox()
            for value, title in values:
                widget.addItem(title, value)
            index = widget.findData(data.get(key, default))
            if index < 0 and record and key in data:
                widget.addItem(f"#{data[key]}", data[key])
                index = widget.count() - 1
            widget.setCurrentIndex(max(0, index))
            self.fields[key] = widget
            form.addRow(label, widget)

        if kind == "company":
            text("name", "Company name")
            text("website", "Website URL")
            text("slug", "Slug (optional)")
            number("location_id", "Location ID", 1)
            location = QLabel("Location IDs: /api/locations/?loc=<name prefix>")
            location.setTextInteractionFlags(location.textInteractionFlags())
            form.addRow("", location)
            choice("type", "Type", [(1, "Shop"), (2, "Service"), (3, "Supermarket"), (4, "Market")], 1)
            text("description", "Description")
        else:
            choice("company_id", "Company", [(c["id"], c["name"]) for c in companies])
            choice("category_id", "Category", [(c["pk"], c["value"]) for c in categories])
            text("url", "Source URL")
            choice("source_type", "Runner", [("static", "HTML / JSON"), ("browser", "Browser (external worker)")], "static")
            text("parser_config_version", "Configuration version")
            text("experiment_label", "Experiment label")
            number("crawl_interval_minutes", "Crawl interval (minutes)", 1440)
            number("priority", "Priority", 100, 0)

        active = QCheckBox("Enabled")
        active.setChecked(data.get("active", False))
        self.fields["active"] = active
        form.addRow("Scheduling" if kind == "source" else "Visibility", active)
        self.inherit = QCheckBox("Use company parser defaults")
        if kind == "source":
            # Effective parser_map must never be mistaken for the stored override.
            if record and "stored_parser_map" not in record:
                raise ValueError("Backend does not expose stored_parser_map. Update it before editing sources.")
            self.inherit.setChecked(not data.get("stored_parser_map"))
            form.addRow("Configuration", self.inherit)
            config = data.get("stored_parser_map") or {}
        else:
            config = data.get("parser_map")
        self.config = QPlainTextEdit(json.dumps(config, ensure_ascii=False, indent=2))
        self.config.setPlaceholderText('Parser map JSON, e.g. {"item": "//article", "name": ".//h2/text()"}')
        self.config.setMinimumHeight(160)
        form.addRow("Parser map (JSON)", self.config)
        if kind == "source":
            self.inherit.toggled.connect(self.config.setDisabled)
            self.config.setDisabled(self.inherit.isChecked())
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.original = self.values()

    def values(self):
        values = {}
        for key, widget in self.fields.items():
            if isinstance(widget, QLineEdit):
                values[key] = widget.text().strip()
            elif isinstance(widget, QComboBox):
                values[key] = widget.currentData()
            elif isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            else:
                values[key] = widget.value()
        config = None if self.kind == "source" and self.inherit.isChecked() else json.loads(self.config.toPlainText())
        if config is not None and not isinstance(config, dict):
            raise ValueError("Parser map must be a JSON object or null.")
        values["parser_map"] = config
        if not values.get("slug"):
            values.pop("slug", None)
        return values

    def _save(self):
        try:
            values = self.values()
            required = ("name", "website", "location_id") if self.kind == "company" else (
                "company_id", "category_id", "url"
            )
            if any(not values.get(key) for key in required):
                raise ValueError("Complete all required name, URL and ownership fields.")
            if self.record:
                values = {key: value for key, value in values.items() if self.original.get(key) != value}
            self.payload = values
        except (ValueError, TypeError) as exc:
            self.error.setText(str(exc))
            return
        self.accept()
