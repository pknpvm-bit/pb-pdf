"""Text / image helpers that rely on Qt (proper Bangla shaping via HarfBuzz)."""
import math

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter, QPen,
                           QTransform)

_FAMILIES = ["Segoe UI", "Nirmala UI", "Noto Sans", "Noto Sans Bengali", "Arial", "DejaVu Sans"]
_FLAGS = int(Qt.AlignmentFlag.AlignLeft.value) | int(Qt.TextFlag.TextWordWrap.value)


def needs_image(text: str) -> bool:
    """True when the text cannot be written with PDF base-14 fonts (e.g. Bangla)."""
    try:
        text.encode("cp1252")
        return False
    except UnicodeEncodeError:
        return True


def qimage_png(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def qimage_bytes(img: QImage, fmt="PNG", quality=-1) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, fmt, quality)
    buf.close()
    return bytes(ba)


def _font(px: float, bold=False, italic=False) -> QFont:
    f = QFont()
    f.setFamilies(_FAMILIES)
    f.setPixelSize(max(4, int(px)))
    f.setBold(bold)
    f.setItalic(italic)
    return f


def render_text_image(text, size_pt=14, color=(0, 0, 0), opacity=1.0, bold=False,
                      italic=False, max_width_pt=None, angle=0.0, scale=4,
                      border=0.0, pad_pt=0.0, fill=None):
    """Render text to a transparent PNG. Returns (png_bytes, width_pt, height_pt)."""
    font = _font(size_pt * scale, bold, italic)
    fm = QFontMetricsF(font)
    maxw = (max_width_pt * scale) if max_width_pt else 20000.0
    br = fm.boundingRect(QRectF(0, 0, maxw, 20000), _FLAGS, text)
    pad = pad_pt * scale + border * scale
    w = int(math.ceil(br.width() + 2 * pad)) + 2
    h = int(math.ceil(br.height() + 2 * pad)) + 2
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.setOpacity(max(0.02, min(1.0, opacity)))
    col = QColor.fromRgbF(*color)
    if fill:
        p.setBrush(QColor.fromRgbF(*fill))
        p.setPen(Qt.NoPen)
        p.drawRect(QRectF(0, 0, w, h))
    if border:
        pen = QPen(col)
        pen.setWidthF(border * scale)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        bw = border * scale
        p.drawRoundedRect(QRectF(bw / 2, bw / 2, w - bw, h - bw), 6 * scale / 4, 6 * scale / 4)
    p.setFont(font)
    p.setPen(col)
    p.drawText(QRectF(pad + 1, pad + 1, br.width() + 2, br.height() + 2), _FLAGS, text)
    p.end()
    if angle:
        img = img.transformed(QTransform().rotate(angle), Qt.SmoothTransformation)
    return qimage_png(img), img.width() / scale, img.height() / scale


def render_stamp(text, color=(0.0, 0.5, 0.0), size_pt=36):
    return render_text_image(text, size_pt=size_pt, color=color, bold=True, border=2.5,
                             pad_pt=6, angle=0)


def image_with_opacity(path, opacity=1.0, max_px=2400):
    """Load an image file, apply opacity, return (png_bytes, w_px, h_px)."""
    src = QImage(str(path))
    if src.isNull():
        raise ValueError("Cannot read image: %s" % path)
    if max(src.width(), src.height()) > max_px:
        src = src.scaled(max_px, max_px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QImage(src.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setOpacity(max(0.02, min(1.0, opacity)))
    p.drawImage(0, 0, src)
    p.end()
    return qimage_png(out), out.width(), out.height()


def knock_out_white(path, out_path, ink=(0, 0, 0)):
    """Turn a scanned signature (dark ink on white paper) into a transparent PNG."""
    import numpy as np
    img = QImage(str(path)).convertToFormat(QImage.Format_RGBA8888)
    if img.isNull():
        raise ValueError("Cannot read image")
    w, h = img.width(), img.height()
    ptr = img.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4 + 0).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :]
    lum = arr[:, :, :3].astype(np.float32).mean(axis=2)
    alpha = np.clip((235.0 - lum) * 255.0 / (235.0 - 110.0), 0, 255).astype(np.uint8)
    res = np.zeros((h, w, 4), dtype=np.uint8)
    res[:, :, 0], res[:, :, 1], res[:, :, 2] = ink
    res[:, :, 3] = alpha
    ys, xs = np.where(alpha > 12)
    if len(xs) == 0:
        raise ValueError("No ink found")
    res = res[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    out = QImage(res.data, res.shape[1], res.shape[0], res.shape[1] * 4, QImage.Format_RGBA8888).copy()
    out.save(str(out_path), "PNG")
