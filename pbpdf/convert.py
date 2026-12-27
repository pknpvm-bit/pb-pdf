"""PDF -> Word / Excel / PowerPoint with layout, fonts and tables kept as close as possible.
Works for typed PDFs (text layer) and for scanned / photo PDFs (via OCR)."""
import io
import os
import re
import tempfile

import numpy as np
import pymupdf as fitz

from . import ocr, ops

BN = re.compile("[\u0980-\u09ff]")


# ------------------------------------------------------------------ model
class Span:
    __slots__ = ("text", "bbox", "size", "color", "bold", "italic", "font")

    def __init__(self, text, bbox, size, color, bold, italic, font):
        self.text, self.bbox, self.size, self.color = text, tuple(bbox), size, color
        self.bold, self.italic, self.font = bold, italic, font


class Line:
    def __init__(self, spans):
        self.spans = spans
        self.x0 = min(s.bbox[0] for s in spans)
        self.y0 = min(s.bbox[1] for s in spans)
        self.x1 = max(s.bbox[2] for s in spans)
        self.y1 = max(s.bbox[3] for s in spans)

    @property
    def text(self):
        return "".join(s.text for s in self.spans)


class Block:
    def __init__(self, lines):
        self.lines = lines
        self.x0 = min(l.x0 for l in lines)
        self.y0 = min(l.y0 for l in lines)
        self.x1 = max(l.x1 for l in lines)
        self.y1 = max(l.y1 for l in lines)


class Table:
    def __init__(self, bbox, rows, cols, cells):
        self.bbox = bbox          # (x0,y0,x1,y1)
        self.rows, self.cols = rows, cols
        self.cells = cells        # dict (r,c) -> dict(bbox, lines:[Line], fill, align)
        self.col_w = []
        self.row_h = []


class PageModel:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.blocks, self.tables, self.images = [], [], []
        self.scanned = False
        self.dpi = 72


def _rgb(c):
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def _span(s):
    f = s.get("font", "")
    fl = s.get("flags", 0)
    return Span(s["text"], s["bbox"], s["size"], _rgb(s["color"]),
                bool(fl & 16) or "bold" in f.lower(), bool(fl & 2) or "italic" in f.lower() or "oblique" in f.lower(), f)


def _inside(b, t, pad=1.5):
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return t[0] - pad <= cx <= t[2] + pad and t[1] - pad <= cy <= t[3] + pad


# --------------------------------------------------------- digital pages
def digital_model(page):
    m = PageModel(page.rect.width, page.rect.height)
    d = page.get_text("dict", sort=True)
    fills = []
    try:
        for dr in page.get_drawings():
            if dr.get("fill") and dr.get("rect") is not None and not dr["rect"].is_empty:
                fills.append((dr["rect"], tuple(int(round(v * 255)) for v in dr["fill"][:3])))
    except Exception:
        pass
    tables = []
    try:
        for t in page.find_tables().tables:
            if t.row_count >= 1 and t.col_count >= 2:
                tables.append(t)
    except Exception:
        pass
    spans_all = []
    blocks = []
    for b in d["blocks"]:
        if b["type"] == 1:
            bb = b["bbox"]
            if (bb[2] - bb[0]) > 8 and (bb[3] - bb[1]) > 8 and b.get("image"):
                m.images.append((tuple(bb), b["image"], b.get("ext", "png")))
            continue
        lines = []
        for ln in b["lines"]:
            sp = [_span(s) for s in ln["spans"] if s["text"].strip() != "" or len(ln["spans"]) == 1]
            sp = [s for s in sp if s.text != ""]
            if sp:
                lines.append(Line(sp))
        if lines:
            blocks.append(Block(lines))
    # tables
    for t in tables:
        tb = tuple(t.bbox)
        rows = t.extract()
        cells = {}
        nrow, ncol = t.row_count, t.col_count
        for r, row in enumerate(t.rows):
            for c, cb in enumerate(row.cells):
                if cb is None:
                    continue
                cells[(r, c)] = dict(bbox=tuple(cb), lines=[], fill=_cell_fill(cb, fills), align="left")
        tab = Table(tb, nrow, ncol, cells)
        tab.col_w = _col_widths(cells, ncol)
        tab.row_h = _row_heights(cells, nrow)
        m.tables.append(tab)
    # assign blocks
    rest = []
    for b in blocks:
        bb = (b.x0, b.y0, b.x1, b.y1)
        tab = next((t for t in m.tables if _inside(bb, t.bbox)), None)
        if tab is None:
            rest.append(b)
            continue
        for ln in b.lines:
            lb = (ln.x0, ln.y0, ln.x1, ln.y1)
            for key, cell in tab.cells.items():
                if _inside(lb, cell["bbox"], 1):
                    cell["lines"].append(ln)
                    break
    for t in m.tables:
        for cell in t.cells.values():
            cell["lines"].sort(key=lambda l: (round(l.y0), l.x0))
            cb = cell["bbox"]
            if cell["lines"]:
                lx0 = min(l.x0 for l in cell["lines"])
                lx1 = max(l.x1 for l in cell["lines"])
                left, right = lx0 - cb[0], cb[2] - lx1
                if abs(left - right) < max(4, 0.12 * (cb[2] - cb[0])) and left > 6:
                    cell["align"] = "center"
                elif right < left / 3 and left > 10:
                    cell["align"] = "right"
    m.blocks = rest
    return m


