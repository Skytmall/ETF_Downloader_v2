
from PySide6.QtCore import Qt,QSortFilterProxyModel,Signal,QSize,QTimer
from PySide6.QtWidgets import QHeaderView,QLineEdit
from ui.components.holdings_expression import predicate
class FilterProxy(QSortFilterProxyModel):
    def __init__(self,parent=None):
        super().__init__(parent);self.tests={}
    def filterAcceptsRow(self,row,parent):
        m=self.sourceModel()
        return all(f(m.data(m.index(row,c,parent),Qt.ItemDataRole.UserRole)) for c,f in self.tests.items())
class FilterHeader(QHeaderView):
    changed=Signal()
    def __init__(self,table,proxy):
        super().__init__(Qt.Orientation.Horizontal,table);self.table=table;self.proxy=proxy;self.edits=[];self.saved={};self.kind=None;self.setSectionsClickable(True);self.setSortIndicatorShown(True)
        self.sectionResized.connect(self.place);self.sectionMoved.connect(self.place);self.geometriesChanged.connect(self.place);table.horizontalScrollBar().valueChanged.connect(self.place)
    def sizeHint(self):
        s=super().sizeHint();return QSize(s.width(),s.height()+30)
    def paintSection(self,painter,rect,index):
        r=rect.adjusted(0,0,0,-30);super().paintSection(painter,r,index)
    def resizeEvent(self,e):
        super().resizeEvent(e);self.place()
    def place(self,*_):
        for c,e in enumerate(self.edits):
            e.setGeometry(self.sectionViewportPosition(c)+2,self.height()-28,max(1,self.sectionSize(c)-4),26);e.setVisible(not self.isSectionHidden(c))
    def configure(self,kind,columns):
        for e in self.edits:e.hide();e.deleteLater()
        self.edits=[];self.kind=kind;self.proxy.tests={}
        for c,name in enumerate(columns):
            e=QLineEdit(self.viewport());e.setPlaceholderText('篩選…');self.edits.append(e)
            q=self.saved.get((kind,name),'');e.setText(q);self.apply(c,name,q);e.textChanged.connect(lambda q,c=c,name=name:self.apply(c,name,q))
        self.place();self.proxy.invalidateFilter();self.changed.emit()
    def apply(self,c,name,q):
        e=self.edits[c]
        try:f=predicate(q,name not in ('代號','名稱','狀態'))
        except ValueError as ex:e.setStyleSheet('border:1px solid #c33');e.setToolTip(str(ex));return
        e.setStyleSheet('');e.setToolTip('');self.saved[self.kind,name]=q
        if q.strip():self.proxy.tests[c]=f
        else:self.proxy.tests.pop(c,None)
        self.proxy.invalidateFilter();self.changed.emit()
    def clear(self):
        for e in self.edits:e.clear()
