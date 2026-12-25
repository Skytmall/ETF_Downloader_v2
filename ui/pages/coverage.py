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


class CoveragePage:


    def coverage_page(self):


        page = QWidget()


        layout = QVBoxLayout(page)


        controls = QHBoxLayout()


        self.coverage_mode = QComboBox()


        self.coverage_mode.addItems(["綜合", "Raw", "Diff"])


        self.coverage_scale = QComboBox()


        self.coverage_scale.addItems(["日", "月", "年"])


        self.coverage_filter = QComboBox()


        self.coverage_filter.addItems(["全部資料", "僅突出缺失"])


        for label, widget in [("資料", self.coverage_mode), ("尺度", self.coverage_scale), ("顯示", self.coverage_filter)]:


            controls.addWidget(QLabel(label)); controls.addWidget(widget)


            widget.currentIndexChanged.connect(self.render_coverage)


        for label, fn in [("重新掃描", self.refresh_coverage), ("補齊選取缺失", self.retry_coverage)]:


            button = QPushButton(label); button.clicked.connect(fn); controls.addWidget(button)


        layout.addLayout(controls)


        legend = QHBoxLayout()


        for name, color in CoverageModel.colors.items():


            label = QLabel("  " + name + "  "); label.setStyleSheet(f"background:{color};color:#111;"); legend.addWidget(label)


        legend.addStretch(); layout.addLayout(legend)


        self.coverage_summary = QLabel(); layout.addWidget(self.coverage_summary)


        self.coverage_view = QTableView()


        self.coverage_view.setHorizontalHeader(CoverageDateHeader(self.coverage_view))


        self.coverage_view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)


        self.coverage_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)


        self.coverage_view.setShowGrid(False)


        self.coverage_view.setItemDelegate(CoverageCellDelegate(self.coverage_view))


        self.coverage_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)


        self.coverage_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)


        self.coverage_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)


        self.coverage_view.horizontalHeader().setDefaultSectionSize(76)


        self.coverage_view.verticalHeader().setDefaultSectionSize(25)


        self.coverage_view.clicked.connect(self.coverage_clicked)


        self.coverage_view.doubleClicked.connect(self.coverage_detail)


        nav = QHBoxLayout()


        self.coverage_nav_code = QComboBox(); self.coverage_nav_code.addItem("全部 ETF")


        self.coverage_nav_code.currentIndexChanged.connect(self.coverage_nav_refresh)


        nav.addWidget(self.coverage_nav_code)


        self.coverage_prev = QPushButton("上一個缺失"); self.coverage_prev.clicked.connect(lambda: self.coverage_step(-1)); nav.addWidget(self.coverage_prev)


        self.coverage_count = QLabel("0 / 0"); nav.addWidget(self.coverage_count)


        self.coverage_next = QPushButton("下一個缺失"); self.coverage_next.clicked.connect(lambda: self.coverage_step(1)); nav.addWidget(self.coverage_next)


        for label, fn in [("補齊目前", self.coverage_retry_current), ("補齊全部", self.coverage_retry_all)]:


            b = QPushButton(label); b.clicked.connect(fn); nav.addWidget(b)


        layout.addLayout(nav)


        self.coverage_overview = CoverageOverview(self); layout.addWidget(self.coverage_overview)



        lod_row=QHBoxLayout()
        lod_row.addWidget(QLabel('地圖解析度'))
        lod_resolution=QSlider(Qt.Orientation.Horizontal); lod_resolution.setRange(10,100); lod_resolution.setValue(100)
        lod_label=QLabel('100%'); lod_resolution.valueChanged.connect(lambda v: lod_label.setText(f'{v}%'))
        lod_resolution.valueChanged.connect(self.coverage_overview.set_resolution)
        lod_row.addWidget(lod_resolution,1); lod_row.addWidget(lod_label)
        lod_reset=QPushButton('全域'); lod_reset.clicked.connect(self.coverage_overview.reset_camera); lod_row.addWidget(lod_reset)
        layout.addLayout(lod_row)

        zoom = QHBoxLayout(); zoom.addWidget(QLabel("欄寬"))


        self.coverage_zoom = QSlider(Qt.Orientation.Horizontal); self.coverage_zoom.setRange(18,140); self.coverage_zoom.setValue(32)


        self.coverage_zoom.valueChanged.connect(self.coverage_set_zoom); zoom.addWidget(self.coverage_zoom)


        layout.addLayout(zoom)


        self.coverage_view.horizontalScrollBar().valueChanged.connect(self.coverage_overview.update)


        self.coverage_view.verticalScrollBar().valueChanged.connect(self.coverage_overview.update)


        self.coverage_view.viewport().installEventFilter(self.coverage_overview)


        for header in (self.coverage_view.horizontalHeader(),self.coverage_view.verticalHeader()):


            header.sectionResized.connect(self.coverage_overview.update)


            header.geometriesChanged.connect(self.coverage_overview.update)


        self.coverage_current = None; self.coverage_missing_pairs = []; self.coverage_runs=[]; self.coverage_run_index={}


        layout.addWidget(self.coverage_view)


        self.coverage_info = QLabel("點擊查看狀態，雙擊查看日期及資料內容。")


        self.coverage_info.setWordWrap(True); layout.addWidget(self.coverage_info)


        self.coverage_data = None


        height_row=QHBoxLayout(); height_row.addWidget(QLabel("縮略圖高度"))

        height=QSlider(Qt.Orientation.Horizontal); height.setRange(100,700); height.setValue(240)

        height.valueChanged.connect(self.coverage_overview.setFixedHeight); self.coverage_overview.setFixedHeight(240)

        height_row.addWidget(height); layout.addLayout(height_row)

        self.coverage_overview.setMouseTracking(True)


        from PySide6.QtWidgets import QScrollArea, QSplitter, QSizePolicy
        from PySide6.QtCore import QSettings
        scroll=QScrollArea(page); scroll.setWidgetResizable(True)
        body=QWidget(); body_layout=QVBoxLayout(body); scroll.setWidget(body)
        splitter=QSplitter(Qt.Orientation.Vertical); splitter.setChildrenCollapsible(True)
        upper=QWidget(); ul=QVBoxLayout(upper); lower=QWidget(); ll=QVBoxLayout(lower)
        # Move existing controls, without recreating signals or models.
        moving=False; lower_part=False
        for i in range(layout.count()-1,-1,-1):
            item=layout.itemAt(i)
            if item.widget() is self.coverage_overview: start=i; break
        else: raise RuntimeError('找不到縮略圖')
        while layout.count()>start:
            item=layout.takeAt(start); w=item.widget(); sub=item.layout()
            if w is self.coverage_view: lower_part=True
            target=ll if lower_part else ul
            if sub is not None:
                labels=[sub.itemAt(j).widget() for j in range(sub.count())]
                if any(isinstance(x,QLabel) and x.text()=='縮略圖高度' for x in labels):
                    for x in labels:
                        if x is not None:x.hide();x.deleteLater()
                    sub.deleteLater();continue
                sub.setParent(None); target.addLayout(sub)
            elif w is not None:target.addWidget(w,1 if w in (self.coverage_overview,self.coverage_view) else 0)
        self.coverage_overview.setMinimumHeight(100);self.coverage_overview.setMaximumHeight(16777215)
        self.coverage_view.setMinimumHeight(150)
        splitter.addWidget(upper);splitter.addWidget(lower);body_layout.addWidget(splitter)
        settings=QSettings('ETF_Downloader_v2','CoverageLayout')
        saved=settings.value('sizes',[280,480]);splitter.setSizes([int(x) for x in saved])
        body.setMinimumHeight(sum(int(x) for x in saved)+30)
        splitter.splitterMoved.connect(lambda *_:settings.setValue('sizes',splitter.sizes()))
        size_row=QHBoxLayout();size_row.addWidget(QLabel('頁面內容高度'))
        height_control=QSpinBox();height_control.setRange(400,100000);height_control.setValue(max(400,body.minimumHeight()));height_control.valueChanged.connect(body.setMinimumHeight);size_row.addWidget(height_control)
        for label,fn in [('地圖最大化',lambda:splitter.setSizes([splitter.height(),0])),('表格最大化',lambda:splitter.setSizes([0,splitter.height()])),('恢復',lambda:splitter.setSizes([280,480]))]:
            b=QPushButton(label);b.clicked.connect(fn);size_row.addWidget(b)
        layout.addLayout(size_row);layout.addWidget(scroll,1)
        from ui.components.coverage_context import install
        install(self)
        return page








    def refresh_coverage(self):


        if not hasattr(self, "coverage_view"): return


        try:


            raw, diff = set(), set()


            for folder, kind, target in [(self.data_raw, "raw", raw), (self.data_diff, "diff", diff)]:


                for path in folder.glob(f"*_{kind}.parquet"):


                    code, stamp, _ = path.stem.rsplit("_", 2)


                    try: day = datetime.strptime(stamp, "%Y%m%d").date()


                    except ValueError: continue


                    target.add((code, day))


            scope = {code: {date.fromisoformat(d) for d in ds} for code, ds in self.missing_scope.items()}


            codes = sorted(set(scope) | {c for c,d in raw | diff})


            dates = {d for c,d in raw | diff} | {d for ds in scope.values() for d in ds}


            days = sorted(set(calendar_days(min(dates), max(dates))) | dates) if dates else []


            self.coverage_data = codes, days, raw, diff, scope


            self.render_coverage()


        except Exception as exc:


            self.coverage_summary.setText(f"掃描失敗：{exc}")








    def render_coverage(self, *_):


        if not getattr(self, "coverage_data", None): return


        codes, days, raw, diff, scope = self.coverage_data


        fmt = {"日":"%Y-%m-%d", "月":"%Y-%m", "年":"%Y"}[self.coverage_scale.currentText()]


        groups = {}


        for day in days: groups.setdefault(day.strftime(fmt), []).append(day)


        old = self.coverage_view.model()


        model = CoverageModel(codes, list(groups.items()), raw, diff, scope, self.coverage_mode.currentText(), self.coverage_filter.currentIndex()==1, self.coverage_view)


        self.coverage_view.setModel(model)


        if old is not None: old.deleteLater()


        self.coverage_set_zoom(self.coverage_zoom.value())


        old_code = self.coverage_nav_code.currentText()


        self.coverage_nav_code.blockSignals(True); self.coverage_nav_code.clear(); self.coverage_nav_code.addItems(["全部 ETF"]+codes)


        self.coverage_nav_code.setCurrentIndex(max(0,self.coverage_nav_code.findText(old_code))); self.coverage_nav_code.blockSignals(False)


        self.coverage_overview.rebuild(model, days)


        self.coverage_nav_refresh()


        self.coverage_summary.setText(f"{len(codes)} 檔 ETF｜{len(days)} 日｜Raw {len(raw)}｜Diff {len(diff)}；月／年色塊顯示最嚴重缺失及缺失日數。未追蹤不推定缺失。")








    def coverage_set_zoom(self, value):


        self.coverage_view.horizontalHeader().setMinimumSectionSize(18)


        self.coverage_view.horizontalHeader().setDefaultSectionSize(value)


        self.coverage_view.horizontalHeader().viewport().update()


        self.coverage_overview.update()








    def coverage_nav_refresh(self, *_):


        model = self.coverage_view.model()


        if model is None: return


        code_filter = self.coverage_nav_code.currentText()


        self.coverage_missing_pairs = sorted(((code,day) for code, ds in model.scope.items() if code_filter in ("全部 ETF",code) for day in ds if model.state(code,day) in ("缺 Raw","缺 Diff","皆缺")), key=lambda x:(x[1],x[0]))


        order={d:i for i,d in enumerate(self.coverage_overview.days)}


        runs=[]


        by_code={}


        for code,day in self.coverage_missing_pairs: by_code.setdefault(code,[]).append(day)


        for code,ds in by_code.items():


            run=[]


            for day in ds:


                if run and order[day]!=order[run[-1][1]]+1: runs.append(run); run=[]


                run.append((code,day))


            if run: runs.append(run)


        self.coverage_runs=sorted(runs,key=lambda run:(run[0][1],run[0][0]))


        self.coverage_run_index={pair:i for i,run in enumerate(self.coverage_runs) for pair in run}


        if self.coverage_current not in self.coverage_missing_pairs:


            self.coverage_current = None


        self.coverage_nav_status()








    def coverage_nav_status(self):


        pairs = self.coverage_runs


        i = self.coverage_run_index.get(self.coverage_current,-1)


        self.coverage_count.setText(f"{i+1} / {len(pairs)} 區間")


        self.coverage_prev.setEnabled(bool(pairs) and i != 0)


        self.coverage_next.setEnabled(bool(pairs) and i < len(pairs)-1)


        self.coverage_overview.update()








    def coverage_step(self, direction):


        pairs = self.coverage_runs


        if not pairs: return


        i = self.coverage_run_index.get(self.coverage_current,-1 if direction>0 else len(pairs))


        run=pairs[max(0,min(len(pairs)-1,i+direction))]


        self.coverage_locate(run[0])


        self.coverage_info.setText(f"{run[0][0]} / {run[0][1]} ~ {run[-1][1]}：缺失 {len(run)} 日")








    def coverage_locate(self, pair, select=True):


        model = self.coverage_view.model()


        if model is None or pair[0] not in model.codes: return


        col = next((i for i,(_,ds) in enumerate(model.groups) if pair[1] in ds),None)


        if col is None: return


        index = model.index(model.codes.index(pair[0]),col)


        self.coverage_view.scrollTo(index,QAbstractItemView.ScrollHint.PositionAtCenter)


        if select:


            self.coverage_view.selectionModel().setCurrentIndex(index,QItemSelectionModel.SelectionFlag.ClearAndSelect)


            self.coverage_current = pair


            self.coverage_info.setText(f"{pair[0]} / {pair[1]}：{model.state(*pair)}")


        self.coverage_nav_status()








    def coverage_retry_current(self):


        i=self.coverage_run_index.get(self.coverage_current)


        if i is not None: self.coverage_retry_pairs(self.coverage_runs[i])








    def coverage_retry_all(self):


        self.coverage_retry_pairs(self.coverage_missing_pairs)








    def coverage_retry_pairs(self, pairs):


        if not pairs or (self.worker and self.worker.isRunning()): return


        from ui.components.coverage_context import execute
        execute(self,set(pairs),'fill')

    def coverage_clicked(self, index):


        model = self.coverage_view.model()


        code = model.codes[index.row()]


        self.coverage_current = next(((code,d) for d in model.groups[index.column()][1] if (code,d) in self.coverage_missing_pairs),None)


        self.coverage_nav_status()


        self.coverage_info.setText(model.data(index, Qt.ItemDataRole.ToolTipRole))








    def coverage_detail(self, index, initial_kind=None, initial_day=None):


        from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel


        from PySide6.QtGui import QColor, QKeySequence, QShortcut


        from PySide6.QtWidgets import (QTableView, QHeaderView, QAbstractItemView, QHBoxLayout, QVBoxLayout, QDialog, QLabel, QPushButton, QComboBox, QButtonGroup, QMenu, QFileDialog, QApplication, QMessageBox)


        import pandas as pd


        import csv, io


        class HoldingsModel(QAbstractTableModel):


            def __init__(self, frame, parent=None):


                super().__init__(parent)


                self.frame = frame


            def rowCount(self, parent=QModelIndex()):


                return 0 if parent.isValid() else len(self.frame)


            def columnCount(self, parent=QModelIndex()):


                return 0 if parent.isValid() else len(self.frame.columns)


            def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):


                if role == Qt.ItemDataRole.DisplayRole:


                    if orientation == Qt.Orientation.Horizontal:


                        name = str(self.frame.columns[section])


                        return name + (' (%)' if name in ('權重','目前權重') else ' (百分點)' if name == '權重增減' else '')


                    return str(section+1)


            def data(self, idx, role=Qt.ItemDataRole.DisplayRole):


                if not idx.isValid(): return None


                name = self.frame.columns[idx.column()]


                value = self.frame.iat[idx.row(),idx.column()]


                numeric = name not in ('代號','名稱','狀態')


                if role == Qt.ItemDataRole.UserRole:


                    if pd.isna(value): return None


                    return value.item() if hasattr(value,'item') else value


                if role == Qt.ItemDataRole.TextAlignmentRole:


                    return int((Qt.AlignmentFlag.AlignRight if numeric else Qt.AlignmentFlag.AlignLeft)|Qt.AlignmentFlag.AlignVCenter)


                if role == Qt.ItemDataRole.DisplayRole:


                    if pd.isna(value): return '—'


                    if name in ('權重','目前權重'): return f'{value:.2f}%'


                    if name == '權重增減': return f'{value:+.2f}' if value else '0.00'


                    if numeric: return f'{value:+,d}' if name == '持股增減' and value else f'{value:,d}'


                    return str(value)


                if role == Qt.ItemDataRole.ForegroundRole and name in ('權重增減','持股增減') and not pd.isna(value) and value:


                    return QColor('#b54747' if value>0 else '#27805e')


        model = self.coverage_view.model()


        code = model.codes[index.row()]


        selected_days = model.groups[index.column()][1]


        all_days = sorted({d for _, group in model.groups for d in group})


        dialog = QDialog(self); dialog.setWindowTitle(f'{code} 持股資料'); dialog.resize(1100,650)


        layout = QVBoxLayout(dialog); bar = QHBoxLayout(); layout.addLayout(bar)


        prev = QPushButton('上一日'); nxt = QPushButton('下一日'); dates = QComboBox()


        dates.addItems([d.isoformat() for d in all_days]); dates.setCurrentIndex(all_days.index(initial_day or selected_days[0]))


        for widget in (prev,dates,nxt): bar.addWidget(widget)


        bar.addStretch(); buttons = QButtonGroup(dialog); buttons.setExclusive(True)


        raw = QPushButton('Raw'); diff = QPushButton('Diff')


        for widget in (raw,diff): widget.setCheckable(True); buttons.addButton(widget); bar.addWidget(widget)


        diff.setChecked((initial_kind or getattr(model,'mode',''))=='Diff'); raw.setChecked(not diff.isChecked())


        status = QLabel(); layout.addWidget(status)


        table = QTableView(); layout.addWidget(table); table.setAlternatingRowColors(True)


        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection); table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)


        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); table.setSortingEnabled(True)


        table.verticalHeader().setDefaultSectionSize(26)


        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)


        table.horizontalHeader().setStretchLastSection(True)



        from ui.components.holdings_filters import FilterProxy, FilterHeader
        proxy = FilterProxy(dialog); proxy.setSortRole(Qt.ItemDataRole.UserRole); table.setModel(proxy)
        header = FilterHeader(table,proxy); table.setHorizontalHeader(header)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        help_button=QPushButton('篩選教學'); bar.addWidget(help_button)
        from ui.components import holdings_tools
        update_help=holdings_tools.tutorial(layout,help_button,header)
        clear_button=QPushButton('清除篩選'); bar.addWidget(clear_button); clear_button.clicked.connect(header.clear)
        def counts():
            source=proxy.sourceModel()
            if source is not None and source.columnCount(): status.setText(f'{code} | {dates.currentText()} | 顯示 {proxy.rowCount()} / {source.rowCount()} 筆')
        proxy.rowsInserted.connect(lambda *_:counts()); proxy.rowsRemoved.connect(lambda *_:counts()); header.changed.connect(counts)


        def load(*_):


            day = date.fromisoformat(dates.currentText()); folder = self.data_raw if raw.isChecked() else self.data_diff


            path = cache_path(folder,code,day)


            try:


                frame = read_frame(path) if path.exists() else pd.DataFrame()


                status.setText(f'{code} | {day} | {len(frame)} 筆' if path.exists() else f'{day}：檔案不存在')


            except Exception as exc:


                frame = pd.DataFrame(); status.setText(f'讀取失敗：{exc}')


            proxy.tests={}
            old = proxy.sourceModel(); proxy.setSourceModel(HoldingsModel(frame,proxy))
            header.columns=list(frame.columns)
            header.configure("raw" if raw.isChecked() else "diff",list(frame.columns))
            update_help()
            counts()


            if old is not None: old.deleteLater()


            table.resizeColumnsToContents()


            for c in range(proxy.columnCount()): table.setColumnWidth(c,max(90,table.columnWidth(c)+16))


            prev.setEnabled(dates.currentIndex()>0); nxt.setEnabled(dates.currentIndex()+1<dates.count())


        def copy():


            indexes = table.selectedIndexes()


            if not indexes: return


            rows=sorted({i.row() for i in indexes}); cols=sorted({i.column() for i in indexes}); chosen={(i.row(),i.column()) for i in indexes}


            out=io.StringIO(); writer=csv.writer(out,delimiter='\t',lineterminator='\n')


            for r in rows: writer.writerow([proxy.data(proxy.index(r,c)) if (r,c) in chosen else '' for c in cols])


            QApplication.clipboard().setText(out.getvalue())


        def menu(pos):
            folder=self.data_raw if raw.isChecked() else self.data_diff
            path=cache_path(folder,code,date.fromisoformat(dates.currentText()))
            holdings_tools.menu(table,header,pos,copy,path)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); table.customContextMenuRequested.connect(menu)


        shortcut=QShortcut(QKeySequence.StandardKey.Copy,table); shortcut.activated.connect(copy)


        prev.clicked.connect(lambda: dates.setCurrentIndex(dates.currentIndex()-1)); nxt.clicked.connect(lambda: dates.setCurrentIndex(dates.currentIndex()+1))


        dates.currentIndexChanged.connect(load); buttons.buttonClicked.connect(load); load(); dialog.exec()








    def retry_coverage(self):


        if self.worker and self.worker.isRunning(): return


        model = self.coverage_view.model()


        if model is None: return


        pairs = set()


        for index in self.coverage_view.selectedIndexes():


            code = model.codes[index.row()]


            for day in model.groups[index.column()][1]:


                if model.state(code, day) in ("缺 Raw", "缺 Diff", "皆缺"): pairs.add((code, day))


        if not pairs: return


        self.coverage_retry_pairs(pairs)

    def track_missing(self, codes, start, end):


        days = [d.isoformat() for d in calendar_days(start, end)]


        for code in codes:


            self.missing_scope[code] = sorted(set(self.missing_scope.get(code, [])) | set(days))


        try:


            tmp = self.missing_scope_path.with_suffix(".tmp")


            tmp.write_text(json.dumps(self.missing_scope, ensure_ascii=False), encoding="utf-8")


            tmp.replace(self.missing_scope_path)


        except OSError as exc:


            self.log.appendPlainText(f"缺失追蹤範圍儲存失敗：{exc}")








    def refresh_missing(self):


        self.refresh_coverage()








