# SPDX-License-Identifier: GPL-3.0-only
"""Explicit local inspection and background readback."""
from PySide6 import QtCore as C, QtWidgets as W
from . import transfer_records as records
from .desktop_preferences import detail as display, current


class Check(C.QThread):
    def run(self):
        try:
            self.result = records.inspect(self.path, verify=self.verify, reference=self.reference)
        except Exception:
            self.result = dict(status="failed", contents_verified=False)


class Inspector(W.QDialog):
    def __init__(self, parent, reference=None):
        super().__init__(parent)
        self.setWindowTitle("Inspect transfers")
        self.resize(875, 520)
        body = W.QVBoxLayout(self)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(12)
        title = W.QLabel("Inspect transfers")
        title.setObjectName("brand")
        body.addWidget(title)
        body.addWidget(W.QLabel("Select the original destination containing completed or a partial folder. Inspection is offline. Recovery requires approval."))
        row = W.QHBoxLayout()
        self.path = W.QComboBox()
        self.path.setEditable(True)
        self.path.setInsertPolicy(W.QComboBox.NoInsert)
        self.path.setAccessibleName("Transfer destination")
        self.path.lineEdit().setPlaceholderText("Browse to the original transfer destination")
        row.addWidget(self.path, 1)
        self.browse = W.QPushButton("Browse…")
        self.browse.clicked.connect(self.choose)
        row.addWidget(self.browse)
        body.addLayout(row)
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("accent")
        body.addWidget(self.status)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Inspection details")
        body.addWidget(self.details)
        row = W.QHBoxLayout()
        self.last = None
        self.hashes = W.QPushButton("SHA-256 details")
        self.hashes.setCheckable(True)
        self.hashes.setChecked(current["hashes"])
        self.hashes.toggled.connect(self.show_verified)
        row.addWidget(self.hashes)
        row.addStretch()
        self.quick = W.QPushButton("Inspect folder")
        self.full = W.QPushButton("Verify files")
        self.recover = W.QPushButton("Review recovery…")
        self.recover.clicked.connect(self.review_recovery)
        self.close_button = W.QPushButton("Close")
        self.quick.clicked.connect(lambda: self.start(False))
        self.full.setObjectName("primary")
        self.full.clicked.connect(lambda: self.start(True))
        self.close_button.clicked.connect(self.reject)
        for button in (self.quick, self.full, self.recover, self.close_button):
            row.addWidget(button)
            button.setAutoDefault(False)
        body.addLayout(row)
        self.worker = Check(self)
        self.worker.finished.connect(self.finish)
        self.path.currentTextChanged.connect(self.reset)
        self.reference = reference
        if reference:
            self.path.setEditText(reference["folder"])
            self.path.setEnabled(False)
            self.browse.hide()
        self.reset()

    def review_recovery(self):
        if self.worker.isRunning() or not self.recover.isEnabled():
            return
        from .desktop_recovery import RecoveryJob
        from .pilot_dialog import Pilot
        folder = W.QFileDialog.getExistingDirectory(self, "Select a separate empty recovery folder",
                 current["folder"], W.QFileDialog.DontUseNativeDialog |
                 W.QFileDialog.ShowDirsOnly | W.QFileDialog.DontResolveSymlinks)
        if folder:
            dialog = Pilot(self, RecoveryJob(self.path.currentText(), folder))
            dialog.exec()
            completed = bool(dialog.worker.result and dialog.worker.result.get("contents_verified"))
            dialog.deleteLater()
            self.reset()
            if completed and self.reference:
                self.accept()
            elif completed:
                self.path.setEditText(folder)

    def reset(self):
        self.recover.hide()
        self.hashes.hide()
        self.last = None
        self.recover.setEnabled(False)
        self.status.setStyleSheet("color: #dce6ef")
        self.status.setText("No check performed")
        self.details.setPlainText("Inspect folder checks layout only. Verify files rereads the payload against saved hashes. "
                                  "For interrupted transfers, Verify files also estimates recovery. No files are changed.")

    def choose(self):
        folder = W.QFileDialog.getExistingDirectory(self, "Choose transfer destination", "",
                 W.QFileDialog.DontUseNativeDialog | W.QFileDialog.ReadOnly |
                 W.QFileDialog.ShowDirsOnly | W.QFileDialog.DontResolveSymlinks)
        if folder:
            self.path.setEditText(folder)

    def controls(self, enabled):
        for obj in (self.quick, self.full, self.path, self.browse, self.close_button):
            obj.setEnabled(enabled)

    def start(self, verify):
        if self.worker.isRunning():
            return
        self.recover.hide()
        self.hashes.hide()
        self.last = None
        self.recover.setEnabled(False)
        self.controls(False)
        self.worker.path = self.path.currentText()
        self.worker.reference = self.reference["reference"] if self.reference else None
        self.worker.verify = verify
        self.status.setText("Reading files…" if verify else "Inspecting folder…")
        self.details.clear()
        self.worker.start()

    def finish(self):
        self.controls(True)
        if self.reference:
            self.path.setEnabled(False)
        result = self.worker.result
        state = result["status"]
        messages = dict(completed_unverified="Completed folder found. Use Verify files to check contents.",
                        empty="Empty destination.", busy="Transfer is busy. Wait before checking again.",
                        no_reference="No independent reference for this destination. Contents unverified.",
                        partial_review="Interrupted transfer. Preserve all files. Resume is disabled.",
                        review_required="Unexpected folder layout. Inspect manually and preserve the contents.",
                        failed="Check failed. Review the path, permissions, file integrity and saved reference.")
        lines = [self.worker.path, ""]
        if result["contents_verified"]:
            count = result["file_count"]
            noun = "file" if count == 1 else "files"
            self.status.setStyleSheet("color: #65e2cb")
            self.status.setText(f"Verified {count} {noun}   ·   {display(result['total_bytes'])}")
            self.last = result
            self.hashes.show()
            self.show_verified()
            return
        else:
            self.status.setStyleSheet("color: #ffce83")
            self.status.setText(messages.get(state, "Review required"))
        if "estimated_bytes" in result:
            eligible = (sorted(i["action"] for i in result["files"]) == ["range", "reuse"]
                        and result["full_bytes"] < 10_000_000)
            self.recover.setVisible(eligible)
            self.recover.setEnabled(eligible)
            lines.append("Review recovery checks the pinned plan again." if eligible else
                         "Live recovery requires one matched and one short file under 10 MB combined.")
            self.status.setText("Recovery estimate only   ·   No download started")
            lines.extend(["Full payload    " + display(result["full_bytes"]),
                          "Estimated download if ranges work    " + display(result["estimated_bytes"]),
                          "Download if short files restart    " + display(result["unverified_planned_bytes"]),
                          "Verified whole files    " + display(result["matched_bytes"]), "",
                          "Partial data is unverified. A reconstructed file must pass its full SHA-256 check.",
                          "Recovery would require a separate empty destination and new approval.", ""])
        elif "matched_bytes" in result:
            lines.extend(["Matched    " + display(result["matched_bytes"]),
                          "Unverified    " + display(result["unverified_planned_bytes"])])
        for item in result.get("files", []):
            lines.append(item["path"])
            if "action" in item:
                action = {"reuse": "Verified whole file · reuse", "range": "Unverified prefix · request remaining bytes",
                          "replace": "Fetch full file"}[item["action"]]
                lines.extend([action + "    (" + item["state"].replace("_", " ") + ")",
                              "Estimated download    " + display(item["needed"])])
                if "header" in item:
                    lines.append("Range    " + item["header"])
                lines.append("")
            elif "sha256" in item:
                lines.extend([display(item["size_bytes"]), item["sha256"], ""])
            else:
                lines.append(item["state"].replace("_", " "))
        self.details.setPlainText("\n".join(lines))

    def show_verified(self):
        if self.last is None:
            return
        lines = [self.worker.path, "", "Manifest and all file hashes matched."]
        if self.hashes.isChecked():
            lines.extend(["Manifest SHA-256", self.last["manifest_sha256"]])
        for item in self.last["files"]:
            lines.extend(["", item["path"], display(item["size_bytes"])])
            if self.hashes.isChecked():
                lines.append("SHA-256    " + item["sha256"])
        self.details.setPlainText("\n".join(lines))

    def reject(self):
        if not self.worker.isRunning():
            super().reject()
