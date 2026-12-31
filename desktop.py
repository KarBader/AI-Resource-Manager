# SPDX-License-Identifier: GPL-3.0-only
"""Linux desktop. Explicit public metadata lookup."""
from pathlib import Path
import sys
import time
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"src"))
from ai_resource_manager import desktop_data as data, desktop_preferences as prefs, desktop_workspace as workspace

from ai_resource_manager.desktop_resources import resources, capacity

VERSION = "0.2.0-beta.1"

STYLE = """
QWidget {color:#e5edf6; background:#101620; font-size:14px}
QFrame#rail, #rail QLabel {background:#161f2c}
#brand {font-weight:700; font-size:19px}
#accent {color:#58dec5; font-weight:600}
#title {font-size:28px; font-weight:700}
#muted {color:#a2b4c8}
#warning {color:#ffcc80}
QPushButton,QComboBox,QLineEdit {border-radius:7px; border:1px solid #334359;
padding:9px 13px; background:#192434}
QPushButton:hover {background:#26394a}
QPushButton:checked {background:#1b3b40;color:#66ead1;border-color:#2a5c60}
QPushButton:focus,QComboBox:focus,QLineEdit:focus,QTableWidget:focus,QPlainTextEdit:focus,QSpinBox:focus {border:2px solid #facc5b}
QPushButton#nav {text-align:left;padding:9px 12px}
QPushButton:disabled {color:#8596ac;background:#131b26;border-color:#273446}
QPushButton#primary:enabled {background:#22665d;color:white;border-color:#52c6b7}
QPushButton#primary:hover:enabled {background:#2e7a70}
QSpinBox {background:#192434;border:1px solid #51637a;border-radius:5px;padding:4px}
QPushButton#card {text-align:left; font-size:16px; font-weight:600;padding:16px}
QProgressBar {background:#324258;border:0;border-radius:4px}
QProgressBar::chunk {background:#57d6bc;border-radius:4px}
QTableWidget,QPlainTextEdit {background:#141e2b;alternate-background-color:#172230;
border:1px solid #2b394e;border-radius:6px;selection-background-color:#26505c;
selection-color:white;outline:0}
QHeaderView::section {background:#213044;color:#b9ccdf;border:0;padding:10px;font-weight:600}
QTableWidget::item {padding:6px}
QPlainTextEdit {padding:8px}
QTabBar::tab {padding:9px;background:#192434;color:#e5edf6}
QTabBar::tab:selected {background:#26505c}
QSplitter::handle {background:#263347}
QScrollBar:vertical {width:12px;background:#16202d}
QScrollBar::handle:vertical {background:#51637a; min-height:24px;border-radius:5px}
"""


class Estimate(C.QThread):
    def run(self):
        try:
            self.answer = capacity(*self.request)
        except Exception:
            self.answer = "Cannot inspect this directory. Check permissions, links and mount availability."