def _cell_fill(cb, fills):
    cr = fitz.Rect(cb)
    area = max(1.0, cr.width * cr.height)
    best = None
    for r, col in fills:
        inter = fitz.Rect(r) & cr
        if inter.is_empty:
            continue
        if inter.width * inter.height / area > 0.85 and col != (255, 255, 255):
            best = col
    return best


def _col_widths(cells, ncol):
    w = [None] * ncol
    for (r, c), cell in cells.items():
        if w[c] is None:
            w[c] = cell["bbox"][2] - cell["bbox"][0]
    return [x or 40 for x in w]


def _row_heights(cells, nrow):
    h = [None] * nrow
    for (r, c), cell in cells.items():
        if h[r] is None:
            h[r] = cell["bbox"][3] - cell["bbox"][1]
    return [x or 16 for x in h]


# ----------------------------------------------------------- scanned pages
def _runs(mask_line):
    """Longest run of True in a 1-D bool array."""
    if not mask_line.any():
        return 0
    x = np.concatenate(([0], mask_line.astype(np.int8), [0]))
    d = np.diff(x)
    s, e = np.where(d == 1)[0], np.where(d == -1)[0]
    return int((e - s).max())


def _group(idx, gap=3):
    out, cur = [], []
    for v in idx:
        if cur and v - cur[-1] > gap:
            out.append(cur)
            cur = []
        cur.append(v)
    if cur:
        out.append(cur)
    return [int(round(sum(g) / len(g))) for g in out]


def _run_extent(mask_line):
    """(start, length) of the longest True run in a 1-D bool array."""
    if not mask_line.any():
        return 0, 0
    x = np.concatenate(([0], mask_line.astype(np.int8), [0]))
    d = np.diff(x)
    s, e = np.where(d == 1)[0], np.where(d == -1)[0]
    k = int((e - s).argmax())
    return int(s[k]), int((e - s)[k])


