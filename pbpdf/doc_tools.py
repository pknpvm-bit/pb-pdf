"""Auto bookmarks, add link, AI letter draft."""
from collections import Counter
import pymupdf as fitz
from PySide6.QtWidgets import QInputDialog, QMessageBox
from . import gemini
from .strings import STR
from .tasks import run_task

STR["x.toc"] = ("Auto bookmarks", "অটো সূচিপত্র")
STR["x.link"] = ("Add link to text", "লেখায় লিংক জোড়ো")
STR["x.draft"] = ("AI letter draft", "AI চিঠি / দরখাস্ত")


def headings(doc):
    """Lines clearly larger than the body text, as a PyMuPDF table of contents."""
    lines, sizes = [], Counter()
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                text = "".join(s["text"] for s in line["spans"]).strip()
                if text:
                    size = round(max(s["size"] for s in line["spans"]))
                    sizes[size] += len(text)
                    lines.append((size, text, page.number + 1))
    if not lines:
        return []
    body = sizes.most_common(1)[0][0]
    big = [x for x in lines if x[0] >= body * 1.2 and len(x[1]) < 100]
    top = max((x[0] for x in big), default=0)
    toc = []
    for size, text, page in big:
        toc.append([1 if size == top or not toc else 2, text, page])
    return toc


def add_links(page, word, target):
    hits = page.search_for(word)
    for rect in hits:
        if target.isdigit():
            page.insert_link({"kind": fitz.LINK_GOTO, "from": rect, "page": int(target) - 1})
        else:
            page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": target})
    return len(hits)


class DocToolsMixin:
    def auto_toc(self):
        t = self._tab()
        if not t:
            return
        toc = headings(t.doc)
        if not toc:
            QMessageBox.information(self, "PB PDF", "কোনো heading পাওয়া যায়নি।")
            return
        old = "আগের bookmark মুছে যাবে। " if t.doc.get_toc() else ""
        if QMessageBox.question(self, "PB PDF", f"{old}{len(toc)}টি bookmark বানাবো?") == QMessageBox.Yes:
            self.mutate(t, lambda d: d.set_toc(toc), pages=[])

    def add_link(self):
        t = self._tab()
        if not t:
            return
        n, ok = QInputDialog.getInt(self, "PB PDF", "কোন পাতায়?", 1, 1, len(t.doc))
        if not ok:
            return
        word, ok = QInputDialog.getText(self, "PB PDF", "কোন লেখায় লিংক হবে?")
        if not ok or not word.strip():
            return
        target, ok = QInputDialog.getText(self, "PB PDF", "Web ঠিকানা (https://…) বা পাতার নম্বর")
        target = target.strip()
        if not ok or not target:
            return
        valid = 1 <= int(target) <= len(t.doc) if target.isdecimal() else target.startswith(("https://", "http://"))
        if not valid or not t.doc[n - 1].search_for(word):
            QMessageBox.warning(self, "PB PDF", "লেখাটি পাওয়া যায়নি বা ঠিকানা ভুল।")
            return
        self.mutate(t, lambda d: add_links(d[n - 1], word, target))

    def draft_letter(self):
        if not gemini.get_key():
            QMessageBox.information(self, "PB PDF", "আগে AI সেটিংসে key দিন।")
            return
        ask, ok = QInputDialog.getMultiLineText(self, "PB PDF", "কী নিয়ে চিঠি? (Google-এ পাঠানো হবে)")
        if ok and ask.strip():
            prompt = "Draft a formal letter in the language of this request. Leave unknown details as [blanks].\n" + ask
            run_task(self, "AI লিখছে…", lambda wk: gemini.generate([{"text": prompt}]), self.show_text)
