"""Photo editor: crop, 4-corner straighten, clean-up, signature cut-out, size limit."""
import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QGridLayout, QInputDialog, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout)
from .strings import STR

STR["x.pic"] = ("Photo editor", "ছবি এডিট")


def straighten(img, pts):
    p = np.array(pts, np.float32)
    s, d = p.sum(1), p[:, 0] - p[:, 1]
    tl, tr_, br, bl = p[s.argmin()], p[d.argmax()], p[s.argmax()], p[d.argmin()]
    w = int(max(np.linalg.norm(tr_ - tl), np.linalg.norm(br - bl)))
    h = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr_)))
    m = cv2.getPerspectiveTransform(np.array([tl, tr_, br, bl]), np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    return cv2.warpPerspective(img, m, (w, h))


def flat(img):
    """Put transparent pixels on white."""
    if img.shape[2] == 3:
        return img
    a = img[:, :, 3:] / 255.0
    return (img[:, :, :3] * a + 255 * (1 - a)).astype(np.uint8)


def under_kb(img, kb):
    img = flat(img)
    while True:
        for q in range(95, 25, -10):
            data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1]
            if len(data) <= kb * 1024:
                return data
        if min(img.shape[:2]) < 40:
            raise ValueError("এত ছোট করা গেল না")
        img = cv2.resize(img, None, fx=0.85, fy=0.85, interpolation=cv2.INTER_AREA)


def signature(img):
    img = flat(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 51, 15)
    return np.dstack([img, ink])


def auto_fix(img):
    lab = cv2.cvtColor(flat(img), cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


class Canvas(QLabel):
    def __init__(self):
        super().__init__()
        self.setFixedSize(700, 460)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.img, self.points, self.scale = None, [], 1.0

    def show_image(self, img):
        self.img, self.points = img, []
        self.draw()

    def draw(self):
        rgb = np.ascontiguousarray(flat(self.img)[:, :, ::-1])
        h, w = rgb.shape[:2]
        pix = QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888))
        self.scale = min(700 / w, 460 / h, 1.0)
        pix = pix.scaled(max(1, int(w * self.scale)), max(1, int(h * self.scale)))
        painter = QPainter(pix)
        painter.setPen(QPen(Qt.red, 7))
        for x, y in self.points:
            painter.drawPoint(int(x * self.scale), int(y * self.scale))
        painter.end()
        self.setPixmap(pix)

    def mousePressEvent(self, e):
        if self.img is None or len(self.points) >= 4:
            return
        p = e.position()
        h, w = self.img.shape[:2]
        self.points.append((min(w, p.x() / self.scale), min(h, p.y() / self.scale)))
        self.draw()


