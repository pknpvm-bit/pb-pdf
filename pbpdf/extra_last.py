"""Text and sepia for photos, collage, batch watermark/convert, bill maker."""
import html
from pathlib import Path
import cv2
import numpy as np
import pymupdf as fitz
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from .photo import flat
from .strings import STR

STR["x.collage"] = ("Photo collage", "ছবির কোলাজ")
STR["x.convert"] = ("Watermark / convert photos", "অনেক ছবিতে watermark / format বদল")
STR["x.bill"] = ("Make a bill", "বিল বানান")
IMAGES = "Image (*.jpg *.jpeg *.png *.webp)"


def read(path):
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"ছবি খোলা গেল না: {Path(path).name}")
    return img


def sepia(img):
    m = np.array([[.131, .534, .272], [.168, .686, .349], [.189, .769, .393]])
    return cv2.transform(flat(img), m)


def write_text(img, text, point=None):
    """Qt draws the text, so Bengali is shaped correctly."""
    src = np.ascontiguousarray(flat(img)[:, :, ::-1])
    h, w = src.shape[:2]
    q = QImage(src.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    painter = QPainter(q)
    font = QFont()
    font.setPixelSize(max(14, w // 20))
    painter.setFont(font)
    x, y = point or (w * 0.05, h * 0.95)
    for dx, color in ((2, "black"), (0, "white")):
        painter.setPen(QColor(color))
        painter.drawText(int(x) + dx, int(y) + dx, text)
    painter.end()
    buf = np.frombuffer(q.constBits(), np.uint8).reshape(h, q.bytesPerLine())
    return buf[:, :w * 3].reshape(h, w, 3)[:, :, ::-1].copy()


def collage(images, cols, cell=600):
    rows = (len(images) + cols - 1) // cols
    out = np.full((rows * cell, cols * cell, 3), 255, np.uint8)
    for i, img in enumerate(images):
        s = (cell - 20) / max(img.shape[:2])
        small = cv2.resize(img, (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))))
        h, w = small.shape[:2]
        y, x = i // cols * cell + (cell - h) // 2, i % cols * cell + (cell - w) // 2
        out[y:y + h, x:x + w] = small
    return out


def parse_items(text):
    """Lines of 'name, quantity, price'."""
    items = []
    for line in text.splitlines():
        if line.strip():
            name, qty, price = line.rsplit(",", 2)
            qty, price = float(qty), float(price)
            if not (0 <= qty < 1e9 and 0 <= price < 1e9):
                raise ValueError(line)
            items.append((name.strip(), qty, price))
    if not items:
        raise ValueError("কোনো জিনিস নেই")
    return items


def bill_pdf(shop, customer, items, date):
    rows = "".join(f"<tr><td>{html.escape(n)}</td><td>{q:g}</td><td>{p:.2f}</td><td>{q * p:.2f}</td></tr>"
                   for n, q, p in items)
    body = (f"<h2>{html.escape(shop)}</h2><p>Date: {date}<br>Customer: {html.escape(customer)}</p>"
            "<table><tr><th>Item</th><th>Qty</th><th>Price</th><th>Amount</th></tr>"
            f"{rows}</table><h3>Total: {sum(q * p for _, q, p in items):.2f}</h3>")
    story = fitz.Story(body, user_css="td,th{border:1px solid black;padding:4px} table{width:100%}")
    import io
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    more = True
    while more:
        dev = writer.begin_page(fitz.Rect(0, 0, 595, 842))
        more, _ = story.place(fitz.Rect(50, 50, 545, 792))
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()


class LastMixin:
    def make_collage(self):
        files, _ = QFileDialog.getOpenFileNames(self, "ছবি", "", IMAGES)
        if not files:
            return
        cols, ok = QInputDialog.getInt(self, "PB PDF", "এক সারিতে কয়টা?", 2, 1, 6)
        if not ok:
            return
        if len(files) > 36:
            QMessageBox.warning(self, "PB PDF", "সর্বোচ্চ ৩৬টি ছবি।")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save", "collage.jpg", "JPG (*.jpg)")
        if path:
            self._safe(lambda: cv2.imencode(".jpg", collage([read(f) for f in files], cols))[1].tofile(path))

    def convert_photos(self):
        files, _ = QFileDialog.getOpenFileNames(self, "ছবি", "", IMAGES)
        if not files:
            return
        fmt, ok = QInputDialog.getItem(self, "PB PDF", "Format", ["jpg", "png", "webp"], 0, False)
        if not ok:
            return
        mark, ok = QInputDialog.getText(self, "PB PDF", "Watermark (ফাঁকা রাখলে বসবে না)")
        if not ok:
            return
        failed = []
        for f in map(Path, files):
            try:
                img = read(f)
                if mark.strip():
                    img = write_text(img, mark)
                target, i = f.with_name(f"{f.stem}_new.{fmt}"), 2
                while target.exists():
                    target, i = f.with_name(f"{f.stem}_new{i}.{fmt}"), i + 1
                cv2.imencode("." + fmt, img)[1].tofile(str(target))
            except Exception:
                failed.append(f.name)
        QMessageBox.information(self, "PB PDF", "হয়নি: " + ", ".join(failed) if failed else "হয়ে গেছে।")

    def make_bill(self):
        shop, ok = QInputDialog.getText(self, "PB PDF", "দোকানের নাম")
        if not ok:
            return
        customer, ok = QInputDialog.getText(self, "PB PDF", "ক্রেতার নাম")
        if not ok:
            return
        text, ok = QInputDialog.getMultiLineText(self, "PB PDF", "প্রতি লাইনে: জিনিস, পরিমাণ, দাম")
        if not ok:
            return
        from datetime import date

        def make():
            data = bill_pdf(shop, customer, parse_items(text), date.today().strftime("%d/%m/%Y"))
            self.open_path(None, data=data, title="bill.pdf", modified=True)
        self._safe(make)
