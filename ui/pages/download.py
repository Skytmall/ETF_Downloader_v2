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
class DownloadPage:
    def download_page(self):
        self.data_raw, self.data_diff = RAW, DIFF
        self.data_directory = ""
        from PySide6.QtWidgets import QGroupBox
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(8)
        folders = QGroupBox("資料目錄")
        folder_layout = QVBoxLayout(folders)
        row = QHBoxLayout()
        path_label = QLabel(str(ROOT))
        path_label.setWordWrap(True)
        row.addWidget(path_label, 1)
        for title, folder in [("開啟資料夾", ROOT), ("Raw", self.data_raw), ("Diff", self.data_diff)]:
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, f=folder: self.open_data_folder(f))
            row.addWidget(button)
        folder_layout.addLayout(row)
        layout.addWidget(folders)
        settings = QHBoxLayout()
        etf_group = QGroupBox("ETF 選擇")
        form = QFormLayout(etf_group)
        settings.addWidget(etf_group, 1)

        self.codes = QLineEdit()
        self.codes.setPlaceholderText("0050, 0056, 00878")
        form.addRow("手動輸入 ETF", self.codes)

        excel_button = QPushButton("選擇 Excel")
        excel_button.clicked.connect(self.load_excel)
        form.addRow("ETF 清單", excel_button)

        self.sheets = QListWidget()
        self.sheets.setSelectionMode(
            QAbstractItemView.SelectionMode.MultiSelection
        )
        self.sheets.setMaximumHeight(110)
        form.addRow("工作表（可多選）", self.sheets)

        self.column = QLineEdit("ETF")
        form.addRow("ETF 代號欄名", self.column)

        import_button = QPushButton("匯入選定工作表")
        import_button.clicked.connect(self.import_excel)
        form.addRow("", import_button)

        date_group = QGroupBox("下載設定")
        form = QFormLayout(date_group)
        settings.addWidget(date_group, 1)
        self.start = QDateEdit(
            QDate.currentDate().addDays(-30)
        )
        self.end = QDateEdit(QDate.currentDate())

        for widget in (self.start, self.end):
            widget.setCalendarPopup(True)
            widget.setDisplayFormat("yyyy-MM-dd")

        self.lookback = QSpinBox()
        self.lookback.setRange(1, 1000000)
        self.lookback.setValue(20)

        self.start.dateChanged.connect(self.sync_dates)
        self.end.dateChanged.connect(self.sync_dates)
        self.lookback.valueChanged.connect(self.sync_lookback)

        form.addRow("開始日期", self.start)
        form.addRow("結束日期", self.end)
        form.addRow("回溯交易日數", self.lookback)

        self.mode = QComboBox()
        self.mode.addItems(["補齊缺失日期", "完全重建", "測試下載（不儲存）"])
        form.addRow("下載模式", self.mode)

        self.cooldown = QDoubleSpinBox()
        self.cooldown.setRange(0, 86400)
        self.cooldown.setValue(3)
        self.cooldown.setSuffix(" 秒")
        form.addRow("手動冷卻", self.cooldown)

        from ui.components.task_scripts import script_panel
        layout.addWidget(script_panel(self))
        layout.addLayout(settings)

        controls = QHBoxLayout()

        for title, handler in [
            ("下載預覽", self.preview),
            ("開始下載", self.start_download),
            ("暫停 / 繼續", self.pause_download),
            ("取消", self.cancel_download),
            ("重試失敗", self.retry_failed),
        ]:
            button = QPushButton(title)
            button.clicked.connect(handler)
            controls.addWidget(button)

        from ui.components.coverage_context import run_queue
        self.exact_queue={}
        self.queue_button=QPushButton()
        self.queue_button.hide()
        self.queue_button.clicked.connect(lambda: run_queue(self))
        controls.addWidget(self.queue_button)
        layout.addLayout(controls)

        layout.addWidget(QLabel("任務進度"))
        self.bar = QProgressBar()
        layout.addWidget(self.bar)

        layout.addWidget(QLabel("執行紀錄"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

        row = QHBoxLayout()

        for title, handler in [
            ("複製紀錄", lambda: QApplication.clipboard().setText(
                self.log.toPlainText()
            )),
            ("清除紀錄", self.log.clear),
            ("匯出紀錄", lambda: self.export_log(self.log)),
        ]:
            button = QPushButton(title)
            button.clicked.connect(handler)
            row.addWidget(button)

        layout.addLayout(row)

        directory_row = QHBoxLayout()
        self.directory_label = QLabel("專案預設目錄")
        directory_row.addWidget(self.directory_label,1)
        for title, fn in [("指定下載目錄",self.choose_data_directory),("使用本地目錄",lambda: self.set_data_directory(""))]:
            b=QPushButton(title); b.clicked.connect(fn); directory_row.addWidget(b)
        layout.addLayout(directory_row)
        return page


    def load_excel(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "ETF 清單", "", "Excel (*.xlsx *.xlsm)"
        )

        if not path:
            return

        try:
            self.excel_path = path
            self.sheets.clear()

            with pd.ExcelFile(path) as book:
                self.sheets.addItems(book.sheet_names)

        except Exception:
            self.log.appendPlainText(traceback.format_exc())


    def import_excel(self):
        if not self.excel_path:
            return

        try:
            codes = self.get_codes()
            columns = [
                c.strip()
                for c in self.column.text().split(",")
                if c.strip()
            ]

            for item in self.sheets.selectedItems():
                frame = pd.read_excel(
                    self.excel_path,
                    sheet_name=item.text(),
                    dtype=str,
                )

                for col in columns:
                    if col not in frame.columns:
                        self.log.appendPlainText(
                            f"{item.text()} 找不到欄位 {col}"
                        )
                        continue

                    codes.extend(
                        str(v).strip()
                        for v in frame[col].dropna()
                        if str(v).strip()
                    )

            self.codes.setText(
                ", ".join(dict.fromkeys(codes))
            )

        except Exception:
            self.log.appendPlainText(traceback.format_exc())


    def get_codes(self):
        import re

        return list(dict.fromkeys(
            x for x in re.split(
                r"[,，;；\s]+",
                self.codes.text().strip()
            )
            if x
        ))


    def dates(self):
        return (
            self.start.date().toPython(),
            self.end.date().toPython(),
        )


    def sync_dates(self, *_):
        if self.syncing:
            return

        self.syncing = True

        try:
            start, end = self.dates()

            if start <= end:
                count = len(calendar_days(start, end))
                self.lookback.setValue(max(1, count))

        except Exception:
            self.log.appendPlainText(traceback.format_exc())

        finally:
            self.syncing = False


    def sync_lookback(self, count):
        if self.syncing:
            return

        self.syncing = True

        try:
            end = self.end.date().toPython()
            span = max(40, count * 2)

            while True:
                days = calendar_days(
                    end - timedelta(days=span),
                    end,
                )

                if len(days) >= count:
                    break

                span *= 2

            day = days[-count]

            self.start.setDate(
                QDate(day.year, day.month, day.day)
            )

        except Exception:
            self.log.appendPlainText(traceback.format_exc())

        finally:
            self.syncing = False


    def preview(self):
        try:
            start, end = self.dates()

            if start > end:
                raise ValueError("開始日期晚於結束日期")

            codes = self.get_codes()
            days = calendar_days(start, end)

            total = len(codes) * len(days)

            raw_count = sum(
                cache_path(self.data_raw, code, day).exists()
                for code in codes
                for day in days
            )

            diff_count = sum(
                cache_path(self.data_diff, code, day).exists()
                for code in codes
                for day in days
            )

            self.log.appendPlainText(
                f"\nETF：{len(codes)} 檔\n"
                f"期間：{start} ~ {end}\n"
                f"交易日：{len(days)}\n"
                f"候選快照：{total}\n"
                f"已有 Raw：{raw_count}\n"
                f"已有 Diff：{diff_count}\n"
                f"未有 Raw：{total - raw_count}\n"
                f"未有 Diff：{total - diff_count}\n"
                f"模式：{self.mode.currentText()}\n"
                "未有快照不一定代表缺失，"
                "可能為成立前或尚未公布。"
            )

        except Exception:
            self.log.appendPlainText(traceback.format_exc())


    def start_download(self, checked=False, codes=None, period=None, fill_only=False):
        if self.worker and self.worker.isRunning():
            return

        codes = codes if codes is not None else self.get_codes()

        if not codes:
            QMessageBox.warning(self, "提示", "請輸入 ETF 代號")
            return

        if any(
            not c.isalnum() or not c.isascii()
            for c in codes
        ):
            QMessageBox.warning(self, "提示", "ETF 代號格式錯誤")
            return

        start, end = period if period is not None else self.dates()

        if start > end or end > date.today():
            QMessageBox.warning(self, "提示", "日期範圍無效")
            return

        test_download = not fill_only and self.mode.currentIndex() == 2
        rebuild = not fill_only and self.mode.currentIndex() == 1

        if rebuild:
            result = QMessageBox.question(
                self,
                "完全重建",
                "重新下載並覆寫指定範圍內成功取得的快取？",
            )

            if result != QMessageBox.StandardButton.Yes:
                return

        if not test_download:
            self.track_missing(codes, start, end)
        self.bar.setRange(0, len(codes))
        self.bar.setValue(0)

        self.worker = Downloader(
            codes,
            start,
            end,
            rebuild,
            self.cooldown.value(),
        )

        self.worker.service.data_raw = self.data_raw
        self.worker.service.data_diff = self.data_diff
        self.worker.test_download = test_download
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.progress.connect(
            lambda n, total: self.bar.setValue(n)
        )
        self.worker.completed.connect(self.finished)
        self.worker.start()


    def finished(self, failed):
        self.failed_codes = failed
        if not self.worker.test_download: self.refresh_missing()

        self.log.appendPlainText(
            f"任務結束，未完整完成 ETF：{len(failed)} 檔"
        )


    def pause_download(self):
        if not self.worker or not self.worker.isRunning():
            return

        if self.worker.pause_event.is_set():
            self.worker.pause_event.clear()
            self.log.appendPlainText("繼續下載")
        else:
            self.worker.pause_event.set()
            self.log.appendPlainText("已要求暫停")


    def cancel_download(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel_event.set()
            self.log.appendPlainText("已要求取消")


    def retry_failed(self):
        if self.worker and self.worker.isRunning():return
        if self.failed_codes and hasattr(self.worker.service,'exact'):
            from ui.components.coverage_context import launch
            service=self.worker.service
            if service.data_raw!=self.data_raw:
                QMessageBox.warning(self,'重試','請先切回原下載目錄')
                return
            launch(self,*service.remaining,service.exact[2])
            return
        if self.failed_codes:
            self.start_download(codes=self.failed_codes)


