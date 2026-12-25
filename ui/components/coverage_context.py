import json
from pathlib import Path
from PySide6.QtWidgets import QMenu,QMessageBox,QFileDialog,QApplication,QInputDialog
from PySide6.QtCore import Qt,QItemSelectionModel
from storage.parquet import cache_path,read_frame
from services.exact import plan
from ui.workers import Downloader

def select_at(table,pos):
    idx=table.indexAt(pos)
    if idx.isValid() and not table.selectionModel().isSelected(idx):
        table.selectionModel().setCurrentIndex(idx,QItemSelectionModel.SelectionFlag.ClearAndSelect)
    return idx

def install(page):
    view=page.coverage_view
    view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    view.customContextMenuRequested.connect(lambda pos: menu(page,pos))

def describe(pairs):
    return '\n'.join(f'{c}  {d}' for c,d in sorted(pairs))

def confirm(page,title,summary,detail):
    box=QMessageBox(page)
    box.setWindowTitle(title)
    box.setText(summary)
    box.setDetailedText(detail)
    box.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
    box.setDefaultButton(QMessageBox.No)
    return box.exec()==QMessageBox.Yes

def track(page,pairs):
    scope=dict(page.missing_scope)
    for c in {c for c,d in pairs}: scope[c]=set(scope.get(c,[]))
    for c,d in pairs: scope[c].add(d.isoformat())
    for c in {c for c,d in pairs}: scope[c]=sorted(scope[c])
    tmp=page.missing_scope_path.with_suffix('.tmp')
    tmp.write_text(json.dumps(scope,ensure_ascii=False),encoding='utf8')
    tmp.replace(page.missing_scope_path)
    page.missing_scope=scope
    page.refresh_coverage()

def launch(page,raw,diff,prev):
    pairs=raw|diff
    if not pairs: return
    codes=sorted({c for c,d in pairs})
    dates=[d for c,d in pairs]
    worker=Downloader(codes,min(dates),max(dates),False,page.cooldown.value())
    page.worker=worker
    worker.service.data_raw,worker.service.data_diff=page.data_raw,page.data_diff
    worker.service.exact=raw,diff,prev
    page.bar.setRange(0,len(codes))
    page.bar.setValue(0)
    worker.log.connect(page.log.appendPlainText)
    worker.progress.connect(lambda n,total:page.bar.setValue(n))
    worker.completed.connect(page.finished)
    page.centralWidget().setCurrentIndex(0)
    worker.start()

def execute(page,pairs,action,title='補齊選取缺失'):
    if not pairs:return
    if page.worker and page.worker.isRunning():
        QMessageBox.warning(page,title,'請等待下載任務結束')
        return
    try:
        raw,diff,affected,prev=plan(page,pairs,action)
        detail='選取\n'+describe(pairs)
        warning=''
        if affected:
            warning=f'\n另有 {len(affected)} 筆當日或下一交易日 Diff 可能失效，保留原檔。請見詳細資料。'
            detail+='\n受影響 Diff\n'+describe(affected)
        if action.startswith('delete'):
            folder=page.data_raw if action=='deleteRaw' else page.data_diff
            if confirm(page,title,f'永久刪除 {len(pairs)} 筆 {action[6:]}？'+warning,detail):
                try:
                    for key in sorted(pairs): cache_path(folder,*key).unlink()
                finally: page.refresh_coverage()
            return
        if not raw and not diff:
            QMessageBox.information(page,title,'沒有需要補齊的資料')
            return
        if affected and action!='raw':
            ready={key for key in affected if key[1] in prev and
                   all(k in raw or cache_path(page.data_raw,*k).is_file()
                       for k in (key,(key[0],prev[key[1]])))}
            if ready:
                answer=QMessageBox.question(page,title,
                    f'有 {len(ready)} 筆相依 Diff 可一併重建，不需額外下載。加入確認清單？\n'
                    '選否會保留原檔。下一步可檢視完整清單。',QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.No)
                if answer==QMessageBox.Cancel:return
                if answer==QMessageBox.Yes:
                    diff.update(ready)
                    affected-=ready
                    warning=f'\n另保留 {len(affected)} 筆可能失效的 Diff。' if affected else ''
        detail+='\n寫入 Raw\n'+describe(raw)+'\n建立 Diff\n'+describe(diff)
        msg=f'選取 {len(pairs)} 筆，寫入 Raw {len(raw)} 筆（含選取外前置日 {len(raw-set(pairs))} 筆），建立 Diff {len(diff)} 筆（含選取外 {len(diff-set(pairs))} 筆）。'
        if confirm(page,title,msg+warning+'\n確認執行？',detail):
            if action=='queue':
                page.exact_queue[page.data_raw].difference_update(pairs)
                update_queue(page)
            launch(page,raw,diff,prev)
    except Exception as exc: QMessageBox.warning(page,title,str(exc))

def update_queue(page):
    q=page.exact_queue.setdefault(page.data_raw,set())
    page.queue_button.setText(f'執行待下載（{len(q)}）')
    page.queue_button.setVisible(bool(q))

def run_queue(page):
    execute(page,set(page.exact_queue.get(page.data_raw,())),'queue','執行待下載')

