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
class CoverageCellDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        try:
            rect = option.rect
            painter.fillRect(rect, option.palette.base())
            color = index.data(Qt.ItemDataRole.BackgroundRole)
            if color is not None:
                painter.fillRect(rect.adjusted(0, 0, -1, -1), color)
            text = index.data(Qt.ItemDataRole.DisplayRole)
            if text:
                painter.setPen(QColor('#202020') if color is not None else option.palette.text().color())
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(text))
            if option.state & QStyle.StateFlag.State_Selected:
                painter.setPen(QPen(QColor('#2468cf'), 2))
                painter.drawRect(rect.adjusted(1, 1, -2, -2))
        finally:
            painter.restore()


class CoverageDateHeader(QHeaderView):
    def __init__(self, view):
        super().__init__(Qt.Orientation.Horizontal, view)
        self.setFixedHeight(48)
        self.setMinimumSectionSize(18)
        self.setSectionsClickable(False)

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        try:
            p.fillRect(self.viewport().rect(), self.palette().window())
            m = self.model()
            if m is None or not m.groups: return
            width = self.viewport().width()
            first = max(0, self.logicalIndexAt(0))
            last = self.logicalIndexAt(max(0, width-1))
            if last < 0: last = len(m.groups)-1
            fm = p.fontMetrics()
            p.setPen(self.palette().text().color())
            last_end = 0
            i = first
            while i <= last:
                label, ds = m.groups[i]
                daily = len(label) == 10
                monthly = len(label) == 7
                group = ds[0].strftime('%Y-%m' if daily else '%Y')
                j = i+1
                while j <= last and m.groups[j][1][0].strftime('%Y-%m' if daily else '%Y') == group:
                    j += 1
                left = max(0, self.sectionViewportPosition(i))
                right = min(width, self.sectionViewportPosition(j-1)+self.sectionSize(j-1))
                fits = right-left >= fm.horizontalAdvance(group)+6
                if fits:
                    p.drawText(QRectF(left+3,0,right-left-6,23), Qt.AlignmentFlag.AlignVCenter, group)
                for k in range(i,j):
                    lab, dates = m.groups[k]
                    x = self.sectionViewportPosition(k)
                    sw = self.sectionSize(k)
                    tick = dates[0].strftime('%d' if daily else '%m') if (daily or monthly) and fits else lab
                    tw = fm.horizontalAdvance(tick)+6
                    tx = x+(sw-tw)/2
                    if tx >= max(left,last_end) and tx+tw <= right:
                        p.drawText(QRectF(tx,24,tw,22), Qt.AlignmentFlag.AlignCenter,tick)
                        last_end = tx+tw
                i=j
        finally:
            p.end()


