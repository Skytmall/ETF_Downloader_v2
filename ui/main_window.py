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
from ui.pages.coverage import CoveragePage
from ui.pages.comparison import ComparisonPage
from ui.pages.download import DownloadPage
class MainWindow(QMainWindow, DownloadPage, ComparisonPage, CoveragePage):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("ETF Downloader v2 1.0.0")
        self.resize(1100, 800)

        self.worker = None
        self.compare_worker = None
        self.failed_codes = []
        self.syncing = False
        self.excel_path = None

        tabs = QTabWidget()
        self.setCentralWidget(tabs)

        tabs.addTab(self.download_page(), "資料下載")
        tabs.addTab(self.compare_page(), "快取比對")

        self.missing_scope = {}
        self.missing_scope_path = ROOT / "missing_scope.json"
        if self.missing_scope_path.exists():
            try:
                self.missing_scope = json.loads(self.missing_scope_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                self.log.appendPlainText(f"缺失追蹤清單讀取失敗：{exc}")
        tabs.addTab(self.coverage_page(), "資料覆蓋")
        self.sync_dates()
        from PySide6.QtCore import QSettings
        saved = QSettings("ETF_Downloader_v2","Storage").value("directory","",type=str)
        if saved: self.set_data_directory(saved)
        self.refresh_missing()


    def open_data_folder(self, folder):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve()))):
            QMessageBox.warning(self, "開啟失敗", str(folder))


    def export_log(self, widget):
        path, _ = QFileDialog.getSaveFileName(
            self, "匯出紀錄", "ETF_log.txt", "TXT (*.txt)"
        )

        if path:
            Path(path).write_text(
                widget.toPlainText(),
                encoding="utf-8-sig"
            )


    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.cancel_event.set()
            event.ignore()
            self.log.appendPlainText(
                "正在取消任務，請等待請求結束後關閉"
            )
            return

        if self.compare_worker and self.compare_worker.isRunning():
            event.ignore()
            return

        event.accept()



    def choose_data_directory(self, *_):
        folder = QFileDialog.getExistingDirectory(self, "指定下載目錄", str(self.data_raw.parent))
        if folder: self.set_data_directory(folder)

    def set_data_directory(self, folder=""):
        if any(w is not None and w.isRunning() for w in (self.worker, self.compare_worker)):
            QMessageBox.warning(self,"任務執行中","請先等待任務結束")
            return
        from PySide6.QtCore import QSettings
        base = Path(folder).expanduser().resolve() if folder else None
        raw = base / RAW.name if base else RAW
        diff = base / DIFF.name if base else DIFF
        raw.mkdir(parents=True,exist_ok=True); diff.mkdir(parents=True,exist_ok=True)
        scope = base / "missing_scope.json" if base else ROOT / "missing_scope.json"
        data = json.loads(scope.read_text(encoding="utf-8")) if scope.exists() else {}
        self.data_raw, self.data_diff = raw, diff
        self.data_directory = str(base) if base else ""
        self.missing_scope_path, self.missing_scope = scope, data
        self.directory_label.setText(self.data_directory or "專案預設目錄")
        QSettings("ETF_Downloader_v2","Storage").setValue("directory",self.data_directory)
        from ui.components.coverage_context import update_queue
        update_queue(self)
        self.compare_exact.setChecked(False)
        self.compare_exact.hide()
        if hasattr(self,"coverage_view"): self.refresh_coverage()

    def coverage_compare_selection(self,pairs=None,kind="Raw + Diff"):
        from ui.components.coverage_context import describe
        if not pairs:
            model=self.coverage_view.model()
            pairs={(model.codes[i.row()],d) for i in self.coverage_view.selectedIndexes() for d in model.groups[i.column()][1]}
        if not pairs:return
        self.compare_selection=frozenset(pairs)
        self.compare_codes.setText(", ".join(sorted({c for c,d in pairs})))
        self.compare_all_dates.setChecked(False)
        self.compare_from.setDate(QDate.fromString(str(min(d for c,d in pairs)),"yyyy-MM-dd"))
        self.compare_to.setDate(QDate.fromString(str(max(d for c,d in pairs)),"yyyy-MM-dd"))
        self.compare_kind.setCurrentText(kind)
        self.compare_exact.setText(f"限選取配對（{len(pairs)}）")
        self.compare_exact.show()
        self.compare_exact.setChecked(True)
        self.centralWidget().setCurrentIndex(1)
        self.compare_log.appendPlainText("僅比對以下配對，取消勾選可回到區間模式。\n"+describe(pairs))