def groups(page,model,pairs):
    result={k:set() for k in ('Raw','Diff','red','grey')}
    for key in pairs:
        c,d=key
        r=cache_path(page.data_raw,c,d).is_file()
        f=cache_path(page.data_diff,c,d).is_file()
        if r: result['Raw'].add(key)
        if f: result['Diff'].add(key)
        if not (r or f):
            result['red' if d in model.scope.get(c,()) else 'grey'].add(key)
    return result

def menu(page,pos):
    view=page.coverage_view
    idx=select_at(view,pos)
    if not idx.isValid():return
    model=view.model()
    pairs={(model.codes[i.row()],d) for i in view.selectedIndexes() for d in model.groups[i.column()][1]}
    data=groups(page,model,pairs)
    r,f,red,grey=(data[k] for k in ('Raw','Diff','red','grey'))
    m=QMenu(view)
    def add(label,keys,fn):
        if not keys:return
        def call():
            try:fn(keys)
            except Exception as exc: QMessageBox.warning(page,label,str(exc))
        m.addAction(f'{label}（{len(keys)}）',call)
    def job(label,keys,action):
        add(label,keys,lambda a:execute(page,a,action,label))
    def info(keys):
        lines=[]
        for c,d in sorted(keys):
            lines.append(f'{c} {d} '+('已追蹤' if d in model.scope.get(c,()) else '未追蹤'))
            for folder in (page.data_raw,page.data_diff):
                path=cache_path(folder,c,d)
                lines.append(f'{path}  {path.stat().st_size} bytes' if path.is_file() else f'{path}  缺失')
        box=QMessageBox(page)
        box.setText(f'{len(keys)} 筆，Raw {len(keys&r)}，Diff {len(keys&f)}')
        box.setDetailedText('\n'.join(lines))
        box.exec()
    def show(keys,kind):
        options={f'{c}  {d}':(c,d) for c,d in sorted(keys)}
        choice=next(iter(options))
        if len(keys)>1:
            choice,ok=QInputDialog.getItem(page,'檢視 '+kind,'ETF / 日期',list(options),0,False)
            if not ok:return
        c,d=options[choice]
        col=next(i for i,(_,ds) in enumerate(model.groups) if d in ds)
        page.coverage_detail(model.index(model.codes.index(c),col),kind,d)
    def paths(keys,only):
        return [cache_path(folder,*key) for folder,available in ((page.data_raw,r),(page.data_diff,f)) if only is None or folder==only for key in sorted(keys&available)]
    def export(keys,fmt,only=None):
        dest=QFileDialog.getExistingDirectory(page,'匯出資料夾')
        if not dest:return
        files={src:Path(dest)/(src.stem+'.'+fmt) for src in paths(keys,only)}
        existing=[str(p) for p in files.values() if p.exists()]
        if existing and not confirm(page,'匯出',f'覆寫 {len(existing)} 個檔案？','\n'.join(existing)):return
        from ui.components.holdings_tools import save
        for src,out in files.items():save(read_frame(src),out)
        QMessageBox.information(page,'匯出',f'已匯出 {len(files)} 個檔案')
    def queue(keys):
        page.exact_queue.setdefault(page.data_raw,set()).update(keys)
        update_queue(page)
        page.centralWidget().setCurrentIndex(0)
    add('資料狀態',pairs,info)
    add('檢視 Raw',r,lambda a:show(a,'Raw'))
    add('檢視 Diff',f,lambda a:show(a,'Diff'))
    add('檔案資訊',r&f,info)
    add('檢視缺失資訊',red,info)
    add('檢視追蹤狀態',grey,info)
    add('加入追蹤範圍',grey,lambda a:track(page,a))
    add('加入下載任務',red,queue)
    job('下載資料',grey,'fill')
    job('下載缺失 Raw 並建立 Diff',red,'fill')
    job('補齊 Raw',f-r,'raw')
    job('補齊 Raw 並重建 Diff',f-r,'both')
    job('建立缺失 Diff',r-f,'diff')
    if len(pairs)>1:
        job('批次補齊缺失 Raw',(f-r)|red,'raw')
        job('批次補齊缺失 Diff',(r-f)|red,'diff')
    job('重新下載 Raw',r,'reload')
    job('重新建立 Diff',f,'rebuild')
    add('資料比對',r&f,lambda a:page.coverage_compare_selection(a,'Raw + Diff'))
    add('比對 Raw',r,lambda a:page.coverage_compare_selection(a,'Raw'))
    add('比對 Diff',f,lambda a:page.coverage_compare_selection(a,'Diff'))
    for kind,keys,folder in [('Raw',r,page.data_raw),('Diff',f,page.data_diff)]:
        add('開啟所在資料夾 '+kind,keys,lambda a,p=folder:page.open_data_folder(p))
        add('複製檔案路徑 '+kind,keys,lambda a,p=folder:QApplication.clipboard().setText('\n'.join(str(cache_path(p,*k)) for k in sorted(a))))
        for fmt in ('csv','xlsx'):
            add('匯出 '+kind+' '+fmt.upper(),keys,lambda a,p=folder,x=fmt:export(a,x,p))
    if r and f:
        for fmt in ('csv','xlsx'):add('批次匯出 '+fmt.upper(),r|f,lambda a,x=fmt:export(a,x))
    job('刪除 Raw',r,'deleteRaw')
    job('刪除 Diff',f,'deleteDiff')
    m.exec(view.viewport().mapToGlobal(pos))
    m.deleteLater()
