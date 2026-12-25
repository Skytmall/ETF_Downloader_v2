import argparse, sys
from core.paths import initialize
from core.config import TaskConfig
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, QDate
from ui.main_window import MainWindow

def main():
    p=argparse.ArgumentParser(); p.add_argument('--config'); p.add_argument('--smoke-test',action='store_true'); a=p.parse_args()
    initialize(); app=QApplication(sys.argv[:1]); w=MainWindow()
    if a.config:
        c=TaskConfig.load(a.config); w.codes.setText(', '.join(c.etf_codes)); w.start.setDate(QDate.fromString(c.start_date,'yyyy-MM-dd')); w.end.setDate(QDate.fromString(c.end_date,'yyyy-MM-dd')); w.mode.setCurrentIndex({'missing':0,'rebuild':1,'test':2}[c.download_mode]); w.cooldown.setValue(c.cooldown)
        if c.auto_start and not a.smoke_test: QTimer.singleShot(0,w.start_download)
    w.show()
    if a.smoke_test:
        assert w.isVisible() and w.centralWidget().count()==3
        print('Main window / three pages: PASS'); QTimer.singleShot(1200,app.quit)
    result=app.exec()
    if a.smoke_test: print('GUI loop exit:',result)
    return result
if __name__=='__main__': sys.exit(main())
