"""PDF operations built on PyMuPDF. All page coordinates passed in are *displayed*
(rotation-aware) coordinates unless a name says otherwise."""
import datetime
import io
import math
import os
import re
import shutil
import subprocess
import sys
import warnings

import pymupdf as fitz

from . import textutil

BASE14 = {
    ("sans", 0): "helv", ("sans", 1): "hebo", ("sans", 2): "heit", ("sans", 3): "hebi",
    ("serif", 0): "tiro", ("serif", 1): "tibo", ("serif", 2): "tiit", ("serif", 3): "tibi",
    ("mono", 0): "cour", ("mono", 1): "cobo", ("mono", 2): "coit", ("mono", 3): "cobi",
}


# ---------------------------------------------------------------- helpers
def parse_ranges(spec: str, n: int):
    """'1-3,5,8-' -> zero based page list. 'all' / '' -> all pages."""
    spec = (spec or "").strip().lower()
    if spec in ("", "all", "*"):
        return list(range(n))
    out = []
    for tok in re.split(r"[,\s;]+", spec):
        if not tok:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", tok)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else n
            step = 1 if a <= b else -1
            rng = range(a, b + step, step)
        elif tok.isdigit():
            rng = [int(tok)]
        else:
            raise ValueError(tok)
        for p in rng:
            if p < 1 or p > n:
                raise ValueError(str(p))
            out.append(p - 1)
    if not out:
        raise ValueError(spec)
    return out


def to_unrot(page, rect):
    r = fitz.Rect(rect) * page.derotation_matrix
    r.normalize()
    return r


def to_unrot_pt(page, pt):
    return fitz.Point(pt) * page.derotation_matrix


def to_disp(page, rect):
    r = fitz.Rect(rect) * page.rotation_matrix
    r.normalize()
    return r


def open_bytes(data: bytes, password: str = None):
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise PermissionError("password")
    return doc


def doc_bytes(doc, **kw) -> bytes:
    kw.setdefault("encryption", fitz.PDF_ENCRYPT_NONE)
    kw.setdefault("deflate", True)
    return doc.tobytes(**kw)


# ----------------------------------------------------- annotations (viewer)
def add_markup(page, kind, rects_disp, color, opacity=1.0):
    quads = [to_unrot(page, r) for r in rects_disp]
    if kind == "highlight":
        a = page.add_highlight_annot(quads=quads)
    elif kind == "underline":
        a = page.add_underline_annot(quads=quads)
    elif kind == "strike":
        a = page.add_strikeout_annot(quads=quads)
    else:
        a = page.add_squiggly_annot(quads=quads)
    a.set_colors(stroke=color)
    a.set_opacity(opacity)
    a.update()
    return a


def add_note(page, pt_disp, text):
    a = page.add_text_annot(to_unrot_pt(page, pt_disp), text, icon="Note")
    a.set_info(title="PB PDF")
    a.update()
    return a


def add_shape(page, kind, p0, p1, color, width=2.0, fill=False, opacity=1.0):
    if kind in ("line", "arrow"):
        a = page.add_line_annot(to_unrot_pt(page, p0), to_unrot_pt(page, p1))
        if kind == "arrow":
            a.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
        a.set_colors(stroke=color)
    else:
        r = to_unrot(page, fitz.Rect(p0, p1).normalize())
        a = page.add_rect_annot(r) if kind == "rect" else page.add_circle_annot(r)
        a.set_colors(stroke=color, fill=color if fill else None)
    a.set_border(width=width)
    a.set_opacity(opacity)
    a.update()
    return a


def add_ink(page, pts_disp, color, width=2.0, opacity=1.0):
    stroke = [tuple(to_unrot_pt(page, fitz.Point(p))) for p in pts_disp]
    if len(stroke) < 2:
        return None
    a = page.add_ink_annot([stroke])
    a.set_colors(stroke=color)
    a.set_border(width=width)
    a.set_opacity(opacity)
    a.update()
    return a


def add_redact(page, rect_disp):
    a = page.add_redact_annot(to_unrot(page, rect_disp), fill=(0, 0, 0))
    return a


def _wrap_lines(text, fontname, size, width):
    n = 0
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word).strip()
            if cur and fitz.get_text_length(trial, fontname=fontname, fontsize=size) > width:
                n += 1
                cur = word
            else:
                cur = trial
        n += 1
    return n


def insert_image_disp(page, rect_disp, png=None, path=None):
    rect = to_unrot(page, rect_disp)
    kw = dict(keep_proportion=True, rotate=page.rotation, overlay=True)
    if png is not None:
        return page.insert_image(rect, stream=png, **kw)
    return page.insert_image(rect, filename=path, **kw)


