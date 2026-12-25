from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import sys
import time
import traceback
import threading

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from PySide6.QtCore import QThread, Signal, QTimer
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog,
    QSpinBox, QCheckBox, QProgressBar, QPlainTextEdit
)

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "diagnostics" / "fast_comparison"
REPORTS.mkdir(parents=True, exist_ok=True)

PATTERN = re.compile(
    r"^([A-Za-z0-9]+)_(\d{8})_(raw|diff)\.parquet$",
    re.I
)

RULE_VERSION = "1"


def scan(root):
    result = {}
    for folder, _, files in os.walk(root):
        for name in files:
            match = PATTERN.fullmatch(name)
            if not match:
                continue
            key = tuple(match.groups())
            key = (key[0].upper(), key[1], key[2].lower())
            path = Path(folder) / name

            if key in result:
                raise ValueError(
                    f"Duplicate file key: {key}\n"
                    f"{result[key]}\n{path}"
                )

            result[key] = path
    return result


def signature(path):
    if path is None:
        return None
    stat = path.stat()
    return [
        str(path.resolve()),
        stat.st_size,
        stat.st_mtime_ns
    ]


def json_value(value):
    return json.dumps(
        value, ensure_ascii=False,
        default=str
    )


def compare_pair(left, right):
    if left is None:
        return "extra", []

    if right is None:
        return "missing", []

    a = pq.read_table(left, use_threads=False)
    b = pq.read_table(right, use_threads=False)

    details = []

    if a.column_names != b.column_names:
        details.append({
            "type": "columns",
            "old": a.column_names,
            "new": b.column_names
        })

    if not a.schema.equals(b.schema, check_metadata=False):
        details.append({
            "type": "schema",
            "old": str(a.schema),
            "new": str(b.schema)
        })

    key = "\u4ee3\u865f"

    if key not in a.column_names or key not in b.column_names:
        if not a.equals(b):
            details.append({
                "type": "unkeyed_content",
                "old": str(left),
                "new": str(right)
            })
        return ("different" if details else "same"), details

    for table in (a, b):
        if table[key].null_count:
            raise ValueError("Null asset key")
        if pc.count_distinct(table[key]).as_py() != table.num_rows:
            raise ValueError("Duplicate asset key")

    a = a.sort_by([(key, "ascending")]).combine_chunks()
    b = b.sort_by([(key, "ascending")]).combine_chunks()

    if a.equals(b) and not details:
        return "same", []

    ak = a[key].to_pylist()
    bk = b[key].to_pylist()

    ai = {value: i for i, value in enumerate(ak)}
    bi = {value: i for i, value in enumerate(bk)}

    for asset in ai.keys() - bi.keys():
        details.append({
            "type": "missing_asset",
            "asset": asset,
            "old": a.slice(ai[asset], 1).to_pylist()[0],
            "new": None
        })

    for asset in bi.keys() - ai.keys():
        details.append({
            "type": "extra_asset",
            "asset": asset,
            "old": None,
            "new": b.slice(bi[asset], 1).to_pylist()[0]
        })

    common = sorted(ai.keys() & bi.keys())

    if common:
        aa = a.take(pa.array(
            [ai[x] for x in common], type=pa.int64()
        ))
        bb = b.take(pa.array(
            [bi[x] for x in common], type=pa.int64()
        ))

        for column in a.column_names:
            if column == key or column not in b.column_names:
                continue

            x = aa[column]
            y = bb[column]

            try:
                equal = pc.fill_null(pc.equal(x, y), False)

                equal = pc.or_(
                    equal,
                    pc.and_(pc.is_null(x), pc.is_null(y))
                )

                if (
                    pa.types.is_floating(x.type)
                    and pa.types.is_floating(y.type)
                ):
                    both_nan = pc.fill_null(
                        pc.and_(pc.is_nan(x), pc.is_nan(y)),
                        False
                    )
                    equal = pc.or_(equal, both_nan)

                indices = pc.indices_nonzero(
                    pc.invert(equal)
                ).to_pylist()

            except (pa.ArrowException, TypeError):
                indices = [
                    i for i, (v, w) in enumerate(
                        zip(x.to_pylist(), y.to_pylist())
                    )
                    if v != w
                ]

            for i in indices:
                details.append({
                    "type": "value",
                    "asset": common[i],
                    "column": column,
                    "old": x[i].as_py(),
                    "new": y[i].as_py()
                })

    return ("different" if details else "same"), details


def execute_job(job):
    key, left, right, sig = job
    started = time.perf_counter()

    try:
        status, details = compare_pair(left, right)

        if json_value([
            RULE_VERSION,
            signature(left),
            signature(right)
        ]) != sig:
            raise RuntimeError("File changed during comparison")

    except Exception:
        status = "error"
        details = [{
            "type": "error",
            "message": traceback.format_exc()
        }]

    return (
        key, sig, status, details,
        time.perf_counter() - started
    )


