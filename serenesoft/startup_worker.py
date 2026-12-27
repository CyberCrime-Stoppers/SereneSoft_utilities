"""Qt workers for the Startup & Services page.

Refreshing the lists runs ``systemctl`` a few times, which can take a moment,
so it happens off the GUI thread.  Following the house pattern (see project
documentation section 1.3) nothing crosses the thread boundary except one
``finished`` signal per job — progress text goes through a queue drained by a
100 ms QTimer on the GUI thread.
"""

from __future__ import annotations

import queue

from PySide6.QtCore import QObject, QTimer, QThread, Signal

from .startup_engine import StartupSnapshot, collect_snapshot


def _noop_stage(_text: str) -> None:  # pragma: no cover - trivial
    pass


class _RefreshWorker(QObject):
    finished = Signal(object)

    def __init__(
        self,
        stage_queue: "queue.SimpleQueue[str]",
    ) -> None:
        super().__init__()
        self._stage_queue = stage_queue

    def run(self) -> None:
        try:
            snapshot = collect_snapshot(
                stage=lambda text: self._stage_queue.put(text)
            )
        except Exception as exc:  # noqa: BLE001 - report, never kill the thread
            snapshot = StartupSnapshot(notes=[f"Refresh failed: {exc}"])
        self.finished.emit(snapshot)


class StartupRefreshJob(QObject):
    """Owns the worker thread for one snapshot refresh."""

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

    def _on_finished(self, snapshot: StartupSnapshot) -> None:
        self._timer.stop()
        self._drain()
        self._thread.quit()
        self.finished.emit(snapshot)

    def wait(self, msecs: int = 10000) -> None:
        self._timer.stop()
        self._thread.quit()
        self._thread.wait(msecs)