class CoverageOverview(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.image = None
        self.setMinimumHeight(90)
        self.setMaximumHeight(150)

    def rebuild(self, model, days):
        self.days = days
        self.codes = model.codes
        self.image = None
        if days and self.codes:
            image = QImage(len(days), len(self.codes), QImage.Format.Format_RGB32)
            colors = {k: QColor(v).rgb() for k,v in model.colors.items()}
            for r, code in enumerate(self.codes):
                for c, day in enumerate(days):
                    image.setPixel(c, r, colors[model.state(code, day)])
            self.image = image
        self.update()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest): self.update()
        return super().eventFilter(obj,event)

    def plot(self):
        return QRectF(1, 22, max(1,self.width()-2), max(1,self.height()-44))

    def viewport_box(self):
        view=self.owner.coverage_view; m=view.model(); plot=self.plot()
        if not m or not m.groups or not self.codes: return QRectF()
        def bounds(header, size, count):
            first=header.logicalIndexAt(0); last=header.logicalIndexAt(max(0,size-1))
            if first<0: first=0
            if last<0: last=count-1
            def frac(i,x): return max(0.,min(1.,(x-header.sectionViewportPosition(i))/max(1,header.sectionSize(i))))
            return first,last,frac(first,0),frac(last,size)
        c0,c1,f0,f1=bounds(view.horizontalHeader(),view.viewport().width(),len(m.groups))
        r0,r1,g0,g1=bounds(view.verticalHeader(),view.viewport().height(),len(self.codes))
        def daypos(c,f):
            ds=m.groups[c][1]; a=bisect_left(self.days,ds[0]); b=bisect_right(self.days,ds[-1]); return a+(b-a)*f
        a,b=daypos(c0,f0),daypos(c1,f1)
        return QRectF(plot.x()+a*plot.width()/len(self.days),plot.y()+(r0+g0)*plot.height()/len(self.codes),(b-a)*plot.width()/len(self.days),(r1+g1-r0-g0)*plot.height()/len(self.codes))

    def paintEvent(self,event):
        if self.image is None: return
        p=QPainter(self); plot=self.plot(); p.drawImage(plot,self.image)
        box=self.viewport_box(); p.setPen(QPen(QColor('#4285df'),2)); p.drawRect(box)
        p.setPen(self.palette().text().color())
        p.drawText(2,16,'全域縮略圖')
        p.drawText(2,self.height()-4,self.days[0].isoformat())
        end=self.days[-1].isoformat(); p.drawText(self.width()-p.fontMetrics().horizontalAdvance(end)-2,self.height()-4,end)
        p.end()

    def seek(self,event):
        if self.image is None: return
        plot=self.plot(); point=event.position()-getattr(self,'drag_offset',QPointF())
        c=max(0,min(len(self.days)-1,int((point.x()-plot.x())*len(self.days)/plot.width())))
        r=max(0,min(len(self.codes)-1,int((point.y()-plot.y())*len(self.codes)/plot.height())))
        self.owner.coverage_locate((self.codes[r],self.days[c]),False)
        self.update()

    def mousePressEvent(self,event):
        box=self.viewport_box(); self.drag_offset=event.position()-box.center() if box.contains(event.position()) else QPointF()
        if not box.contains(event.position()): self.seek(event)
    def mouseMoveEvent(self,event):
        if event.buttons() & Qt.MouseButton.LeftButton: self.seek(event)

    def hit(self, point):
        if self.image is None or not self.plot().contains(point): return None
        p=self.plot(); r=min(len(self.codes)-1,int((point.y()-p.y())*len(self.codes)/p.height())); c=min(len(self.days)-1,int((point.x()-p.x())*len(self.days)/p.width()))
        m=self.owner.coverage_view.model()
        col=next((i for i,(_,ds) in enumerate(m.groups) if self.days[c] in ds),None)
        return m.index(r,col) if col is not None else None

    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton: return
        self.press_point=event.position(); self.drag_offset=QPointF(); self.dragging=False

    def mouseMoveEvent(self,event):
        from PySide6.QtWidgets import QToolTip
        if event.buttons() & Qt.MouseButton.LeftButton:
            if not hasattr(self,'press_point'): return
            if (event.position()-self.press_point).manhattanLength()>4: self.dragging=True
            if self.dragging and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier: self.seek(event)
        else:
            i=self.hit(event.position())
            if i is not None: QToolTip.showText(event.globalPosition().toPoint(),str(i.data(Qt.ItemDataRole.ToolTipRole)),self)

    def mouseReleaseEvent(self,event):
        from PySide6.QtCore import QItemSelection
        if event.button()!=Qt.MouseButton.LeftButton: return
        i=self.hit(event.position())
        if i is None: return
        view=self.owner.coverage_view; sm=view.selectionModel(); flags=QItemSelectionModel.SelectionFlag
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            a=self.hit(getattr(self,'press_point',event.position()))
            if a is not None:
                m=view.model(); sm.select(QItemSelection(m.index(min(a.row(),i.row()),min(a.column(),i.column())),m.index(max(a.row(),i.row()),max(a.column(),i.column()))),flags.ClearAndSelect)
        elif not getattr(self,'dragging',False):
            sm.setCurrentIndex(i,flags.Toggle if event.modifiers() & Qt.KeyboardModifier.ControlModifier else flags.ClearAndSelect)
            view.scrollTo(i,QAbstractItemView.ScrollHint.PositionAtCenter); self.owner.coverage_clicked(i)
        self.update()

    def mouseDoubleClickEvent(self,event):
        i=self.hit(event.position())
        if i is not None: self.owner.coverage_detail(i)

    def wheelEvent(self,event):
        view=self.owner.coverage_view
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            z=self.owner.coverage_zoom; z.setValue(z.value()+(4 if event.angleDelta().y()>0 else -4))
        else:
            bar=view.horizontalScrollBar() if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else view.verticalScrollBar()
            bar.setValue(bar.value()-int(event.angleDelta().y()/120)*bar.singleStep()*3)
        event.accept()

    def contextMenuEvent(self,event):
        from PySide6.QtWidgets import QMenu
        i=self.hit(QPointF(event.pos()))
        if i is None: return
        owner=self.owner; view=owner.coverage_view; sm=view.selectionModel()
        if not sm.isSelected(i): sm.setCurrentIndex(i,QItemSelectionModel.SelectionFlag.ClearAndSelect)
        menu=QMenu(self)
        menu.addAction("檢視 Raw / Diff 明細（可匯出）",lambda:owner.coverage_detail(i))
        menu.addAction("定位至表格",lambda:view.scrollTo(i,QAbstractItemView.ScrollHint.PositionAtCenter))
        menu.addAction("補齊選取缺失",owner.retry_coverage)
        menu.addAction("比對選取範圍",owner.coverage_compare_selection)
        menu.addAction("開啟 Raw 目錄",lambda:owner.open_data_folder(owner.data_raw))
        menu.addAction("開啟 Diff 目錄",lambda:owner.open_data_folder(owner.data_diff))
        menu.exec(event.globalPos())


