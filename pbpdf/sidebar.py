"""Side panels: thumbnails, bookmarks, search, annotations."""
import warnings

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import ops
from .i18n import tr

THUMB_W = 118


class ThumbPanel(QListWidget):
    pageActivated = Signal(int)
    reordered = Signal(list)
    action = Signal(str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tab = None
        self._queue = []
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Snap)
        self.setResizeMode(QListView.Adjust)
        self.setIconSize(QSize(THUMB_W, 168))
        self.setSpacing(6)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setUniformItemSizes(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(lambda it: self.pageActivated.emit(it.data(Qt.UserRole)))
        self.model().rowsMoved.connect(self._moved)
        self._timer = QTimer(self)
        self._timer.setInterval(12)
        self._timer.timeout.connect(self._render_some)
        self._suppress = False

    def set_tab(self, tab):
        self.tab = tab
        self.rebuild()

    def rebuild(self):
        self._suppress = True
        self.clear()
        self._queue = []
        if self.tab is not None:
            doc = self.tab.doc
            for i in range(len(doc)):
                r = doc[i].rect
                h = int(THUMB_W * r.height / max(1.0, r.width))
                pm = QPixmap(THUMB_W, max(40, min(h, 260)))
                pm.fill(QColor(255, 255, 255))
                it = QListWidgetItem(QIcon(pm), str(i + 1))
                it.setData(Qt.UserRole, i)
                it.setTextAlignment(Qt.AlignHCenter)
                self.addItem(it)
                self._queue.append(i)
            cur = self.tab.view.current_page()
            self._queue.sort(key=lambda i: abs(i - cur))
            self._timer.start()
        self._suppress = False

    def refresh_pages(self, pages):
        if self.tab is None:
            return
        if pages is None or self.count() != len(self.tab.doc):
            self.rebuild()
            return
        self._queue = list(dict.fromkeys(list(pages) + self._queue))
        self._timer.start()

    def _render_some(self):
        if self.tab is None or not self._queue:
            self._timer.stop()
            return
        doc = self.tab.doc
        for _ in range(3):
            if not self._queue:
                break
            i = self._queue.pop(0)
            if i >= len(doc) or i >= self.count():
                continue
            page = doc[i]
            s = THUMB_W / max(1.0, page.rect.width)
            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                self.item(i).setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass

    def highlight_page(self, i):
        if 0 <= i < self.count() and not self.hasFocus():
            self.blockSignals(True)
            self.setCurrentRow(i)
            self.scrollToItem(self.item(i))
            self.blockSignals(False)

    def selected_pages(self):
        return sorted(it.data(Qt.UserRole) for it in self.selectedItems())

    def _moved(self, *a):
        if self._suppress:
            return
        order = [self.item(i).data(Qt.UserRole) for i in range(self.count())]
        if order != sorted(order):
            self.reordered.emit(order)

    def _menu(self, pos):
        pages = self.selected_pages()
        if not pages:
            return
        m = QMenu(self)
        for key, label in (("rotate_cw", "pg.rotate_cw"), ("rotate_ccw", "pg.rotate_ccw"),
                           ("delete", "pg.delete"), ("duplicate", "pg.duplicate"),
                           ("extract", "pg.extract"), ("insert_blank", "pg.insert_blank"),
                           ("move_up", "pg.move_up"), ("move_down", "pg.move_down")):
            m.addAction(tr(label), lambda k=key: self.action.emit(k, pages))
        m.exec(self.mapToGlobal(pos))


class OutlinePanel(QTreeWidget):
    pageActivated = Signal(int)
    action = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.itemClicked.connect(self._clicked)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.tab = None

    def set_tab(self, tab):
        self.tab = tab
        self.clear()
        if tab is None:
            return
        stack = []
        try:
            toc = tab.doc.get_toc(simple=True)
        except Exception:
            toc = []
        for idx, (lvl, title, page) in enumerate(toc):
            it = QTreeWidgetItem([title])
            it.setData(0, Qt.UserRole, page - 1)
            it.setData(0, Qt.UserRole + 1, idx)
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            if stack:
                stack[-1][1].addChild(it)
            else:
                self.addTopLevelItem(it)
            stack.append((lvl, it))
        self.expandToDepth(1)

    def _clicked(self, it, col):
        p = it.data(0, Qt.UserRole)
        if p is not None and p >= 0:
            self.pageActivated.emit(p)

    def _menu(self, pos):
        m = QMenu(self)
        m.addAction(tr("bm.add"), lambda: self.action.emit("add", -1))
        it = self.itemAt(pos)
        if it is not None:
            idx = it.data(0, Qt.UserRole + 1)
            m.addAction(tr("bm.rename"), lambda: self.action.emit("rename", idx))
            m.addAction(tr("bm.delete"), lambda: self.action.emit("delete", idx))
        m.exec(self.mapToGlobal(pos))


class SearchPanel(QWidget):
    hitsReady = Signal(list)
    gotoHit = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tab = None
        self.hits = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.btn = QPushButton()
        row.addWidget(self.edit)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.info = QLabel("")
        lay.addWidget(self.info)
        self.list = QListWidget()
        lay.addWidget(self.list)
        self.btn.clicked.connect(self.start)
        self.edit.returnPressed.connect(self.start)
        self.list.currentRowChanged.connect(self._row)
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._tick)
        self._next = 0
        self._term = ""
        self.retranslate()

    def retranslate(self):
        self.btn.setText(tr("search.go"))
        self.edit.setPlaceholderText(tr("search.hint"))

    def set_tab(self, tab):
        self._timer.stop()
        self.tab = tab
        self.hits = []
        self.list.clear()
        self.info.setText("")
        self.hitsReady.emit([])

    def focus_search(self):
        self.edit.setFocus()
        self.edit.selectAll()

    def start(self):
        term = self.edit.text().strip()
        if not term or self.tab is None:
            return
        self._term = term
        self.hits = []
        self.list.clear()
        self._next = 0
        self._timer.start()

    def _tick(self):
        if self.tab is None:
            self._timer.stop()
            return
        doc = self.tab.doc
        for _ in range(4):
            if self._next >= len(doc) or len(self.hits) >= 3000:
                self._timer.stop()
                self.info.setText(tr("search.found", len(self.hits)))
                self.hitsReady.emit(list(self.hits))
                if self.hits and self.list.currentRow() < 0:
                    self.list.setCurrentRow(0)
                return
            i = self._next
            self._next += 1
            page = doc[i]
            try:
                rects = page.search_for(self._term)
            except Exception:
                rects = []
            for r in rects:
                try:
                    snip = " ".join(page.get_textbox(fitz.Rect(r.x0 - 70, r.y0 - 2, r.x1 + 90, r.y1 + 2)).split())
                except Exception:
                    snip = ""
                self.hits.append((i, ops.to_disp(page, r)))
                self.list.addItem("%d  |  %s" % (i + 1, snip[:80]))
        self.info.setText(tr("search.progress", self._next, len(doc)))

    def _row(self, row):
        if row >= 0:
            self.gotoHit.emit(row)

    def step(self, d):
        if not self.hits:
            return
        r = (self.list.currentRow() + d) % len(self.hits)
        self.list.setCurrentRow(r)


