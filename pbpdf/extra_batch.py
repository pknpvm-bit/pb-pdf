"""Background change, spot removal, border, batch resize, QR code, mail merge."""
import html
from pathlib import Path
import cv2
import numpy as np
import openpyxl
import pymupdf as fitz
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from .photo import flat, under_kb
from .strings import STR

STR["x.batch"] = ("Resize many photos", "অনেক ছবির সাইজ কমান")
STR["x.qr"] = ("Add QR code", "QR code বসান")
STR["x.merge_mail"] = ("Mail merge from Excel", "Excel থেকে অনেক চিঠি")
COLORS = {"সাদা": (255, 255, 255), "হালকা নীল": (235, 190, 110), "লাল": (40, 40, 200)}  # BGR


def change_background(img, pts, color):
    img = flat(img)
    (x1, y1), (x2, y2) = pts
    rect = (int(min(x1, x2)), int(min(y1, y2)), int(abs(x2 - x1)), int(abs(y2 - y1)))
    mask = np.zeros(img.shape[:2], np.uint8)
    cv2.grabCut(img, mask, rect, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_RECT)
    a = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1.0, 0.0).astype(np.float32)
    a = cv2.GaussianBlur(a, (5, 5), 0)[:, :, None]
    return (img * a + np.array(color) * (1 - a)).astype(np.uint8)


def remove_spots(img, pts):
    img = flat(img)
    mask = np.zeros(img.shape[:2], np.uint8)
    radius = max(5, min(img.shape[:2]) // 80)
    for x, y in pts:
        cv2.circle(mask, (int(x), int(y)), radius, 255, -1)
    return cv2.inpaint(img, mask, 5, cv2.INPAINT_TELEA)


def border(img):
    b = max(4, min(img.shape[:2]) // 40)
    return cv2.copyMakeBorder(flat(img), b, b, b, b, cv2.BORDER_CONSTANT, value=(255, 255, 255))


def qr_png(text):
    code = cv2.QRCodeEncoder_create().encode(text)
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    code = cv2.resize(code, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    return cv2.imencode(".png", code)[1].tobytes()


def mail_merge(xlsx, template):
    rows = openpyxl.load_workbook(xlsx, data_only=True, read_only=True).active.iter_rows(values_only=True)
    heads = [str(h or "").strip() for h in next(rows)]
    out = fitz.open()
    for row in rows:
        if all(v is None for v in row):
            continue
        text = template
        for h, v in zip(heads, row):
            if h:
                text = text.replace("{" + h + "}", "" if v is None else str(v))
        page = out.new_page(width=595, height=842)
        page.insert_htmlbox(fitz.Rect(60, 70, 535, 780),
                            f'<div style="font-size:13px;white-space:pre-wrap">{html.escape(text)}</div>')
    if not len(out):
        raise ValueError("Excel-এ কোনো তথ্যের সারি নেই")
    return out.tobytes(garbage=3, deflate=True)


class BatchMixin:
    def batch_resize(self):
        files, _ = QFileDialog.getOpenFileNames(self, "ছবি", "", "Image (*.jpg *.jpeg *.png *.webp)")
        if not files:
            return
        kb, ok = QInputDialog.getInt(self, "PB PDF", "প্রতিটি সর্বোচ্চ কত KB?", 100, 5, 5000)
        if not ok:
            return
        failed = []
        for f in map(Path, files):
            try:
                img = cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_COLOR)
                target, i = f.with_name(f"{f.stem}_small.jpg"), 2
                while target.exists():
                    target, i = f.with_name(f"{f.stem}_small{i}.jpg"), i + 1
                under_kb(img, kb).tofile(str(target))
            except Exception:
                failed.append(f.name)
        QMessageBox.information(self, "PB PDF", "হয়নি: " + ", ".join(failed) if failed else "হয়ে গেছে।")

    def add_qr(self):
        t = self._tab()
        if not t:
            return
        text, ok = QInputDialog.getText(self, "PB PDF", "QR-এ কী থাকবে?")
        if not ok or not text:
            return
        n, ok = QInputDialog.getInt(self, "PB PDF", "কোন পাতায় (উপরে ডান কোণে)?", 1, 1, len(t.doc))
        if not ok:
            return

        def put():
            png = qr_png(text)

            def change(d):
                page = d[n - 1]
                box = fitz.Rect(page.rect.width - 100, 20, page.rect.width - 20, 100)
                page.insert_image(box * page.derotation_matrix, stream=png, rotate=page.rotation)
            self.mutate(t, change)
        self._safe(put)

    def merge_letters(self):
        xlsx, _ = QFileDialog.getOpenFileName(self, "Excel (প্রথম সারিতে শিরোনাম)", "", "Excel (*.xlsx)")
        if not xlsx:
            return
        text, ok = QInputDialog.getMultiLineText(self, "PB PDF", "চিঠি লিখুন। Excel-এর শিরোনাম {name} এভাবে দিন")
        if ok and text.strip():
            self._safe(lambda: self.open_path(None, data=mail_merge(xlsx, text), title="letters.pdf", modified=True))