class PhotoEditor(QDialog):
    def __init__(self, img, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ছবি এডিট")
        self.history = []
        self.canvas = Canvas()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("ক্রপ: ২টি কোণে ক্লিক করুন। বাঁকা কাগজ সোজা: ৪টি কোণে ক্লিক করুন।"))
        lay.addWidget(self.canvas)
        grid = QGridLayout()
        lay.addLayout(grid)
        buttons = [
            ("ক্রপ", self.crop), ("৪ কোণ সোজা", self.warp),
            ("ঘোরান", lambda: self.apply(lambda i: cv2.rotate(i, cv2.ROTATE_90_CLOCKWISE))),
            ("উল্টান", lambda: self.apply(lambda i: cv2.flip(i, 1))),
            ("অটো ঠিক", lambda: self.apply(auto_fix)),
            ("উজ্জ্বল +", lambda: self.apply(lambda i: cv2.convertScaleAbs(flat(i), beta=20))),
            ("উজ্জ্বল −", lambda: self.apply(lambda i: cv2.convertScaleAbs(flat(i), beta=-20))),
            ("কনট্রাস্ট +", lambda: self.apply(lambda i: cv2.convertScaleAbs(flat(i), alpha=1.15, beta=-19))),
            ("সাদা-কালো", lambda: self.apply(lambda i: cv2.cvtColor(
                cv2.cvtColor(flat(i), cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR))),
            ("শার্প", lambda: self.apply(lambda i: cv2.addWeighted(
                flat(i), 1.6, cv2.GaussianBlur(flat(i), (0, 0), 2), -0.6, 0))),
            ("Noise কমান", lambda: self.apply(lambda i: cv2.fastNlMeansDenoisingColored(flat(i), None, 5, 5))),
            ("সই স্বচ্ছ", lambda: self.apply(signature)),
            ("ব্যাকগ্রাউন্ড", self.background), ("দাগ মুছুন", self.spots), ("বর্ডার", self.add_border),
            ("লেখা", self.add_text), ("সেপিয়া", self.sepia_filter), ("আনডু", self.undo), ("সেভ", self.save), ("KB মাপে সেভ", self.save_kb),
        ]
        for n, (label, slot) in enumerate(buttons):
            b = QPushButton(label)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            grid.addWidget(b, n // 5, n % 5)
        self.canvas.show_image(img)

    def apply(self, fn):
        try:
            new = fn(self.canvas.img)
        except Exception as e:
            QMessageBox.warning(self, "PB PDF", str(e))
            return
        self.history = self.history[-9:] + [self.canvas.img]
        self.canvas.show_image(new)

    def crop(self):
        if len(self.canvas.points) != 2:
            QMessageBox.information(self, "PB PDF", "ছবির ২টি বিপরীত কোণে ক্লিক করুন।")
            return
        (x1, y1), (x2, y2) = self.canvas.points
        self.apply(lambda i: i[int(min(y1, y2)):int(max(y1, y2)), int(min(x1, x2)):int(max(x1, x2))].copy())

    def warp(self):
        if len(self.canvas.points) != 4:
            QMessageBox.information(self, "PB PDF", "৪টি কোণে ক্লিক করুন।")
            return
        pts = self.canvas.points
        self.apply(lambda i: straighten(i, pts))

    def background(self):
        from .extra_batch import COLORS, change_background
        pts = list(self.canvas.points)
        if len(pts) != 2:
            QMessageBox.information(self, "PB PDF", "আগে মানুষটিকে ঘিরে ২টি কোণে ক্লিক করুন।")
            return
        name, ok = QInputDialog.getItem(self, "PB PDF", "রং", list(COLORS), 0, False)
        if ok:
            self.apply(lambda i: change_background(i, pts, COLORS[name]))

    def spots(self):
        from .extra_batch import remove_spots
        pts = list(self.canvas.points)
        if not pts:
            QMessageBox.information(self, "PB PDF", "দাগের ওপর ক্লিক করুন (একবারে ৪টি পর্যন্ত)।")
            return
        self.apply(lambda i: remove_spots(i, pts))

    def add_border(self):
        from .extra_batch import border
        self.apply(border)

    def add_text(self):
        from .extra_last import write_text
        point = self.canvas.points[0] if self.canvas.points else None
        text, ok = QInputDialog.getText(self, "PB PDF", "লেখা (জায়গা বাছতে আগে ছবিতে ক্লিক করুন)")
        if ok and text:
            self.apply(lambda i: write_text(i, text, point))

    def sepia_filter(self):
        from .extra_last import sepia
        self.apply(sepia)

    def undo(self):
        if self.history:
            self.canvas.show_image(self.history.pop())
        else:
            self.canvas.show_image(self.canvas.img)  # clears the clicked points

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save", "photo.png", "PNG (*.png);;JPG (*.jpg);;WEBP (*.webp)")
        if not path:
            return
        ext = "." + path.rsplit(".", 1)[-1].lower()
        try:
            img = flat(self.canvas.img) if ext == ".jpg" else self.canvas.img
            cv2.imencode(ext, img)[1].tofile(path)
        except Exception as e:
            QMessageBox.warning(self, "PB PDF", str(e))

    def save_kb(self):
        kb, ok = QInputDialog.getInt(self, "PB PDF", "সর্বোচ্চ কত KB?", 50, 5, 5000)
        if not ok:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save", "photo.jpg", "JPG (*.jpg)")
        if path:
            try:
                under_kb(self.canvas.img, kb).tofile(path)
            except Exception as e:
                QMessageBox.warning(self, "PB PDF", str(e))


class PhotoMixin:
    def photo_editor(self):
        path, _ = QFileDialog.getOpenFileName(self, "ছবি", "", "Image (*.jpg *.jpeg *.png *.webp *.bmp)")
        if not path:
            return
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            QMessageBox.warning(self, "PB PDF", "ছবিটি খোলা গেল না।")
            return
        PhotoEditor(img, self).exec()
