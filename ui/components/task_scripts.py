import json
from dataclasses import asdict
from pathlib import Path
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QApplication, QGroupBox, QHBoxLayout, QVBoxLayout, QComboBox, QPushButton, QFileDialog, QInputDialog, QMessageBox)
from core.config import TaskConfig
from core.paths import ROOT
from core.calendar import sessions

MODES = ("missing", "rebuild", "test")

def capture(page):
    start, end = page.dates()
    return TaskConfig(etf_codes=page.get_codes(), start_date=str(start), end_date=str(end), download_mode=MODES[page.mode.currentIndex()], cooldown=page.cooldown.value(), download_directory=page.data_directory).validate()

def apply(page, config):
    config.validate()
    page.set_data_directory(config.download_directory)
    index = MODES.index(config.download_mode)
    start = QDate.fromString(config.start_date, "yyyy-MM-dd")
    end = QDate.fromString(config.end_date, "yyyy-MM-dd")
    count = max(1, len(sessions(config.start_date, config.end_date)))
    if not start.isValid() or not end.isValid() or not page.cooldown.minimum() <= config.cooldown <= page.cooldown.maximum():
        raise ValueError("設定超出目前介面可接受範圍")
    old = page.syncing
    page.syncing = True
    try:
        page.codes.setText(", ".join(config.etf_codes))
        page.start.setDate(start)
        page.end.setDate(end)
        page.lookback.setValue(count)
        page.mode.setCurrentIndex(index)
        page.cooldown.setValue(config.cooldown)
    finally:
        page.syncing = old

def script_panel(page):
    folder = ROOT / "scripts"
    folder.mkdir(exist_ok=True)
    group = QGroupBox("設定腳本")
    layout = QVBoxLayout(group)
    row = QHBoxLayout()
    combo = QComboBox()
    row.addWidget(combo, 1)
    layout.addLayout(row)
    def refresh(selected=None):
        previous = selected or combo.currentData()
        combo.clear()
        for path in sorted(folder.glob("*.json")):
            combo.addItem(path.stem, str(path))
        i = combo.findData(previous)
        if i >= 0: combo.setCurrentIndex(i)
    def current():
        if not combo.currentData(): raise ValueError("請先選擇腳本")
        return Path(combo.currentData())
    def name_path():
        name, ok = QInputDialog.getText(page, "腳本名稱", "名稱")
        if not ok: return None
        name = name.strip()
        if not name or name in (".", "..") or any(c in name for c in '<>:"/\\|?*') or name.endswith("."):
            raise ValueError("無效的檔案名稱")
        return folder / (name + ".json")
    def confirm(message):
        return QMessageBox.question(page, "確認", message) == QMessageBox.StandardButton.Yes
    def write(path):
        config = capture(page)
        tmp = path.with_suffix(".json.tmp")
        config.save(tmp)
        tmp.replace(path)
    def save_new():
        path = name_path()
        if path is None: return
        if path.exists() and not confirm("覆寫 " + path.name + "？"): return
        write(path); refresh(str(path))
    def overwrite():
        path = current()
        if confirm("覆寫 " + path.name + "？"): write(path)
    def rename():
        path = current(); target = name_path()
        if target is None or target == path: return
        if target.exists(): raise ValueError("名稱已存在")
        path.rename(target); refresh(str(target))
    def delete():
        path = current()
        if confirm("刪除 " + path.name + "？"):
            path.unlink(); refresh()
    def load(): apply(page, TaskConfig.load(current()))
    def import_file():
        path, _ = QFileDialog.getOpenFileName(page, "匯入腳本", str(folder), "JSON (*.json)")
        if path: apply(page, TaskConfig.load(path))
    def export_file():
        path, _ = QFileDialog.getSaveFileName(page, "匯出腳本", str(folder / "task.json"), "JSON (*.json)")
        if path: write(Path(path))
        refresh()
    def copy(): QApplication.clipboard().setText(json.dumps(asdict(capture(page)), ensure_ascii=False, indent=2))
    def paste(): apply(page, TaskConfig(**json.loads(QApplication.clipboard().text())).validate())
    def guarded(fn):
        def run(*_):
            try: fn()
            except Exception as exc: QMessageBox.warning(page, "腳本操作失敗", str(exc))
        return run
    def buttons(target, pairs):
        for title, fn in pairs:
            button = QPushButton(title); button.clicked.connect(guarded(fn)); target.addWidget(button)
    buttons(row, [("套用", load), ("另存", save_new), ("覆寫", overwrite), ("重新命名", rename), ("刪除", delete)])
    row2 = QHBoxLayout(); layout.addLayout(row2)
    buttons(row2, [("匯入檔案", import_file), ("匯出檔案", export_file), ("複製腳本", copy), ("貼上腳本", paste)])
    refresh()
    return group