class CoverageModel(QAbstractTableModel):
    colors = {"完整":"#519b83", "缺 Diff":"#d9b66b", "缺 Raw":"#d99a65", "皆缺":"#d96b65", "未追蹤":"#b7bdc6"}

    def __init__(self, codes, groups, raw, diff, scope, mode, only_missing, parent=None):
        super().__init__(parent)
        self.codes, self.groups = codes, groups
        self.raw, self.diff, self.scope = raw, diff, scope
        self.mode, self.only_missing = mode, only_missing

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.codes)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.groups)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.groups[section][0] if orientation == Qt.Orientation.Horizontal else self.codes[section]

    def state(self, code, day):
        r, d = (code, day) in self.raw, (code, day) in self.diff
        tracked = day in self.scope.get(code, set())
        if self.mode == "Raw":
            return "完整" if r else "缺 Raw" if tracked else "未追蹤"
        if self.mode == "Diff":
            return "完整" if d else "缺 Diff" if tracked else "未追蹤"
        if r and d: return "完整"
        if not tracked and not (r or d): return "未追蹤"
        return "缺 Diff" if r else "缺 Raw" if d else "皆缺"

    def counts(self, index):
        code = self.codes[index.row()]
        counts = {}
        for day in self.groups[index.column()][1]:
            state = self.state(code, day)
            counts[state] = counts.get(state, 0) + 1
        return counts

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.TextAlignmentRole): return None
        counts = self.counts(index)
        state = next((x for x in ("皆缺", "缺 Raw", "缺 Diff", "完整", "未追蹤") if x in counts), "未追蹤")
        missing = sum(counts.get(x, 0) for x in ("皆缺", "缺 Raw", "缺 Diff"))
        if role == Qt.ItemDataRole.BackgroundRole:
            return QColor(self.colors[state]) if not self.only_missing or missing else None
        if role == Qt.ItemDataRole.DisplayRole:
            return str(missing) if len(self.groups[index.column()][1]) > 1 and missing else ""
        if role == Qt.ItemDataRole.TextAlignmentRole: return Qt.AlignmentFlag.AlignCenter
        return self.codes[index.row()] + " / " + self.groups[index.column()][0] + "\n" + "；".join(f"{k}: {v} 日" for k,v in counts.items())




# RTS LOD: one map, independent camera, exact bin selection.
import numpy as np
from PySide6.QtCore import QItemSelection, QTimer
from PySide6.QtWidgets import QMenu, QToolTip