def detect_grid(gray, dpi=300):
    """Find ruled tables in a scanned page. Tables are defined by their vertical rules; horizontal rules
    are only taken inside the vertical extent (so Bangla 'matra' lines of headings are never mistaken
    for table lines). Returns a list of (xs, ys) grid line positions in pixels."""
    bw = gray < 140
    h, w = bw.shape
    min_v = int(dpi * 0.35)
    cand = []
    for x in range(w):
        st, ln = _run_extent(bw[:, x])
        if ln >= min_v:
            cand.append((x, st, st + ln))
    if len(cand) < 2:
        return []
    # merge neighbouring columns of pixels belonging to the same rule
    rules = []
    for x, a0, a1 in cand:
        if rules and x - rules[-1]["x1"] <= 3 and abs(a0 - rules[-1]["a0"]) < 20:
            rules[-1]["x1"] = x
            rules[-1]["a0"] = min(rules[-1]["a0"], a0)
            rules[-1]["a1"] = max(rules[-1]["a1"], a1)
        else:
            rules.append(dict(x0=x, x1=x, a0=a0, a1=a1))
    for r in rules:
        r["x"] = (r["x0"] + r["x1"]) // 2
    # cluster rules whose vertical extents overlap strongly
    rules.sort(key=lambda r: r["x"])
    clusters = []
    for r in rules:
        for c in clusters:
            lo, hi = max(c["a0"], r["a0"]), min(c["a1"], r["a1"])
            if hi - lo >= 0.6 * min(c["a1"] - c["a0"], r["a1"] - r["a0"]):
                c["rules"].append(r)
                c["a0"], c["a1"] = min(c["a0"], r["a0"]), max(c["a1"], r["a1"])
                break
        else:
            clusters.append(dict(rules=[r], a0=r["a0"], a1=r["a1"]))
    out = []
    for c in clusters:
        if len(c["rules"]) < 2:
            continue
        xs = [r["x"] for r in c["rules"]]
        y0, y1 = max(0, c["a0"] - 6), min(h, c["a1"] + 6)
        need = 0.6 * (xs[-1] - xs[0])
        rows = [y for y in range(y0, y1) if _runs(bw[y, xs[0] - 3:xs[-1] + 4]) >= need]
        ys = _group(rows)
        if len(ys) >= 2:
            out.append((xs, ys))
    return out


def scanned_model(page, lang, dpi=300):
    m = PageModel(page.rect.width, page.rect.height)
    m.scanned = True
    m.dpi = dpi
    f = 72.0 / dpi
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    gray = None
    with tempfile.TemporaryDirectory() as td:
        png = os.path.join(td, "p.png")
        pix.save(png)
        g = fitz.Pixmap(pix, 0) if pix.alpha else pix
        g = fitz.Pixmap(fitz.csGRAY, g)
        gray = np.frombuffer(g.samples, dtype=np.uint8).reshape(g.h, g.w)
        words = ocr.ocr_words(png, lang, dpi)
    grids = detect_grid(gray, dpi)
    used = set()
    for xs, ys in grids:
        nr, nc = len(ys) - 1, len(xs) - 1
        cells = {}
        for r in range(nr):
            for c in range(nc):
                bb = (xs[c] * f, ys[r] * f, xs[c + 1] * f, ys[r + 1] * f)
                cells[(r, c)] = dict(bbox=bb, lines=[], fill=None, align="left")
        tab = Table((xs[0] * f, ys[0] * f, xs[-1] * f, ys[-1] * f), nr, nc, cells)
        tab.col_w = [(xs[c + 1] - xs[c]) * f for c in range(nc)]
        tab.row_h = [(ys[r + 1] - ys[r]) * f for r in range(nr)]
        per = {}
        for k, wd in enumerate(words):
            cx, cy = wd["x"] + wd["w"] / 2, wd["y"] + wd["h"] / 2
            if not (xs[0] <= cx <= xs[-1] and ys[0] <= cy <= ys[-1]):
                continue
            c = max(i for i in range(nc) if xs[i] <= cx) if cx >= xs[0] else 0
            r = max(i for i in range(nr) if ys[i] <= cy) if cy >= ys[0] else 0
            per.setdefault((r, c), []).append(wd)
            used.add(k)
        for key, ws in per.items():
            cells[key]["lines"] = _words_to_lines(ws, f)
        _ocr_empty_cells(page, cells, lang, dpi)
        _unify_sizes([[ln for cd in cells.values() for ln in cd["lines"]]])
        m.tables.append(tab)
    rest = [wd for k, wd in enumerate(words) if k not in used]
    m.blocks = _words_to_blocks(rest, f)
    _unify_sizes([b.lines for b in m.blocks])
    return m


