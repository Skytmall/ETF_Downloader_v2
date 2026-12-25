from threading import Condition
from time import monotonic

class TaskCancelled(Exception):
    pass

class TaskControl:
    def __init__(self):
        self._condition = Condition()
        self._paused = False
        self._cancelled = False

    @property
    def paused(self):
        with self._condition:
            return self._paused

    @property
    def cancelled(self):
        with self._condition:
            return self._cancelled

    def pause(self):
        with self._condition:
            self._paused = True

    def resume(self):
        with self._condition:
            self._paused = False
            self._condition.notify_all()

    def cancel(self):
        with self._condition:
            self._cancelled = True
            self._condition.notify_all()

    def checkpoint(self):
        with self._condition:
            while self._paused and not self._cancelled:
                self._condition.wait()

            if self._cancelled:
                raise TaskCancelled()

    def wait(self, seconds):
        deadline = monotonic() + seconds

        with self._condition:
            while True:
                self.checkpoint()
                remaining = deadline - monotonic()

                if remaining <= 0:
                    return

                self._condition.wait(
                    timeout=remaining
                )
