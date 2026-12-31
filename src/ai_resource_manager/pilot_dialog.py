# SPDX-License-Identifier: GPL-3.0-only
"""One explicitly approved transfer. No automatic retry or resume."""
from threading import Event
from PySide6 import QtCore as C, QtWidgets as W, QtGui as G
from . import download_job


class Approval(W.QCheckBox):
    """Keep the native checkbox semantics and draw an explicit tick."""
    def __init__(self, text):
        super().__init__(text)
        self.setStyleSheet("""
            QCheckBox {spacing:12px;padding:7px;border:2px solid transparent;border-radius:6px;}
            QCheckBox:focus {border-color:#facc5b;}
            QCheckBox::indicator {width:22px;height:22px;border:2px solid #f1f6ff;
                                  border-radius:4px;background:#0a1322;}
            QCheckBox::indicator:enabled:unchecked {border:2px solid #f1f6ff;background:#0a1322;}
            QCheckBox::indicator:checked {background:#65f2d5;border-color:#65f2d5;}
            QCheckBox::indicator:disabled:unchecked {border-color:#92a6bb;}
        """)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            opt = W.QStyleOptionButton()
            self.initStyleOption(opt)
            rect = self.style().subElementRect(W.QStyle.SE_CheckBoxIndicator, opt, self)
            painter = G.QPainter(self)
            painter.setRenderHint(G.QPainter.Antialiasing)
            painter.setPen(G.QPen(G.QColor("#081523"), 3, C.Qt.SolidLine, C.Qt.RoundCap))
            painter.translate(rect.center())
            painter.drawLine(-6, 0, -2, 5)
            painter.drawLine(-2, 5, 7, -5)
            painter.end()


class Worker(C.QThread):
    progress = C.Signal(object)

    def __init__(self, parent, view=None, approval=None):
        super().__init__(parent)
        self.backend = parent.backend
        self.view = view
        self.approval = approval
        self.keep = parent.keep.isChecked()
        self.stop = Event()
        self.result = None
        self.message = ""

    def run(self):
        try:
            if self.view is None:
                self.result = self.backend.preview()
            else:
                if self.keep:
                    from .transfer_records import save
                    try:
                        save(self.view, getattr(self.backend, "listing_sizes", None))
                    except Exception:
                        self.message = "Cannot save the local reference. Download did not start."
                        return
                self.result = self.backend.execute(self.view, approval=self.approval,
                                            cancel=self.stop, notify=self.progress.emit)
        except download_job.Cancelled:
            self.message = "Cancelled. Preserve any partial files."
        except Exception as exc:
            self.message = ("Preview blocked" if self.view is None else "Transfer or verification stopped")
            self.message += " (" + type(exc).__name__ + "). Inspect before retrying."
        if self.message:
            self.message += " Directory state · " + self.backend.inspect()


