"""Continuous PDF viewer widget with annotation / editing tools."""
import bisect
import warnings
from collections import OrderedDict

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QUrl
from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QGuiApplication, QImage,
                           QKeySequence, QPainter, QPen)
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QFileDialog, QInputDialog,
                               QMenu, QMessageBox)

from . import ops, textutil
from .i18n import tr

GAP = 14
MARGIN = 18
MAX_CACHE_BYTES = 300 * 1024 * 1024

TOOLS = ("select", "hand", "highlight", "underline", "strike", "squiggly", "note", "ink", "rect",
         "ellipse", "line", "arrow", "eraser", "edit_text", "text", "whiteout", "replace_area",
         "image", "signature", "stamp", "redact", "ocr_region", "ai_region")
SELECTION_TOOLS = ("select", "highlight", "underline", "strike", "squiggly")
DRAG_RECT_TOOLS = ("text", "rect", "ellipse", "image", "signature", "stamp", "redact", "whiteout",
                   "replace_area", "ocr_region", "ai_region")


class ToolOptions:
    def __init__(self):
        self.colors = {"highlight": (1.0, 0.92, 0.0), "underline": (0.1, 0.5, 0.1),
                       "strike": (0.85, 0.1, 0.1), "squiggly": (0.85, 0.1, 0.1),
                       "text": (0.0, 0.0, 0.0), "edit_text": (0.0, 0.0, 0.0),
                       "ink": (0.1, 0.2, 0.85), "rect": (0.85, 0.1, 0.1),
                       "ellipse": (0.85, 0.1, 0.1), "line": (0.85, 0.1, 0.1),
                       "arrow": (0.85, 0.1, 0.1), "stamp": (0.0, 0.5, 0.0),
                       "replace_area": (0.0, 0.0, 0.0), "whiteout": (0.9, 0.5, 0.0), "ocr_region": (0.1, 0.4, 0.9)}
        self.width = 2.0
        self.opacity = 1.0
        self.font_size = 14.0
        self.fill = False
        self.image_path = None
        self.signature_path = None
        self.stamp_text = "APPROVED"

    def color(self, tool):
        return self.colors.get(tool, (0.85, 0.1, 0.1))