def add_textbox(page, rect_disp, text, size=14, color=(0, 0, 0), fill=None, border=False,
                bold=False):
    """Latin text -> editable FreeText annotation; other scripts (Bangla...) -> shaped image."""
    rect_disp = fitz.Rect(rect_disp).normalize()
    if textutil.needs_image(text):
        png, w, h = textutil.render_text_image(text, size, color, bold=bold,
                                               max_width_pt=max(rect_disp.width, 40),
                                               fill=fill, border=1.0 if border else 0.0,
                                               pad_pt=2 if (fill or border) else 0)
        r = fitz.Rect(rect_disp.x0, rect_disp.y0, rect_disp.x0 + w, rect_disp.y0 + h)
        return insert_image_disp(page, r, png=png)
    fname = "hebo" if bold else "helv"
    lines = _wrap_lines(text, fname, size, max(rect_disp.width - 6, 10))
    need_h = lines * size * 1.3 + 8
    if rect_disp.height < need_h:
        rect_disp.y1 = rect_disp.y0 + need_h
    a = page.add_freetext_annot(to_unrot(page, rect_disp), text, fontsize=size,
                                fontname=fname, text_color=color, fill_color=fill,
                                border_width=1 if border else 0, rotate=page.rotation)
    return a


def find_line(page, pt_disp):
    """Return the text line (dict) of the page under the displayed point, or None."""
    pt = to_unrot_pt(page, pt_disp)
    best = None
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            r = fitz.Rect(ln["bbox"])
            r.x0 -= 2
            r.x1 += 2
            r.y0 -= 1
            r.y1 += 1
            if r.contains(pt) and ln["spans"]:
                best = ln
    return best


def line_info(line):
    text = "".join(s["text"] for s in line["spans"])
    sp = line["spans"][0]
    return dict(text=text, size=sp["size"], color=sp["color"], font=sp["font"],
                flags=sp["flags"], origin=sp["origin"], bbox=line["bbox"], dir=line["dir"])


def _base_font(info):
    fl = info["flags"]
    fam = "mono" if fl & 8 else ("serif" if fl & 4 else "sans")
    name = info["font"].lower()
    if "courier" in name or "mono" in name:
        fam = "mono"
    elif "times" in name or "serif" in name and "sans" not in name:
        fam = "serif"
    style = (1 if (fl & 16 or "bold" in name) else 0) + (2 if (fl & 2 or "italic" in name or "oblique" in name) else 0)
    return BASE14[(fam, style)]


def replace_line(page, info, new_text, size=None, color=None):
    """Replace one text line: cover the old text, write the new text at the same place."""
    bbox = fitz.Rect(info["bbox"])
    size = size or info["size"]
    if color is None:
        c = info["color"]
        color = (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)
    # sample the background colour next to the text
    try:
        clip = fitz.Rect(bbox.x0 - 3, bbox.y0 - 1, bbox.x0 - 1, bbox.y0 + 1) & page.rect
        pix = page.get_pixmap(clip=clip if not clip.is_empty else bbox, dpi=72, alpha=False)
        bg = tuple(v / 255 for v in pix.pixel(0, 0)[:3])
    except Exception:
        bg = (1, 1, 1)
    page.add_redact_annot(bbox, fill=bg)
    kw = {}
    try:
        kw = dict(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        page.apply_redactions(**kw)
    except TypeError:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    if not new_text.strip():
        return
    if textutil.needs_image(new_text):
        png, w, h = textutil.render_text_image(new_text, size, color)
        r = fitz.Rect(bbox.x0, bbox.y0, bbox.x0 + w, bbox.y0 + h)
        insert_image_disp(page, to_disp(page, r), png=png)
        return
    dx, dy = info["dir"]
    rot = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}.get((round(dx), round(dy)), 0)
    page.insert_text(fitz.Point(info["origin"]), new_text, fontsize=size,
                     fontname=_base_font(info), color=color, rotate=rot)


# ------------------------------------------------------------ page edits
def rotate_pages(doc, pages, angle):
    for i in pages:
        p = doc[i]
        p.set_rotation((p.rotation + angle) % 360)


def delete_pages(doc, pages):
    if len(set(pages)) >= len(doc):
        raise ValueError("all")
    doc.delete_pages(sorted(set(pages)))


def insert_blank(doc, after, count=1):
    ref = doc[min(max(after, 0), len(doc) - 1)]
    w, h = ref.rect.width, ref.rect.height
    for k in range(count):
        doc.new_page(pno=after + 1 + k, width=w, height=h)


def insert_pdf_pages(doc, other_bytes, other_pw, after, src_pages):
    other = open_bytes(other_bytes, other_pw)
    first = True
    for pno in src_pages:
        doc.insert_pdf(other, from_page=pno, to_page=pno, start_at=after + 1)
        after += 1
    other.close()


def reorder_pages(doc, order):
    doc.select(order)


def duplicate_pages(doc, pages):
    for off, i in enumerate(sorted(set(pages))):
        src = i + off
        doc.fullcopy_page(src, src + 1 if src + 1 < len(doc) else -1)


