"""Dialogs: generic form builder, text boxes, signature manager, text viewer."""
import datetime
import os

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTextBrowser, QVBoxLayout,
                               QWidget)

from . import ops, textutil
from .i18n import tr
from .settings import sub_dir


def pick_color(parent, rgb):
    c = QColorDialog.getColor(QColor.fromRgbF(*rgb), parent, tr("pick.color"))
    if c.isValid():
        return (c.redF(), c.greenF(), c.blueF())
    return None


class ColorButton(QPushButton):
    def __init__(self, rgb=(0, 0, 0), parent=None):
        super().__init__(parent)
        self.rgb = tuple(rgb)
        self.setFixedWidth(60)
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        c = QColor.fromRgbF(*self.rgb)
        self.setStyleSheet("background:%s; border:1px solid #888; border-radius:4px; min-height:20px;" % c.name())

    def _pick(self):
        c = pick_color(self, self.rgb)
        if c:
            self.rgb = c
            self._paint()


class PathEdit(QWidget):
    def __init__(self, kind, flt="", default="", parent=None):
        super().__init__(parent)
        self.kind, self.flt = kind, flt
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(default)
        b = QPushButton("…")
        b.setFixedWidth(34)
        b.clicked.connect(self._browse)
        lay.addWidget(self.edit)
        lay.addWidget(b)

    def _browse(self):
        cur = self.edit.text()
        if self.kind == "dir":
            p = QFileDialog.getExistingDirectory(self, tr("pick.folder"), cur)
        elif self.kind == "file_save":
            p, _ = QFileDialog.getSaveFileName(self, tr("pick.file"), cur, self.flt)
        else:
            p, _ = QFileDialog.getOpenFileName(self, tr("pick.file"), cur, self.flt)
        if p:
            self.edit.setText(p)

    def text(self):
        return self.edit.text().strip()


def build_field(f):
    """Return (widget, getter, show_label)."""
    t, d = f["type"], f.get("default")
    if t in ("text", "range"):
        w = QLineEdit(str(d or ""))
        if f.get("hint"):
            w.setPlaceholderText(f["hint"])
        return w, w.text, True
    if t == "password":
        w = QLineEdit(str(d or ""))
        w.setEchoMode(QLineEdit.Password)
        return w, w.text, True
    if t == "multiline":
        w = QPlainTextEdit(str(d or ""))
        w.setMaximumHeight(90)
        return w, w.toPlainText, True
    if t == "int":
        w = QSpinBox()
        w.setRange(f.get("min", 0), f.get("max", 100000))
        w.setValue(int(d if d is not None else f.get("min", 0)))
        return w, w.value, True
    if t == "float":
        w = QDoubleSpinBox()
        w.setRange(f.get("min", 0), f.get("max", 100000))
        w.setDecimals(f.get("dec", 1))
        w.setValue(float(d if d is not None else 0))
        return w, w.value, True
    if t == "combo":
        w = QComboBox()
        for label, val in f["options"]:
            w.addItem(label, val)
        if d is not None:
            i = w.findData(d)
            if i >= 0:
                w.setCurrentIndex(i)
        return w, w.currentData, True
    if t == "check":
        w = QCheckBox(f.get("label", ""))
        w.setChecked(bool(d))
        return w, w.isChecked, False
    if t == "color":
        w = ColorButton(d or (0, 0, 0))
        return w, (lambda: w.rgb), True
    if t in ("file_open", "file_save", "dir"):
        w = PathEdit(t, f.get("filter", ""), d or "")
        return w, w.text, True
    raise ValueError(t)


