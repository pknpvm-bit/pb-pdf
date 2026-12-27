"""ID card sheet, passport photos, comment export, AI study helper."""
import docx
import pymupdf as fitz
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QPlainTextEdit, QDialog, QVBoxLayout, QPushButton
from . import gemini
from .strings import STR
from .tasks import run_task

STR["x.id"] = ("ID card print", "ID কার্ড প্রিন্ট")
STR["x.photo"] = ("Passport photo sheet", "পাসপোর্ট ফটো শিট")
STR["x.notes"] = ("Export comments", "নোট/হাইলাইটের তালিকা")
STR["x.study"] = ("AI study helper", "AI পড়াশোনা সহায়ক")

MM = 72 / 25.4
IMG = "Image / PDF (*.jpg *.jpeg *.png *.pdf)"


def picture(path):
    """First page of an image or PDF as an upright pixmap."""
    with fitz.open(path) as d:
        return d[0].get_pixmap(dpi=300 if d.is_pdf else 72 * 300 // 96, alpha=False)


def id_sheet(front, back):
    out = fitz.open()
    page = out.new_page(width=595, height=842)
    w, h = 85.6 * MM, 54 * MM
    for i, path in enumerate((front, back)):
        x = (595 - 2 * w - 20) / 2 + i * (w + 20)
        rect = fitz.Rect(x, 60, x + w, 60 + h)
        page.insert_image(rect, pixmap=picture(path))
        page.draw_rect(rect, width=0.3)
    return out.tobytes(garbage=3, deflate=True)


def photo_sheet(path, count):
    pix = picture(path)
    w, h = 35 * MM, 45 * MM
    with fitz.open() as tmp:  # centre-crop to 35:45
        s = min(pix.width / 35, pix.height / 45)
        cw, ch = 35 * s, 45 * s
        x, y = (pix.width - cw) / 2, (pix.height - ch) / 2
        p = tmp.new_page(width=cw, height=ch)
        p.insert_image(fitz.Rect(-x, -y, pix.width - x, pix.height - y), pixmap=pix)
        crop = p.get_pixmap(alpha=False)
    out = fitz.open()
    for i in range(count):
        if i % 30 == 0:
            page = out.new_page(width=595, height=842)
        r, c = divmod(i % 30, 5)
        x, y = 25 + c * (w + 11), 30 + r * (h + 8)
        rect = fitz.Rect(x, y, x + w, y + h)
        page.insert_image(rect, pixmap=crop)
        page.draw_rect(rect, width=0.3)
    return out.tobytes(garbage=3, deflate=True)


def comment_rows(doc):
    rows = []
    for page in doc:
        for a in page.annots():
            kind = a.type[1]
            text = a.info.get("content", "").strip()
            if kind in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
                marked = page.get_textbox(a.rect).strip()
                text = " | ".join(t for t in (marked, text) if t)
            if text:
                rows.append((page.number + 1, kind, text))
    return rows


TASKS = {
    "প্রশ্নপত্র ও উত্তর": "Make MCQs and short questions with an answer key.",
    "ছোট নোট": "Make short revision notes.",
    "সহজ করে বোঝাও": "Explain the content in very simple words.",
    "চুক্তি/নোটিসের মূল কথা": "List key dates, amounts, duties and conditions, with page wording where unclear.",
    "Flashcard": "Make question-answer flashcards.",
}


class MoreMixin:
    def id_card(self):
        a, _ = QFileDialog.getOpenFileName(self, "সামনের দিক", "", IMG)
        b = a and QFileDialog.getOpenFileName(self, "পিছনের দিক", "", IMG)[0]
        if b:
            self._safe(lambda: self.open_path(None, data=id_sheet(a, b), title="ID-card.pdf", modified=True))

    def passport(self):
        a, _ = QFileDialog.getOpenFileName(self, "ছবি", "", IMG)
        if not a:
            return
        n, ok = QInputDialog.getInt(self, "PB PDF", "কয়টা ফটো?", 8, 1, 120)
        if ok:
            self._safe(lambda: self.open_path(None, data=photo_sheet(a, n), title="photos.pdf", modified=True))

    def export_comments(self):
        t = self._tab()
        if not t:
            return
        rows = comment_rows(t.doc)
        if not rows:
            QMessageBox.information(self, "PB PDF", "কোনো নোট বা হাইলাইট নেই।")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save", "comments.docx", "Word (*.docx)")
        if path:
            def save():
                d = docx.Document()
                for p, kind, text in rows:
                    d.add_paragraph(f"পাতা {p} ({kind}): {text}")
                d.save(path)
            self._safe(save)

    def study(self):
        t = self._tab()
        if not t:
            return
        text = "\n".join(p.get_text() for p in t.doc).strip()
        if not gemini.get_key() or not text:
            QMessageBox.information(self, "PB PDF", "আগে AI সেটিংসে key দিন। স্ক্যান করা PDF হলে আগে OCR করুন।")
            return
        kind, ok = QInputDialog.getItem(self, "PB PDF", "কী বানাবো?", list(TASKS), 0, False)
        if not ok:
            return
        limit = 60000
        note = f"\nপ্রথম {limit} অক্ষরই পাঠানো হবে।" if len(text) > limit else ""
        if QMessageBox.question(self, "PB PDF", "এই PDF-এর লেখা Google-এ যাবে। পাঠাবো?" + note) != QMessageBox.Yes:
            return
        prompt = f"{TASKS[kind]} Reply in the document's language.\n\n{text[:limit]}"
        run_task(self, "AI কাজ করছে…", lambda wk: gemini.generate([{"text": prompt}]), self.show_text)

    def show_text(self, result):
        d = QDialog(self)
        d.resize(600, 500)
        lay = QVBoxLayout(d)
        box = QPlainTextEdit(str(result))
        lay.addWidget(box)
        btn = QPushButton("Save .txt")
        lay.addWidget(btn)

        def save():
            path, _ = QFileDialog.getSaveFileName(d, "Save", "study.txt", "Text (*.txt)")
            if path:
                self._safe(lambda: open(path, "w", encoding="utf-8").write(box.toPlainText()))
        btn.clicked.connect(save)
        d.show()

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            QMessageBox.warning(self, "PB PDF", str(e))