def _ocr_empty_cells(page, cells, lang, dpi, limit=240):
    """Page-level OCR sometimes skips cells; read each empty-looking cell on its own."""
    done = 0
    for key, cd in cells.items():
        if cd["lines"] or done >= limit:
            continue
        bb = fitz.Rect(cd["bbox"])
        clip = fitz.Rect(bb.x0 + 2, bb.y0 + 2, bb.x1 - 2, bb.y1 - 2)
        if clip.width < 6 or clip.height < 6:
            continue
        pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, 0]
        ink = arr < 140
        if ink.mean() < 0.004:
            continue
        ys, xs = np.nonzero(ink)
        k = 72.0 / dpi
        ink_box = (clip.x0 + xs.min() * k, clip.y0 + ys.min() * k, clip.x0 + (xs.max() + 1) * k,
                   clip.y0 + (ys.max() + 1) * k)
        done += 1
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "c.png")
            pix.save(f)
            try:
                txt = ocr.ocr_text(f, lang, dpi, psm=6).strip()
            except Exception:
                txt = ""
        if txt:
            line = " ".join(txt.split())
            span = _mk_span(line, ink_box[0], ink_box[1], ink_box[2], ink_box[3], max(8.0, ink_box[3] - ink_box[1]))
            cd["lines"] = [Line([span])]


def _unify_sizes(lines_groups):
    """OCR word heights vary (digits, short words). Use the median size for a whole table / paragraph."""
    for lines in lines_groups:
        sizes = sorted(sp.size for ln in lines for sp in ln.spans)
        if not sizes:
            continue
        med = sizes[len(sizes) // 2]
        for ln in lines:
            for sp in ln.spans:
                if abs(sp.size - med) / med > 0.15:
                    sp.size = med


def _mk_span(text, x0, y0, x1, y1, hpx_pt):
    k = 0.92 if BN.search(text) else 1.02
    size = max(6.0, round(hpx_pt * k * 2) / 2)
    font = "Nirmala UI" if BN.search(text) else "Arial"
    return Span(text, (x0, y0, x1, y1), size, (0, 0, 0), False, False, font)


def _words_to_lines(ws, f):
    lines = {}
    for w in ws:
        lines.setdefault((w["block"], w["par"], w["line"]), []).append(w)
    out = []
    for key in sorted(lines, key=lambda k: (min(x["y"] for x in lines[k]), min(x["x"] for x in lines[k]))):
        lw = sorted(lines[key], key=lambda x: x["x"])
        text = " ".join(x["text"] for x in lw)
        hs = sorted(x["h"] for x in lw)
        med = hs[min(len(hs) - 1, int(len(hs) * 0.85))] * f
        out.append(Line([_mk_span(text, lw[0]["x"] * f, min(x["y"] for x in lw) * f,
                                  (lw[-1]["x"] + lw[-1]["w"]) * f, max(x["y"] + x["h"] for x in lw) * f, med)]))
    return out


def _words_to_blocks(ws, f):
    pars = {}
    for w in ws:
        pars.setdefault((w["block"], w["par"]), []).append(w)
    blocks = []
    for key in sorted(pars, key=lambda k: (min(x["y"] for x in pars[k]), min(x["x"] for x in pars[k]))):
        lines = _words_to_lines(pars[key], f)
        if lines:
            blocks.append(Block(lines))
    return blocks


# ------------------------------------------------------------- fonts
_KNOWN_BN = ("nirmala", "kalpurush", "siyam", "solaiman", "sutonny", "shonar", "vrinda", "noto sans bengali",
             "akaash", "mukti", "lohit", "bangla")


def map_font(name, text=""):
    n = re.sub(r"^[A-Z]{6}\+", "", name or "")
    low = n.lower()
    if BN.search(text):
        if any(k in low for k in _KNOWN_BN):
            return re.split(r"[-,]", n)[0] or "Nirmala UI"
        return "Nirmala UI"
    for k, v in (("arial", "Arial"), ("helvetica", "Arial"), ("times", "Times New Roman"),
                 ("courier", "Courier New"), ("mono", "Courier New"), ("calibri", "Calibri"),
                 ("cambria", "Cambria"), ("tahoma", "Tahoma"), ("verdana", "Verdana"),
                 ("georgia", "Georgia"), ("segoe", "Segoe UI"), ("garamond", "Garamond"),
                 ("comic", "Comic Sans MS"), ("trebuchet", "Trebuchet MS")):
        if k in low:
            return v
    fam = re.split(r"[-,]", n)[0]
    return fam if fam and len(fam) < 40 else "Arial"


# ---------------------------------------------------------------- DOCX
def _docx_font(run, span_text, font, size, bold, italic, color):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    name = map_font(font, span_text)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    if color and color != (0, 0, 0):
        run.font.color.rgb = RGBColor(*color)
    rPr = run._element.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), name)
    for tag, val in (("w:szCs", str(int(size * 2))),):
        e = rPr.find(qn(tag))
        if e is None:
            e = OxmlElement(tag)
            rPr.append(e)
        e.set(qn("w:val"), val)
    if bold:
        rPr.append(OxmlElement("w:bCs"))
    if italic:
        rPr.append(OxmlElement("w:iCs"))