def crop_pages(doc, pages, top, right, bottom, left):
    for i in pages:
        p = doc[i]
        d = p.rect
        nd = fitz.Rect(d.x0 + left, d.y0 + top, d.x1 - right, d.y1 - bottom)
        if nd.is_empty or nd.width < 20 or nd.height < 20:
            raise ValueError("too small")
        u = to_unrot(p, nd)
        cb = p.cropbox
        u = fitz.Rect(u.x0 + cb.x0, u.y0 + cb.y0, u.x1 + cb.x0, u.y1 + cb.y0)  # relative to media box
        p.set_cropbox(u)


def _is_blank(page, thr=250):
    if page.get_text("text").strip():
        return False
    if page.get_images() or page.get_drawings():
        pix = page.get_pixmap(dpi=24, colorspace=fitz.csGRAY, alpha=False)
        return min(pix.samples) >= thr if len(pix.samples) else True
    return True


def blank_pages(doc):
    return [i for i in range(len(doc)) if _is_blank(doc[i])]


def set_metadata(doc, meta: dict):
    m = dict(doc.metadata or {})
    m.update(meta)
    doc.set_metadata(m)


def apply_redactions(doc):
    n = 0
    for p in doc:
        reds = [a for a in p.annots() if a.type[0] == fitz.PDF_ANNOT_REDACT]
        if reds:
            n += len(reds)
            try:
                p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
            except TypeError:
                p.apply_redactions()
    return n


def count_redactions(doc):
    return sum(1 for p in doc for a in p.annots() if a.type[0] == fitz.PDF_ANNOT_REDACT)


def flatten(doc, annots=True, widgets=True):
    doc.bake(annots=annots, widgets=widgets)


# ------------------------------------------------- stamps / watermark / numbers
def stamp_image(doc, png, w_pt, h_pt, pages, mode="center", gap=40):
    xref = 0
    for i in pages:
        p = doc[i]
        r = p.rect
        if mode == "tile":
            y = r.y0 + gap / 2
            row = 0
            while y < r.y1:
                x = r.x0 + gap / 2 + (w_pt / 2 if row % 2 else 0)
                while x < r.x1:
                    rect = to_unrot(p, fitz.Rect(x, y, x + w_pt, y + h_pt))
                    xref = p.insert_image(rect, stream=png, rotate=p.rotation, overlay=True) if not xref else \
                        p.insert_image(rect, xref=xref, rotate=p.rotation, overlay=True)
                    x += w_pt + gap
                y += h_pt + gap
                row += 1
        else:
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            sc = min(1.0, (r.width * 0.95) / w_pt, (r.height * 0.95) / h_pt)
            ww, hh = w_pt * sc, h_pt * sc
            rect = to_unrot(p, fitz.Rect(cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2))
            xref = p.insert_image(rect, stream=png, rotate=p.rotation, overlay=True) if not xref else \
                p.insert_image(rect, xref=xref, rotate=p.rotation, overlay=True)


def watermark_text(doc, text, size, color, opacity, angle, pages, mode="center"):
    png, w, h = textutil.render_text_image(text, size, color, opacity=opacity, bold=True, angle=angle)
    stamp_image(doc, png, w, h, pages, mode)


def watermark_image(doc, path, scale_pct, opacity, pages, mode="center"):
    png, wpx, hpx = textutil.image_with_opacity(path, opacity)
    w = wpx * 0.75 * scale_pct / 100.0
    h = hpx * 0.75 * scale_pct / 100.0
    stamp_image(doc, png, w, h, pages, mode)


_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right")


def draw_text(page, text, pos, size, color, margin):
    r = page.rect
    if textutil.needs_image(text):
        png, w, h = textutil.render_text_image(text, size, color)
        wd, ht = w, h
    else:
        wd = fitz.get_text_length(text, fontname="helv", fontsize=size)
        ht = size * 1.2
    vert, horiz = pos.split("-")
    x = {"left": r.x0 + margin, "center": (r.x0 + r.x1) / 2 - wd / 2, "right": r.x1 - margin - wd}[horiz]
    y = r.y0 + margin if vert == "top" else r.y1 - margin - ht
    if textutil.needs_image(text):
        insert_image_disp(page, fitz.Rect(x, y, x + wd, y + ht), png=png)
    else:
        pt = to_unrot_pt(page, fitz.Point(x, y + size))
        page.insert_text(pt, text, fontsize=size, fontname="helv", color=color, rotate=page.rotation)


def stamp_pages(doc, template, pos, size, color, margin, pages, start=1, pad=0,
                bangla_digits=False, filename=""):
    total = len(doc)
    today = datetime.date.today().strftime("%d-%m-%Y")
    for k, i in enumerate(pages):
        n = start + k
        num = str(n).zfill(pad) if pad else str(n)
        txt = (template.replace("{n}", num).replace("{page}", num)
               .replace("{total}", str(total)).replace("{file}", filename)
               .replace("{date}", today))
        if bangla_digits:
            txt = txt.translate(_BN_DIGITS)
        draw_text(doc[i], txt, pos, size, color, margin)


