"""One open document: PDF bytes in memory, undo/redo, viewer."""
import os

import pymupdf as fitz
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from . import ops
from .viewer import PdfView

MAX_UNDO = 30
MAX_UNDO_BYTES = 400 * 1024 * 1024


class DocTab(QWidget):
    modifiedChanged = Signal()
    docChanged = Signal(object)  # list of page numbers, or None = everything

    def __init__(self, main, data: bytes, path, password=None, title=None):
        super().__init__()
        self.main = main
        self.path = path
        self.password = password
        self.title = title or (os.path.basename(path) if path else "Untitled.pdf")
        self.modified = False
        self.undo_stack = []
        self.redo_stack = []
        self.recovery_id = None
        self.doc = ops.open_bytes(data, password)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = PdfView(self, main.tool_opts)
        lay.addWidget(self.view)
        self.view.set_document(self.doc)

    # --------------------------------------------------------------- state
    def set_modified(self, v=True):
        if self.modified != v:
            self.modified = v
            self.modifiedChanged.emit()
        else:
            self.modifiedChanged.emit()

    def _trim(self):
        while len(self.undo_stack) > MAX_UNDO or (
                sum(len(b) for b in self.undo_stack) > MAX_UNDO_BYTES and len(self.undo_stack) > 1):
            self.undo_stack.pop(0)

    def snapshot(self):
        self.undo_stack.append(ops.doc_bytes(self.doc))
        self.redo_stack.clear()
        self._trim()
        self.set_modified(True)

    def after_edit(self, pages=None):
        self.view.invalidate(pages)
        self.docChanged.emit(pages)

    def mutate(self, fn, pages=None):
        """Run fn(doc) as one undoable step; roll back if it raises."""
        self.snapshot()
        try:
            fn(self.doc)
        except Exception:
            data = self.undo_stack.pop()
            self._load(data)
            raise
        self.after_edit(pages)

    def apply_bytes(self, data: bytes):
        """Replace the whole document (undoable)."""
        self.snapshot()
        self._load(data)

    def _load(self, data: bytes):
        old = self.doc
        self.doc = ops.open_bytes(data)
        self.view.set_document(self.doc, keep_position=True)
        try:
            old.close()
        except Exception:
            pass
        self.docChanged.emit(None)

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(ops.doc_bytes(self.doc))
        self._load(self.undo_stack.pop())
        self.set_modified(True)

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(ops.doc_bytes(self.doc))
        self._load(self.redo_stack.pop())
        self.set_modified(True)

    # ---------------------------------------------------------------- save
    def to_bytes(self, with_password=False):
        if with_password and self.password:
            return self.doc.tobytes(garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
                                    user_pw=self.password, owner_pw=self.password)
        return ops.doc_bytes(self.doc, garbage=3, deflate=True)

    def save_to(self, path):
        data = self.to_bytes(with_password=True)
        tmp = path + ".pbtmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        self.path = path
        self.title = os.path.basename(path)
        self.modified = False
        self.modifiedChanged.emit()
