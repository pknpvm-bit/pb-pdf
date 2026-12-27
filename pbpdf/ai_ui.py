"""Dialogs for the Gemini AI features."""
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTextBrowser,
                               QVBoxLayout)

from .secret import load_key, save_key
from . import gemini, ocr
from .i18n import tr
from .settings import settings
from .tasks import Worker


def error_text(msg):
    m = str(msg)
    low = m.lower()
    if "no key" in low:
        return tr("ai.err.nokey")
    if "network" in low or "timed out" in low or "urlopen" in low:
        return tr("ai.err.network")
    if m.startswith("429") or "quota" in low or "rate" in low:
        return tr("ai.err.limit") + "\n" + m[:160]
    if m.startswith(("400", "401", "403")) or "api key" in low:
        return tr("ai.err.key") + "\n" + m[:160]
    if "blocked" in low:
        return tr("ai.err.blocked")
    return m[:300]


def write_text_docx(text, path):
    from docx import Document
    from docx.shared import Pt
    from .convert import _docx_font
    doc = Document()
    for line in text.split("\n"):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        r = p.add_run(line)
        _docx_font(r, line, "Nirmala UI", 12, False, False, (0, 0, 0))
    doc.save(path)


class AiSettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("ai.settings"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        note = QLabel(tr("ai.privacy"))
        note.setWordWrap(True)
        lay.addWidget(note)
        form = QFormLayout()
        self.key = QLineEdit(load_key())
        self.key.setEchoMode(QLineEdit.Password)
        self.model = QLineEdit(settings().get("gemini_model", ""))
        self.model.setPlaceholderText(tr("ai.model_auto"))
        self.engine = QCheckBox(tr("ai.use_for_translate"))
        self.engine.setChecked(settings().get("translate_engine", "google") == "gemini")
        form.addRow(tr("ai.key"), self.key)
        form.addRow(tr("ai.model"), self.model)
        form.addRow(self.engine)
        lay.addLayout(form)
        link = QLabel('<a href="https://aistudio.google.com/apikey">aistudio.google.com/apikey</a>')
        link.setOpenExternalLinks(True)
        lay.addWidget(link)
        row = QHBoxLayout()
        self.test = QPushButton(tr("ai.check"))
        self.test.clicked.connect(self._check)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.test)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText(tr("act.save"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.w = None

    def _check(self):
        key = self.key.text().strip()
        if not key:
            self.status.setText(tr("ai.err.nokey"))
            return
        self.status.setText(tr("tr.working"))
        settings().set("gemini_model_auto", "")
        w = Worker(lambda wk: gemini.list_models(key), self)
        w.done.connect(lambda names: self.status.setText(tr("ai.ok", len(names))))
        w.failed.connect(lambda m: self.status.setText(error_text(m)))
        self.w = w
        w.start()

    def _save(self):
        save_key(self.key.text().strip())
        settings().set("gemini_model", self.model.text().strip())
        settings().set("gemini_model_auto", "")
        settings().set("translate_engine", "gemini" if self.engine.isChecked() else "google")
        self.accept()


class AiResultDialog(QDialog):
    def __init__(self, parent, title, text, save_name="ai.txt"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        note = QLabel(tr("ai.check_note"))
        note.setStyleSheet("color: gray;")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.view = QPlainTextEdit(text)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        for key, fn in (("act.copy", self._copy), ("ai.save_txt", self._save_txt), ("ai.save_word", self._save_word)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        c = QPushButton(tr("close"))
        c.clicked.connect(self.accept)
        row.addWidget(c)
        lay.addLayout(row)
        self.save_name = save_name

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.view.toPlainText())

    def _save_txt(self):
        p, _ = QFileDialog.getSaveFileName(self, tr("act.save"), self.save_name, "Text (*.txt)")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.view.toPlainText())

    def _save_word(self):
        p, _ = QFileDialog.getSaveFileName(self, tr("act.save"), os.path.splitext(self.save_name)[0] + ".docx",
                                           "Word (*.docx)")
        if p:
            try:
                write_text_docx(self.view.toPlainText(), p)
            except Exception as ex:
                QMessageBox.warning(self, "PB PDF", str(ex))


class AiTextDialog(QDialog):
    """Show the AI-corrected version of a piece of text."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle(tr("ai.fix"))
        self.resize(600, 480)
        lay = QVBoxLayout(self)
        src = QPlainTextEdit(text)
        src.setReadOnly(True)
        src.setMaximumHeight(140)
        lay.addWidget(src)
        self.out = QPlainTextEdit()
        lay.addWidget(self.out, 1)
        self.status = QLabel(tr("tr.working"))
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton(tr("act.copy"))
        b.clicked.connect(self._copy)
        c = QPushButton(tr("close"))
        c.clicked.connect(self.accept)
        row.addWidget(b)
        row.addStretch(1)
        row.addWidget(c)
        lay.addLayout(row)
        self.w = Worker(lambda wk: gemini.fix_text(text), self)
        self.w.done.connect(lambda r: (self.out.setPlainText(r), self.status.setText("")))
        self.w.failed.connect(lambda m: self.status.setText(error_text(m)))
        QTimer.singleShot(50, self.w.start)

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.out.toPlainText())


class AiChatDialog(QDialog):
    """Ask questions about the open PDF."""

    def __init__(self, main, tab):
        super().__init__(main)
        self.setWindowTitle(tr("ai.chat") + " — " + tab.title)
        self.resize(720, 600)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.history = []
        lay = QVBoxLayout(self)
        self.log = QTextBrowser()
        lay.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText(tr("ai.chat_hint"))
        self.q.returnPressed.connect(self.send)
        self.btn = QPushButton(tr("ai.send"))
        self.btn.clicked.connect(self.send)
        row.addWidget(self.q, 1)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.parts = self._context(tab)
        self.log.append("<i>%s</i>" % tr("ai.chat_ready", len(tab.doc)))
        self.w = None

    @staticmethod
    def _context(tab):
        doc = tab.doc
        texts, total = [], 0
        for i, pg in enumerate(doc):
            t = pg.get_text("text").strip()
            texts.append("--- Page %d ---\n%s" % (i + 1, t))
            total += len(t)
        if total > 300:
            return [{"text": "Document text:\n" + "\n".join(texts)[:150000]}]
        parts = [{"text": "This is a scanned document. Pages follow as images (page 1, 2, ...)."}]
        for i in range(min(12, len(doc))):
            pix = doc[i].get_pixmap(dpi=110, alpha=False)
            parts.append(gemini.image_part(pix.tobytes("jpg", jpg_quality=80)))
        return parts

    def send(self):
        q = self.q.text().strip()
        if not q or (self.w and self.w.isRunning()):
            return
        self.q.clear()
        self.log.append("<p><b>%s</b> %s</p>" % (tr("ai.you"), q.replace("<", "&lt;")))
        self.btn.setEnabled(False)
        hist = list(self.history)
        system = ("You answer questions about the user's document. Use only the document. If the answer is not in "
                  "it, say so. Reply in the language of the question and mention page numbers when helpful.")
        if not hist:
            parts = self.parts + [{"text": "Question: " + q}]
        else:
            parts = [{"text": q}]
        w = Worker(lambda wk: gemini.generate(parts, system=system, history=hist), self)
        w.done.connect(lambda ans: self._answer(q, parts, ans))
        w.failed.connect(lambda m: (self.log.append("<p style='color:#b00'>%s</p>" % error_text(m).replace("\n", "<br>")),
                                    self.btn.setEnabled(True)))
        self.w = w
        w.start()

    def _answer(self, q, parts, ans):
        self.history.append(("user", parts))
        self.history.append(("model", ans))
        self.log.append("<p><b>AI:</b> %s</p>" % ans.replace("<", "&lt;").replace("\n", "<br>"))
        self.btn.setEnabled(True)
        self.q.setFocus()
