"""Qt workers that run :class:`Cleaner` off the GUI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from .cleanup_engine import Cleaner, CleanReport, ScanReport


class _ScanWorker(QObject):
    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, cleaner: Cleaner, keys: list[str] | None) -> None:
        super().__init__()
        self._cleaner = cleaner
        self._keys = keys
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        report = self._cleaner.scan(
            keys=self._keys,
            progress=lambda done, total, path: self.progressed.emit(done, total, path),
            cancel_check=lambda: self._cancelled,
        )
        self.finished.emit(report)


class _CleanWorker(QObject):
    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, cleaner: Cleaner, keys: list[str]) -> None:
        super().__init__()
        self._cleaner = cleaner
        self._keys = keys
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        report = self._cleaner.clean(
            self._keys,
            progress=lambda done, total, path: self.progressed.emit(done, total, path),
            cancel_check=lambda: self._cancelled,
        )
        self.finished.emit(report)


class CleanupScanJob(QObject):
    """Owns the worker thread for one cleanup scan."""

    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(
        self, cleaner: Cleaner, keys: list[str] | None = None, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _ScanWorker(cleaner, keys)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progressed.connect(self.progressed)
        self._worker.finished.connect(self._on_finished)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._worker.cancel()

    def _on_finished(self, report: ScanReport) -> None:
        self._thread.quit()
        self.finished.emit(report)

    def wait(self, msecs: int = 10000) -> None:
        self._thread.quit()
        self._thread.wait(msecs)


class CleanupCleanJob(QObject):
    """Owns the worker thread for one cleanup run."""

    progressed = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, cleaner: Cleaner, keys: list[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _CleanWorker(cleaner, keys)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progressed.connect(self.progressed)
        self._worker.finished.connect(self._on_finished)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._worker.cancel()

    def _on_finished(self, report: CleanReport) -> None:
        self._thread.quit()
        self.finished.emit(report)

    def wait(self, msecs: int = 10000) -> None:
        self._thread.quit()
        self._thread.wait(msecs)
