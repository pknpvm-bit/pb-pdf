"""N-up: several pages on one sheet, with user-editable front/back placement."""
import math
import pymupdf as fitz
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QMessageBox, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)
from .strings import STR

STR["pg.impose"] = ("Pages per sheet / booklet", "এক কাগজে একাধিক পাতা")


def plan(n, rows, cols, duplex, mode):
    """Return sheet sides; each is a list (row by row) of page numbers, 0 = blank."""
    k, pg = rows * cols, (lambda p: p if p <= n else 0)
    if mode == 2:  # booklet, saddle stitch (1 row x 2 cols, duplex)
        t, out = math.ceil(n / 4) * 4, []
        for j in range(t // 4):
            out += [[pg(t - 2 * j), pg(2 * j + 1)], [pg(2 * j + 2), pg(t - 2 * j - 1)]]
        return out
    step = 2 if duplex else 1
    total = math.ceil(n / (k * step))
    out = []
    for s in range(total):
        front, back = [], [0] * k
        for i in range(k):
            if mode == 1:  # cut and stack
                p = (i * total + s) * step + 1
            else:
                p = s * k * step + i + 1
            front.append(pg(p))
            if duplex:
                r, c = divmod(i, cols)
                if mode == 1:  # mirrored so it lands behind its front
                    back[r * cols + cols - 1 - c] = pg(p + 1)
                else:
                    back[i] = pg(p + k)
        out.append(front)
        if duplex:
            out.append(back)
    return out


def build(data, sides, rows, cols, landscape, border, password=None):
    src = fitz.open(stream=data, filetype="pdf")
    if src.needs_pass:
        src.authenticate(password or "")
    src.bake()  # keep highlights, notes, form values
    for p in src:
        p.remove_rotation()
    w, h = (842, 595) if landscape else (595, 842)  # A4
    out = fitz.open()
    m, gap = 14, 6
    cw, ch = (w - 2 * m) / cols, (h - 2 * m) / rows
    for side in sides:
        page = out.new_page(width=w, height=h)
        for i, num in enumerate(side):
            r, c = divmod(i, cols)
            rect = fitz.Rect(m + c * cw, m + r * ch, m + (c + 1) * cw, m + (r + 1) * ch) + (gap, gap, -gap, -gap)
            if num and src[num - 1].get_contents():
                page.show_pdf_page(rect, src, num - 1)
            if border and num:
                page.draw_rect(rect, color=(0.6, 0.6, 0.6), width=0.5)
    res = out.tobytes(garbage=3, deflate=True)
    out.close()
    src.close()
    return res


class ImposeDialog(QDialog):
    def __init__(self, n, parent=None):
        super().__init__(parent)
        self.n = n
        self.setWindowTitle("এক কাগজে একাধিক পাতা")
        self.resize(620, 480)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.rows, self.cols = QSpinBox(), QSpinBox()
        for label, box in (("সারি", self.rows), ("কলাম", self.cols)):
            box.setRange(1, 8)
            box.setValue(2)
            top.addWidget(QLabel(label))
            top.addWidget(box)
        self.mode = QComboBox()
        self.mode.addItems(["পরপর", "কেটে সাজানো (cut & stack)", "বই (booklet)"])
        self.land, self.duplex, self.border = QCheckBox("Landscape"), QCheckBox("দুই পিঠে"), QCheckBox("বর্ডার")
        self.duplex.setChecked(True)
        for x in (self.mode, self.land, self.duplex, self.border):
            top.addWidget(x)
        lay.addLayout(top)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget()
        lay.addWidget(self.table)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.mode.currentIndexChanged.connect(self.fill)
        for sig in (self.rows.valueChanged, self.cols.valueChanged, self.land.toggled, self.duplex.toggled):
            sig.connect(self.fill)
        self.fill()

    def fill(self, *_):
        booklet = self.mode.currentIndex() == 2
        if booklet:
            self.rows.setValue(1)
            self.cols.setValue(2)
            self.land.setChecked(True)
            self.duplex.setChecked(True)
        for x in (self.rows, self.cols, self.land, self.duplex):
            x.setEnabled(not booklet)
        r, c, d = self.rows.value(), self.cols.value(), self.duplex.isChecked()
        sides = plan(self.n, r, c, d, self.mode.currentIndex())
        self.table.setRowCount(len(sides))
        self.table.setColumnCount(r * c)
        self.table.setHorizontalHeaderLabels([f"সারি {i // c + 1}, ঘর {i % c + 1}" for i in range(r * c)])
        self.table.setVerticalHeaderLabels(
            [f"কাগজ {i // 2 + 1} {'পিছনে' if i % 2 else 'সামনে'}" if d else f"কাগজ {i + 1}" for i in range(len(sides))])
        for y, side in enumerate(sides):
            for x, num in enumerate(side):
                self.table.setItem(y, x, QTableWidgetItem(str(num) if num else ""))
        flip = "short edge" if self.land.isChecked() else "long edge"
        self.info.setText(f"প্রতি পিঠে {r * c}টি পাতা, মোট {self.n}টি। যে কোনো ঘরের নম্বর বদলাতে পারেন (ফাঁকা ঘর = খালি)। "
                          + (f"প্রিন্টের সময় 'Flip on {flip}' বেছে নিন।" if d else ""))

    def sides(self):
        out = []
        for y in range(self.table.rowCount()):
            row = []
            for x in range(self.table.columnCount()):
                text = self.table.item(y, x).text().strip()
                num = int(text) if text else 0
                if not 0 <= num <= self.n:
                    raise ValueError(text)
                row.append(num)
            out.append(row)
        return out

    def check(self):
        try:
            used = {p for s in self.sides() for p in s}
        except ValueError:
            QMessageBox.warning(self, "PB PDF", f"1 থেকে {self.n} এর মধ্যে নম্বর দিন।")
            return
        missing = [str(p) for p in range(1, self.n + 1) if p not in used]
        if missing and QMessageBox.question(
                self, "PB PDF", "এই পাতাগুলো বাদ পড়ছে: " + ", ".join(missing[:30]) + "\nতবুও বানাবেন?") != QMessageBox.Yes:
            return
        self.accept()