class PdfView(QAbstractScrollArea):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    selectionChanged = Signal(bool)
    statusMessage = Signal(str)

    def __init__(self, tab, opts: ToolOptions, parent=None):
        super().__init__(parent)
        self.tab = tab
        self.opts = opts
        self.doc = None
        self.zoom = 1.0
        self.fit = "width"
        self.two_page = False
        self.page_mode = "normal"
        self.bg = QColor("#d9dde3")
        self.tool = "select"
        self.rects = []
        self._row_tops = []
        self._cache = OrderedDict()
        self._cache_bytes = 0
        self._words = {}
        self._links = {}
        self._widgets = {}
        self._redacts = {}
        self.sel_page = -1
        self.sel_rects = []
        self.sel_words = []
        self.hits = []
        self.hit_index = -1
        self.drag = None
        self._pan = None
        self._last_page = -1
        self._content = (0, 0)
        self._layout_vh = 0
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.verticalScrollBar().setSingleStep(48)
        self.horizontalScrollBar().setSingleStep(48)

    # ----------------------------------------------------------- document
    def set_document(self, doc, keep_position=False):
        keep = self.current_page() if keep_position and self.doc is not None else 0
        self.doc = doc
        self._clear_caches()
        self.clear_selection()
        self.hits, self.hit_index = [], -1
        self.relayout()
        if keep_position:
            self.go_to_page(min(keep, max(0, len(doc) - 1)))
        self.viewport().update()

    def _clear_caches(self, pages=None):
        if pages is None:
            self._cache.clear()
            self._cache_bytes = 0
            self._words.clear()
            self._links.clear()
            self._widgets.clear()
            self._redacts.clear()
            return
        for k in [k for k in self._cache if k[0] in pages]:
            self._cache_bytes -= self._cache[k].sizeInBytes()
            del self._cache[k]
        for d in (self._words, self._links, self._widgets, self._redacts):
            for p in pages:
                d.pop(p, None)

    def invalidate(self, pages=None):
        """Call after the document content changed."""
        if pages is None:
            self.set_document(self.doc, keep_position=True)
            return
        self._clear_caches(set(pages))
        self.viewport().update()

    # ------------------------------------------------------------- layout
    @property
    def scale(self):
        return self.zoom * 96.0 / 72.0

    def _page_sizes(self):
        return [(p.rect.width, p.rect.height) for p in self.doc] if self.doc else []

    def relayout(self):
        if not self.doc or len(self.doc) == 0:
            self.rects = []
            self._row_tops = []
            self._content = (0, 0)
            self._update_bars()
            return
        sizes = self._page_sizes()
        cols = 2 if self.two_page and len(sizes) > 1 else 1
        vw = self.viewport().width()
        vh = self.viewport().height()
        if self.fit == "width":
            colw = max(w for w, h in sizes)
            avail = vw - 2 * MARGIN - (cols - 1) * GAP
            self.zoom = max(0.1, min(4.0, avail / (cols * colw) / (96 / 72)))
        elif self.fit == "page":
            colw = max(w for w, h in sizes)
            maxh = max(h for w, h in sizes)
            zw = (vw - 2 * MARGIN - (cols - 1) * GAP) / (cols * colw)
            zh = (vh - 2 * MARGIN) / maxh
            self.zoom = max(0.1, min(4.0, min(zw, zh) / (96 / 72)))
        s = self.scale
        rects, tops = [], []
        y = MARGIN
        rows = [sizes[i:i + cols] for i in range(0, len(sizes), cols)]
        maxrow = 0
        for row in rows:
            rw = sum(w * s for w, h in row) + (len(row) - 1) * GAP
            maxrow = max(maxrow, rw)
        cw = maxrow + 2 * MARGIN
        for row in rows:
            rw = sum(w * s for w, h in row) + (len(row) - 1) * GAP
            rh = max(h * s for w, h in row)
            x = (cw - rw) / 2
            tops.append(y)
            for w, h in row:
                rects.append(QRectF(x, y + (rh - h * s) / 2, w * s, h * s))
                x += w * s + GAP
            y += rh + GAP
        self.rects = rects
        self._row_tops = tops
        self._content = (cw, y - GAP + MARGIN)
        self._cols = cols
        self._update_bars()

    def _update_bars(self):
        cw, ch = self._content
        vp = self.viewport().size()
        self._layout_vh = vp.height()
        self.horizontalScrollBar().setRange(0, max(0, int(cw - vp.width())))
        self.horizontalScrollBar().setPageStep(vp.width())
        self.verticalScrollBar().setRange(0, max(0, int(ch - vp.height())))
        self.verticalScrollBar().setPageStep(vp.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.doc:
            top = self.current_page()
            self.relayout()
            if self.fit:
                self.go_to_page(top, keep_offset=True)
            self.zoomChanged.emit(self.zoom)
        else:
            self._update_bars()

    def _xoff(self):
        return max(0.0, (self.viewport().width() - self._content[0]) / 2)

    # ------------------------------------------------------------ zooming
    def set_zoom(self, z, fit=None):
        z = max(0.1, min(4.0, z))
        top = self.current_page()
        frac = self._page_fraction(top)
        self.fit = fit
        self.zoom = z
        self._cache.clear()
        self._cache_bytes = 0
        self.relayout()
        self.go_to_page(top, offset_frac=frac)
        self.zoomChanged.emit(self.zoom)
        self.viewport().update()

    def set_fit(self, mode):
        top = self.current_page()
        self.fit = mode
        self._cache.clear()
        self._cache_bytes = 0
        self.relayout()
        self.go_to_page(top)
        self.zoomChanged.emit(self.zoom)
        self.viewport().update()

    def zoom_in(self):
        self.set_zoom(self.zoom * 1.15)

    def zoom_out(self):
        self.set_zoom(self.zoom / 1.15)

    def set_two_page(self, on):
        top = self.current_page()
        self.two_page = on
        self.relayout()
        self.go_to_page(top)
        self.viewport().update()

    def set_page_mode(self, mode):
        self.page_mode = mode
        self._cache.clear()
        self._cache_bytes = 0
        self.viewport().update()

    def set_background(self, color):
        self.bg = QColor(color)
        self.viewport().update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            d = e.angleDelta().y()
            if d:
                self.set_zoom(self.zoom * (1.12 if d > 0 else 1 / 1.12))
            e.accept()
            return
        super().wheelEvent(e)

    # --------------------------------------------------------- navigation
    def _page_fraction(self, i):
        if not self.rects or i >= len(self.rects):
            return 0.0
        r = self.rects[i]
        return (self.verticalScrollBar().value() - r.top()) / max(1.0, r.height())

    def go_to_page(self, i, keep_offset=False, offset_frac=None):
        if not self.rects:
            return
        i = max(0, min(i, len(self.rects) - 1))
        r = self.rects[i]
        if offset_frac is not None:
            y = r.top() + offset_frac * r.height()
        elif keep_offset:
            y = r.top() - MARGIN / 2
        else:
            y = r.top() - MARGIN / 2
        self.verticalScrollBar().setValue(int(y))
        self._emit_page()

    def current_page(self):
        if not self.rects:
            return 0
        vy = self.verticalScrollBar().value() + (self._layout_vh or self.viewport().height()) * 0.35
        r = bisect.bisect_right(self._row_tops, vy) - 1
        r = max(0, r)
        cols = getattr(self, "_cols", 1)
        return min(len(self.rects) - 1, r * cols)

    def _emit_page(self):
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.pageChanged.emit(p)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._emit_page()

    def next_page(self):
        self.go_to_page(self.current_page() + (2 if self.two_page else 1))

    def prev_page(self):
        self.go_to_page(self.current_page() - (2 if self.two_page else 1))

    # ----------------------------------------------------------- mapping
    def _visible_pages(self):
        if not self.rects:
            return []
        sy = self.verticalScrollBar().value()
        vh = self.viewport().height()
        r0 = max(0, bisect.bisect_right(self._row_tops, sy) - 1)
        out = []
        cols = getattr(self, "_cols", 1)
        for r in range(r0, len(self._row_tops)):
            if self._row_tops[r] > sy + vh:
                break
            out.extend(range(r * cols, min(len(self.rects), r * cols + cols)))
        return out

    def _to_view(self, i, x, y):
        r = self.rects[i]
        s = self.scale
        return QPointF(r.x() + x * s - self.horizontalScrollBar().value() + self._xoff(),
                       r.y() + y * s - self.verticalScrollBar().value())

    def _rect_to_view(self, i, rc):
        a = self._to_view(i, rc.x0, rc.y0)
        b = self._to_view(i, rc.x1, rc.y1)
        return QRectF(a, b)

    def _page_at(self, pos):
        """viewport pos -> (page index, displayed page point) or None."""
        if not self.rects:
            return None
        cx = pos.x() + self.horizontalScrollBar().value() - self._xoff()
        cy = pos.y() + self.verticalScrollBar().value()
        for i in self._visible_pages():
            r = self.rects[i]
            if r.contains(cx, cy):
                s = self.scale
                return i, fitz.Point((cx - r.x()) / s, (cy - r.y()) / s)
        return None

    def _pt_on(self, i, pos, clamp=True):
        r = self.rects[i]
        s = self.scale
        cx = pos.x() + self.horizontalScrollBar().value() - self._xoff()
        cy = pos.y() + self.verticalScrollBar().value()
        x = (cx - r.x()) / s
        y = (cy - r.y()) / s
        if clamp:
            x = min(max(x, 0), r.width() / s)
            y = min(max(y, 0), r.height() / s)
        return fitz.Point(x, y)

    # ------------------------------------------------------------ render
    def _page_image(self, i):
        dpr = self.devicePixelRatioF()
        key = (i, round(self.scale * dpr, 3), self.page_mode)
        img = self._cache.get(key)
        if img is not None:
            self._cache.move_to_end(key)
            return img
        page = self.doc[i]
        s = self.scale * dpr
        pix = page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        if self.page_mode == "night":
            img.invertPixels()
        img.setDevicePixelRatio(dpr)
        self._cache[key] = img
        self._cache_bytes += img.sizeInBytes()
        while self._cache_bytes > MAX_CACHE_BYTES and len(self._cache) > 2:
            _, old = self._cache.popitem(last=False)
            self._cache_bytes -= old.sizeInBytes()
        return img

    def paintEvent(self, e):
        p = QPainter(self.viewport())
        p.fillRect(e.rect(), self.bg)
        if not self.doc:
            return
        sx, sy, xo = self.horizontalScrollBar().value(), self.verticalScrollBar().value(), self._xoff()
        for i in self._visible_pages():
            r = self.rects[i].translated(xo - sx, -sy)
            p.fillRect(r.translated(3, 3), QColor(0, 0, 0, 55))
            p.fillRect(r, Qt.white)
            try:
                p.drawImage(r, self._page_image(i))
            except Exception:
                p.setPen(Qt.red)
                p.drawText(r, Qt.AlignCenter, "render error")
            if self.page_mode == "sepia":
                p.setCompositionMode(QPainter.CompositionMode_Multiply)
                p.fillRect(r, QColor(244, 226, 184))
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            self._paint_overlays(p, i)
        self._paint_drag(p)

    def _paint_overlays(self, p, i):
        # search hits
        for k, (pg, rc) in enumerate(self.hits):
            if pg == i:
                col = QColor(255, 140, 0, 120) if k == self.hit_index else QColor(255, 235, 0, 110)
                p.fillRect(self._rect_to_view(i, rc), col)
        # selection
        if i == self.sel_page:
            for rc in self.sel_rects:
                p.fillRect(self._rect_to_view(i, rc), QColor(40, 110, 255, 90))
        # pending redactions
        for rc in self._redact_rects(i):
            vr = self._rect_to_view(i, rc)
            p.fillRect(vr, QColor(0, 0, 0, 90))
            p.setPen(QPen(QColor(220, 0, 0), 1.5))
            p.drawRect(vr)
        # form fields
        if self.tool == "select":
            for rc, _w in self._widget_rects(i):
                p.fillRect(self._rect_to_view(i, rc), QColor(80, 140, 255, 40))

    def _paint_drag(self, p):
        d = self.drag
        if not d:
            return
        i, tool = d["page"], d["tool"]
        col = QColor.fromRgbF(*self.opts.color(tool))
        w = max(1.0, self.opts.width * self.scale)
        if tool == "ink":
            pen = QPen(col, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            pts = [self._to_view(i, q.x, q.y) for q in d["pts"]]
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
        elif tool in ("line", "arrow"):
            p.setPen(QPen(col, w))
            p.drawLine(self._to_view(i, d["p0"].x, d["p0"].y), self._to_view(i, d["p1"].x, d["p1"].y))
        elif tool in DRAG_RECT_TOOLS or (tool in SELECTION_TOOLS and not self.sel_rects):
            rc = self._rect_to_view(i, fitz.Rect(d["p0"], d["p1"]).normalize())
            p.setPen(QPen(col if tool not in ("select",) else QColor(40, 110, 255), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            if tool == "ellipse":
                p.drawEllipse(rc)
            else:
                p.drawRect(rc)

    # ------------------------------------------------------- page caches
    def words(self, i):
        w = self._words.get(i)
        if w is None:
            page = self.doc[i]
            m = page.rotation_matrix
            w = []
            for x0, y0, x1, y1, t, b, l, n in page.get_text("words"):
                r = fitz.Rect(x0, y0, x1, y1) * m
                r.normalize()
                w.append((r, b, l, n, t))
            self._words[i] = w
        return w

    def _links_of(self, i):
        v = self._links.get(i)
        if v is None:
            page = self.doc[i]
            m = page.rotation_matrix
            v = []
            for ln in page.get_links():
                r = fitz.Rect(ln["from"]) * m
                r.normalize()
                v.append((r, ln))
            self._links[i] = v
        return v

    def _widget_rects(self, i):
        v = self._widgets.get(i)
        if v is None:
            page = self.doc[i]
            m = page.rotation_matrix
            v = []
            try:
                for w in page.widgets():
                    r = fitz.Rect(w.rect) * m
                    r.normalize()
                    v.append((r, w.xref))
            except Exception:
                pass
            self._widgets[i] = v
        return v

    def _redact_rects(self, i):
        v = self._redacts.get(i)
        if v is None:
            page = self.doc[i]
            m = page.rotation_matrix
            v = []
            try:
                for a in page.annots(types=[fitz.PDF_ANNOT_REDACT]):
                    r = fitz.Rect(a.rect) * m
                    r.normalize()
                    v.append(r)
            except Exception:
                pass
            self._redacts[i] = v
        return v

    # -------------------------------------------------------- selection
    def clear_selection(self):
        had = bool(self.sel_rects)
        self.sel_page, self.sel_rects, self.sel_words = -1, [], []
        if had:
            self.selectionChanged.emit(False)
            self.viewport().update()

    def _nearest_word(self, words, pt):
        best, bd = -1, 1e18
        for k, (r, *_x) in enumerate(words):
            dx = max(r.x0 - pt.x, 0, pt.x - r.x1)
            dy = max(r.y0 - pt.y, 0, pt.y - r.y1)
            d = dx * dx + dy * dy * 4
            if d < bd:
                best, bd = k, d
        return best

    def _select_between(self, i, p0, p1):
        ws = self.words(i)
        if not ws:
            self.sel_page, self.sel_rects, self.sel_words = i, [], []
            return
        a, b = self._nearest_word(ws, p0), self._nearest_word(ws, p1)
        if a > b:
            a, b = b, a
        self.sel_page = i
        self.sel_words = ws[a:b + 1]
        self.sel_rects = [w[0] for w in self.sel_words]

    def selected_text(self):
        out, last = [], None
        for r, b, l, n, t in self.sel_words:
            if last is not None:
                out.append("\n" if (b, l) != last else " ")
            out.append(t)
            last = (b, l)
        return "".join(out)

    def copy_selection(self):
        t = self.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t)
            self.statusMessage.emit(tr("copied"))

    def _merged_line_rects(self):
        lines = OrderedDict()
        for r, b, l, n, t in self.sel_words:
            lines.setdefault((b, l), []).append(r)
        out = []
        for rs in lines.values():
            u = fitz.Rect(rs[0])
            for r in rs[1:]:
                u |= r
            out.append(u)
        return out

    def _do(self, fn, pages):
        """Run an edit as one undoable step; roll back and report on error."""
        try:
            self.tab.mutate(lambda d: fn(), pages)
            return True
        except Exception as ex:
            QMessageBox.warning(self, "PB PDF", str(ex))
            return False

    def apply_markup(self, kind, rect_fallback=None):
        i = self.sel_page
        if i < 0:
            return False
        rects = self._merged_line_rects() or ([rect_fallback] if rect_fallback else [])
        if not rects:
            return False
        col, op = self.opts.color(kind), self.opts.opacity
        self.clear_selection()
        return self._do(lambda: ops.add_markup(self.doc[i], kind, rects, col, op), [i])

    # ------------------------------------------------------------ tools
    def set_tool(self, tool):
        self.tool = tool
        self.drag = None
        self._update_cursor()
        self.viewport().update()

    def _update_cursor(self):
        c = {"hand": Qt.OpenHandCursor, "select": Qt.IBeamCursor, "eraser": Qt.PointingHandCursor,
             "note": Qt.PointingHandCursor, "edit_text": Qt.IBeamCursor}.get(self.tool, Qt.CrossCursor)
        self.viewport().setCursor(QCursor(c))

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.tool == "hand"):
            self._pan = (e.position(), self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton or not self.doc:
            return
        hit = self._page_at(e.position())
        if hit is None:
            if self.tool == "select":
                self.clear_selection()
            return
        i, pt = hit
        t = self.tool
        if t == "select":
            if self._click_special(i, pt, e):
                return
            self.clear_selection()
            self.drag = dict(tool=t, page=i, p0=pt, p1=pt)
        elif t in SELECTION_TOOLS or t in DRAG_RECT_TOOLS or t in ("line", "arrow"):
            self.clear_selection()
            self.drag = dict(tool=t, page=i, p0=pt, p1=pt)
        elif t == "ink":
            self.drag = dict(tool=t, page=i, pts=[pt])
        elif t == "note":
            self._do_note(i, pt)
        elif t == "edit_text":
            self._do_edit_text(i, pt)
        elif t == "eraser":
            self._do_erase(i, pt)

    def mouseMoveEvent(self, e):
        if self._pan:
            p0, hx, vy = self._pan
            d = e.position() - p0
            self.horizontalScrollBar().setValue(int(hx - d.x()))
            self.verticalScrollBar().setValue(int(vy - d.y()))
            return
        d = self.drag
        if d:
            if d["tool"] == "ink":
                d["pts"].append(self._pt_on(d["page"], e.position()))
            else:
                d["p1"] = self._pt_on(d["page"], e.position())
                if d["tool"] in SELECTION_TOOLS:
                    self._select_between(d["page"], d["p0"], d["p1"])
            self.viewport().update()
            return
        if self.doc and self.tool == "select":
            hit = self._page_at(e.position())
            cur = Qt.IBeamCursor
            if hit:
                i, pt = hit
                if any(r.contains(pt) for r, _ in self._widget_rects(i)) or \
                        any(r.contains(pt) for r, _ in self._links_of(i)):
                    cur = Qt.PointingHandCursor
            self.viewport().setCursor(QCursor(cur))

    def mouseReleaseEvent(self, e):
        if self._pan:
            self._pan = None
            self._update_cursor()
            return
        d, self.drag = self.drag, None
        if not d or e.button() != Qt.LeftButton:
            return
        t, i = d["tool"], d["page"]
        if t == "ink":
            self._finish_ink(i, d["pts"])
        else:
            d["p1"] = self._pt_on(i, e.position())
            p0, p1 = d["p0"], d["p1"]
            dist = ((p1.x - p0.x) ** 2 + (p1.y - p0.y) ** 2) ** 0.5
            if t == "select":
                if self.sel_rects:
                    self.selectionChanged.emit(True)
            elif t in ("highlight", "underline", "strike", "squiggly"):
                fb = fitz.Rect(p0, p1).normalize() if dist * self.scale > 6 else None
                if self.sel_rects:
                    self.apply_markup(t)
                elif fb:
                    self.sel_page = i
                    self.apply_markup(t, rect_fallback=fb)
            elif t in ("line", "arrow"):
                if dist * self.scale > 6:
                    self._finish_shape(i, t, p0, p1)
            elif t in DRAG_RECT_TOOLS:
                self._finish_rect_tool(i, t, p0, p1, dist)
        self.viewport().update()

    def mouseDoubleClickEvent(self, e):
        if self.tool != "select" or not self.doc:
            return
        hit = self._page_at(e.position())
        if not hit:
            return
        i, pt = hit
        ws = self.words(i)
        k = self._nearest_word(ws, pt)
        if k >= 0 and ws[k][0].contains(pt):
            self.sel_page, self.sel_words, self.sel_rects = i, [ws[k]], [ws[k][0]]
            self.selectionChanged.emit(True)
            self.viewport().update()

    def contextMenuEvent(self, e):
        if not self.doc:
            return
        m = QMenu(self)
        if self.sel_rects:
            m.addAction(tr("act.copy"), self.copy_selection)
            m.addSeparator()
            m.addAction(tr("tool.highlight"), lambda: self.apply_markup("highlight"))
            m.addAction(tr("tool.underline"), lambda: self.apply_markup("underline"))
            m.addAction(tr("tool.strike"), lambda: self.apply_markup("strike"))
            m.addSeparator()
            m.addAction(tr("tl.translate_sel"), lambda: self.tab.main.translate_text_popup(self.selected_text()))
            m.addAction(tr("ai.fix"), lambda: self.tab.main.ai_fix_text(self.selected_text()))
            m.addAction(tr("ctx.delete_text"), self.delete_selection)
        else:
            hit = self._page_at(self.viewport().mapFromGlobal(e.globalPos()))
            if hit:
                i, pt = hit
                m.addAction(tr("tool.note"), lambda: self._do_note(i, pt))
        if not m.isEmpty():
            m.exec(e.globalPos())

    def keyPressEvent(self, e):
        k = e.key()
        vb = self.verticalScrollBar()
        if e.matches(QKeySequence.Copy):
            self.copy_selection()
        elif k == Qt.Key_Down:
            vb.setValue(vb.value() + 60)
        elif k == Qt.Key_Up:
            vb.setValue(vb.value() - 60)
        elif k == Qt.Key_PageDown:
            vb.setValue(vb.value() + int(self.viewport().height() * 0.9))
        elif k == Qt.Key_PageUp:
            vb.setValue(vb.value() - int(self.viewport().height() * 0.9))
        elif k == Qt.Key_Home:
            self.go_to_page(0)
        elif k == Qt.Key_End:
            self.go_to_page(len(self.rects) - 1)
        elif k == Qt.Key_Right:
            if self.horizontalScrollBar().maximum() > 0:
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + 60)
            else:
                self.next_page()
        elif k == Qt.Key_Left:
            if self.horizontalScrollBar().maximum() > 0:
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - 60)
            else:
                self.prev_page()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel_rects:
            self.delete_selection()
        elif k == Qt.Key_Escape:
            if getattr(self.tab.main, "presenting", False):
                self.tab.main.toggle_presentation()
                return
            self.clear_selection()
            self.drag = None
            self.viewport().update()
        else:
            super().keyPressEvent(e)

    # ------------------------------------------------- tool completions
    def _click_special(self, i, pt, e):
        """Click on form field / link / note in select mode. Returns True when handled."""
        page = self.doc[i]
        for r, xref in self._widget_rects(i):
            if r.contains(pt):
                self._edit_widget(i, xref)
                return True
        for r, ln in self._links_of(i):
            if r.contains(pt):
                if ln.get("kind") == fitz.LINK_URI and ln.get("uri"):
                    QDesktopServices.openUrl(QUrl(ln["uri"]))
                elif ln.get("kind") in (fitz.LINK_GOTO, fitz.LINK_NAMED) and ln.get("page", -1) >= 0:
                    self.go_to_page(ln["page"])
                return True
        up = ops.to_unrot_pt(page, pt)
        try:
            for a in page.annots(types=[fitz.PDF_ANNOT_TEXT]):
                if fitz.Rect(a.rect).contains(up):
                    xref = a.xref
                    txt, ok = QInputDialog.getMultiLineText(self, tr("tool.note"), tr("note.text"),
                                                            a.info.get("content", ""))
                    if ok:
                        def setnote():
                            pg = self.doc[i]
                            an = pg.load_annot(xref)
                            an.set_info(content=txt)
                            an.update()
                        self._do(setnote, [i])
                    return True
        except Exception:
            pass
        return False

    def _edit_widget(self, i, xref):
        page = self.doc[i]
        w = next((c for c in page.widgets() if c.xref == xref), None)
        if w is None:
            return
        T = fitz
        ft = w.field_type
        apply = None
        if ft == T.PDF_WIDGET_TYPE_TEXT:
            cur = str(w.field_value or "")
            if w.field_flags & 4096:
                txt, ok = QInputDialog.getMultiLineText(self, tr("form.edit"), w.field_name or "", cur)
            else:
                txt, ok = QInputDialog.getText(self, tr("form.edit"), w.field_name or "", text=cur)
            if not ok:
                return

            def apply():
                pg, f = self._widget_by_xref(i, xref)
                f.field_value = txt
                f.update()
        elif ft == T.PDF_WIDGET_TYPE_CHECKBOX:
            def apply():
                pg, f = self._widget_by_xref(i, xref)
                on = f.on_state()
                is_on = str(f.field_value) in (str(on), "True", "Yes", "On", "1")
                f.field_value = "Off" if is_on else on
                f.update()
        elif ft == T.PDF_WIDGET_TYPE_RADIOBUTTON:
            def apply():
                pg = self.doc[i]
                for o in pg.widgets():
                    if o.field_type == T.PDF_WIDGET_TYPE_RADIOBUTTON and o.field_name == w.field_name:
                        o.field_value = o.on_state() if o.xref == xref else "Off"
                        o.update()
        elif ft in (T.PDF_WIDGET_TYPE_COMBOBOX, T.PDF_WIDGET_TYPE_LISTBOX):
            vals = [str(v[0] if isinstance(v, (list, tuple)) else v) for v in (w.choice_values or [])]
            if not vals:
                return
            cur = vals.index(str(w.field_value)) if str(w.field_value) in vals else 0
            v, ok = QInputDialog.getItem(self, tr("form.edit"), w.field_name or "", vals, cur, False)
            if not ok:
                return

            def apply():
                pg, f = self._widget_by_xref(i, xref)
                f.field_value = v
                f.update()
        if apply:
            self._do(apply, [i])

    def _widget_by_xref(self, i, xref):
        pg = self.doc[i]  # keep the page alive while the widget is used
        return pg, next(c for c in pg.widgets() if c.xref == xref)

    def _do_note(self, i, pt):
        txt, ok = QInputDialog.getMultiLineText(self, tr("tool.note"), tr("note.text"), "")
        if ok and txt.strip():
            self._do(lambda: ops.add_note(self.doc[i], pt, txt), [i])

    def _do_erase(self, i, pt):
        page = self.doc[i]
        up = ops.to_unrot_pt(page, pt)
        target = None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for a in page.annots():
                if a.type[0] in (fitz.PDF_ANNOT_WIDGET, fitz.PDF_ANNOT_POPUP, fitz.PDF_ANNOT_LINK):
                    continue
                r = fitz.Rect(a.rect)
                r.x0 -= 3
                r.y0 -= 3
                r.x1 += 3
                r.y1 += 3
                if r.contains(up):
                    target = a.xref
        if target is None:
            self.statusMessage.emit(tr("erase.none"))
            return

        def rm():
            pg = self.doc[i]
            pg.delete_annot(pg.load_annot(target))

        self._do(rm, [i])

    def _do_edit_text(self, i, pt):
        page = self.doc[i]
        blk = ops.find_block_at(page, pt)
        if blk is None:
            self.statusMessage.emit(tr("edit.none"))
            return
        info = ops.block_info(blk)
        from .dialogs import EditTextDialog
        dlg = EditTextDialog(self, info)
        if dlg.exec():
            v = dlg.result_values()
            self._do(lambda: ops.replace_block(self.doc[i], info, v["text"], v["size"], v["color"], v["bold"],
                                               v["italic"], v["family"], v["align"]), [i])

    def delete_selection(self):
        i = self.sel_page
        if i < 0 or not self.sel_rects:
            return False
        rects = self._merged_line_rects()
        self.clear_selection()
        return self._do(lambda: ops.erase_rects(self.doc[i], rects), [i])

    def _finish_ink(self, i, pts):
        if len(pts) < 2:
            return
        pts = [(q.x, q.y) for q in pts]
        col, wd, op = self.opts.color("ink"), self.opts.width, self.opts.opacity
        self._do(lambda: ops.add_ink(self.doc[i], pts, col, wd, op), [i])

    def _finish_shape(self, i, kind, p0, p1):
        col, wd, op = self.opts.color(kind), self.opts.width, self.opts.opacity
        self._do(lambda: ops.add_shape(self.doc[i], kind, p0, p1, col, wd, False, op), [i])

    def _finish_rect_tool(self, i, t, p0, p1, dist):
        small = dist * self.scale < 8
        rc = fitz.Rect(p0, p1).normalize()
        if t == "redact":
            if not small:
                self._do(lambda: ops.add_redact(self.doc[i], rc), [i])
        elif t == "whiteout":
            if not small:
                self._do(lambda: ops.erase_rects(self.doc[i], [rc]), [i])
        elif t == "ocr_region":
            if not small:
                self.tab.main.ocr_region(i, rc)
        elif t == "ai_region":
            if not small:
                self.tab.main.ai_region(i, rc)
        elif t == "replace_area":
            if small:
                return
            from .dialogs import TextBoxDialog
            dlg = TextBoxDialog(self, self.opts.font_size, self.opts.color("replace_area"))
            if dlg.exec():
                text, size, color, bold, fill, border = dlg.result_values()
                self.opts.font_size = size
                self.opts.colors["replace_area"] = color
                self._do(lambda: ops.replace_area(self.doc[i], rc, text, size, color, bold), [i])
        elif t in ("rect", "ellipse"):
            if not small:
                col, wd, fl, op = self.opts.color(t), self.opts.width, self.opts.fill, self.opts.opacity
                self._do(lambda: ops.add_shape(self.doc[i], t, p0, p1, col, wd, fl, op), [i])
        elif t == "text":
            if small:
                rc = fitz.Rect(p0.x, p0.y, p0.x + 200, p0.y + 40)
            from .dialogs import TextBoxDialog
            dlg = TextBoxDialog(self, self.opts.font_size, self.opts.color("text"))
            if dlg.exec():
                text, size, color, bold, fill, border = dlg.result_values()
                if text.strip():
                    self.opts.font_size = size
                    self.opts.colors["text"] = color
                    self._do(lambda: ops.add_textbox(self.doc[i], rc, text, size, color, fill, border, bold), [i])
        elif t == "image":
            path = self.opts.image_path
            if not path:
                path, _ = QFileDialog.getOpenFileName(self, tr("tool.image"), "",
                                                      "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff)")
                if not path:
                    return
                self.opts.image_path = path
            self._place_image(i, rc, small, p0, path=path)
        elif t == "signature":
            path = self.opts.signature_path
            if not path:
                self.statusMessage.emit(tr("sig.choose"))
                self.tab.main.open_signature_manager()
                path = self.opts.signature_path
                if not path:
                    return
            self._place_image(i, rc, small, p0, path=path, default_w=130)
        elif t == "stamp":
            png, w, h = textutil.render_stamp(self.opts.stamp_text, self.opts.color("stamp"))
            self._place_image(i, rc, small, p0, png=png, native=(w, h))

    def _place_image(self, i, rc, small, p0, path=None, png=None, default_w=160, native=None):
        if small:
            if native:
                w, h = native
                w, h = min(w, 220), min(w, 220) * h / w
            else:
                img = QImage(path)
                w = default_w
                h = w * img.height() / max(1, img.width()) if not img.isNull() else w / 2
            rc = fitz.Rect(p0.x, p0.y, p0.x + w, p0.y + h)
        rc = fitz.Rect(rc)
        self._do(lambda: ops.insert_image_disp(self.doc[i], rc, png=png, path=None if png else path), [i])

    # ---------------------------------------------------------- search
    def set_hits(self, hits, index=-1):
        self.hits = hits
        self.hit_index = index
        self.viewport().update()

    def goto_hit(self, index):
        if not (0 <= index < len(self.hits)):
            return
        self.hit_index = index
        pg, rc = self.hits[index]
        r = self.rects[pg]
        y = r.top() + rc.y0 * self.scale - self.viewport().height() * 0.3
        self.verticalScrollBar().setValue(int(y))
        self.viewport().update()
