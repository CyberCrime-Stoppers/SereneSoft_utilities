"""Qt worker that runs :class:`DuplicateFinder` off the GUI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from .engine import DuplicateFinder, FindResult


class _Worker(QObject):
    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, finder: DuplicateFinder, roots: list[str]) -> None:
        super().__init__()
        self._finder = finder
        self._roots = roots
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        result = self._finder.find(
            self._roots,
            progress=lambda done, total, path: self.progressed.emit(done, total, path),
            cancel_check=lambda: self._cancelled,
        )
        self.finished.emit(result)


class DuplicateScanJob(QObject):
    """Owns the worker thread for one scan."""

    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, finder: DuplicateFinder, roots: list[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _Worker(finder, roots)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progressed.connect(self.progressed)
        self._worker.finished.connect(self._on_finished)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._worker.cancel()

    def _on_finished(self, result: FindResult) -> None:
        self._thread.quit()
        self.finished.emit(result)

    def wait(self, msecs: int = 10000) -> None:
        self._thread.quit()
        self._thread.wait(msecs)