# ------------------------------------------------------------- doc level
def merge_files(items, out_path, progress=None):
    """items: list of (path, password)."""
    out = fitz.open()
    for k, (path, pw) in enumerate(items):
        if progress:
            progress(k, len(items))
        with open(path, "rb") as f:
            d = open_bytes(f.read(), pw)
        out.insert_pdf(d)
        d.close()
    out.save(out_path, garbage=3, deflate=True)
    out.close()


def split_ranges(data, spec_groups, out_dir, base):
    doc = fitz.open(stream=data, filetype="pdf")
    files = []
    for k, grp in enumerate(spec_groups, 1):
        pages = parse_ranges(grp, len(doc))
        new = fitz.open()
        for p in pages:
            new.insert_pdf(doc, from_page=p, to_page=p)
        f = os.path.join(out_dir, "%s_part%02d.pdf" % (base, k))
        new.save(f, garbage=3, deflate=True)
        new.close()
        files.append(f)
    return files


def split_every(data, n, out_dir, base):
    doc = fitz.open(stream=data, filetype="pdf")
    files = []
    for k, start in enumerate(range(0, len(doc), n), 1):
        new = fitz.open()
        new.insert_pdf(doc, from_page=start, to_page=min(start + n, len(doc)) - 1)
        f = os.path.join(out_dir, "%s_part%02d.pdf" % (base, k))
        new.save(f, garbage=3, deflate=True)
        new.close()
        files.append(f)
    return files


def extract_pages_bytes(data, pages):
    doc = fitz.open(stream=data, filetype="pdf")
    new = fitz.open()
    for p in pages:
        new.insert_pdf(doc, from_page=p, to_page=p)
    return new.tobytes(garbage=3, deflate=True)


_COMPRESS = {"light": (250, 200, 85), "medium": (180, 130, 65), "strong": (120, 90, 45)}


def compress_bytes(data, level="medium"):
    doc = fitz.open(stream=data, filetype="pdf")
    thr, target, q = _COMPRESS.get(level, _COMPRESS["medium"])
    try:
        doc.rewrite_images(dpi_threshold=thr, dpi_target=target, quality=q)
    except Exception:
        pass
    try:
        doc.subset_fonts()
    except Exception:
        pass
    out = doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    doc.close()
    return out


def encrypt_bytes(data, user_pw, owner_pw=None, allow_print=True, allow_copy=True, allow_edit=False):
    doc = fitz.open(stream=data, filetype="pdf")
    perm = int(fitz.PDF_PERM_ACCESSIBILITY)
    if allow_print:
        perm |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    if allow_copy:
        perm |= fitz.PDF_PERM_COPY
    if allow_edit:
        perm |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE
    out = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user_pw,
                      owner_pw=owner_pw or user_pw, permissions=perm)
    doc.close()
    return out


def extract_text(doc, pages):
    parts = []
    for i in pages:
        parts.append("--- %d ---\n%s" % (i + 1, doc[i].get_text("text")))
    return "\n".join(parts)


def extract_images(data, pages, out_dir, base):
    doc = fitz.open(stream=data, filetype="pdf")
    seen, count = set(), 0
    for i in pages:
        for img in doc[i].get_images(full=True):
            xref = img[0]
            if xref in seen:
                continue
            seen.add(xref)
            try:
                pix = fitz.Pixmap(doc, xref)
                if pix.colorspace and pix.colorspace.n > 3:
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                if pix.alpha:
                    pix = fitz.Pixmap(pix, 0)
                count += 1
                pix.save(os.path.join(out_dir, "%s_p%d_%d.png" % (base, i + 1, count)))
            except Exception:
                continue
    return count


def pdf_to_images(data, pages, out_dir, base, dpi=150, fmt="png", progress=None, cancel=None):
    doc = fitz.open(stream=data, filetype="pdf")
    files = []
    for k, i in enumerate(pages):
        if cancel and cancel():
            break
        if progress:
            progress(k, len(pages))
        pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
        f = os.path.join(out_dir, "%s_%03d.%s" % (base, i + 1, "jpg" if fmt == "jpg" else "png"))
        pix.save(f)
        files.append(f)
    return files


PAGE_SIZES = {"a4": (595.28, 841.89), "letter": (612, 792), "a5": (419.53, 595.28)}