class FormDialog(QDialog):
    def __init__(self, parent, title, fields, note=None, ok_text=None, validate=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.validate = validate
        lay = QVBoxLayout(self)
        if note:
            lb = QLabel(note)
            lb.setWordWrap(True)
            lay.addWidget(lb)
        form = QFormLayout()
        self._get = {}
        self._widgets = {}
        for f in fields:
            w, getter, show = build_field(f)
            self._get[f["key"]] = getter
            self._widgets[f["key"]] = w
            if show:
                form.addRow(f.get("label", ""), w)
            else:
                form.addRow(w)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(ok_text or tr("ok"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        return {k: g() for k, g in self._get.items()}

    def widget(self, key):
        return self._widgets[key]

    def _ok(self):
        if self.validate:
            msg = self.validate(self.values())
            if msg:
                QMessageBox.warning(self, "PB PDF", msg)
                return
        self.accept()


def ask(parent, title, fields, **kw):
    dlg = FormDialog(parent, title, fields, **kw)
    return dlg.values() if dlg.exec() else None


class FileListDialog(QDialog):
    """Ordered list of files (merge PDFs / images to PDF) with extra form fields."""

    def __init__(self, parent, title, flt, extra=None, initial=None, note=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(520, 420)
        self.flt = flt
        lay = QVBoxLayout(self)
        if note:
            lb = QLabel(note)
            lb.setWordWrap(True)
            lay.addWidget(lb)
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.InternalMove)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        row.addWidget(self.list, 1)
        col = QVBoxLayout()
        for key, fn in (("fl.add", self._add), ("fl.remove", self._remove), ("fl.up", lambda: self._move(-1)),
                        ("fl.down", lambda: self._move(1)), ("fl.sort", self._sort)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col)
        lay.addLayout(row)
        self._get = {}
        form = QFormLayout()
        for f in extra or []:
            w, g, show = build_field(f)
            self._get[f["key"]] = g
            form.addRow(f.get("label", ""), w) if show else form.addRow(w)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("ok"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for p in initial or []:
            self.list.addItem(p)

    def _add(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("pick.file"), "", self.flt)
        for f in files:
            self.list.addItem(f)

    def _remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def _move(self, d):
        rows = sorted(self.list.row(i) for i in self.list.selectedItems())
        if not rows:
            return
        if d > 0:
            rows = rows[::-1]
        for r in rows:
            nr = r + d
            if 0 <= nr < self.list.count():
                it = self.list.takeItem(r)
                self.list.insertItem(nr, it)
                it.setSelected(True)

    def _sort(self):
        self.list.sortItems()

    def _ok(self):
        if self.list.count() == 0:
            QMessageBox.warning(self, "PB PDF", tr("msg.no_files"))
            return
        self.accept()

    def files(self):
        return [self.list.item(i).text() for i in range(self.list.count())]

    def values(self):
        return {k: g() for k, g in self._get.items()}


def _rgb255(c):
    return (c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255


class TextBoxDialog(QDialog):
    def __init__(self, parent, size=14, color=(0, 0, 0)):
        super().__init__(parent)
        self.setWindowTitle(tr("tool.text"))
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit()
        self.edit.setMinimumHeight(110)
        self.edit.setPlaceholderText(tr("textbox.hint"))
        lay.addWidget(self.edit)
        form = QFormLayout()
        self.size = QDoubleSpinBox()
        self.size.setRange(5, 120)
        self.size.setValue(size)
        self.color = ColorButton(color)
        self.bold = QCheckBox(tr("f.bold"))
        self.fill = QCheckBox(tr("f.bg_yellow"))
        self.border = QCheckBox(tr("f.border"))
        form.addRow(tr("f.font_size"), self.size)
        form.addRow(tr("f.color"), self.color)
        form.addRow(self.bold)
        form.addRow(self.fill)
        form.addRow(self.border)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("ok"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def result_values(self):
        return (self.edit.toPlainText().rstrip(), float(self.size.value()), self.color.rgb,
                self.bold.isChecked(), (1, 1, 0.8) if self.fill.isChecked() else None,
                self.border.isChecked())


class EditTextDialog(QDialog):
    """Edit one text block: text, size, colour, style, alignment."""

    def __init__(self, parent, info):
        super().__init__(parent)
        self.setWindowTitle(tr("tool.edit_text"))
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        note = QLabel(tr("edit.note"))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.edit = QPlainTextEdit(info["text"])
        self.edit.setMinimumHeight(140)
        lay.addWidget(self.edit)
        form = QFormLayout()
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 200)
        self.size.setValue(round(info["size"], 1))
        self.color = ColorButton(_rgb255(info["color"]))
        fl = info["flags"]
        nm = info["font"].lower()
        self.bold = QCheckBox(tr("f.bold"))
        self.bold.setChecked(bool(fl & 16) or "bold" in nm)
        self.italic = QCheckBox(tr("f.italic"))
        self.italic.setChecked(bool(fl & 2) or "italic" in nm or "oblique" in nm)
        self.family = QComboBox()
        for label, v in ((tr("font.sans"), "sans"), (tr("font.serif"), "serif"), (tr("font.mono"), "mono")):
            self.family.addItem(label, v)
        fam = "mono" if (fl & 8 or "cour" in nm or "mono" in nm) else ("serif" if (fl & 4 or "times" in nm) and "sans" not in nm else "sans")
        self.family.setCurrentIndex(self.family.findData(fam))
        self.align = QComboBox()
        for label, v in ((tr("al.left"), 0), (tr("al.center"), 1), (tr("al.right"), 2), (tr("al.justify"), 3)):
            self.align.addItem(label, v)
        form.addRow(tr("f.font_size"), self.size)
        form.addRow(tr("f.color"), self.color)
        form.addRow(tr("f.font"), self.family)
        form.addRow(self.bold)
        form.addRow(self.italic)
        form.addRow(tr("f.align"), self.align)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("ok"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def result_values(self):
        return dict(text=self.edit.toPlainText().rstrip(), size=float(self.size.value()), color=self.color.rgb,
                    bold=self.bold.isChecked(), italic=self.italic.isChecked(),
                    family=self.family.currentData(), align=self.align.currentData())


class TextViewDialog(QDialog):
    """Show plain text or HTML; copy / save."""

    def __init__(self, parent, title, text="", html=None, save_name="output.txt"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        if html is not None:
            self.view = QTextBrowser()
            self.view.setHtml(html)
        else:
            self.view = QPlainTextEdit()
            self.view.setPlainText(text)
            self.view.setReadOnly(False)
        lay.addWidget(self.view)
        row = QHBoxLayout()
        b1 = QPushButton(tr("act.copy"))
        b2 = QPushButton(tr("act.save"))
        b3 = QPushButton(tr("close"))
        b1.clicked.connect(self._copy)
        b2.clicked.connect(lambda: self._save(save_name))
        b3.clicked.connect(self.accept)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        row.addWidget(b3)
        lay.addLayout(row)

    def _text(self):
        return self.view.toPlainText()

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self._text())

    def _save(self, name):
        p, _ = QFileDialog.getSaveFileName(self, tr("act.save"), name, "Text (*.txt)")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                f.write(self._text())


# ------------------------------------------------------------ signatures
class SigCanvas(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 200)
        self.strokes = []
        self.cur = None
        self.ink = QColor(10, 10, 60)
        self.setCursor(Qt.CrossCursor)

    def mousePressEvent(self, e):
        self.cur = [e.position()]
        self.strokes.append(self.cur)

    def mouseMoveEvent(self, e):
        if self.cur is not None:
            self.cur.append(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        self.cur = None

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            self.update()

    def clear(self):
        self.strokes = []
        self.update()

    def _path(self, st):
        p = QPainterPath()
        p.moveTo(st[0])
        if len(st) == 1:
            p.lineTo(st[0] + QPointF(0.1, 0.1))
        for a, b in zip(st, st[1:]):
            p.quadTo(a, (a + b) / 2)
        return p

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor(200, 200, 200), 1, Qt.DashLine))
        y = self.height() * 0.72
        p.drawLine(20, y, self.width() - 20, y)
        p.setPen(QPen(self.ink, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for st in self.strokes:
            p.drawPath(self._path(st))

    def to_png(self, path, scale=3):
        if not self.strokes:
            return False
        union = QRectF()
        paths = [self._path(s) for s in self.strokes]
        for pth in paths:
            union = union.united(pth.boundingRect())
        union = union.adjusted(-6, -6, 6, 6)
        img = QImage(int(union.width() * scale), int(union.height() * scale), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing)
        q.scale(scale, scale)
        q.translate(-union.topLeft())
        q.setPen(QPen(self.ink, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for pth in paths:
            q.drawPath(pth)
        q.end()
        return img.save(str(path), "PNG")


class SignatureDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("sig.draw"))
        lay = QVBoxLayout(self)
        lb = QLabel(tr("sig.draw.hint"))
        lb.setWordWrap(True)
        lay.addWidget(lb)
        self.canvas = SigCanvas()
        lay.addWidget(self.canvas)
        row = QHBoxLayout()
        self.color = QComboBox()
        for name, c in ((tr("c.black"), QColor(10, 10, 10)), (tr("c.blue"), QColor(10, 10, 140)),
                        (tr("c.darkblue"), QColor(10, 10, 60))):
            self.color.addItem(name, c)
        self.color.setCurrentIndex(2)
        self.color.currentIndexChanged.connect(self._ink)
        undo, clear = QPushButton(tr("act.undo")), QPushButton(tr("sig.clear"))
        undo.clicked.connect(self.canvas.undo)
        clear.clicked.connect(self.canvas.clear)
        row.addWidget(QLabel(tr("f.color")))
        row.addWidget(self.color)
        row.addWidget(undo)
        row.addWidget(clear)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("sig.save"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.path = None

    def _ink(self):
        self.canvas.ink = self.color.currentData()
        self.canvas.update()

    def _save(self):
        p = sub_dir("signatures") / ("sig_%s.png" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        if self.canvas.to_png(p):
            self.path = str(p)
            self.accept()


class SignatureManager(QDialog):
    def __init__(self, parent, current=None):
        super().__init__(parent)
        self.setWindowTitle(tr("sig.manager"))
        self.resize(560, 420)
        self.chosen = None
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(150, 70))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSpacing(8)
        self.list.itemDoubleClicked.connect(lambda *_: self._use())
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for key, fn in (("sig.draw", self._draw), ("sig.import", self._import), ("sig.delete", self._delete)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        use = QPushButton(tr("sig.use"))
        use.setDefault(True)
        use.clicked.connect(self._use)
        row.addWidget(use)
        lay.addLayout(row)
        self._load(current)

    def _load(self, current=None):
        self.list.clear()
        for f in sorted(sub_dir("signatures").glob("*.png")):
            pm = QPixmap(str(f))
            bg = QPixmap(pm.size())
            bg.fill(Qt.white)
            q = QPainter(bg)
            q.drawPixmap(0, 0, pm)
            q.end()
            it = QListWidgetItem(QIcon(bg), "")
            it.setData(Qt.UserRole, str(f))
            self.list.addItem(it)
            if current and str(f) == current:
                self.list.setCurrentItem(it)

    def _draw(self):
        d = SignatureDialog(self)
        if d.exec() and d.path:
            self._load(d.path)

    def _import(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("sig.import"), "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if not p:
            return
        out = sub_dir("signatures") / ("sig_%s.png" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            textutil.knock_out_white(p, out)
        except Exception as ex:
            QMessageBox.warning(self, "PB PDF", str(ex))
            return
        self._load(str(out))

    def _delete(self):
        it = self.list.currentItem()
        if it:
            try:
                os.remove(it.data(Qt.UserRole))
            except OSError:
                pass
            self._load()

    def _use(self):
        it = self.list.currentItem()
        if it:
            self.chosen = it.data(Qt.UserRole)
            self.accept()