class Storage(W.QDialog):
    def __init__(self, parent, row, path):
        super().__init__(parent)
        self.setWindowTitle("Check storage")
        self.resize(730, 415)
        self.size_bytes = row[3]
        self.worker = Estimate(self)
        self.worker.finished.connect(self.done_reading)
        body = W.QVBoxLayout(self)
        body.setSpacing(12)
        title = label(row[0], "brand")
        title.setWordWrap(True)
        body.addWidget(title)
        body.addWidget(label("Payload size    " + prefs.detail(row[3]), "accent"))
        line = W.QHBoxLayout()
        self.path = W.QLineEdit(path)
        self.path.setAccessibleName("Existing destination folder")
        self.path.setPlaceholderText("Absolute path to an existing directory")
        self.pick = W.QPushButton("Browse…")
        self.pick.clicked.connect(self.browse)
        line.addWidget(self.path, 1)
        line.addWidget(self.pick)
        body.addLayout(line)
        line = W.QHBoxLayout()
        self.reserve = W.QSpinBox()
        self.reserve.setRange(0, 1000000)
        self.reserve.setSuffix(" GiB")
        self.reserve.setValue(prefs.current["reserve"])
        self.reserve.setAccessibleName("Reserve in GiB")
        self.reserve.setMinimumHeight(32)
        line.addWidget(label("Keep free"))
        line.addWidget(self.reserve)
        line.addStretch()
        self.check = W.QPushButton("Check space")
        self.check.setDefault(True)
        self.check.clicked.connect(self.start)
        line.addWidget(self.check)
        body.addLayout(line)
        self.output = W.QPlainTextEdit()
        self.output.setReadOnly(True)
        body.addWidget(self.output)
        self.path.textChanged.connect(self.output.clear)
        self.reserve.valueChanged.connect(self.output.clear)
        note = label("Estimate only. Allow room for filesystem overhead. No files are created or copied.")
        note.setWordWrap(True)
        body.addWidget(note)
        close = W.QPushButton("Close")
        close.clicked.connect(self.reject)
        body.addWidget(close, 0, C.Qt.AlignRight)

    def browse(self):
        dialog = W.QFileDialog(self, "Choose existing directory")
        dialog.setOptions(W.QFileDialog.DontUseNativeDialog | W.QFileDialog.ReadOnly |
                          W.QFileDialog.ShowDirsOnly | W.QFileDialog.DontResolveSymlinks)
        dialog.setFileMode(W.QFileDialog.Directory)
        if prefs.current["folder"]:
            dialog.setDirectory(prefs.current["folder"])
        if dialog.exec():
            self.path.setText(dialog.selectedFiles()[0])

    def start(self):
        if self.worker.isRunning():
            return
        self.worker.request = self.path.text(), self.size_bytes, self.reserve.value() * 2**30
        self.output.setPlainText("Checking space…")
        for obj in (self.check, self.path, self.pick, self.reserve):
            obj.setEnabled(False)
        self.worker.start()

    def done_reading(self):
        self.output.setPlainText(self.worker.answer)
        for obj in (self.check, self.path, self.pick, self.reserve):
            obj.setEnabled(True)

    def reject(self):
        if not self.worker.isRunning():
            super().reject()


class Reader(C.QThread):
    result = C.Signal(object)

    def run(self):
        try:
            self.result.emit(workspace.read(self.folder))
        except Exception as exc:
            self.result.emit(type(exc).__name__)


def label(text, style="muted"):
    obj = W.QLabel(text)
    obj.setTextFormat(C.Qt.PlainText)
    obj.setObjectName(style)
    return obj


class Cell(W.QTableWidgetItem):
    def __lt__(self, other):
        return self.data(C.Qt.UserRole) < other.data(C.Qt.UserRole)


