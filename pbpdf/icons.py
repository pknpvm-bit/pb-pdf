"""Small vector icons drawn with QPainter (theme aware, no image files needed)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QBrush)

S = 28


def _pm(draw, color):
    pm = QPixmap(S * 2, S * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    pen = QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    draw(p, color)
    p.end()
    return pm


def _letter(p, color, ch="A", y=20, size=15):
    f = QFont("Segoe UI", 1)
    f.setPixelSize(size)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 0, S, y), Qt.AlignCenter, ch)


def _select(p, c):
    poly = QPolygonF([QPointF(8, 5), QPointF(8, 22), QPointF(12.5, 17.5), QPointF(16, 24), QPointF(18.5, 22.8),
                      QPointF(15, 16.5), QPointF(21, 16.5)])
    p.setBrush(c)
    p.drawPolygon(poly)


def _hand(p, c):
    p.drawLine(14, 4, 14, 24)
    p.drawLine(4, 14, 24, 14)
    for a, b, d, e in ((14, 4, 11, 7), (14, 4, 17, 7), (14, 24, 11, 21), (14, 24, 17, 21),
                       (4, 14, 7, 11), (4, 14, 7, 17), (24, 14, 21, 11), (24, 14, 21, 17)):
        p.drawLine(a, b, d, e)


def _highlight(p, c):
    p.fillRect(QRectF(3, 8, 22, 14), QColor(255, 225, 0, 200))
    _letter(p, c, "A", 24)


def _underline(p, c):
    _letter(p, c, "A", 21)
    p.drawLine(6, 23, 22, 23)


def _strike(p, c):
    _letter(p, c, "A", 25)
    p.drawLine(5, 14, 23, 14)


def _squiggly(p, c):
    _letter(p, c, "A", 21)
    path = QPainterPath(QPointF(5, 23))
    x = 5.0
    up = True
    while x < 23:
        path.lineTo(x + 2, 21.5 if up else 24.5)
        up = not up
        x += 2
    p.drawPath(path)


def _note(p, c):
    p.drawRoundedRect(QRectF(4, 5, 20, 15), 3, 3)
    p.drawLine(10, 20, 8, 25)
    p.drawLine(10, 20, 14, 20)
    p.drawLine(9, 10, 19, 10)
    p.drawLine(9, 14, 16, 14)


def _text(p, c):
    p.drawRect(QRectF(4, 5, 20, 18))
    _letter(p, c, "T", 28, 16)


def _edit_text(p, c):
    f = QFont("Segoe UI", 1)
    f.setPixelSize(13)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(2, 3, 18, 20), Qt.AlignCenter, "ab")
    p.drawLine(21, 6, 21, 21)
    p.drawLine(19, 6, 23, 6)
    p.drawLine(19, 21, 23, 21)


def _ink(p, c):
    path = QPainterPath(QPointF(4, 20))
    path.cubicTo(8, 4, 12, 26, 16, 12)
    path.cubicTo(18, 6, 22, 10, 24, 6)
    p.drawPath(path)


def _rect(p, c):
    p.drawRoundedRect(QRectF(4, 6, 20, 16), 2, 2)


def _ellipse(p, c):
    p.drawEllipse(QRectF(4, 6, 20, 16))


def _line(p, c):
    p.drawLine(5, 23, 23, 5)


def _arrow(p, c):
    p.drawLine(5, 23, 22, 6)
    p.setBrush(c)
    p.drawPolygon(QPolygonF([QPointF(24, 4), QPointF(15, 7.5), QPointF(20.5, 13)]))


def _image(p, c):
    p.drawRoundedRect(QRectF(4, 5, 20, 18), 2, 2)
    p.drawEllipse(QRectF(8, 8, 4, 4))
    path = QPainterPath(QPointF(5, 21))
    path.lineTo(11, 15)
    path.lineTo(15, 19)
    path.lineTo(19, 14)
    path.lineTo(23, 19)
    p.drawPath(path)


def _signature(p, c):
    path = QPainterPath(QPointF(4, 18))
    path.cubicTo(7, 6, 10, 6, 11, 14)
    path.cubicTo(12, 20, 15, 8, 19, 12)
    path.cubicTo(21, 14, 22, 16, 24, 12)
    p.drawPath(path)
    p.drawLine(4, 23, 24, 23)


def _stamp(p, c):
    p.drawRoundedRect(QRectF(3, 8, 22, 12), 3, 3)
    f = QFont("Segoe UI", 1)
    f.setPixelSize(9)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(3, 8, 22, 12), Qt.AlignCenter, "OK")
    p.drawLine(6, 24, 22, 24)


def _redact(p, c):
    p.setBrush(c)
    p.drawRect(QRectF(3, 8, 22, 12))
    p.setPen(QPen(QColor(255, 255, 255), 1.6))
    p.drawLine(7, 14, 21, 14)


def _eraser(p, c):
    poly = QPolygonF([QPointF(4, 17), QPointF(15, 6), QPointF(24, 12), QPointF(15, 22), QPointF(9, 22)])
    p.drawPolygon(poly)
    p.drawLine(10, 11, 19, 18)


def _whiteout(p, c):
    poly = QPolygonF([QPointF(4, 18), QPointF(14, 6), QPointF(22, 12), QPointF(13, 23), QPointF(8, 23)])
    p.setBrush(QColor(255, 255, 255, 40))
    p.drawPolygon(poly)
    p.drawLine(5, 25, 24, 25)


def _replace_area(p, c):
    p.drawRect(QRectF(3, 6, 22, 16))
    p.drawLine(7, 11, 14, 11)
    p.drawLine(7, 17, 11, 17)
    p.setBrush(c)
    p.drawPolygon(QPolygonF([QPointF(15, 17), QPointF(21, 13), QPointF(21, 21)]))


def _ocr_region(p, c):
    p.drawLine(3, 8, 3, 3)
    p.drawLine(3, 3, 8, 3)
    p.drawLine(20, 3, 25, 3)
    p.drawLine(25, 3, 25, 8)
    p.drawLine(3, 20, 3, 25)
    p.drawLine(3, 25, 8, 25)
    p.drawLine(25, 20, 25, 25)
    p.drawLine(20, 25, 25, 25)
    _letter(p, c, "Aa", 25, 11)


def _ai_region(p, c):
    for a, b, d, e in ((3, 8, 3, 3), (3, 3, 8, 3), (20, 3, 25, 3), (25, 3, 25, 8), (3, 20, 3, 25), (3, 25, 8, 25),
                       (25, 20, 25, 25), (20, 25, 25, 25)):
        p.drawLine(a, b, d, e)
    p.setBrush(c)
    star = QPolygonF([QPointF(14, 7), QPointF(15.8, 12.2), QPointF(21, 14), QPointF(15.8, 15.8), QPointF(14, 21),
                      QPointF(12.2, 15.8), QPointF(7, 14), QPointF(12.2, 12.2)])
    p.drawPolygon(star)


_DRAW = {"ai_region": _ai_region, "whiteout": _whiteout, "replace_area": _replace_area, "ocr_region": _ocr_region,"select": _select, "hand": _hand, "highlight": _highlight, "underline": _underline,
         "strike": _strike, "squiggly": _squiggly, "note": _note, "text": _text,
         "edit_text": _edit_text, "ink": _ink, "rect": _rect, "ellipse": _ellipse, "line": _line,
         "arrow": _arrow, "image": _image, "signature": _signature, "stamp": _stamp,
         "redact": _redact, "eraser": _eraser}


def tool_icon(name, color):
    c = QColor(color)
    pm = _pm(_DRAW[name], c)
    ic = QIcon()
    ic.addPixmap(pm, QIcon.Normal, QIcon.Off)
    pm2 = _pm(_DRAW[name], QColor("#ffffff"))
    ic.addPixmap(pm2, QIcon.Normal, QIcon.On)
    ic.addPixmap(pm2, QIcon.Active, QIcon.On)
    return ic


_BADGES = {}


def badge_icon(label, color, fg="#ffffff"):
    """Coloured rounded badge with a short label (used for non-tool commands)."""
    def draw(p, c):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(2, 3, 24, 22), 5, 5)
        p.setPen(QColor(fg))
        f = QFont("Segoe UI", 1)
        f.setPixelSize(11 if len(label) <= 2 else 9)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(2, 3, 24, 22), Qt.AlignCenter, label)
    return QIcon(_pm(draw, QColor(color)))
