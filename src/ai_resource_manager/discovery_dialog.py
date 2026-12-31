# SPDX-License-Identifier: GPL-3.0-only
"""Qt metadata browser. No payload transfer interface."""
from PySide6 import QtCore as C, QtWidgets as W
from .desktop_discovery import lookup, review, evidence
from .desktop_preferences import detail as display, current, size as readable


class Request(C.QThread):
    def run(self):
        try:
            self.answer = lookup(*self.source, consent=True, with_hashes=True)
        except Exception as exc:
            safe = {"Metadata request timed out", "Metadata access denied", "Model unavailable",
                    "Metadata rate limited", "Metadata transport failed", "Invalid or restricted model metadata",
                    "Enter owner/model", "Enter a revision", "Expected 1 to 5000 files"}
            self.answer = str(exc) if str(exc) in safe else "Check the repository, revision and public access."


class Browser(W.QDialog):
    def __init__(self, parent, storage, inventory):
        super().__init__(parent)
        self.storage = storage
        self.inventory = inventory
        self.job = Request(self)
        self.job.finished.connect(self.finish)
        self.setWindowTitle("Hugging Face   /   Plan a download")
        self.resize(990, 650)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        title = W.QLabel("Public model repository")
        title.setObjectName("brand")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("Fetch sends the repository and revision to huggingface.co. Fetching metadata uses no token and retrieves no model files."))
        line = W.QHBoxLayout()
        self.repo = W.QLineEdit()
        self.repo.setPlaceholderText("owner/model")
        self.repo.setAccessibleName("Repository ID")
        self.revision = W.QLineEdit("main")
        self.revision.setAccessibleName("Revision")
        self.fetch = W.QPushButton("Fetch metadata")
        self.fetch.clicked.connect(self.start)
        self.demo = W.QPushButton("Offline example")
        self.demo.clicked.connect(self.example)
        line.addWidget(self.repo, 3)
        line.addWidget(W.QLabel("Revision"))
        line.addWidget(self.revision, 1)
        line.addWidget(self.fetch)
        line.addWidget(self.demo)
        layout.addLayout(line)
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        self.status.setWordWrap(True)
        self.status.setObjectName("accent")
        layout.addWidget(self.status)
        line = W.QHBoxLayout()
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Filter repository paths")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        clear = W.QPushButton("Clear selection")
        clear.clicked.connect(self.clear_selection)
        line.addWidget(self.search)
        self.group = W.QPushButton("Select shard set")
        self.group.setToolTip("Replace selection with the complete numbered set for the highlighted row")
        self.group.clicked.connect(self.select_group)
        line.addWidget(self.group)
        line.addWidget(clear)
        layout.addLayout(line)
        self.table = W.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Select files", "Listed size", "Saved inventory"])
        self.table.horizontalHeader().setDefaultAlignment(C.Qt.AlignLeft | C.Qt.AlignVCenter)
        self.table.setStyleSheet("QTableWidget::indicator {width:17px;height:17px;} QTableWidget::indicator:unchecked {background:#071120;border:2px solid #f1f6ff;border-radius:3px;}")
        self.table.horizontalHeader().setSectionResizeMode(0, W.QHeaderView.Stretch)
        self.table.setColumnWidth(1, 158)
        self.table.setColumnWidth(2, 170)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.itemChanged.connect(self.update_plan)
        layout.addWidget(self.table, 3)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Draft selection summary")
        layout.addWidget(self.details, 2)
        line = W.QHBoxLayout()
        self.hint = W.QLabel()
        self.hint.setWordWrap(True)
        line.addWidget(self.hint, 1)
        self.reserve = current["reserve"] * 2**30
        self.transfer = W.QPushButton("Review download…")
        self.transfer.clicked.connect(self.open_transfer)
        line.addWidget(self.transfer)
        self.space = W.QPushButton("Check storage…")
        self.space.clicked.connect(self.check)
        line.addWidget(self.space)
        self.close_button = W.QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        line.addWidget(self.close_button)
        layout.addLayout(line)
        for button in self.findChildren(W.QPushButton):
            button.setAutoDefault(False)
        self.repo.textChanged.connect(self.reset)
        self.revision.textChanged.connect(self.reset)
        self.reset()

    def reset(self):
        self.snapshot = None
        self.table.setRowCount(0)
        self.status.setText("Enter an exact repository ID or try the local example.")
        self.search.clear()
        self.update_plan()

    def example(self):
        self.repo.clear()
        self.revision.setText("main")
        self.reset()
        self.install((dict(repository="demo/offline", provider="huggingface", kind="models"),
                      "a"*40, {"demo-00001-of-00002.gguf": 2**30,
                               "demo-00002-of-00002.gguf": 2**29, "config.json": None}), True)

    def start(self):
        if self.job.isRunning():
            return
        self.reset()
        self.status.setText("Requesting public metadata…")
        self.job.source = self.repo.text().strip(), self.revision.text().strip()
        for obj in (self.fetch, self.demo, self.repo, self.revision, self.close_button):
            obj.setEnabled(False)
        self.job.start()

    def finish(self):
        for obj in (self.fetch, self.demo, self.repo, self.revision, self.close_button):
            obj.setEnabled(True)
        if isinstance(self.job.answer, str):
            self.status.setText(self.job.answer)
        else:
            self.install(self.job.answer)

    def install(self, snapshot, demo=False):
        self.snapshot = snapshot
        rules, commit, files = snapshot
        self.status.setText(("SIMULATED   ·   " if demo else "") + rules["repository"] +
                            f"   /   {len(files)} files   /   Commit " + commit)
        self.search.clear()
        with C.QSignalBlocker(self.table):
            self.table.setRowCount(len(files))
            for i, (name, size) in enumerate(sorted(files.items())):
                item = W.QTableWidgetItem(name)
                item.setCheckState(C.Qt.Unchecked)
                self.table.setItem(i, 0, item)
                amount = W.QTableWidgetItem(readable(size))
                amount.setToolTip(display(size))
                self.table.setItem(i, 1, amount)
                self.table.setItem(i, 2, W.QTableWidgetItem(evidence(name, size, self.inventory)))
        self.filter_rows()

    def filter_rows(self):
        query = self.search.text().casefold()
        for i in range(self.table.rowCount()):
            self.table.setRowHidden(i, query not in self.table.item(i, 0).text().casefold())
        self.update_plan()

    def select_group(self):
        from .desktop_discovery import shard_family
        row = self.table.currentRow()
        if not self.snapshot or row < 0 or self.table.isRowHidden(row):
            self.hint.setText("Highlight a numbered shard first.")
            return
        try:
            names = set(shard_family(self.table.item(row, 0).text(), self.snapshot[2]))
        except ValueError:
            self.hint.setText("Incomplete or inconsistent shard set. Selection unchanged.")
            return
        if not names or len(names) > 128:
            self.hint.setText("Choose a numbered set with at most 128 files.")
            return
        with C.QSignalBlocker(self.table):
            for i in range(self.table.rowCount()):
                item = self.table.item(i, 0)
                item.setCheckState(C.Qt.Checked if item.text() in names else C.Qt.Unchecked)
        self.search.clear()
        self.update_plan()

    def clear_selection(self):
        with C.QSignalBlocker(self.table):
            for i in range(self.table.rowCount()):
                self.table.item(i, 0).setCheckState(C.Qt.Unchecked)
        self.update_plan()

    def update_plan(self):
        self.space.setEnabled(False)
        self.transfer.setEnabled(False)
        self.hint.setText("Select weights with SHA-256 hashes. Up to 128 files.")
        indices = [i for i in range(self.table.rowCount())
                   if self.table.item(i, 0).checkState() == C.Qt.Checked]
        if not indices or self.snapshot is None:
            self.details.setPlainText("Check individual files to calculate their total. No files are selected.")
            return
        chosen = [self.table.item(i, 0).text() for i in indices]
        hidden = sum(self.table.isRowHidden(i) for i in indices)
        result = review(self.snapshot, chosen)
        lines = [f"{len(chosen)} selected   ·   {hidden} hidden by filter   ·   Total    " + display(result["total"])]
        if result["unknown"]:
            lines.append("Known subtotal    " + display(result["known"]))
        if result["issues"]:
            lines.append("Review    " + ", ".join(s.replace("_", " ") for s in result["issues"]))
        if result["total"] and not result["issues"]:
            self.amount = result["total"]
            self.space.setEnabled(True)
            pins = self.snapshot[0].get("hashes", {})
            if "hashes" not in self.snapshot[0]:
                self.hint.setText("Example only")
            elif hidden:
                self.hint.setText("Clear the filter to review hidden files.")
            elif any(name not in pins for name in chosen):
                self.hint.setText("Missing SHA-256. Preview only.")
                lines.extend("No upstream SHA-256    " + k for k in chosen if k not in pins)
            else:
                self.hint.setText("Review requires a new, empty folder.")
                self.chosen = chosen
                self.transfer.setEnabled(True)
                lines.extend(k + "    SHA-256    " + pins[k] for k in chosen)
        self.details.setPlainText("\n".join(lines + ([] if self.transfer.isEnabled() else chosen) + ["Metadata pin", result["pin"]]))

    def check(self):
        if self.space.isEnabled():
            window = self.storage(self, (self.snapshot[0]["repository"], "", "", self.amount),
                                  self.parent().destination)
            window.reserve.setValue(self.reserve // 2**30)
            window.exec()
            self.parent().destination = window.path.text()
            self.reserve = window.reserve.value() * 2**30
            window.deleteLater()

    def open_transfer(self):
        from .desktop_transfer import Selection
        from .pilot_dialog import Pilot
        if not self.transfer.isEnabled():
            return
        window = self.storage(self, (self.snapshot[0]["repository"], "", "", self.amount),
                              self.parent().destination)
        window.reserve.setValue(self.reserve // 2**30)
        proceed = W.QPushButton("Continue to review")
        proceed.setAutoDefault(False)
        proceed.clicked.connect(lambda: None if window.worker.isRunning() else window.accept())
        window.layout().addWidget(proceed)
        accepted = window.exec()
        target = window.path.text()
        self.reserve = window.reserve.value() * 2**30
        window.deleteLater()
        if not accepted:
            return
        self.parent().destination = target
        try:
            selection = Selection(self.snapshot, self.chosen, target, self.reserve)
        except ValueError:
            self.hint.setText("Check file eligibility and absolute destination path.")
            return
        dialog = Pilot(self, selection)
        dialog.exec()
        dialog.deleteLater()

    def reject(self):
        if not self.job.isRunning():
            super().reject()
