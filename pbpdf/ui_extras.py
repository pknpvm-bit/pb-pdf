"""v1.2 UI pieces: page picker, search in many PDFs, translate popup, favourites panel."""
import json
import os

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMenu, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import extras, ops, translate
from .dialogs import PathEdit
from .i18n import tr
from .settings import settings
from .tasks import Worker


# ------------------------------------------------------------ page picker
def compact(pages):
    """[0,1,2,6,9] -> '1-3,7,10'"""
    out, p = [], sorted(set(pages))
    i = 0
    while i < len(p):
        j = i
        while j + 1 < len(p) and p[j + 1] == p[j] + 1:
            j += 1
        out.append("%d" % (p[i] + 1) if i == j else "%d-%d" % (p[i] + 1, p[j] + 1))
        i = j + 1
    return ",".join(out)


class PagePickDialog(QDialog):
    def __init__(self, parent, tab):
        super().__init__(parent)
        self.tab = tab
        self.n = len(tab.doc)
        self._sync = False
        self.setWindowTitle(tr("pg.pick"))
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        lb = QLabel(tr("pick.hint", self.n))
        lb.setWordWrap(True)
        lay.addWidget(lb)
        row = QHBoxLayout()
        self.spec = QLineEdit()
        self.spec.setPlaceholderText("1-3,7,10")
        self.spec.textChanged.connect(self._typed)
        row.addWidget(self.spec, 1)
        for key, fn in (("pick.all", lambda: self._set(range(self.n))),
                        ("pick.odd", lambda: self._set(range(0, self.n, 2))),
                        ("pick.even", lambda: self._set(range(1, self.n, 2))),
                        ("pick.clear", lambda: self._set([]))):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setSelectionMode(QAbstractItemView.MultiSelection)
        self.list.setIconSize(QSize(92, 128))
        self.list.setSpacing(6)
        self.list.setUniformItemSizes(True)
        lay.addWidget(self.list, 1)
        self.info = QLabel("")
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("pick.make"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for i in range(self.n):
            r = tab.doc[i].rect
            pm = QPixmap(92, max(40, min(150, int(92 * r.height / max(1, r.width)))))
            pm.fill(Qt.white)
            it = QListWidgetItem(QIcon(pm), str(i + 1))
            it.setTextAlignment(Qt.AlignHCenter)
            self.list.addItem(it)
        self.list.itemSelectionChanged.connect(self._clicked)
        self._queue = list(range(self.n))
        self._timer = QTimer(self)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._render)
        self._timer.start()
        self._order = []

    def _render(self):
        if not self._queue:
            self._timer.stop()
            return
        for _ in range(4):
            if not self._queue:
                break
            i = self._queue.pop(0)
            page = self.tab.doc[i]
            s = 92.0 / max(1.0, page.rect.width)
            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                self.list.item(i).setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass

    def _set(self, pages):
        pages = list(pages)
        self._sync = True
        self.list.clearSelection()
        for p in pages:
            self.list.item(p).setSelected(True)
        self.spec.setText(compact(pages))
        self._order = sorted(set(pages))
        self._sync = False
        self._count()

    def _clicked(self):
        if self._sync:
            return
        sel = sorted(self.list.row(i) for i in self.list.selectedItems())
        self._sync = True
        self.spec.setText(compact(sel))
        self._sync = False
        self._order = sel
        self._count()

    def _typed(self, text):
        if self._sync:
            return
        try:
            pages = ops.parse_ranges(text, self.n) if text.strip() else []
        except ValueError:
            self.info.setText(tr("msg.bad_range", self.n))
            return
        self._sync = True
        self.list.clearSelection()
        for p in pages:
            self.list.item(p).setSelected(True)
        self._sync = False
        self._order = pages
        self._count()

    def _count(self):
        self.info.setText(tr("pick.count", len(set(self._order))))

    def _ok(self):
        if self._order:
            self.accept()

    def pages(self):
        return list(self._order)


# ------------------------------------------------------- search many PDFs
class _SearchThread(QThread):
    found = Signal(str, int, str)
    progress = Signal(int, int, str)

    def __init__(self, files, term):
        super().__init__()
        self.files, self.term = files, term
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        total = 0
        for k, f in enumerate(self.files):
            if self._stop or total > 4000:
                break
            self.progress.emit(k, len(self.files), os.path.basename(f))
            try:
                for page, snip in extras.search_file(f, self.term):
                    self.found.emit(f, page, snip)
                    total += 1
            except Exception:
                continue
        self.progress.emit(len(self.files), len(self.files), "")


class MultiSearchDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle(tr("tl.multisearch"))
        self.resize(860, 560)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        lay = QVBoxLayout(self)
        note = QLabel(tr("ms.note"))
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        self.folder = PathEdit("dir", "", settings().get("ms_folder", ""))
        row.addWidget(QLabel(tr("f.folder")))
        row.addWidget(self.folder, 1)
        self.rec = QCheckBox(tr("ms.sub"))
        self.rec.setChecked(True)
        row.addWidget(self.rec)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText(tr("search.hint"))
        self.q.returnPressed.connect(self.start)
        self.go = QPushButton(tr("search.go"))
        self.go.clicked.connect(self.start)
        self.stop = QPushButton(tr("ms.stop"))
        self.stop.clicked.connect(self._stop)
        self.stop.setEnabled(False)
        row2.addWidget(self.q, 1)
        row2.addWidget(self.go)
        row2.addWidget(self.stop)
        lay.addLayout(row2)
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("ms.file"), tr("f.page"), tr("ms.text")])
        self.tree.setColumnWidth(0, 330)
        self.tree.setColumnWidth(1, 60)
        self.tree.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.tree, 1)
        self.th = None
        self.count = 0
        self.nodes = {}

    def start(self):
        term = self.q.text().strip()
        folder = self.folder.text()
        if not term or not os.path.isdir(folder):
            return
        settings().set("ms_folder", folder)
        files = extras.list_pdfs(folder, self.rec.isChecked())
        self.tree.clear()
        self.nodes, self.count = {}, 0
        self.th = _SearchThread(files, term)
        self.th.found.connect(self._found)
        self.th.progress.connect(self._prog)
        self.th.finished.connect(lambda: (self.go.setEnabled(True), self.stop.setEnabled(False)))
        self.go.setEnabled(False)
        self.stop.setEnabled(True)
        self.th.start()

    def _stop(self):
        if self.th:
            self.th.stop()

    def _found(self, f, page, snip):
        node = self.nodes.get(f)
        if node is None:
            node = QTreeWidgetItem([f, "", ""])
            node.setData(0, Qt.UserRole, (f, 1))
            self.tree.addTopLevelItem(node)
            self.nodes[f] = node
        ch = QTreeWidgetItem(["", str(page), snip])
        ch.setData(0, Qt.UserRole, (f, page))
        node.addChild(ch)
        node.setText(1, str(node.childCount()))
        node.setExpanded(True)
        self.count += 1

    def _prog(self, k, n, name):
        if k >= n:
            self.status.setText(tr("ms.done", self.count, len(self.nodes), n))
        else:
            self.status.setText(tr("ms.progress", k + 1, n, name))

    def _open(self, item, col):
        f, page = item.data(0, Qt.UserRole)
        tab = self.main.open_path(f)
        if tab is not None:
            QTimer.singleShot(150, lambda: tab.view.go_to_page(page - 1))

    def closeEvent(self, e):
        self._stop()
        if self.th:
            self.th.wait(2000)
        super().closeEvent(e)