def images_to_pdf(paths, out_path, size="fit", margin=0, progress=None, cancel=None):
    """Photos / scans -> PDF. Honours EXIF rotation and accepts every format Qt can read."""
    from PySide6.QtGui import QImage, QImageReader
    out = fitz.open()
    for k, p in enumerate(paths):
        if cancel and cancel():
            break
        if progress:
            progress(k, len(paths))
        rd = QImageReader(p)
        rd.setAutoTransform(True)
        img = rd.read()
        if img.isNull():
            raise ValueError("%s: %s" % (os.path.basename(p), rd.errorString()))
        blob = textutil.qimage_bytes(img, "JPG", 92) if img.format() != QImage.Format_ARGB32 else textutil.qimage_bytes(img, "PNG")
        iw, ih = img.width(), img.height()
        if size == "fit":
            w, h = iw * 0.75, ih * 0.75
            if max(w, h) > 1600:
                f = 1600 / max(w, h)
                w, h = w * f, h * f
        else:
            w, h = PAGE_SIZES[size]
            if iw > ih:
                w, h = h, w
        page = out.new_page(width=w, height=h)
        page.insert_image(fitz.Rect(margin, margin, w - margin, h - margin), stream=blob, keep_proportion=True)
    out.save(out_path, garbage=3, deflate=True)
    out.close()


def open_any_as_pdf_bytes(path):
    """Open images / EPUB / XPS / SVG etc. and convert them to a PDF."""
    d = fitz.open(path)
    if d.is_pdf:
        return open(path, "rb").read()
    pdf = fitz.open("pdf", d.convert_to_pdf())
    return pdf.tobytes()


# --------------------------------------------------------------- conversion
def _soffice():
    for c in (shutil.which("soffice"), r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if c and os.path.exists(c):
            return c
    return None


def office_to_pdf(path, out_path):
    """Word / Excel / PowerPoint -> PDF using installed Microsoft Office or LibreOffice."""
    ext = os.path.splitext(path)[1].lower()
    path, out_path = os.path.abspath(path), os.path.abspath(out_path)
    if sys.platform == "win32":
        try:
            import pythoncom
            import win32com.client as wc
            pythoncom.CoInitialize()
            if ext in (".doc", ".docx", ".rtf", ".odt", ".txt"):
                app = wc.DispatchEx("Word.Application")
                app.Visible = False
                try:
                    d = app.Documents.Open(path, ReadOnly=True)
                    d.SaveAs2(out_path, FileFormat=17)
                    d.Close(False)
                finally:
                    app.Quit()
                return
            if ext in (".xls", ".xlsx", ".xlsm", ".csv"):
                app = wc.DispatchEx("Excel.Application")
                app.Visible = False
                app.DisplayAlerts = False
                try:
                    wb = app.Workbooks.Open(path, ReadOnly=True)
                    wb.ExportAsFixedFormat(0, out_path)
                    wb.Close(False)
                finally:
                    app.Quit()
                return
            if ext in (".ppt", ".pptx"):
                app = wc.DispatchEx("PowerPoint.Application")
                try:
                    pres = app.Presentations.Open(path, WithWindow=False)
                    pres.SaveAs(out_path, 32)
                    pres.Close()
                finally:
                    app.Quit()
                return
        except Exception:
            pass  # fall back to LibreOffice
    so = _soffice()
    if not so:
        raise RuntimeError("no-office")
    outdir = os.path.dirname(out_path)
    flags = 0x08000000 if sys.platform == "win32" else 0
    subprocess.run([so, "--headless", "--convert-to", "pdf", "--outdir", outdir, path],
                   check=True, timeout=300, creationflags=flags)
    produced = os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + ".pdf")
    if os.path.abspath(produced) != out_path:
        shutil.move(produced, out_path)


def pdf_to_word(data, out_path, pages=None):
    from pdf2docx import Converter  # optional dependency
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tmp = os.path.join(td, "in.pdf")
        with open(tmp, "wb") as f:
            f.write(data)
        cv = Converter(tmp)
        try:
            cv.convert(out_path, pages=pages)
        finally:
            cv.close()


# ------------------------------------------------------------------ compare
def compare_html(data_a, data_b, name_a="A", name_b="B"):
    import difflib
    from html import escape
    a = fitz.open(stream=data_a, filetype="pdf")
    b = fitz.open(stream=data_b, filetype="pdf")
    out, changed = [], 0
    for i in range(max(len(a), len(b))):
        ta = a[i].get_text("text").splitlines() if i < len(a) else []
        tb = b[i].get_text("text").splitlines() if i < len(b) else []
        diff = [l for l in difflib.unified_diff(ta, tb, lineterm="", n=0) if not l.startswith(("---", "+++", "@@"))]
        if diff:
            changed += 1
            out.append("<h3>Page %d</h3>" % (i + 1))
            for l in diff:
                col = "#c62828" if l.startswith("-") else "#2e7d32"
                out.append('<div style="color:%s"><b>%s</b> %s</div>' % (col, l[0], escape(l[1:])))
    if not out:
        out.append("<p><b>Identical text.</b></p>")
    head = "<p>%s: %d pages &nbsp;|&nbsp; %s: %d pages &nbsp;|&nbsp; changed pages: %d</p>" % (
        escape(name_a), len(a), escape(name_b), len(b), changed)
    return head + "".join(out), changed