def connect_db():
    db = sqlite3.connect(REPORTS / "comparison.sqlite3")

    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")

    db.execute("""
        CREATE TABLE IF NOT EXISTS results (
            scope TEXT NOT NULL,
            file_key TEXT NOT NULL,
            signature TEXT NOT NULL,
            status TEXT NOT NULL,
            details TEXT NOT NULL,
            seconds REAL NOT NULL,
            PRIMARY KEY(scope, file_key)
        )
    """)

    db.commit()
    return db


def run_compare(left_root, right_root, workers,
                incremental, stop, progress):

    started = time.perf_counter()
    left = scan(left_root)
    right = scan(right_root)

    keys = sorted(left.keys() | right.keys())
    total = len(keys)

    scope = json_value([
        str(Path(left_root).resolve()),
        str(Path(right_root).resolve())
    ])

    scan_seconds = time.perf_counter() - started

    db = connect_db()
    counts = Counter()
    categories = Counter()
    reused = 0
    done = 0
    work_seconds = 0.0
    pending = set()

    stamp = time.strftime("%Y%m%d_%H%M%S")
    output = REPORTS / f"comparison_{stamp}.csv"
    summary_path = REPORTS / f"summary_{stamp}.txt"

    try:
        with output.open(
            "w", encoding="utf-8-sig", newline=""
        ) as stream, ThreadPoolExecutor(
            max_workers=workers
        ) as pool:

            writer = csv.writer(stream)
            writer.writerow([
                "ETF", "Date", "Kind", "Status",
                "Category", "Asset", "Column",
                "Old", "New", "Message"
            ])

            def save(result, cached=False):
                nonlocal done, reused, work_seconds

                key, sig, status, details, seconds = result
                key_text = json_value(key)

                if not cached:
                    db.execute("""
                        INSERT OR REPLACE INTO results
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        scope, key_text, sig, status,
                        json_value(details), seconds
                    ))
                    work_seconds += seconds
                else:
                    reused += 1

                counts[status] += 1
                done += 1

                if status != "same":
                    for detail in details or [{}]:
                        category = detail.get("type", status)
                        categories[category] += 1

                        writer.writerow([
                            *key, status, category,
                            detail.get("asset", ""),
                            detail.get("column", ""),
                            json_value(detail.get("old")),
                            json_value(detail.get("new")),
                            detail.get("message", "")
                        ])

                if done % 256 == 0:
                    db.commit()
                    stream.flush()

            last_refresh = time.monotonic()

            def drain(block=True):
                nonlocal last_refresh

                if not pending:
                    return

                finished, _ = wait(
                    pending,
                    timeout=None if block else 0,
                    return_when=FIRST_COMPLETED
                )

                for future in finished:
                    pending.remove(future)
                    save(future.result())

                now = time.monotonic()

                if now - last_refresh >= 0.25:
                    progress(done, total, dict(counts))
                    last_refresh = now

            for key in keys:
                if stop.is_set():
                    break

                lp = left.get(key)
                rp = right.get(key)

                sig = json_value([
                    RULE_VERSION,
                    signature(lp),
                    signature(rp)
                ])

                row = None

                if incremental:
                    row = db.execute("""
                        SELECT status, details, seconds
                        FROM results
                        WHERE scope=? AND file_key=?
                          AND signature=? AND status!='error'
                    """, (
                        scope, json_value(key), sig
                    )).fetchone()

                if row:
                    save((
                        key, sig, row[0],
                        json.loads(row[1]), row[2]
                    ), cached=True)
                else:
                    pending.add(pool.submit(
                        execute_job, (key, lp, rp, sig)
                    ))

                if len(pending) >= workers * 4:
                    drain()

                if time.monotonic() - last_refresh >= 0.25:
                    progress(done, total, dict(counts))
                    last_refresh = time.monotonic()

            while pending:
                drain()

            db.commit()

        elapsed = time.perf_counter() - started

        summary = "\n".join([
            "=== Fast Comparison ===",
            f"Status: {'Cancelled' if stop.is_set() else 'Completed'}",
            f"Total: {total:,}",
            f"Processed: {done:,}",
            f"Reused: {reused:,}",
            f"Same: {counts['same']:,}",
            f"Different: {counts['different']:,}",
            f"Missing: {counts['missing']:,}",
            f"Extra: {counts['extra']:,}",
            f"Errors: {counts['error']:,}",
            f"Scan seconds: {scan_seconds:.3f}",
            f"Worker seconds: {work_seconds:.3f}",
            f"Wall seconds: {elapsed:.3f}",
            f"Files/sec: {done / max(elapsed, 0.001):.2f}",
            "",
            "=== Difference categories ===",
            *[
                f"{name}: {count:,}"
                for name, count in categories.most_common()
            ],
            "",
            f"Details: {output}",
            f"Database: {REPORTS / 'comparison.sqlite3'}"
        ])

        summary_path.write_text(summary, encoding="utf-8")
        progress(done, total, dict(counts))

        return summary

    finally:
        db.close()


class Worker(QThread):
    progress = Signal(int, int, object)
    result = Signal(str)
    failure = Signal(str)

    def __init__(self, left, right, workers, incremental):
        super().__init__()
        self.args = left, right, workers, incremental
        self.stop = threading.Event()

    def run(self):
        try:
            result = run_compare(
                *self.args,
                self.stop,
                self.progress.emit
            )
            self.result.emit(result)

        except Exception:
            error = traceback.format_exc()
            path = REPORTS / (
                "error_" + time.strftime("%Y%m%d_%H%M%S") + ".txt"
            )
            path.write_text(error, encoding="utf-8")
            self.failure.emit(error)


class Window(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("ETF - Fast Comparison")
        self.resize(850, 620)

        self.worker = None
        layout = QVBoxLayout(self)

        self.left = self.path_row(layout, "Reference")
        self.right = self.path_row(layout, "Current")

        self.right.setText(str(ROOT))

        settings = QHBoxLayout()
        settings.addWidget(QLabel("Workers"))

        self.workers = QSpinBox()
        self.workers.setRange(1, 256)
        self.workers.setValue(min(8, os.cpu_count() or 4))
        settings.addWidget(self.workers)

        self.incremental = QCheckBox("Incremental comparison")
        self.incremental.setChecked(True)
        settings.addWidget(self.incremental)
        settings.addStretch()
        layout.addLayout(settings)

        actions = QHBoxLayout()

        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self.start)
        actions.addWidget(self.start_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel)
        actions.addWidget(self.cancel_button)

        copy_button = QPushButton("Copy summary")
        copy_button.clicked.connect(self.copy_summary)
        actions.addWidget(copy_button)

        folder_button = QPushButton("Open reports")
        folder_button.clicked.connect(
            lambda: os.startfile(str(REPORTS))
        )
        actions.addWidget(folder_button)

        layout.addLayout(actions)

        self.bar = QProgressBar()
        layout.addWidget(self.bar)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

    def path_row(self, layout, label):
        row = QHBoxLayout()
        row.addWidget(QLabel(label))

        edit = QLineEdit()
        row.addWidget(edit)

        button = QPushButton("Browse")
        button.clicked.connect(
            lambda: self.choose_folder(edit)
        )

        row.addWidget(button)
        layout.addLayout(row)
        return edit

    def choose_folder(self, edit):
        path = QFileDialog.getExistingDirectory(
            self, "Select folder", edit.text()
        )
        if path:
            edit.setText(path)

    def start(self):
        left = self.left.text().strip()
        right = self.right.text().strip()

        if not left or not right:
            self.log.setPlainText("Select both folders.")
            return

        if not Path(left).is_dir() or not Path(right).is_dir():
            self.log.setPlainText("Invalid folder.")
            return

        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)

        self.worker = Worker(
            left, right,
            self.workers.value(),
            self.incremental.isChecked()
        )

        self.worker.progress.connect(self.update_progress)
        self.worker.result.connect(self.show_result)
        self.worker.failure.connect(self.show_result)
        self.worker.finished.connect(self.finished)

        self.worker.start()

    def update_progress(self, done, total, counts):
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)

        self.log.setPlainText(
            f"Processed: {done:,} / {total:,}\n\n"
            + "\n".join(
                f"{key}: {value:,}"
                for key, value in sorted(counts.items())
            )
        )

    def show_result(self, text):
        self.log.setPlainText(text)
        self.copy_summary()

    def copy_summary(self):
        text = self.log.toPlainText()
        data = text.encode("utf-8")

        if len(data) > 16384:
            text = data[:16000].decode(
                "utf-8", errors="ignore"
            )
            text += "\n[Full report saved to disk]"

        QApplication.clipboard().setText(text)

    def cancel(self):
        if self.worker:
            self.worker.stop.set()
            self.cancel_button.setEnabled(False)

    def finished(self):
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.stop.set()
            event.ignore()
            return
        event.accept()


def smoke_test():
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    print("Comparison window created:", window.isVisible())
    QTimer.singleShot(500, app.quit)
    code = app.exec()
    print("GUI loop exit:", code)
    return code


def main():
    if "--smoke-test" in sys.argv:
        return smoke_test()

    app = QApplication(sys.argv)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())