def about_dialog(parent):
    dialog = W.QDialog(parent)
    dialog.setWindowTitle("About AI Resource Manager")
    dialog.resize(720, 520)
    layout = W.QVBoxLayout(dialog)
    layout.addWidget(label("AI Resource Manager   ·   " + VERSION, "brand"))
    layout.addWidget(label("Linux   ·   Qt " + C.qVersion() + "   ·   GPL-3.0-only", "accent"))
    notice = label("You may modify and redistribute this software under the GNU General Public "
                   "License, version 3 only. It comes without warranty to the extent permitted by law.")
    notice.setWordWrap(True)
    layout.addWidget(notice)
    tabs = W.QTabWidget()
    for title, filename in (("License", "LICENSE"), ("Dependencies", "THIRD_PARTY.md")):
        text = W.QPlainTextEdit()
        text.setReadOnly(True)
        text.setAccessibleName(title)
        try:
            text.setPlainText((ROOT/filename).read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            text.setPlainText("Cannot read " + filename + ". Check the application files.")
        tabs.addTab(text, title)
    layout.addWidget(tabs, 1)
    close = W.QPushButton("Close")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    return dialog


def show_about(parent):
    dialog = about_dialog(parent)
    dialog.exec()
    dialog.deleteLater()


class Window(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI Resource Manager  ·  " + VERSION)
        self.resize(1150, 680)
        self.setMinimumSize(940, 600)
        self.state = None
        self.page = 0
        self.filters = {}
        self.reader = Reader(self)
        self.reader.folder = ""
        self.reader.result.connect(self.loaded)
        self.reader.finished.connect(self.idle)
        outer = W.QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        rail = W.QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(216)
        outer.addWidget(rail)
        left = W.QVBoxLayout(rail)
        left.setContentsMargins(18, 28, 18, 22)
        left.addWidget(label("AI   /   RM", "accent"))
        left.addWidget(label("Resource\nManager", "brand"))
        left.addSpacing(12)
        left.setSpacing(5)
        left.addWidget(label("WORKSPACE"))
        self.nav = []
        self.cards = []
        for i, title in enumerate(["Overview", "Local files", "Model catalog"]):
            b = W.QPushButton(title)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.clicked.connect(lambda checked, n=i: self.show_page(n))
            self.nav.append(b)
            left.addWidget(b)
        self.discover = W.QPushButton("Hugging Face…")
        self.discover.setObjectName("nav")
        self.discover.clicked.connect(self.browse_models)
        self.discover.setEnabled(False)
        left.addWidget(self.discover)
        self.choose = W.QPushButton("Choose folder…")
        self.choose.setObjectName("nav")
        self.choose.clicked.connect(self.choose_folder)
        left.addWidget(self.choose)
        self.inspector = W.QPushButton("Inspect transfers…")
        self.inspector.setObjectName("nav")
        self.inspector.clicked.connect(self.inspect_transfers)
        left.addWidget(self.inspector)
        self.history = W.QPushButton("Transfer history…")
        self.history.setObjectName("nav")
        self.history.clicked.connect(self.show_history)
        left.addWidget(self.history)
        left.addStretch()
        self.settings = W.QPushButton("Settings…")
        self.settings.setObjectName("nav")
        self.settings.clicked.connect(self.preferences)
        left.addWidget(self.settings)
        left.addWidget(label("●   Local session", "accent"))
        self.about = W.QPushButton("About and license")
        self.about.setObjectName("nav")
        self.about.clicked.connect(lambda: show_about(self))
        left.addWidget(self.about)
        left.addWidget(label(VERSION + "   ·   Linux"))
        body = W.QVBoxLayout()
        body.setContentsMargins(22, 20, 28, 20)
        body.setSpacing(12)
        outer.addLayout(body, 1)
        header = W.QHBoxLayout()
        self.title = label("Overview", "title")
        header.addWidget(self.title, 1)
        self.time = label("Opening workspace…")
        header.addWidget(self.time)
        self.refresh = W.QPushButton("Refresh   F5")
        self.refresh.clicked.connect(self.reload)
        header.addWidget(self.refresh)
        body.addLayout(header)
        self.warning = label("", "warning")
        self.warning.setWordWrap(True)
        body.addWidget(self.warning)
        self.summary = W.QWidget()
        stack = W.QVBoxLayout(self.summary)
        stack.setContentsMargins(0, 0, 0, 6)
        tiles = W.QHBoxLayout()
        for n in range(1, 3):
            tile = W.QPushButton()
            tile.setObjectName("card")
            tile.clicked.connect(lambda checked, page=n: self.show_page(page))
            tiles.addWidget(tile, 1)
            self.cards.append(tile)
        stack.addLayout(tiles)
        self.disk = label("")
        stack.addWidget(self.disk)
        self.bar = W.QProgressBar()
        self.bar.setFixedHeight(8)
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Filesystem used")
        stack.addWidget(self.bar)
        body.addWidget(self.summary)
        self.note = label("")
        self.note.setWordWrap(True)
        actions = W.QHBoxLayout()
        actions.addWidget(self.note, 1)
        self.destination = ""
        self.space = W.QPushButton("Check storage…")
        self.space.setEnabled(False)
        self.space.clicked.connect(self.inspect_storage)
        actions.addWidget(self.space)
        body.addLayout(actions)
        line = W.QHBoxLayout()
        self.search = W.QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Filter by name, path or status    ·    Ctrl+F")
        self.search.setAccessibleName("Filter records")
        self.category = W.QComboBox()
        self.category.setMinimumWidth(193)
        self.category.setAccessibleName("Filter by format or status")
        self.count = label("")
        line.addWidget(self.search, 1)
        line.addWidget(self.category)
        line.addWidget(self.count)
        body.addLayout(line)
        split = W.QSplitter(C.Qt.Vertical)
        self.table = W.QTableWidget()
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setDefaultAlignment(C.Qt.AlignLeft | C.Qt.AlignVCenter)
        self.table.itemSelectionChanged.connect(self.detail)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Selected record details")
        split.addWidget(self.table)
        split.addWidget(self.details)
        split.setSizes([305, 155])
        split.setChildrenCollapsible(False)
        body.addWidget(split, 1)
        self.split = split
        self.welcome = W.QFrame()
        self.welcome.setStyleSheet("QFrame#first {background:#141e2b;border:1px solid #334359;border-radius:9px;} #first QLabel {background:transparent;}")
        self.welcome.setObjectName("first")
        intro = W.QVBoxLayout(self.welcome)
        intro.setContentsMargins(26, 20, 26, 20)
        intro.setSpacing(12)
        intro.addStretch()
        intro.addWidget(label("Explore your models", "brand"))
        blurb = label("Choose a folder to list GGUF and Safetensors files by name and size. The selection lasts for this session. No model is loaded or run.")
        blurb.setWordWrap(True)
        intro.addWidget(blurb)
        links = W.QHBoxLayout()
        local = W.QPushButton("Choose folder…")
        local.setObjectName("primary")
        local.clicked.connect(self.choose_folder)
        links.addWidget(local)
        examples = W.QPushButton("Browse starter catalog")
        examples.clicked.connect(lambda: self.show_page(2))
        links.addWidget(examples)
        links.addStretch()
        intro.addLayout(links)
        intro.addWidget(label("Offline until you request metadata or approve a transfer.", "accent"))
        intro.addStretch()
        self.welcome.hide()
        body.addWidget(self.welcome, 1)
        self.search.textChanged.connect(self.populate)
        self.category.currentIndexChanged.connect(self.populate)
        G.QShortcut(G.QKeySequence.Find, self, activated=self.search.setFocus)
        G.QShortcut(G.QKeySequence("F5"), self, activated=self.reload)
        self.summary.hide()
        self.nav[0].setChecked(True)

    def closeEvent(self, event):
        if self.reader.isRunning():
            event.ignore()
            self.time.setText("Close after refresh")
            self.reader.finished.connect(self.close)
        else:
            event.accept()

    def choose_folder(self):
        if self.reader.isRunning():
            return
        selected = W.QFileDialog.getExistingDirectory(self, "Choose a model folder to scan",
            self.reader.folder or prefs.current["folder"], W.QFileDialog.DontUseNativeDialog |
            W.QFileDialog.ReadOnly | W.QFileDialog.ShowDirsOnly | W.QFileDialog.DontResolveSymlinks)
        if selected:
            self.reader.folder = selected
            self.filters.pop(0, None)
            self.filters.pop(1, None)
            if self.page in (0, 1):
                self.search.clear()
                self.category.setCurrentIndex(0)
            self.show_page(0)
            self.reload()

    def reload(self):
        if not self.reader.isRunning():
            self.choose.setEnabled(False)
            self.refresh.setEnabled(False)
            self.time.setText("Reading records…")
            self.reader.start()

    def idle(self):
        self.choose.setEnabled(True)
        self.refresh.setEnabled(True)

    def loaded(self, snapshot):
        if isinstance(snapshot, str):
            self.time.setText("Refresh failed")
            self.warning.show()
            self.warning.setText("Previous view may be stale. Check the installation. " + snapshot)
            return
        self.state = snapshot
        self.discover.setEnabled(True)
        self.time.setText("Read at " + time.strftime("%H:%M:%S"))
        self.warning.setText("   ·   ".join(snapshot["errors"]))
        self.warning.setVisible(bool(snapshot["errors"]))
        self.cards[0].setText("Local files   ›\n" + str(len(snapshot["inventory"])))
        self.cards[1].setText("Starter repositories   ›\n" + str(len(snapshot["catalog"])))
        d = snapshot["disk"]
        self.disk.setVisible(bool(d))
        self.bar.setVisible(bool(d and d.total))
        self.disk.setText("Choose a folder to view storage and model files." if not snapshot.get("folder") else "Storage unavailable")
        if d and d.total:
            used = 100*d.used/d.total
            volume = "Selected volume"
            self.disk.setText(f"{volume}    {used:.1f}% used    ·    {prefs.size(d.free)} available    ·    {prefs.size(d.total)} total")
            self.disk.setToolTip("Available    " + data.display(d.free))
            self.bar.setValue(round(used))
        self.show_page(self.page)

    def show_page(self, page):
        if self.state is None:
            for i, b in enumerate(self.nav):
                b.setChecked(i == self.page)
            return
        self.filters[self.page] = (self.search.text(), self.category.currentText())
        self.page = page
        for i, b in enumerate(self.nav):
            b.setChecked(i == page)
        self.title.setText(self.nav[page].text())
        self.summary.setVisible(page == 0)
        s = self.state
        self.rows = s[("inventory", "inventory", "catalog")[page]]
        welcome = page in (0, 1) and not s.get("folder")
        self.welcome.setVisible(welcome)
        for widget in (self.split, self.search, self.category, self.count, self.note):
            widget.setVisible(not welcome)
        self.space.setVisible(page == 0 and not welcome)
        if page == 0:
            self.rows = resources(self.rows)
            self.headers = ["File group", "Layout", "Location ID", "Size"]
        elif page == 1:
            self.headers = ["Saved filename", "Format", "Location ID", "Size"]
        if page in (0, 1):
            self.headers[0] = "File group" if page == 0 else "Filename"
            self.note.setText(("Metadata only   ·   " + ("Scan incomplete   ·   " if s["incomplete"] else "")
                               + s["folder"]) if s["folder"] else "No model folder selected")
        if page == 2:
            self.headers = ["Public repository", "Type", "Revision"]
            self.note.setText("Select a repository and click Hugging Face to review its pinned revision offline before fetching metadata.")
        query, category = self.filters.get(page, ("", ""))
        with C.QSignalBlocker(self.search), C.QSignalBlocker(self.category):
            self.search.setText(query)
            self.category.clear()
            self.category.addItems(["All layouts" if page == 0 else "All formats" if page == 1 else "All statuses"] +
                                   sorted({r[1] for r in self.rows}))
            self.category.setCurrentText(category)
        self.table.horizontalHeader().setSortIndicator(0, C.Qt.AscendingOrder)
        self.populate()

    def populate(self):
        if self.state is None:
            return
        view = data.select(self.rows, self.search.text(), self.category.currentText()
                           if self.category.currentIndex() > 0 else "")
        t = self.table
        with C.QSignalBlocker(t):
            t.setSortingEnabled(False)
            t.clear()
            t.setColumnCount(len(self.headers))
            t.setHorizontalHeaderLabels(self.headers)
            t.setRowCount(len(view))
            for i, row in enumerate(view):
                for j, value in enumerate(row[:len(self.headers)]):
                    numeric = j == 3
                    text = str(value)
                    key = text.casefold()
                    if numeric:
                        key = value if value is not None else -1
                        text = prefs.size(value)
                    item = Cell(text)
                    if numeric:
                        item.setToolTip(data.display(value))
                    item.setData(C.Qt.UserRole, key)
                    item.setData(C.Qt.UserRole + 1, i)
                    if j == 1:
                        item.setForeground(G.QColor("#78d8cb" if self.page != 2 else "#ffd18b"))
                    t.setItem(i, j, item)
            head = t.horizontalHeader()
            head.setSectionResizeMode(W.QHeaderView.Interactive)
            head.setSectionResizeMode(0, W.QHeaderView.Stretch)
            for j in range(1, len(self.headers)):
                t.setColumnWidth(j, 176 if j == 1 else 119)
            t.setSortingEnabled(True)
            self.view = view
            if view:
                t.selectRow(0)
        unit = ("groups", "files", "repositories")[self.page]
        self.count.setText(f"{len(view)} of {len(self.rows)} {unit}")
        self.detail()

    def preferences(self):
        from ai_resource_manager.settings_dialog import Settings
        dialog = Settings(self)
        if dialog.exec():
            self.destination = ""
            if self.state is not None:
                self.loaded(self.state)
        dialog.deleteLater()

    def show_history(self):
        from ai_resource_manager.history_dialog import History
        dialog = History(self)
        dialog.exec()
        dialog.deleteLater()

    def inspect_transfers(self):
        from ai_resource_manager.inspector_dialog import Inspector
        dialog = Inspector(self)
        dialog.exec()
        dialog.deleteLater()

    def browse_models(self):
        from ai_resource_manager.discovery_dialog import Browser
        dialog = Browser(self, Storage, self.state["inventory"])
        if self.page == 2 and self.table.selectedItems():
            row = self.view[self.table.selectedItems()[0].data(C.Qt.UserRole + 1)]
            dialog.repo.setText(row[0])
            dialog.revision.setText(row[3])
        dialog.exec()
        dialog.deleteLater()

    def inspect_storage(self):
        if self.page != 0 or not self.table.selectedItems():
            return
        row = self.view[self.table.selectedItems()[0].data(C.Qt.UserRole + 1)]
        if row[3] is None:
            return
        dialog = Storage(self, row, self.destination)
        dialog.exec()
        self.destination = dialog.path.text()
        dialog.deleteLater()

    def detail(self):
        self.space.setEnabled(False)
        items = self.table.selectedItems()
        if not items:
            message = "No matching records. Check filters or refresh the saved data."
            if self.page in (0, 1) and not self.rows:
                message = ("No GGUF or Safetensors files listed. Check the folder and scan status."
                           if self.reader.folder else
                           "Choose folder to list local GGUF and Safetensors files, or open Model catalog to explore a public repository.")
            self.details.setPlainText(message)
            return
        row = self.view[items[0].data(C.Qt.UserRole + 1)]
        text = row[0] + "   ·   " + row[1] + "\n"
        if self.page == 0:
            self.space.setEnabled(row[3] is not None)
            text += row[4]
        elif self.page == 1:
            text += "Location " + row[2] + "    /    " + row[4] + "\n" + prefs.detail(row[3])
        elif self.page == 2:
            text += "Pinned revision    " + row[3]
        self.details.setPlainText(text)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args not in ([], ["--portable-smoke"]):
        sys.exit("Standard desktop only")
    checking = bool(args)
    if checking:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    app = W.QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if not checking:
        try:
            prefs.current.update(prefs.load())
        except (OSError, ValueError, RecursionError):
            W.QMessageBox.warning(None, "Settings unavailable",
                "Using defaults. Check ~/.arm-desktop/preferences.json before saving.")
    window = Window()
    if checking:
        window.setAttribute(C.Qt.WA_DontShowOnScreen)
    window.show()
    if checking:
        window.loaded(workspace.read())
        app.processEvents()
        if len(window.nav) != 3 or hasattr(window, "transfer") or not window.choose.isVisible():
            raise RuntimeError("Unexpected desktop controls")
        if window.table.rowCount() or window.state["errors"] or window.grab().isNull():
            raise RuntimeError("Review empty workspace")
        window.nav[2].click()
        if window.table.rowCount() != len(workspace.CATALOG):
            raise RuntimeError("Starter catalog unavailable")
        from ai_resource_manager.inspector_dialog import Inspector
        inspector = Inspector(window)
        if inspector.path.count() or inspector.path.currentText():
            raise RuntimeError("Unexpected saved paths")
        print("PORTABLE_SMOKE=PASS")
    else:
        window.reload()
        sys.exit(app.exec())