# ------------------------------------------------------------------ deskew
def estimate_skew(gray):
    """Estimate page skew in degrees (projection-profile search). gray: 2-D uint8 array."""
    import numpy as np
    ys, xs = np.nonzero(gray < 150)
    if len(xs) < 200:
        return 0.0
    if len(xs) > 120000:
        idx = np.random.default_rng(1).choice(len(xs), 120000, replace=False)
        ys, xs = ys[idx], xs[idx]
    xs = xs.astype(np.float32) - gray.shape[1] / 2.0
    ys = ys.astype(np.float32)

    def score(a):
        r = ys - xs * np.tan(np.radians(a))
        r = np.round(r - r.min()).astype(np.int64)
        prof = np.bincount(r).astype(np.float64)
        return float((prof ** 2).sum())

    best = max(np.arange(-7.0, 7.01, 0.5), key=score)
    best = max(np.arange(best - 0.5, best + 0.51, 0.1), key=score)
    return float(best)


def deskew_bytes(data, pages, progress=None, cancel=None, dpi=200):
    """Straighten scanned (image-only) pages. Returns (bytes, number_of_pages_changed)."""
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QTransform
    src = fitz.open(stream=data, filetype="pdf")
    changed = 0
    for k, i in enumerate(pages):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(pages))
        page = src[i]
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w)
        small = arr[::3, ::3]
        ang = estimate_skew(small)
        if abs(ang) < 0.15:
            continue
        rgb = page.get_pixmap(dpi=dpi, alpha=False)
        img = QImage(rgb.samples, rgb.width, rgb.height, rgb.stride, QImage.Format_RGB888).copy()
        rot = img.transformed(QTransform().rotate(ang), Qt.SmoothTransformation)
        out = QImage(img.size(), QImage.Format_RGB888)
        out.fill(QColor(255, 255, 255))
        p = QPainter(out)
        p.drawImage((img.width() - rot.width()) // 2, (img.height() - rot.height()) // 2, rot)
        p.end()
        jpg = textutil.qimage_bytes(out, "JPG", 88)
        rotation = page.rotation
        new = src.new_page(pno=i + 1, width=page.mediabox.width, height=page.mediabox.height)
        new.set_rotation(rotation)
        insert_image_disp(new, new.rect, png=jpg)
        src.delete_page(i)
        changed += 1
    return src.tobytes(garbage=3, deflate=True), changed


# ====================================================== text editing (v1.1)
def is_scanned_page(page):
    """True when one image covers most of the page (scan / photo PDF)."""
    try:
        area = page.rect.width * page.rect.height
        cov = 0.0
        for info in page.get_image_info():
            r = fitz.Rect(info["bbox"]) & page.rect
            cov = max(cov, r.width * r.height / max(1.0, area))
        return cov > 0.6
    except Exception:
        return False


def sample_bg(page, rect_unrot):
    """Median colour of a thin frame just outside the rectangle (the paper colour)."""
    try:
        r = fitz.Rect(rect_unrot)
        big = fitz.Rect(r.x0 - 4, r.y0 - 4, r.x1 + 4, r.y1 + 4) & page.rect
        pix = page.get_pixmap(clip=big, dpi=72, alpha=False)
        import numpy as np
        a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
        edge = np.concatenate([a[0:2].reshape(-1, 3), a[-2:].reshape(-1, 3),
                               a[:, 0:2].reshape(-1, 3), a[:, -2:].reshape(-1, 3)])
        med = np.median(edge, axis=0)
        return tuple(float(v) / 255.0 for v in med)
    except Exception:
        return (1.0, 1.0, 1.0)


def _apply_local(page, items, pixels):
    """Apply redaction fills for items=[(rect_unrot, fill)] without touching the user's pending
    redaction marks."""
    pending = []
    for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
        pending.append(fitz.Rect(a.rect))
        page.delete_annot(a)
    for r, fill in items:
        page.add_redact_annot(r, fill=fill)
    try:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS if pixels else fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    except TypeError:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS if pixels else fitz.PDF_REDACT_IMAGE_NONE)
    for r in pending:
        page.add_redact_annot(r, fill=(0, 0, 0))


def erase_rects(page, rects_disp):
    """Remove text/ink under rectangles and paint the paper colour (works on scans too)."""
    items = []
    for rd in rects_disp:
        r = to_unrot(page, rd)
        items.append((r, sample_bg(page, r)))
    _apply_local(page, items, is_scanned_page(page))


def find_block_at(page, pt_disp):
    pt = to_unrot_pt(page, pt_disp)
    best = None
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        r = fitz.Rect(b["bbox"])
        r.x0 -= 3
        r.x1 += 3
        r.y0 -= 2
        r.y1 += 2
        if r.contains(pt) and b["lines"]:
            best = b
    return best


