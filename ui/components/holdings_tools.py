from pathlib import Path
import pandas as pd
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QWidget,QGridLayout,QComboBox,QPushButton,
    QLabel,QMenu,QMessageBox,QFileDialog)
from ui.components.coverage_context import select_at

TEXT=('代號','名稱','狀態')
EXAMPLES=[
    ('>5','大於 5'),('>=1000000','至少一百萬'),('!=0','非零'),
    ('>=3 & <=8','介於 3 到 8'),('<-100 | >100','超出正負 100'),
    ('(>=3 & <=8) | =0','介於 3 到 8 或為零'),('=NULL','空值'),('!=NULL','非空值'),
    ('=2330','指定代號'),('台積電','包含名稱'),('!台積電','排除名稱'),
    ('=2330 | =2317','任一代號'),('台灣 & !金融','包含台灣且排除金融'),('=建倉 | =調升','任一狀態')
]

def tutorial(layout,button,header):
    panel=QWidget()
    grid=QGridLayout(panel)
    layout.insertWidget(1,panel)
    panel.hide()
    button.setCheckable(True)
    button.toggled.connect(panel.setVisible)
    column=QComboBox()
    example=QComboBox()
    copy=QPushButton('複製範例')
    apply=QPushButton('套用至欄位')
    for i,w in enumerate((QLabel('範例'),example,copy,column,apply)):grid.addWidget(w,0,i)
    grid.addWidget(QLabel('數值以百分點輸入權重。文字預設包含，= 完全符合，! 排除。&& 且，| 或，括號優先。各欄條件同時成立。'),1,0,1,5)
    for i,(q,desc) in enumerate(EXAMPLES):
        example.addItem(('數值' if i<8 else '文字')+'  '+q+'   '+desc,q)
    def update(*_):
        column.clear()
        i=example.currentIndex()
        for c,name in enumerate(header.columns):
            if i in (6,7) or (name in TEXT)==(i>=8):
                column.addItem(name,c)
        preferred=('代號' if i in (8,11) else '狀態' if i==13 else '名稱' if i>=8 else '持有數' if i==1 else '權重')
        column.setCurrentText(preferred)
        apply.setEnabled(bool(column.count()))
    def use():
        c=column.currentData()
        header.table.showColumn(c)
        header.edits[c].setText(example.currentData())
    example.currentIndexChanged.connect(update)
    copy.clicked.connect(lambda:QApplication.clipboard().setText(example.currentData()))
    apply.clicked.connect(use)
    return update

def save(frame,path):
    if Path(path).suffix.lower()=='.xlsx':
        with pd.ExcelWriter(path,engine='openpyxl') as writer:
            frame.to_excel(writer,index=False)
            for row in writer.sheets['Sheet1'].iter_rows():
                for cell in row:
                    if cell.data_type=='f':cell.data_type='s'
    else:frame.to_csv(path,index=False,encoding='utf-8-sig')

def subset(proxy,indexes,scope):
    frame=proxy.sourceModel().frame
    if scope=='全部資料':return frame
    chosen={(i.row(),i.column()) for i in indexes}
    rows=range(proxy.rowCount()) if scope=='篩選結果' else sorted({r for r,c in chosen})
    order=[proxy.mapToSource(proxy.index(r,0)).row() for r in rows]
    if scope=='篩選結果':return frame.iloc[order]
    cols=sorted({c for r,c in chosen})
    return frame.iloc[order,cols].where([[ (r,c) in chosen for c in cols] for r in rows])

def menu(table,header,pos,copy,path):
    idx=select_at(table,pos)
    proxy=table.model()
    indexes=table.selectedIndexes()
    m=QMenu(table)
    if indexes:
        m.addAction('複製選取資料',copy)
        if '代號' in header.columns:
            def codes():
                c=header.columns.index('代號')
                QApplication.clipboard().setText('\n'.join(str(proxy.index(r,c).data()) for r in sorted({i.row() for i in indexes})))
            m.addAction('複製股票代號',codes)
    if idx.isValid():
        def filter_value(exclude):
            value=idx.data(Qt.UserRole)
            header.edits[idx.column()].setText(('!=' if exclude else '=')+('NULL' if value is None else str(value)))
        m.addAction('依選取值篩選',lambda:filter_value(False))
        m.addAction('排除選取值',lambda:filter_value(True))
    m.addAction('清除篩選',header.clear)
    def export(scope,fmt):
        out,_=QFileDialog.getSaveFileName(table,'匯出'+scope,f'{path.stem}_{scope}.{fmt}',f'{fmt.upper()} (*.{fmt})')
        if not out:return
        try:
            if not out.lower().endswith('.'+fmt):
                out+='.'+fmt
                if Path(out).exists() and QMessageBox.question(table,'匯出',f'覆寫 {out}？')!=QMessageBox.Yes:return
            save(subset(proxy,indexes,scope),out)
        except Exception as exc: QMessageBox.warning(table,'匯出失敗',str(exc))
    for scope in ('選取資料','篩選結果','全部資料'):
        sub=m.addMenu('匯出'+scope)
        sub.setEnabled(bool(indexes) if scope=='選取資料' else bool(header.columns))
        for fmt in ('csv','xlsx'):
            sub.addAction(fmt.upper(),lambda checked=False,s=scope,x=fmt:export(s,x))
    m.addAction('開啟來源檔案所在資料夾',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))))
    m.addAction('自動調整欄寬',table.resizeColumnsToContents)
    columns=m.addMenu('顯示或隱藏欄位')
    for c,name in enumerate(header.columns):
        a=columns.addAction(name)
        a.setCheckable(True)
        a.setChecked(not table.isColumnHidden(c))
        a.toggled.connect(lambda visible,c=c:table.setColumnHidden(c,not visible))
    m.exec(table.viewport().mapToGlobal(pos))
    m.deleteLater()
