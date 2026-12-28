"""Qt workers for the Package Uninstaller page.

Listing packages (dpkg-query / rpm / pacman / flatpak / snap) can take a
moment, so it runs off the GUI thread.  Following the house pattern (see the
dupfinder / cleanup workers) nothing crosses the thread boundary except one
``finished`` signal per job — progress text goes through a queue drained by a
100 ms QTimer on the GUI thread.

The remove job is one-shot: it runs the package-manager command and reports
the (ok, message) result.
"""

from __future__ import annotations

import queue

from PySide6.QtCore import QObject, QTimer, QThread, Signal

from .uninstall_engine import Package, PackageSnapshot, collect_packages, remove_package


class _RefreshWorker(QObject):
    finished = Signal(object)

    def __init__(self, stage_queue: "queue.SimpleQueue[str]") -> None:
        super().__init__()
        self._stage_queue = stage_queue

    def run(self) -> None:
        try:
            snapshot = collect_packages(
                stage=lambda text: self._stage_queue.put(text)
            )
        except Exception as exc:  # noqa: BLE001 - report, never kill the thread
            snapshot = PackageSnapshot(notes=[f"Refresh failed: {exc}"])
        self.finished.emit(snapshot)


class PackageRefreshJob(QObject):
    """Owns the worker thread for one package-list refresh."""

    staged = Signal(str)
    finished = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._queue: "queue.SimpleQueue[str]" = queue.SimpleQueue()
        self._worker = _RefreshWorker(self._queue)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_finished)

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._drain)

    def start(self) -> None:
        self._thread.start()
        self._timer.start()

    def _drain(self) -> None:
        latest: str | None = None
        while True:
            try:
                latest = self._queue.get_nowait()
            except queue.Empty:
                break
        if latest is not None:
            self.staged.emit(latest)

    def _on_finished(self, snapshot: PackageSnapshot) -> None:
        self._timer.stop()
        self._drain()
        self._thread.quit()
        self.finished.emit(snapshot)

    def wait(self, msecs: int = 10000) -> None:
        self._timer.stop()
        self._thread.quit()
        self._thread.wait(msecs)


class _RemoveWorker(QObject):
    finished = Signal(bool, str)

    def __init__(self, package: Package, purge: bool) -> None:
        super().__init__()
        self._package = package
        self._purge = purge

    def run(self) -> None:
        try:
            ok, message = remove_package(self._package, purge=self._purge)
        except Exception as exc:  # noqa: BLE001 - report, never kill the thread
            ok, message = False, f"Remove failed: {exc}"
        self.finished.emit(ok, message)


class PackageRemoveJob(QObject):
    """Owns the worker thread for removing one package."""

    finished = Signal(bool, str)

    def __init__(
        self, package: Package, purge: bool = False, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _RemoveWorker(package, purge)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_finished)

    def start(self) -> None:
        self._thread.start()

    def _on_finished(self, ok: bool, message: str) -> None:
        self._thread.quit()
        self.finished.emit(ok, message)

    def wait(self, msecs: int = 30000) -> None:
        self._thread.quit()
        self._thread.wait(msecs)