def _add_runs(par, lines, keep_breaks=True):
    for li, ln in enumerate(lines):
        for s in ln.spans:
            r = par.add_run(s.text)
            _docx_font(r, s.text, s.font, s.size, s.bold, s.italic, s.color)
        if li < len(lines) - 1:
            if keep_breaks:
                par.add_run().add_break()
            else:
                par.add_run(" ")


def _shade(cell, rgb):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcPr = cell._element.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "%02X%02X%02X" % rgb)
    tcPr.append(shd)


def write_docx(models, out_path, keep_breaks=True):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Pt
    doc = Document()
    st = doc.styles["Normal"]
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.space_before = Pt(0)
    first = True
    for m in models:
        if first:
            sec = doc.sections[0]
            first = False
        else:
            sec = doc.add_section(WD_SECTION.NEW_PAGE)
        sec.page_width, sec.page_height = Pt(m.w), Pt(m.h)
        xs0 = [b.x0 for b in m.blocks] + [t.bbox[0] for t in m.tables] + [i[0][0] for i in m.images]
        xs1 = [b.x1 for b in m.blocks] + [t.bbox[2] for t in m.tables] + [i[0][2] for i in m.images]
        ys0 = [b.y0 for b in m.blocks] + [t.bbox[1] for t in m.tables] + [i[0][1] for i in m.images]
        left = max(14.0, min(xs0)) if xs0 else 36.0
        right = max(14.0, m.w - max(xs1)) if xs1 else 36.0
        top = max(14.0, min(ys0)) if ys0 else 36.0
        sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin = Pt(left), Pt(right), Pt(top), Pt(28)
        sec.header_distance = sec.footer_distance = Pt(8)
        items = [("b", b.y0, b.x0, b) for b in m.blocks] + [("t", t.bbox[1], t.bbox[0], t) for t in m.tables] + \
                [("i", i[0][1], i[0][0], i) for i in m.images]
        items.sort(key=lambda it: (round(it[1] / 3), it[2]))
        prev_bottom = top
        text_w = m.w - left - right
        n_added = 0
        for kind, y0, x0, obj in items:
            if kind == "b":
                p = doc.add_paragraph()
                pf = p.paragraph_format
                pf.space_before = Pt(max(0.0, obj.y0 - prev_bottom)) if n_added else Pt(0)
                pf.left_indent = Pt(max(0.0, obj.x0 - left))
                cx = (obj.x0 + obj.x1) / 2
                if len(obj.lines) >= 1 and abs(cx - m.w / 2) < 8 and obj.x0 - left > 20:
                    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    pf.left_indent = Pt(0)
                elif obj.x1 > m.w - right - 4 and obj.x0 - left > text_w * 0.3:
                    pf.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    pf.left_indent = Pt(0)
                n = len(obj.lines)
                pitch = (obj.lines[-1].y0 - obj.lines[0].y0) / (n - 1) if n > 1 else max(obj.y1 - obj.y0, 8)
                pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
                pf.line_spacing = Pt(max(6.0, pitch))
                _add_runs(p, obj.lines, keep_breaks)
                prev_bottom = obj.y1
            elif kind == "t":
                _docx_table(doc, obj, left, text_w, max(0.0, obj.bbox[1] - prev_bottom) if n_added else 0)
                prev_bottom = obj.bbox[3]
            else:
                bb, data, ext = obj
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(max(0.0, bb[1] - prev_bottom)) if n_added else Pt(0)
                p.paragraph_format.left_indent = Pt(max(0.0, bb[0] - left))
                try:
                    p.add_run().add_picture(io.BytesIO(data), width=Pt(min(bb[2] - bb[0], text_w)))
                except Exception:
                    pass
                prev_bottom = bb[3]
            n_added += 1
        if not n_added:
            doc.add_paragraph()
    doc.save(out_path)


