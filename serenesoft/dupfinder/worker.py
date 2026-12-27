"""Qt worker that runs :class:`DuplicateFinder` off the GUI thread.

Progress flows through a plain thread-safe queue that a QTimer drains on the
GUI thread (~10 Hz) instead of one cross-thread Qt signal per file. Heavy
per-file signal traffic made PySide6 crash natively while a scan ran
(segmentation fault inside the receiving slot; see project documentation
section 1.3). The ``progressed`` signal is still emitted, but from the GUI
thread's timer, so page code does not change.
"""

from __future__ import annotations

import queue

from PySide6.QtCore import QObject, QTimer, QThread, Signal

from .engine import DuplicateFinder, FindResult

ProgressTuple = tuple[int, int, str]


class _Worker(QObject):
    finished = Signal(object)

    def __init__(
        self,
        finder: DuplicateFinder,
        roots: list[str],
        progress_queue: "queue.SimpleQueue[ProgressTuple]",
    ) -> None:
        super().__init__()
        self._finder = finder
        self._roots = roots
        self._progress_queue = progress_queue
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        result = self._finder.find(
            self._roots,
            progress=lambda done, total, path: self._progress_queue.put(
                (done, total, path)
            ),
            cancel_check=lambda: self._cancelled,
        )
        self.finished.emit(result)


class DuplicateScanJob(QObject):
    """Owns the worker thread for one scan."""

    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(
        self,
        finder: DuplicateFinder,
        roots: list[str],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._queue: "queue.SimpleQueue[ProgressTuple]" = queue.SimpleQueue()
        self._worker = _Worker(finder, roots, self._queue)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_finished)

        # Drains the queue on the GUI thread. The page receives at most one
        # progress tick per interval regardless of scan speed.
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._drain_progress)

    def start(self) -> None:
        self._thread.start()
        self._timer.start()

    def cancel(self) -> None:
        self._worker.cancel()

    def _drain_progress(self) -> None:
        latest: ProgressTuple | None = None
        while True:
            try:
                latest = self._queue.get_nowait()
            except queue.Empty:
                break
        if latest is not None:
            done, total, path = latest
            self.progressed.emit(done, total, path)

    def _on_finished(self, result: FindResult) -> None:
        self._timer.stop()
        self._drain_progress()
        self._thread.quit()
        self.finished.emit(result)

    def wait(self, msecs: int = 10000) -> None:
        self._timer.stop()
        self._thread.quit()
        self._thread.wait(msecs)