def block_info(b):
    lines = []
    for ln in b["lines"]:
        lines.append("".join(s["text"] for s in ln["spans"]))
    sp = b["lines"][0]["spans"][0]
    pitch = None
    if len(b["lines"]) > 1:
        pitch = (b["lines"][-1]["bbox"][1] - b["lines"][0]["bbox"][1]) / (len(b["lines"]) - 1)
    return dict(text="\n".join(lines), size=sp["size"], color=sp["color"], font=sp["font"], flags=sp["flags"],
                origin=sp["origin"], bbox=b["bbox"], dir=b["lines"][0]["dir"], pitch=pitch,
                nlines=len(lines))


def _fit_image(text, rect, size, color, bold, italic, min_size=5):
    s = size
    while True:
        png, w, h = textutil.render_text_image(text, s, color, bold=bold, italic=italic,
                                               max_width_pt=max(10, rect.width))
        if h <= rect.height * 1.02 + 2 or s <= min_size:
            return png, w, h
        s -= 0.5


def write_text_in_rect(page, rect_unrot, text, size, color, bold=False, italic=False,
                       family="sans", align=0, rot=0, fit=True):
    """Write (wrapped) text into a rectangle given in unrotated page coordinates."""
    rect = fitz.Rect(rect_unrot)
    if textutil.needs_image(text):
        if fit:
            png, w, h = _fit_image(text, rect, size, color, bold, italic)
        else:
            png, w, h = textutil.render_text_image(text, size, color, bold=bold, italic=italic,
                                                   max_width_pt=max(10, rect.width))
        r = fitz.Rect(rect.x0, rect.y0, rect.x0 + w, rect.y0 + h)
        insert_image_disp(page, to_disp(page, r), png=png)
        return
    fname = BASE14[(family, (1 if bold else 0) + (2 if italic else 0))]
    s = size
    box = fitz.Rect(rect.x0, rect.y0, rect.x1 + 3, rect.y1 + (0 if fit else 4000))
    while True:
        # test fit on a scratch page first so a failed attempt does not leave text behind
        tmp = fitz.open()
        tp = tmp.new_page(width=page.mediabox.width, height=page.mediabox.height)
        res = tp.insert_textbox(box, text, fontsize=s, fontname=fname, color=color, align=align, rotate=rot)
        tmp.close()
        if res >= 0 or s <= 5 or not fit:
            break
        s -= 0.5
    page.insert_textbox(box, text, fontsize=s, fontname=fname, color=color, align=align, rotate=rot)


def replace_block(page, info, new_text, size=None, color=None, bold=None, italic=None, family=None, align=0):
    bbox = fitz.Rect(info["bbox"])
    size = size or info["size"]
    if color is None:
        c = info["color"]
        color = (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)
    fl = info["flags"]
    name = info["font"].lower()
    if bold is None:
        bold = bool(fl & 16) or "bold" in name
    if italic is None:
        italic = bool(fl & 2) or "italic" in name or "oblique" in name
    if family is None:
        family = "mono" if (fl & 8 or "courier" in name or "mono" in name) else \
            ("serif" if (fl & 4 or "times" in name) and "sans" not in name else "sans")
    items = [(bbox, sample_bg(page, bbox))]
    _apply_local(page, items, is_scanned_page(page))
    if not new_text.strip():
        return
    dx, dy = info["dir"]
    rot = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}.get((round(dx), round(dy)), 0)
    write_text_in_rect(page, bbox, new_text, size, color, bold, italic, family, align, rot, fit=True)


def replace_area(page, rect_disp, text, size, color, bold=False, fill=None):
    r = to_unrot(page, rect_disp)
    _apply_local(page, [(r, sample_bg(page, r))], is_scanned_page(page))
    if text.strip():
        write_text_in_rect(page, r, text, size, color, bold, False, "sans", 0, page.rotation, fit=True)


def replace_text(doc, find, repl, pages, whole_word=False):
    """Find & replace text, keeping each hit's size / colour. Returns number of replacements."""
    count = 0
    for i in pages:
        page = doc[i]
        hits = page.search_for(find)
        if not hits:
            continue
        pixels = is_scanned_page(page)
        jobs = []
        for r in hits:
            info = None
            try:
                for b in page.get_text("dict", clip=r)["blocks"]:
                    if b.get("type") != 0:
                        continue
                    for ln in b["lines"]:
                        for sp in ln["spans"]:
                            if fitz.Rect(sp["bbox"]).intersects(r) and info is None:
                                info = sp
            except Exception:
                pass
            jobs.append((r, info))
        _apply_local(page, [(r, sample_bg(page, r)) for r, _ in jobs], pixels)
        for r, sp in jobs:
            size = sp["size"] if sp else max(8.0, r.height * 0.8)
            c = sp["color"] if sp else 0
            color = (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)
            bold = bool(sp and (sp["flags"] & 16 or "bold" in sp["font"].lower()))
            italic = bool(sp and (sp["flags"] & 2 or "italic" in sp["font"].lower()))
            if textutil.needs_image(repl):
                png, w, h = textutil.render_text_image(repl, size, color, bold=bold, italic=italic)
                rr = fitz.Rect(r.x0, r.y0, r.x0 + w, r.y0 + h)
                insert_image_disp(page, to_disp(page, rr), png=png)
            else:
                origin = sp["origin"] if sp else (r.x0, r.y1 - 2)
                fam = "serif" if sp and "times" in sp["font"].lower() else ("mono" if sp and "cour" in sp["font"].lower() else "sans")
                page.insert_text(fitz.Point(origin), repl, fontsize=size,
                                 fontname=BASE14[(fam, (1 if bold else 0) + (2 if italic else 0))], color=color,
                                 rotate=page.rotation)
            count += 1
    return count


