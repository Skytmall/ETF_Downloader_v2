from PySide6.QtCore import QThread, Signal
from services.download import DownloadService
from services.comparison import ComparisonService
class Downloader(QThread):
    log = Signal(str)
    progress = Signal(int,int)
    completed = Signal(object)
    def __init__(self,*args):
        super().__init__()
        self.service = DownloadService(*args,self.log,self.progress,self.completed)
        self.cancel_event = self.service.cancel_event
        self.pause_event = self.service.pause_event
        self.test_download = False
    def run(self):
        self.service.test_download = self.test_download
        self.service.run()
class CompareWorker(QThread):
    log = Signal(str)
    def __init__(self,*args):
        super().__init__()
        self.service = ComparisonService(*args,self.log)
    def run(self): self.service.run()