class AnnotPanel(QWidget):
    pageActivated = Signal(int)
    deleteRequested = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tab = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.btn = QPushButton()
        self.list = QListWidget()
        lay.addWidget(self.btn)
        lay.addWidget(self.list)
        self.btn.clicked.connect(self.refresh)
        self.list.itemClicked.connect(lambda it: self.pageActivated.emit(it.data(Qt.UserRole)[0]))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.retranslate()

    def retranslate(self):
        self.btn.setText(tr("annot.refresh"))

    def set_tab(self, tab):
        self.tab = tab
        self.list.clear()
        if tab is not None and len(tab.doc) <= 150:
            self.refresh()

    def refresh(self):
        self.list.clear()
        if self.tab is None:
            return
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for i, page in enumerate(self.tab.doc):
                for a in page.annots():
                    t = a.type[1]
                    if t in ("Widget", "Popup", "Link"):
                        continue
                    txt = (a.info.get("content") or "").replace("\n", " ")[:60]
                    it = QListWidgetItem("%d  |  %s  %s" % (i + 1, t, txt))
                    it.setData(Qt.UserRole, (i, a.xref))
                    self.list.addItem(it)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it:
            m = QMenu(self)
            i, xref = it.data(Qt.UserRole)
            m.addAction(tr("annot.delete"), lambda: self.deleteRequested.emit(i, xref))
            m.exec(self.list.mapToGlobal(pos))