# ------------------------------------------------------ scan enhancement
def _box(a, k):
    """Box blur of a 2-D float array using an integral image."""
    import numpy as np
    k = max(3, k | 1)
    r = k // 2
    p = np.pad(a, r, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    h, w = a.shape
    s = c[k:k + h, k:k + w] - c[0:h, k:k + w] - c[k:k + h, 0:w] + c[0:h, 0:w]
    return s / (k * k)


def enhance_array(rgb, mode="color"):
    import numpy as np
    gray = rgb.astype(np.float32).mean(axis=2)
    small = gray[::6, ::6]
    pad = np.pad(small, 2, mode="edge")
    dil = small.copy()
    for dy in range(5):
        for dx in range(5):
            dil = np.maximum(dil, pad[dy:dy + small.shape[0], dx:dx + small.shape[1]])
    bgs = _box(dil, 13)
    bg = np.repeat(np.repeat(bgs, 6, axis=0), 6, axis=1)[:gray.shape[0], :gray.shape[1]]
    bg = np.maximum(bg, 40.0)
    if mode == "color":
        scale = (255.0 / bg)[:, :, None]
        out = np.clip(rgb.astype(np.float32) * scale, 0, 255)
        lo, hi = min(float(np.percentile(out, 0.5)), 80.0), 255.0
        out = np.clip((out - lo) * (255.0 / max(1.0, hi - lo)), 0, 255)
        return out.astype(np.uint8)
    norm = np.clip(gray / bg * 255.0, 0, 255)
    if mode == "gray":
        lo = min(float(np.percentile(norm, 0.5)), 80.0)
        norm = np.clip((norm - lo) * (255.0 / max(1.0, 255 - lo)), 0, 255)
        return np.stack([norm] * 3, axis=2).astype(np.uint8)
    # black & white: Otsu on the normalised page
    hist, _ = np.histogram(norm, bins=256, range=(0, 256))
    tot = norm.size
    sum_all = float((np.arange(256) * hist).sum())
    wb, sb, best, thr = 0, 0.0, -1.0, 128
    for t in range(256):
        wb += hist[t]
        if wb == 0:
            continue
        wf = tot - wb
        if wf == 0:
            break
        sb += t * hist[t]
        m1, m2 = sb / wb, (sum_all - sb) / wf
        v = wb * wf * (m1 - m2) ** 2
        if v > best:
            best, thr = v, t
    thr = min(thr * 1.05 + 5, 235)
    out = np.where(norm > thr, 255, 0).astype(np.uint8)
    return np.stack([out] * 3, axis=2)


def enhance_bytes(data, pages, mode="color", straighten=True, dpi=200, progress=None, cancel=None):
    """Clean up photographed / scanned pages: remove shadows, whiten paper, optional straighten."""
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QTransform
    src = fitz.open(stream=data, filetype="pdf")
    changed = 0
    for k, i in enumerate(pages):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(pages))
        page = src[i]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3)
        out = enhance_array(arr, mode)
        h, w = out.shape[:2]
        img = QImage(out.data, w, h, w * 3, QImage.Format_RGB888).copy()
        if straighten:
            ang = estimate_skew(out[::3, ::3, 0])
            if abs(ang) >= 0.15:
                rot = img.transformed(QTransform().rotate(ang), Qt.SmoothTransformation)
                canvas = QImage(img.size(), QImage.Format_RGB888)
                canvas.fill(QColor(255, 255, 255))
                p = QPainter(canvas)
                p.drawImage((w - rot.width()) // 2, (h - rot.height()) // 2, rot)
                p.end()
                img = canvas
        fmt, q = ("PNG", -1) if mode == "bw" else ("JPG", 88)
        blob = textutil.qimage_bytes(img, fmt, q)
        rotation = page.rotation
        new = src.new_page(pno=i + 1, width=page.mediabox.width, height=page.mediabox.height)
        new.set_rotation(rotation)
        insert_image_disp(new, new.rect, png=blob)
        src.delete_page(i)
        changed += 1
    return src.tobytes(garbage=3, deflate=True), changed