class CoverageOverview(CoverageOverview):
    def __init__(self, owner):
        super().__init__(owner)
        self.setMouseTracking(True)
        self.setMinimumHeight(100)
        self.setMaximumHeight(16777215)
        self.resolution=100
        self.camera=None
        self.matrix=None
        self.cache_key=None
        self.raster=None
        self.press=None
        self.setToolTip('滾輪縮放地圖；中鍵拖曳地圖；左鍵定位；Shift 框選；Ctrl 多選')

    def rebuild(self, model, days):
        self.days=list(days); self.codes=list(model.codes); self.model_ref=model
        self.camera=(0,len(self.codes),0,len(self.days))
        self.states=('未追蹤','完整','缺 Diff','缺 Raw','皆缺')
        self.matrix=np.zeros((len(self.codes),len(self.days)),dtype=np.uint8)
        ri={c:i for i,c in enumerate(self.codes)}; ci={d:i for i,d in enumerate(self.days)}
        raw=np.zeros_like(self.matrix,dtype=bool); diff=raw.copy(); tracked=raw.copy()
        for pairs,arr in ((model.raw,raw),(model.diff,diff)):
            for c,d in pairs:
                if c in ri and d in ci: arr[ri[c],ci[d]]=True
        for c,ds in model.scope.items():
            if c in ri:
                for d in ds:
                    if d in ci: tracked[ri[c],ci[d]]=True
        a=self.matrix
        if model.mode=='Raw': a[tracked & ~raw]=3; a[raw]=1
        elif model.mode=='Diff': a[tracked & ~diff]=2; a[diff]=1
        else:
            a[tracked & raw & ~diff]=2; a[tracked & ~raw & diff]=3
            a[tracked & ~raw & ~diff]=4; a[raw & diff]=1
        self.daycols={d:i for i,(_,ds) in enumerate(model.groups) for d in ds}
        self.image=None; self.cache_key=None; self.update()

    def reset_camera(self):
        if self.matrix is not None:
            self.camera=(0,len(self.codes),0,len(self.days)); self.update()

    def set_resolution(self,value):
        self.resolution=value; self.update()

    def bins(self):
        r0,r1,c0,c1=self.camera; p=self.plot()
        def e(a,b,n):
            n=min(b-a,max(1,n)); return np.arange(n+1,dtype=np.int64)*(b-a)//n+a
        # Never render more bins than physical pixels: no hidden missing cells.
        return e(r0,r1,int(p.height()*self.devicePixelRatioF()*self.resolution/100)),e(c0,c1,int(p.width()*self.devicePixelRatioF()*self.resolution/100))

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),self.palette().base())
            if self.matrix is None or not self.matrix.size: return
            plot=self.plot(); re,ce=self.bins(); key=(self.camera,len(re),len(ce))
            if key!=self.cache_key:
                r0,r1,c0,c1=self.camera
                a=self.matrix[r0:r1,c0:c1]
                a=np.maximum.reduceat(a,re[:-1]-r0,axis=0)
                a=np.maximum.reduceat(a,ce[:-1]-c0,axis=1)
                palette=np.array([QColor(self.model_ref.colors[s]).rgb() for s in self.states],dtype=np.uint32)
                pixels=np.ascontiguousarray(palette[a]); h,w=pixels.shape
                self.raster=QImage(pixels.data,w,h,w*4,QImage.Format.Format_RGB32).copy(); self.cache_key=key
            p.drawImage(plot,self.raster)
            p.save(); p.setClipRect(plot)
            p.setPen(QPen(QColor('#ffffff'),2)); p.drawRect(self.viewport_box())
            sm=self.owner.coverage_view.selectionModel()
            if sm:
                p.setPen(QPen(QColor('#245dd1'),1))
                for sel in sm.selection():
                    ds=self.model_ref.groups
                    p.drawRect(self.world_rect(sel.top(),sel.bottom()+1,bisect_left(self.days,ds[sel.left()][1][0]),bisect_right(self.days,ds[sel.right()][1][-1])))
            p.restore(); p.setPen(self.palette().text().color())
            r0,r1,c0,c1=self.camera
            p.drawText(2,16,f'ETF {r0+1}–{r1} / {len(self.codes)}  |  地圖 {len(ce)-1} × {len(re)-1}  |  每格最多 {int(np.diff(re).max())} 檔 × {int(np.diff(ce).max())} 日')
            p.drawText(2,self.height()-4,str(self.days[c0])); end=str(self.days[c1-1]); p.drawText(self.width()-p.fontMetrics().horizontalAdvance(end)-2,self.height()-4,end)
        finally: p.end()

    def world_rect(self,r0,r1,c0,c1):
        a,b,c,d=self.camera; p=self.plot()
        return QRectF(p.x()+(c0-c)*p.width()/(d-c),p.y()+(r0-a)*p.height()/(b-a),(c1-c0)*p.width()/(d-c),(r1-r0)*p.height()/(b-a))

    def viewport_box(self):
        if self.matrix is None or not self.matrix.size: return QRectF()
        # Original header geometry remains authoritative, transform into camera.
        box=super().viewport_box(); p=self.plot()
        return self.world_rect((box.top()-p.top())/p.height()*len(self.codes),(box.bottom()-p.top())/p.height()*len(self.codes),(box.left()-p.left())/p.width()*len(self.days),(box.right()-p.left())/p.width()*len(self.days))

    def region(self,point):
        if self.matrix is None or not self.matrix.size: return None
        p=self.plot()
        if not p.contains(point): return None
        re,ce=self.bins(); r=min(len(re)-2,int((point.y()-p.y())/p.height()*(len(re)-1))); c=min(len(ce)-2,int((point.x()-p.x())/p.width()*(len(ce)-1)))
        return tuple(map(int,(re[r],re[r+1],ce[c],ce[c+1])))

    def hit(self,point):
        z=self.region(point)
        if z is None: return None
        r,b,c,d=z
        if b-r!=1 or d-c!=1: return None
        return self.model_ref.index(r,self.daycols[self.days[c]])

    def select_region(self,z,toggle=False):
        r,b,c,d=z; m=self.model_ref; v=self.owner.coverage_view; sm=v.selectionModel(); f=QItemSelectionModel.SelectionFlag
        i=m.index(r,self.daycols[self.days[c]]); j=m.index(b-1,self.daycols[self.days[d-1]])
        sm.select(QItemSelection(i,j),f.Toggle if toggle else f.ClearAndSelect)
        sm.setCurrentIndex(i,f.NoUpdate); self.owner.coverage_locate((self.codes[(r+b-1)//2],self.days[(c+d-1)//2]),False); self.update()

    def mousePressEvent(self,e):
        self.press=e.position(); self.press_camera=self.camera; self.press_region=self.region(self.press); self.dragging=False

    def mouseMoveEvent(self,e):
        if self.press is not None and e.buttons():
            delta=e.position()-self.press; self.dragging=self.dragging or delta.manhattanLength()>4
            if e.buttons() & Qt.MouseButton.MiddleButton and self.press_camera:
                a,b,c,d=self.press_camera; p=self.plot(); r=max(0,min(len(self.codes)-(b-a),a-round(delta.y()/p.height()*(b-a)))); x=max(0,min(len(self.days)-(d-c),c-round(delta.x()/p.width()*(d-c)))); self.camera=(r,r+b-a,x,x+d-c); self.update()
            elif self.dragging and e.buttons() & Qt.MouseButton.LeftButton and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                z=self.region(e.position())
                if z: r,b,c,d=z; self.owner.coverage_locate((self.codes[(r+b-1)//2],self.days[(c+d-1)//2]),False); self.update()
        else:
            z=self.region(e.position())
            if z:
                r,b,c,d=z; counts=np.bincount(self.matrix[r:b,c:d].ravel(),minlength=5)
                QToolTip.showText(e.globalPosition().toPoint(),f'{self.codes[r]} – {self.codes[b-1]}\n{self.days[c]} – {self.days[d-1]}\n'+ '；'.join(f'{s}: {n}' for s,n in zip(self.states,counts) if n),self)

    def mouseReleaseEvent(self,e):
        z=self.region(e.position()); a=getattr(self,'press_region',None); self.press=None
        if e.button()!=Qt.MouseButton.LeftButton or not z: return
        if a and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            z=(min(a[0],z[0]),max(a[1],z[1]),min(a[2],z[2]),max(a[3],z[3]))
        elif self.dragging: return
        self.select_region(z,bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))

    def mouseDoubleClickEvent(self,e):
        z=self.region(e.position())
        if not z: return
        i=self.hit(e.position())
        if i is not None: self.owner.coverage_detail(i)
        else: self.camera=z; self.update()

    def wheelEvent(self,e):
        z=self.region(e.position())
        if not z: return
        a,b,c,d=self.camera; p=self.plot(); factor=0.75 if e.angleDelta().y()>0 else 1/0.75
        fy=(e.position().y()-p.y())/p.height(); fx=(e.position().x()-p.x())/p.width()
        def axis(lo,hi,total,f):
            n=max(1,min(total,round((hi-lo)*factor))); n=max(1,hi-lo-1) if factor<1 and n==hi-lo and n>1 else n
            start=max(0,min(total-n,round(lo+f*(hi-lo-n)))); return start,start+n
        r,s=axis(a,b,len(self.codes),fy); x,y=axis(c,d,len(self.days),fx); self.camera=(r,s,x,y); self.update(); e.accept()

    def contextMenuEvent(self,e):
        z=self.region(QPointF(e.pos()))
        if not z: return
        i=self.hit(QPointF(e.pos()))
        if i is not None and hasattr(super(),'contextMenuEvent') and 'contextMenuEvent' in type(self).__bases__[0].__dict__:
            super().contextMenuEvent(e); return
        menu=QMenu(self); menu.addAction('放大此區域',lambda:self.zoom_region(z)); menu.addAction('選取此區域',lambda:self.select_region(z)); menu.addAction('恢復全域',self.reset_camera); menu.addAction('補齊此區域缺失',lambda:self.repair_region(z)); menu.exec(e.globalPos())

    def zoom_region(self,z): self.camera=z; self.update()
    def repair_region(self,z): self.select_region(z); self.owner.retry_coverage()