# -------------------------------------------------------- translate popup
class TranslateDialog(QDialog):
    def __init__(self, parent, text, target=None):
        super().__init__(parent)
        self.setWindowTitle(tr("tl.translate_sel"))
        self.resize(560, 460)
        self.text = text
        lay = QVBoxLayout(self)
        src = QPlainTextEdit(text)
        src.setReadOnly(True)
        src.setMaximumHeight(130)
        lay.addWidget(src)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("tr.to")))
        self.lang = QComboBox()
        for label, code in translate.LANG_OPTIONS:
            self.lang.addItem(label, code)
        has_bn = any("\u0980" <= c <= "\u09ff" for c in text)
        want = target or settings().get("translate_target", "en" if has_bn else "bn")
        if has_bn and want == "bn":
            want = "en"
        self.lang.setCurrentIndex(max(0, self.lang.findData(want)))
        self.lang.currentIndexChanged.connect(self.run)
        row.addWidget(self.lang, 1)
        lay.addLayout(row)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        lay.addWidget(self.out, 1)
        self.status = QLabel("")
        lay.addWidget(self.status)
        row2 = QHBoxLayout()
        b1 = QPushButton(tr("act.copy"))
        b1.clicked.connect(self._copy)
        b2 = QPushButton(tr("close"))
        b2.clicked.connect(self.accept)
        row2.addWidget(b1)
        row2.addStretch(1)
        row2.addWidget(b2)
        lay.addLayout(row2)
        self.w = None
        QTimer.singleShot(50, self.run)

    def run(self):
        code = self.lang.currentData()
        settings().set("translate_target", code)
        self.status.setText(tr("tr.working"))
        self.out.clear()
        w = Worker(lambda wk: translate.translate_text(self.text, code, "auto"), self)
        w.done.connect(lambda r, w=w: (self.out.setPlainText(r), self.status.setText("")) if w is self.w else None)
        w.failed.connect(lambda m, w=w: self.status.setText(tr("tr.failed")) if w is self.w else None)
        self.w = w
        w.start()

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.out.toPlainText())


# ------------------------------------------------------------- favourites
class FavoritesPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()
        self.b_file = QPushButton()
        self.b_dir = QPushButton()
        self.b_file.clicked.connect(self.add_current)
        self.b_dir.clicked.connect(self.add_folder)
        row.addWidget(self.b_file)
        row.addWidget(self.b_dir)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemDoubleClicked.connect(self._open)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self.retranslate()

    def retranslate(self):
        self.b_file.setText(tr("fav.add_file"))
        self.b_dir.setText(tr("fav.add_folder"))
        self.reload()

    def _load(self):
        try:
            d = json.loads(settings().get("favorites", "{}"))
        except Exception:
            d = {}
        return {"files": d.get("files", []), "folders": d.get("folders", [])}

    def _save(self, d):
        settings().set("favorites", json.dumps(d))

    def reload(self):
        d = self._load()
        self.tree.clear()
        top_f = QTreeWidgetItem([tr("fav.files")])
        top_d = QTreeWidgetItem([tr("fav.folders")])
        self.tree.addTopLevelItem(top_f)
        self.tree.addTopLevelItem(top_d)
        for p in d["files"]:
            it = QTreeWidgetItem([os.path.basename(p)])
            it.setToolTip(0, p)
            it.setData(0, Qt.UserRole, ("file", p))
            top_f.addChild(it)
        for p in d["folders"]:
            it = QTreeWidgetItem([os.path.basename(p.rstrip("/\\")) or p])
            it.setToolTip(0, p)
            it.setData(0, Qt.UserRole, ("folder", p))
            it.addChild(QTreeWidgetItem(["…"]))
            top_d.addChild(it)
        top_f.setExpanded(True)
        top_d.setExpanded(True)

    def _expand(self, item):
        data = item.data(0, Qt.UserRole)
        if data and data[0] == "folder" and item.childCount() == 1 and item.child(0).data(0, Qt.UserRole) is None:
            item.takeChildren()
            try:
                for f in extras.list_pdfs(data[1], False):
                    ch = QTreeWidgetItem([os.path.basename(f)])
                    ch.setData(0, Qt.UserRole, ("file", f))
                    ch.setToolTip(0, f)
                    item.addChild(ch)
            except OSError:
                pass

    def _open(self, item, col):
        data = item.data(0, Qt.UserRole)
        if data and data[0] == "file":
            self.main.open_path(data[1])

    def add_current(self):
        t = self.main.cur()
        if t and t.path:
            d = self._load()
            if t.path not in d["files"]:
                d["files"].append(t.path)
                self._save(d)
                self.reload()

    def add_folder(self):
        p = self.main.pick_dir()
        if p:
            d = self._load()
            if p not in d["folders"]:
                d["folders"].append(p)
                self._save(d)
                self.reload()

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            return
        m = QMenu(self)
        m.addAction(tr("fav.remove"), lambda: self._remove(data))
        m.exec(self.tree.mapToGlobal(pos))

    def _remove(self, data):
        d = self._load()
        key = "files" if data[0] == "file" else "folders"
        if data[1] in d[key]:
            d[key].remove(data[1])
            self._save(d)
            self.reload()
