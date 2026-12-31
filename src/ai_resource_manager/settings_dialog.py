# SPDX-License-Identifier: GPL-3.0-only
from PySide6 import QtWidgets as W
from . import desktop_preferences as prefs, destination
from .pilot_dialog import Approval


class Settings(W.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(640, 435)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        title = W.QLabel("Settings")
        title.setObjectName("brand")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("Starting folder for new downloads"))
        line = W.QHBoxLayout()
        self.folder = W.QLineEdit()
        self.folder.setAccessibleName("Starting folder")
        self.folder.setPlaceholderText("Choose a folder each time")
        self.folder.setClearButtonEnabled(True)
        line.addWidget(self.folder, 1)
        browse = W.QPushButton("Browse…")
        browse.clicked.connect(self.choose)
        line.addWidget(browse)
        layout.addLayout(line)
        hint = W.QLabel("Browse starts here. Each transfer still needs a separate empty destination and explicit approval.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = W.QFormLayout()
        self.reserve = W.QSpinBox()
        self.reserve.setRange(0, 1000000)
        self.reserve.setSuffix(" GiB")
        self.reserve.setMinimumHeight(36)
        self.units = W.QComboBox()
        self.units.addItems(["Decimal    ·    MB, GB, TB", "Binary    ·    MiB, GiB, TiB"])
        form.addRow("Keep free for new downloads", self.reserve)
        form.addRow("File sizes", self.units)
        layout.addLayout(form)
        self.hashes = Approval("Show SHA-256 details by default in history and inspection")
        layout.addWidget(self.hashes)
        self.note = W.QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName("warning")
        layout.addWidget(self.note)
        layout.addStretch()
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Save | W.QDialogButtonBox.Cancel |
                                     W.QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        buttons.button(W.QDialogButtonBox.RestoreDefaults).clicked.connect(lambda: self.set_values(prefs.DEFAULTS))
        layout.addWidget(buttons)
        self.set_values(prefs.current)

    def set_values(self, values):
        self.folder.setText(values["folder"])
        self.reserve.setValue(values["reserve"])
        self.units.setCurrentIndex(int(values["binary"]))
        self.hashes.setChecked(values["hashes"])
        self.note.setText("Saved on this computer only in ~/.arm-desktop/preferences.json")

    def choose(self):
        path = W.QFileDialog.getExistingDirectory(self, "Starting folder", self.folder.text(),
            W.QFileDialog.DontUseNativeDialog | W.QFileDialog.ShowDirsOnly |
            W.QFileDialog.ReadOnly | W.QFileDialog.DontResolveSymlinks)
        if path:
            self.folder.setText(path)

    def apply(self):
        folder = self.folder.text()
        try:
            if folder:
                destination.existing(folder)
            values = prefs.validate(dict(folder=folder, reserve=self.reserve.value(),
                binary=bool(self.units.currentIndex()), hashes=self.hashes.isChecked()))
        except (ValueError, OSError, RuntimeError):
            self.note.setText("Choose an existing absolute directory without links, or clear the field.")
            return
        try:
            prefs.save(values)
        except (OSError, ValueError, RecursionError):
            self.note.setText("Could not confirm the save. Check the private settings folder and file permissions.")
            return
        self.accept()