def _docx_table(doc, t, left, text_w, space_before):
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Pt
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    gap = doc.add_paragraph()
    gap.paragraph_format.space_before = Pt(0)
    gap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    gap.paragraph_format.line_spacing = Pt(max(1.0, space_before))
    tbl = doc.add_table(rows=t.rows, cols=t.cols)
    tbl.style = "Table Grid"
    tbl.autofit = False
    tblPr = tbl._tbl.tblPr
    ind = OxmlElement("w:tblInd")
    ind.set(qn("w:w"), str(int(max(0, t.bbox[0] - left) * 20)))
    ind.set(qn("w:type"), "dxa")
    tblPr.append(ind)
    lay = OxmlElement("w:tblLayout")
    lay.set(qn("w:type"), "fixed")
    tblPr.append(lay)
    for r in range(t.rows):
        tbl.rows[r].height = Pt(t.row_h[r])
        for c in range(t.cols):
            cell = tbl.cell(r, c)
            cell.width = Pt(t.col_w[c])
            cd = t.cells.get((r, c))
            if not cd:
                continue
            if cd["fill"]:
                _shade(cell, cd["fill"])
            par = cell.paragraphs[0]
            par.paragraph_format.space_after = Pt(0)
            par.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}.get(cd["align"], WD_ALIGN_PARAGRAPH.LEFT)
            _add_runs(par, cd["lines"], True)


# ---------------------------------------------------------------- XLSX
_NUM = re.compile(r"^[-+]?[0-9]{1,3}(,[0-9]{3})*(\.[0-9]+)?$|^[-+]?[0-9]+(\.[0-9]+)?$")


def _cell_value(text, numbers):
    t = text.strip()
    if numbers and _NUM.match(t):
        try:
            v = float(t.replace(",", ""))
            return int(v) if v.is_integer() and "." not in t else v
        except ValueError:
            pass
    return text


def _cell_text(cd):
    return "\n".join(l.text for l in cd["lines"])


def write_xlsx(models, out_path, mode="per_table", include_text=True, numbers=True, first_page=1):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    shared = None
    shared_row = 1
    count = 0

    def new_sheet(name):
        nonlocal count
        count += 1
        return wb.create_sheet(name[:31])

    def put_table(ws, t, r0):
        for (r, c), cd in t.cells.items():
            txt = _cell_text(cd)
            cell = ws.cell(row=r0 + r, column=c + 1, value=_cell_value(txt, numbers))
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="center",
                                       horizontal={"center": "center", "right": "right"}.get(cd["align"], "left"))
            if cd["lines"]:
                s0 = cd["lines"][0].spans[0]
                cell.font = Font(name=map_font(s0.font, txt), size=max(8, min(s0.size, 20)), bold=s0.bold,
                                 italic=s0.italic, color="%02X%02X%02X" % s0.color)
            if cd["fill"]:
                cell.fill = PatternFill("solid", fgColor="%02X%02X%02X" % cd["fill"])
        for c, w in enumerate(t.col_w):
            letter = get_column_letter(c + 1)
            cur = ws.column_dimensions[letter].width or 0
            ws.column_dimensions[letter].width = max(cur, min(60, w / 5.2))
        for r, h in enumerate(t.row_h):
            ws.row_dimensions[r0 + r].height = max(15, h * 0.9)

    for pi, m in enumerate(models):
        pno = first_page + pi
        for ti, t in enumerate(m.tables, 1):
            if mode == "one_sheet":
                if shared is None:
                    shared = new_sheet("Tables")
                put_table(shared, t, shared_row)
                shared_row += t.rows + 2
            else:
                ws = new_sheet("P%d_T%d" % (pno, ti))
                put_table(ws, t, 1)
        if include_text and m.blocks:
            ws = new_sheet("P%d_Text" % pno) if mode != "one_sheet" else (shared or new_sheet("Tables"))
            if mode == "one_sheet":
                shared = ws
            r = shared_row if mode == "one_sheet" else 1
            for b in m.blocks:
                for ln in b.lines:
                    # split a line into columns at large gaps
                    parts, cur, last = [], [], None
                    for s in ln.spans:
                        if last is not None and s.bbox[0] - last > 14 and cur:
                            parts.append(" ".join(cur))
                            cur = []
                        cur.append(s.text.strip())
                        last = s.bbox[2]
                    parts.append(" ".join(cur))
                    for c, txt in enumerate(parts, 1):
                        ws.cell(row=r, column=c, value=_cell_value(txt, numbers))
                    r += 1
            if mode == "one_sheet":
                shared_row = r + 1
    if not wb.sheetnames:
        ws = wb.create_sheet("Sheet1")
        ws["A1"] = "No table or text found"
    wb.save(out_path)
    return count


