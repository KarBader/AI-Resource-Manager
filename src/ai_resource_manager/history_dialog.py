# SPDX-License-Identifier: GPL-3.0-only
"""Saved transfer plans with explicit, per-selection inspection."""
from PySide6 import QtCore as C, QtWidgets as W
from . import transfer_history as history
from .desktop_preferences import detail as display, current, size as readable
from .inspector_dialog import Inspector


class Reader(C.QThread):
    def run(self):
        try:
            self.result = history.history()
        except Exception:
            self.result = None


class History(W.QDialog):
    def __init__(self, parent, *, start=True):
        super().__init__(parent)
        self.setWindowTitle("Transfer history")
        self.resize(1040, 560)
        self.rows = []
        self.visible_rows = []
        self.busy = False
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        title = W.QLabel("Transfer history")
        title.setObjectName("brand")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("Saved plans only. Dates show when references were saved. Inspect a plan to verify its files."))
        line = W.QHBoxLayout()
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search repository, filename, folder or revision")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search saved transfers")
        self.search.textChanged.connect(self.render)
        line.addWidget(self.search, 1)
        self.refresh = W.QPushButton("Refresh")
        self.refresh.clicked.connect(self.reload)
        line.addWidget(self.refresh)
        layout.addLayout(line)
        self.note = W.QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.table = W.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Saved locally", "Repository", "Files", "Planned size", "Destination"])
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for col in (1, 4):
            header.setSectionResizeMode(col, W.QHeaderView.Stretch)
        for col, width in [(0, 185), (2, 62), (3, 135)]:
            self.table.setColumnWidth(col, width)
        self.table.itemSelectionChanged.connect(self.select)
        layout.addWidget(self.table, 3)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Saved plan details")
        layout.addWidget(self.details, 2)
        actions = W.QHBoxLayout()
        self.hashes = W.QPushButton("SHA-256 details")
        self.hashes.setCheckable(True)
        self.hashes.setChecked(current["hashes"])
        self.hashes.toggled.connect(self.select)
        actions.addWidget(self.hashes)
        actions.addStretch()
        self.inspect = W.QPushButton("Inspect selected…")
        self.inspect.setObjectName("primary")
        self.inspect.clicked.connect(self.open_inspector)
        self.close_button = W.QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        for button in (self.inspect, self.close_button):
            actions.addWidget(button)
            button.setAutoDefault(False)
        self.refresh.setAutoDefault(False)
        layout.addLayout(actions)
        self.reader = Reader(self)
        self.reader.finished.connect(self.loaded)
        self.select()
        if start:
            self.reload()

    def reload(self):
        if self.busy:
            return
        self.busy = True
        self.rows = []
        self.render()
        self.note.setText("Reading local references…")
        for item in (self.refresh, self.close_button, self.search):
            item.setEnabled(False)
        self.reader.start()

    def loaded(self):
        self.busy = False
        for item in (self.refresh, self.close_button, self.search):
            item.setEnabled(True)
        if self.reader.result is None:
            self.note.setText("Cannot read ~/.arm-verification. Check ownership and private folder permissions.")
            return
        self.rows, self.skipped, self.limited = self.reader.result
        self.render()
        self.search.setFocus()

    def render(self):
        self.visible_rows = [r for r in self.rows if history.matches(r, self.search.text())]
        with C.QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setRowCount(len(self.visible_rows))
            for i, row in enumerate(self.visible_rows):
                size = row["size"]
                label = readable(size)
                values = (row["saved"], row["repository"], str(len(row["files"])), label, row["folder"])
                for j, value in enumerate(values):
                    self.table.setItem(i, j, W.QTableWidgetItem(value))
            if self.visible_rows:
                self.table.selectRow(0)
        if not self.busy and getattr(self.reader, "result", None) is not None:
            note = f"{len(self.visible_rows)} of {len(self.rows)} saved plans   ·   Newest first"
            if self.skipped:
                note += f"   ·   {self.skipped} unreadable or unsafe records skipped"
            if self.limited:
                note += "   ·   Partial list due to scan limit"
            self.note.setText(note)
        self.select()

    def select(self):
        selected = self.table.selectionModel().selectedRows()
        self.row = self.visible_rows[selected[0].row()] if selected else None
        self.inspect.setEnabled(self.row is not None)
        self.hashes.setEnabled(self.row is not None)
        if not self.row:
            self.details.setPlainText("No matches." if self.rows else
                "No saved plans to show. Select Save plan before a future download to include it here.")
            return
        r = self.row
        self.details.setPlainText("\n".join([r["repository"] + "    ·    " + display(r["size"]),
            r["folder"], "Revision    " + r["revision"],
            *(["Expected manifest SHA-256    " + r["manifest"]] if self.hashes.isChecked() else []),
            "", *r["files"]]))

    def open_inspector(self):
        if self.row and not self.busy:
            dialog = Inspector(self, reference=self.row)
            dialog.exec()
            dialog.deleteLater()
            self.reload()

    def reject(self):
        if not self.busy:
            super().reject()