class Pilot(W.QDialog):
    def __init__(self, parent, backend):
        super().__init__(parent)
        self.backend = backend
        self.target = backend.target
        self.recovering = getattr(backend, "recovering", False)
        self.setWindowTitle("Hugging Face   /   Transfer review")
        self.setStyleSheet("QPushButton:disabled {color:#8393a6;background:#101620;} QPushButton#go:enabled {background:#22665d;color:white;}")
        self.resize(890, 620)
        self.busy = False
        self.view = None
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = W.QLabel("Review recovery" if self.recovering else "Review download")
        title.setObjectName("brand")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("Public model   ·   Fixed revision   ·   No overwriting"))
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Transfer plan")
        layout.addWidget(self.details)
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setObjectName("accent")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.current = W.QLabel()
        self.current.setTextFormat(C.Qt.PlainText)
        self.current.setWordWrap(True)
        self.current.hide()
        layout.addWidget(self.current)
        self.bar = W.QProgressBar()
        self.bar.setFormat("Staged    %p%")
        self.bar.setValue(0)
        self.bar.setStyleSheet("QProgressBar {height:24px;text-align:center;} QProgressBar::chunk {background:#24665f;}")
        layout.addWidget(self.bar)
        self.accept_plan = Approval("I approve one download to the destination above.")
        self.accept_plan.toggled.connect(self.enable)
        self.keep = Approval("Save plan, path and hashes for later verification (~/.arm-verification)")
        if hasattr(backend, "listing_sizes"):
            self.keep.setText("Save plan, paths, hashes and listing for verification and recovery (~/.arm-verification)")
        self.keep.setEnabled(False)
        self.keep.toggled.connect(lambda: self.accept_plan.setChecked(False))
        layout.addWidget(self.keep)
        layout.addWidget(self.accept_plan)
        line = W.QHBoxLayout()
        line.addStretch()
        self.start = W.QPushButton("Recover now" if self.recovering else "Download now")
        self.start.setObjectName("go")
        self.cancel = W.QPushButton("Cancel transfer")
        self.dismiss = W.QPushButton("Close")
        for b, callback in ((self.start, self.launch), (self.cancel, self.request_stop), (self.dismiss, self.reject)):
            b.setAutoDefault(False)
            b.clicked.connect(callback)
            line.addWidget(b)
        layout.addLayout(line)
        self.begin(Worker(self))

    def enable(self):
        self.start.setEnabled(not self.busy and self.view is not None and self.accept_plan.isChecked())

    def begin(self, worker):
        self.busy = True
        self.worker = worker
        self.start.setEnabled(False)
        self.dismiss.setEnabled(False)
        self.keep.setEnabled(False)
        self.accept_plan.setEnabled(False)
        self.cancel.setEnabled(worker.view is not None)
        self.status.setText("Checking saved metadata and destination…" if worker.view is None else "Starting…")
        worker.progress.connect(self.progress, C.Qt.QueuedConnection)
        worker.finished.connect(self.finish)
        worker.start()

    def launch(self):
        if self.busy or self.view is None or not self.accept_plan.isChecked():
            return
        view, self.view = self.view, None
        self.begin(Worker(self, view, view["approval_fingerprint"]))

    def request_stop(self):
        self.worker.stop.set()
        self.cancel.setEnabled(False)
        self.status.setText("Cancellation requested. Waiting for the current operation…")

    @C.Slot(object)
    def progress(self, event):
        state = event["state"]
        if state == "published":
            self.cancel.setEnabled(False)
            self.status.setText("Published. Independently verifying all files and the manifest…")
            return
        self.bar.setValue(int(event["percent"]))
        index = event["file_index"]
        if index:
            name = self.entries[index-1]["path"]
            shown = name if len(name) <= 80 else "…" + name[-79:]
            self.current.setText(f"File {index} of {len(self.entries)}    {shown}    ·    "
                                 f"{event['file_bytes']:,} / {event['file_total']:,} bytes")
            self.current.setToolTip(name)
            self.current.show()
        if state == "verifying":
            self.cancel.setEnabled(False)
        if self.worker.stop.is_set():
            return
        rate, eta = event["average_bytes_per_second"], event["staging_eta_seconds"]
        speed = f"{rate/2**20:.2f} MiB/s" if rate else "Measuring speed"
        remaining = f"{eta}s" if eta is not None else "unknown"
        self.status.setText(f"{state.capitalize()}   ·   {event['staged_bytes']:,} bytes   ·   {speed}   ·   Staging ETA {remaining}")

    @C.Slot()
    def finish(self):
        worker = self.worker
        self.busy = False
        self.cancel.setEnabled(False)
        self.dismiss.setEnabled(True)
        if worker.message:
            self.status.setText(worker.message)
            self.details.appendPlainText("Destination\n" + str(self.target) +
                                         "\nExisting files are preserved. No automatic retries.")
        elif worker.view is None:
            self.view = worker.result
            plan = self.view["plan"]
            from .desktop_preferences import detail as display
            self.entries = plan["files"]
            self.amount = plan["total_bytes"]
            count = len(self.entries)
            noun = "file" if count == 1 else "files"
            self.accept_plan.setText(f"I approve downloading {count} {noun} ({self.amount:,} bytes) to this destination.")
            lines = [f"Repository    {plan['repository']}", f"Revision    {plan['commit']}",
                     "Output folder", plan["destination"] + "/completed/payload/",
                     f"Payload limit    {display(self.amount)}",
                     f"Keep free    {display(plan['reserve_bytes'])}", "Existing files refused", ""]
            if self.recovering:
                amount = self.view["requested_bytes"]
                self.accept_plan.setText(f"I approve downloading {amount:,} bytes to reconstruct these files in the new folder.")
                lines[:0] = ["Original preserved    " + self.view["source"],
                             f"Download    {amount:,} bytes    ·    " + self.view["range_header"],
                             "No full download fallback. The complete output will be verified.", ""]
                for action in self.view["actions"]:
                    label = "Reuse verified file" if action["action"] == "reuse" else "Complete partial file"
                    lines.append(label + "    " + action["path"])
            for i, item in enumerate(self.entries, 1):
                lines.extend([f"{i} / {count}    {item['path']}", display(item["size_bytes"]),
                              "SHA-256    " + item["sha256"], ""])
            lines.extend(["Expected manifest SHA-256", self.view["expected_manifest_sha256"],
                          "Approval fingerprint", self.view["approval_fingerprint"]])
            self.details.setPlainText("\n".join(lines))
            self.keep.setEnabled(True)
            self.accept_plan.setEnabled(True)
            self.status.setText("Preview ready   ·   No payload requested")
            self.enable()
        else:
            self.bar.setValue(100)
            self.status.setText(f"Published and independently verified   ·   {self.amount:,} bytes")
            self.current.setText(f"Verified {len(self.entries)} of {len(self.entries)}    ·    Manifest and payload matched")
            self.current.setToolTip("")
            self.current.show()
            self.details.appendPlainText("\nVerified manifest SHA-256\n" + worker.result["manifest_sha256"])
            for item in worker.result.get("files", self.entries):
                self.details.appendPlainText(item["path"] + "    " + item["sha256"])

    def reject(self):
        if not self.busy:
            super().reject()
