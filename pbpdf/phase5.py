"""Fillable form fields and AI summary of the changes between two PDFs."""
import difflib
import pymupdf as fitz
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from . import gemini
from .strings import STR
from .tasks import run_task

STR["x.field"] = ("Add form field", "ফর্মের ঘর জোড়ো")
STR["x.diff"] = ("AI compare summary", "AI দিয়ে দুই PDF-এর তফাত")


def add_field(page, label, checkbox):
    """Put a field just right of the first occurrence of label (unrotated page)."""
    hits = page.search_for(label)
    if not hits:
        return False
    r = hits[0]
    w = fitz.Widget()
    w.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX if checkbox else fitz.PDF_WIDGET_TYPE_TEXT
    w.field_name = f"field_{page.number + 1}_{int(r.x1)}_{int(r.y0)}"
    width = r.height if checkbox else min(200, page.cropbox.width - r.x1 - 10)
    if width < 8:
        return False
    w.rect = fitz.Rect(r.x1 + 6, r.y0, r.x1 + 6 + width, r.y1)
    w.border_color, w.border_width = (0.4, 0.4, 0.4), 0.8
    page.add_widget(w)
    return True


def changes(a, b):
    lines = []
    for path in (a, b):
        with fitz.open(path) as d:
            lines.append([x.strip() for p in d for x in p.get_text().splitlines() if x.strip()])
    return "\n".join(difflib.unified_diff(*lines, "old", "new", n=2, lineterm=""))


class Phase5Mixin:
    def form_field(self):
        t = self._tab()
        if not t:
            return
        n, ok = QInputDialog.getInt(self, "PB PDF", "কোন পাতায়?", 1, 1, len(t.doc))
        if not ok:
            return
        label, ok = QInputDialog.getText(self, "PB PDF", "কোন লেখার ডানদিকে ঘর বসবে? (যেমন Name:)")
        if not ok or not label.strip():
            return
        kind, ok = QInputDialog.getItem(self, "PB PDF", "ঘরের ধরন", ["লেখার ঘর", "টিক বক্স"], 0, False)
        if not ok:
            return
        if not t.doc[n - 1].search_for(label):
            QMessageBox.warning(self, "PB PDF", "লেখাটি পাওয়া যায়নি।")
            return
        self.mutate(t, lambda d: add_field(d[n - 1], label, kind == "টিক বক্স"))

    def diff_summary(self):
        if not gemini.get_key():
            QMessageBox.information(self, "PB PDF", "আগে AI সেটিংসে key দিন।")
            return
        a, _ = QFileDialog.getOpenFileName(self, "পুরোনো PDF", "", "PDF (*.pdf)")
        b = a and QFileDialog.getOpenFileName(self, "নতুন PDF", "", "PDF (*.pdf)")[0]
        if not b:
            return
        try:
            diff = changes(a, b)
        except Exception as e:
            QMessageBox.warning(self, "PB PDF", str(e))
            return
        if not diff:
            QMessageBox.information(self, "PB PDF", "লেখায় কোনো তফাত নেই (ছবি/স্ক্যান তুলনা হয় না)।")
            return
        note = " প্রথম অংশটুকুই যাবে।" if len(diff) > 60000 else ""
        if QMessageBox.question(self, "PB PDF", "পরিবর্তিত লেখা Google-এ যাবে। পাঠাবো?" + note) != QMessageBox.Yes:
            return
        prompt = "Summarise the changes in this diff in Bengali; list changed dates and amounts.\n" + diff[:60000]
        run_task(self, "AI কাজ করছে…", lambda wk: gemini.generate([{"text": prompt}]), self.show_text)