# ---------------------------------------------------------------- PPTX
def _page_background(doc_tmp, page_index, m, dpi=150):
    """PNG/JPEG bytes of the page with its text removed (digital) or whited-out OCR words (scanned)."""
    page = doc_tmp[page_index]
    if m.scanned:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        f = dpi / 72.0
        for b in m.blocks:
            for ln in b.lines:
                _white(pix, ln.x0 * f, ln.y0 * f, ln.x1 * f, ln.y1 * f)
        for t in m.tables:
            for cd in t.cells.values():
                for ln in cd["lines"]:
                    _white(pix, ln.x0 * f, ln.y0 * f, ln.x1 * f, ln.y1 * f)
        return pix.tobytes("jpg", jpg_quality=85), "jpg"
    for w in page.get_text("words"):
        page.add_redact_annot(fitz.Rect(w[:4]))
    try:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
    except TypeError:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    if page.get_images():
        return pix.tobytes("jpg", jpg_quality=88), "jpg"
    return pix.tobytes("png"), "png"


def _white(pix, x0, y0, x1, y1):
    """Paint the paper colour over a region (colour = lightest pixel of a ring around it)."""
    try:
        x0, y0 = max(0, int(x0) - 2), max(0, int(y0) - 2)
        x1, y1 = min(pix.width - 1, int(x1) + 2), min(pix.height - 1, int(y1) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        pts = []
        for fx in (0.0, 0.25, 0.5, 0.75, 1.0):
            for ox, oy in ((0, -4), (0, 4)):
                pts.append((int(x0 + (x1 - x0) * fx) + ox, (y0 if oy < 0 else y1) + oy))
        for fy in (0.25, 0.5, 0.75):
            pts.append((x0 - 4, int(y0 + (y1 - y0) * fy)))
            pts.append((x1 + 4, int(y0 + (y1 - y0) * fy)))
        cols = []
        for x, y in pts:
            if 0 <= x < pix.width and 0 <= y < pix.height:
                cols.append(tuple(pix.pixel(x, y)[:3]))
        col = max(cols, key=sum) if cols else (255, 255, 255)
        pix.set_rect(fitz.IRect(x0, y0, x1, y1), col)
    except Exception:
        pass


def write_pptx(models, doc_tmp, out_path, mode="exact", first_index=0, indices=None):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt
    prs = Presentation()
    w0, h0 = models[0].w, models[0].h
    prs.slide_width, prs.slide_height = Pt(w0), Pt(h0)
    blank = prs.slide_layouts[6]
    for k, m in enumerate(models):
        slide = prs.slides.add_slide(blank)
        idx = indices[k] if indices else k
        if mode in ("exact", "picture"):
            data, ext = _page_background(doc_tmp, idx, m) if mode == "exact" else _full_picture(doc_tmp, idx)
            slide.shapes.add_picture(io.BytesIO(data), 0, 0, Pt(m.w), Pt(m.h))
        if mode == "picture":
            continue
        if mode == "native":
            for bb, data, ext in m.images:
                try:
                    slide.shapes.add_picture(io.BytesIO(data), Pt(bb[0]), Pt(bb[1]), Pt(bb[2] - bb[0]), Pt(bb[3] - bb[1]))
                except Exception:
                    pass
            for t in m.tables:
                _pptx_table(slide, t)
        else:
            pass
        lines_src = [(b.lines, b) for b in m.blocks]
        if mode != "native":
            for t in m.tables:
                for cd in t.cells.values():
                    if cd["lines"]:
                        lines_src.append((cd["lines"], None))
        for lines, blk in lines_src:
            _pptx_text(slide, lines, blk)
    prs.save(out_path)


def _full_picture(doc_tmp, i):
    pix = doc_tmp[i].get_pixmap(dpi=150, alpha=False)
    return pix.tobytes("jpg", jpg_quality=88), "jpg"


def _pptx_text(slide, lines, blk):
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Pt
    x0 = min(l.x0 for l in lines)
    y0 = min(l.y0 for l in lines)
    x1 = max(l.x1 for l in lines)
    y1 = max(l.y1 for l in lines)
    tb = slide.shapes.add_textbox(Pt(x0 - 1), Pt(y0), Pt(x1 - x0 + 8), Pt(y1 - y0 + 2))
    tf = tb.text_frame
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    p = tf.paragraphs[0]
    n = len(lines)
    pitch = (lines[-1].y0 - lines[0].y0) / (n - 1) if n > 1 else None
    if pitch:
        p.line_spacing = Pt(pitch)
    for li, ln in enumerate(lines):
        for s in ln.spans:
            r = p.add_run()
            r.text = s.text
            r.font.size = Pt(s.size)
            r.font.bold = s.bold
            r.font.italic = s.italic
            r.font.name = map_font(s.font, s.text)
            r.font.color.rgb = RGBColor(*s.color)
        if li < n - 1:
            p.add_line_break()


def _pptx_table(slide, t):
    from pptx.dml.color import RGBColor
    from pptx.util import Pt
    x0, y0, x1, y1 = t.bbox
    gs = slide.shapes.add_table(t.rows, t.cols, Pt(x0), Pt(y0), Pt(x1 - x0), Pt(y1 - y0))
    tbl = gs.table
    for c, w in enumerate(t.col_w):
        tbl.columns[c].width = Pt(w)
    for r, h in enumerate(t.row_h):
        tbl.rows[r].height = Pt(h)
    for (r, c), cd in t.cells.items():
        cell = tbl.cell(r, c)
        cell.text = _cell_text(cd)
        if cd["fill"]:
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(*cd["fill"])
        if cd["lines"]:
            s0 = cd["lines"][0].spans[0]
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(s0.size)
                    run.font.bold = s0.bold
                    run.font.name = map_font(s0.font, run.text)
                    run.font.color.rgb = RGBColor(*s0.color)


# --------------------------------------------------------------- drivers
def build_models(data, pages, lang, progress=None, cancel=None, force_ocr=False):
    doc = fitz.open(stream=data, filetype="pdf")
    models = []
    for k, i in enumerate(pages):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(pages))
        page = doc[i]
        if force_ocr or not ocr.page_has_text(page):
            models.append(scanned_model(page, lang))
        else:
            models.append(digital_model(page))
    return models


