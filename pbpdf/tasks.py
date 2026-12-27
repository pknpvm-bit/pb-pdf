"""Run heavy work in a background thread with a progress dialog."""
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from .i18n import tr


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def is_cancelled(self):
        return self._cancel

    def report(self, k, n):
        if n:
            self.progress.emit(int(100 * k / n))

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except InterruptedError:
            self.failed.emit("__cancel__")
        except Exception as ex:  # noqa
            self.failed.emit("%s: %s" % (type(ex).__name__, ex))


_live = []


def run_task(parent, title, fn, on_done, on_fail=None, determinate=False):
    """fn(worker) runs in a thread; on_done(result) runs in the GUI thread."""
    dlg = QProgressDialog(title, tr("cancel"), 0, 100 if determinate else 0, parent)
    dlg.setWindowTitle("PB PDF")
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setValue(0)
    w = Worker(fn, parent)
    _live.append(w)

    def finish():
        dlg.close()
        if w in _live:
            _live.remove(w)

    def ok(res):
        finish()
        on_done(res)

    def bad(msg):
        finish()
        if msg == "__cancel__":
            return
        if on_fail:
            on_fail(msg)
        else:
            QMessageBox.critical(parent, "PB PDF", msg)

    w.done.connect(ok)
    w.failed.connect(bad)
    w.progress.connect(dlg.setValue)
    dlg.canceled.connect(w.cancel)
    w.start()
    dlg.show()
    return w
