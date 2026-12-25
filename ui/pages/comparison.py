import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from PySide6.QtCore import Qt, QDate, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QPushButton, QLineEdit,
    QSpinBox, QDoubleSpinBox, QDateEdit,
    QComboBox, QPlainTextEdit, QProgressBar,
    QFileDialog, QTabWidget, QListWidget,
    QListWidgetItem, QMessageBox,
    QAbstractItemView, QTableWidget, QTableWidgetItem, QHeaderView
)

from datetime import datetime
from PySide6.QtCore import QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableView, QDialog


from PySide6.QtGui import QPainter, QPen, QImage
from PySide6.QtCore import QRectF, QItemSelectionModel
from PySide6.QtWidgets import QSlider

from PySide6.QtWidgets import QHeaderView
from PySide6.QtCore import QEvent, QPointF
from bisect import bisect_left, bisect_right

from PySide6.QtWidgets import QStyledItemDelegate, QStyle
from PySide6.QtCore import QRect

from core.paths import ROOT, RAW, DIFF
from core.calendar import sessions as calendar_days, previous_session as previous_day, next_session as next_day
from storage.parquet import cache_path, read_frame
from ui.workers import Downloader, CompareWorker
from ui.components.coverage import CoverageCellDelegate, CoverageDateHeader, CoverageOverview, CoverageModel
class ComparisonPage:
    def compare_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        self.old_raw = QLineEdit()
        self.old_diff = QLineEdit()

        for title, field in [
            ("舊 Raw 資料夾", self.old_raw),
            ("舊 Diff 資料夾", self.old_diff),
        ]:
            row = QHBoxLayout()
            row.addWidget(QLabel(title))
            row.addWidget(field)

            button = QPushButton("瀏覽")
            button.clicked.connect(
                lambda checked=False, f=field:
                self.choose_folder(f)
            )
            row.addWidget(button)
            layout.addLayout(row)

        from PySide6.QtWidgets import QCheckBox
        options = QHBoxLayout()
        options.addWidget(QLabel("平行工作數"))
        self.compare_workers = QSpinBox()
        self.compare_workers.setRange(1, 256)
        self.compare_workers.setValue(8)
        options.addWidget(self.compare_workers)
        self.compare_incremental = QCheckBox("增量比對")
        self.compare_incremental.setChecked(True)
        options.addWidget(self.compare_incremental)
        options.addStretch()
        layout.addLayout(options)
        from PySide6.QtWidgets import QCheckBox
        scope_row = QHBoxLayout()
        self.compare_codes = QLineEdit()
        self.compare_codes.setPlaceholderText("留空＝全部；例如 0050, 0056")
        scope_row.addWidget(QLabel("ETF"))
        scope_row.addWidget(self.compare_codes, 1)
        self.compare_kind = QComboBox()
        self.compare_kind.addItems(["Raw + Diff", "Raw", "Diff"])
        scope_row.addWidget(QLabel("資料類型"))
        scope_row.addWidget(self.compare_kind)
        self.compare_exact=QCheckBox()
        self.compare_exact.hide()
        scope_row.addWidget(self.compare_exact)
        layout.addLayout(scope_row)
        dates = QHBoxLayout()
        self.compare_all_dates = QCheckBox("全部日期")
        self.compare_all_dates.setChecked(True)
        dates.addWidget(self.compare_all_dates)
        self.compare_from = QDateEdit(QDate.currentDate().addMonths(-1))
        self.compare_to = QDateEdit(QDate.currentDate())
        for label, field in [("開始", self.compare_from), ("結束", self.compare_to)]:
            field.setCalendarPopup(True)
            field.setDisplayFormat("yyyy-MM-dd")
            field.setEnabled(False)
            self.compare_all_dates.toggled.connect(lambda checked, f=field: f.setEnabled(not checked))
            dates.addWidget(QLabel(label))
            dates.addWidget(field)
        dates.addStretch()
        layout.addLayout(dates)
        button = QPushButton("開始比對")
        button.clicked.connect(self.compare)
        layout.addWidget(button)

        def lock_scope(active):
            for w in (self.compare_codes,self.compare_all_dates,self.compare_from,self.compare_to):
                w.setEnabled(not active)
        self.compare_exact.toggled.connect(lock_scope)
        self.compare_log = QPlainTextEdit()
        self.compare_log.setReadOnly(True)
        self.compare_log.document().setMaximumBlockCount(500)
        layout.addWidget(self.compare_log)

        button = QPushButton("複製統計摘要")
        button.clicked.connect(
            self.copy_comparison_summary
        )
        layout.addWidget(button)

        reports = QPushButton("開啟完整比對報告")
        reports.clicked.connect(self.open_comparison_reports)
        layout.addWidget(reports)
        return page


    def choose_folder(self, field):
        folder = QFileDialog.getExistingDirectory(self)

        if folder:
            field.setText(folder)


    def compare(self):
        if self.compare_worker and self.compare_worker.isRunning():
            return

        import re
        codes = {c.upper() for c in re.split(r"[,，、;；\s]+", self.compare_codes.text().strip()) if c}
        if any(not c.isascii() or not c.isalnum() for c in codes):
            QMessageBox.warning(self, "提示", "ETF 代號格式錯誤")
            return
        start = end = None
        if not self.compare_all_dates.isChecked():
            start = self.compare_from.date().toString("yyyyMMdd")
            end = self.compare_to.date().toString("yyyyMMdd")
            if start > end:
                QMessageBox.warning(self, "提示", "開始日期不得晚於結束日期")
                return
        kind = self.compare_kind.currentText()
        fields = (self.old_raw, self.old_diff) if kind == "Raw + Diff" else (self.old_raw,) if kind == "Raw" else (self.old_diff,)
        if not all(f.text().strip() and Path(f.text()).is_dir() for f in fields):
            QMessageBox.warning(self, "提示", "請選擇本次比對所需的舊快取資料夾")
            return

        self.compare_log.clear()

        self.compare_worker = CompareWorker(
            self.old_raw.text(),
            self.old_diff.text(),
        )

        self.compare_worker.log.connect(
            self.compare_log.appendPlainText
        )

        self.compare_worker.service.workers = self.compare_workers.value()
        self.compare_worker.service.incremental = self.compare_incremental.isChecked()
        self.compare_worker.service.scope_codes = codes
        self.compare_worker.service.scope_dates = (start, end)
        self.compare_worker.service.scope_kind = kind
        self.compare_worker.service.pairs = [(Path(self.old_raw.text()),self.data_raw),(Path(self.old_diff.text()),self.data_diff)]
        self.compare_worker.service.data_raw = self.data_raw
        if self.compare_exact.isChecked():
            self.compare_worker.service.exact_pairs=self.compare_selection
        self.compare_worker.start()



    def copy_comparison_summary(self):
        service = getattr(getattr(self, "compare_worker", None), "service", None)
        text = getattr(service, "summary", "") or self.compare_log.toPlainText()
        QApplication.clipboard().setText(text.encode("utf-8")[:16000].decode("utf-8", "ignore"))

    def open_comparison_reports(self):
        folder = ROOT / "diagnostics" / "comparison"
        folder.mkdir(parents=True, exist_ok=True)
        self.open_data_folder(folder)