def pdf_to_word(data, out_path, pages, lang="ben+eng", keep_breaks=True, engine="auto",
                progress=None, cancel=None):
    """Returns the engine used ('pdf2docx' or 'builtin')."""
    doc = fitz.open(stream=data, filetype="pdf")
    scanned = [i for i in pages if not ocr.page_has_text(doc[i])]
    digital_only = not scanned
    if engine in ("auto", "pdf2docx") and digital_only:
        try:
            from pdf2docx import Converter
            with tempfile.TemporaryDirectory() as td:
                tmp = os.path.join(td, "in.pdf")
                with open(tmp, "wb") as f:
                    f.write(data)
                cv = Converter(tmp)
                try:
                    cv.convert(out_path, pages=pages)
                finally:
                    cv.close()
            return "pdf2docx"
        except Exception:
            if engine == "pdf2docx":
                raise
    models = build_models(data, pages, lang, progress, cancel)
    write_docx(models, out_path, keep_breaks)
    return "builtin"


def pdf_to_excel(data, out_path, pages, lang="ben+eng", mode="per_table", include_text=True,
                 numbers=True, progress=None, cancel=None):
    models = build_models(data, pages, lang, progress, cancel)
    return write_xlsx(models, out_path, mode, include_text, numbers, first_page=pages[0] + 1 if pages else 1)


def pdf_to_pptx(data, out_path, pages, lang="ben+eng", mode="exact", progress=None, cancel=None):
    models = build_models(data, pages, lang, progress, cancel)
    tmp = fitz.open(stream=data, filetype="pdf")
    write_pptx(models, tmp, out_path, mode, indices=pages)
