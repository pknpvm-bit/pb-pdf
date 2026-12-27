"""v1.2 extras: compress to a target size, auto-crop photos, auto-redact, split by text, batch."""
import os
import re

import numpy as np
import pymupdf as fitz

from . import convert, ocr, ops, textutil

# ------------------------------------------------------ compress to size
_STEPS = [(250, 200, 85), (180, 150, 70), (140, 120, 60), (120, 100, 50), (100, 85, 42), (85, 72, 35), (72, 60, 28)]


def compress_to_target(data, target_bytes, progress=None, cancel=None):
    """Try stronger and stronger image compression until the file is below target_bytes.
    Returns (bytes, reached_target)."""
    best = data
    for k, (thr, tgt, q) in enumerate(_STEPS):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(_STEPS) + 1)
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            doc.rewrite_images(dpi_threshold=thr, dpi_target=tgt, quality=q)
        except Exception:
            pass
        try:
            doc.subset_fonts()
        except Exception:
            pass
        out = doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
        if len(out) < len(best):
            best = out
        if len(best) <= target_bytes:
            return best, True
    # last resort: rebuild pages as JPEG pictures (text becomes non-selectable)
    src = fitz.open(stream=data, filetype="pdf")
    for dpi, q in ((110, 55), (90, 45), (72, 35)):
        if cancel and cancel():
            raise InterruptedError
        out = fitz.open()
        for page in src:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            np_ = out.new_page(width=page.rect.width, height=page.rect.height)
            np_.insert_image(np_.rect, stream=pix.tobytes("jpg", jpg_quality=q))
        blob = out.tobytes(garbage=3, deflate=True)
        if len(blob) < len(best):
            best = blob
        if len(best) <= target_bytes:
            return best, True
    return best, len(best) <= target_bytes


# ------------------------------------------------------------- auto crop
def _order(pts):
    pts = np.array(pts, dtype=np.float32).reshape(4, 2)
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], dtype=np.float32)


def find_document_quad(rgb):
    """Corner points of the sheet of paper in a photo (numpy RGB array) or None."""
    import cv2
    h, w = rgb.shape[:2]
    sc = 900.0 / max(h, w)
    small = cv2.resize(rgb, (int(w * sc), int(h * sc))) if sc < 1 else rgb.copy()
    sc = small.shape[1] / w
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    area_img = small.shape[0] * small.shape[1]
    cands = []
    edges = cv2.dilate(cv2.Canny(blur, 40, 140), np.ones((3, 3), np.uint8), iterations=2)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    for mask in (edges, th, 255 - th):
        cs, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cs, key=cv2.contourArea, reverse=True)[:5]:
            a = cv2.contourArea(c)
            if a < 0.2 * area_img or a > 0.985 * area_img:
                continue
            peri = cv2.arcLength(c, True)
            ap = cv2.approxPolyDP(c, 0.02 * peri, True)
            if len(ap) == 4 and cv2.isContourConvex(ap):
                cands.append((a, ap.reshape(4, 2)))
                break
            box = cv2.boxPoints(cv2.minAreaRect(c))
            cands.append((a * 0.9, box))
            break
    if not cands:
        return None
    cands.sort(key=lambda t: -t[0])
    return _order(cands[0][1] / sc)


def autocrop_bytes(data, pages, dpi=200, progress=None, cancel=None):
    """Detect the paper in each (photographed) page, cut it out and straighten the perspective."""
    import cv2
    src = fitz.open(stream=data, filetype="pdf")
    changed = 0
    for k, i in enumerate(pages):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(pages))
        page = src[i]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3)
        quad = find_document_quad(rgb)
        if quad is None:
            continue
        tl, tr, br, bl = quad
        ww = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
        hh = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
        if ww < 200 or hh < 200:
            continue
        M = cv2.getPerspectiveTransform(quad, np.array([[0, 0], [ww - 1, 0], [ww - 1, hh - 1], [0, hh - 1]], np.float32))
        warped = cv2.warpPerspective(rgb, M, (ww, hh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(warped, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            continue
        w_pt = page.rect.width
        new = src.new_page(pno=i + 1, width=w_pt, height=w_pt * hh / ww)
        new.insert_image(new.rect, stream=buf.tobytes())
        src.delete_page(i)
        changed += 1
    return src.tobytes(garbage=3, deflate=True), changed


# ---------------------------------------------------------- auto redact
PRESETS = {
    "phone": r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)",
    "aadhaar": r"(?<!\d)\d{4}\s?\d{4}\s?\d{4}(?!\d)",
    "email": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "pan": r"\b[A-Z]{5}\d{4}[A-Z]\b",
}


def mark_redactions(doc, terms, presets, pages):
    """Add redaction marks over every match. Returns the number of marks."""
    n = 0
    pats = [re.compile(PRESETS[p]) for p in presets if p in PRESETS]
    for i in pages:
        page = doc[i]
        text = page.get_text("text")
        found = set(t for t in terms if t.strip())
        for rx in pats:
            for m in rx.finditer(text):
                found.add(m.group(0).strip())
        for s in found:
            for r in page.search_for(s):
                page.add_redact_annot(r, fill=(0, 0, 0))
                n += 1
    return n


# ----------------------------------------------------- split by page text
def _safe(name, maxlen=60):
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name).strip(" .")
    name = re.sub(r"\s+", " ", name)
    return name[:maxlen] or "page"


def split_by_text(data, out_dir, mode="first_line", keyword="", per=1, prefix="", progress=None, cancel=None):
    """One PDF per page (or per N pages) named from the page text. Returns the list of files."""
    doc = fitz.open(stream=data, filetype="pdf")
    files, used = [], set()
    for k, start in enumerate(range(0, len(doc), per)):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, max(1, (len(doc) + per - 1) // per))
        text = doc[start].get_text("text")
        name = ""
        if mode == "keyword" and keyword:
            m = re.search(re.escape(keyword) + r"\s*[:\-–]?\s*(.+)", text)
            name = m.group(1) if m else ""
        elif mode == "first_line":
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            name = lines[0] if lines else ""
        name = _safe(name) if name else "page_%03d" % (start + 1)
        base = prefix + name
        final, c = base, 2
        while final.lower() in used:
            final = "%s_%d" % (base, c)
            c += 1
        used.add(final.lower())
        new = fitz.open()
        new.insert_pdf(doc, from_page=start, to_page=min(start + per, len(doc)) - 1)
        f = os.path.join(out_dir, final + ".pdf")
        new.save(f, garbage=3, deflate=True)
        new.close()
        files.append(f)
    return files


# ------------------------------------------------------------------ batch
BATCH_ACTIONS = ("ocr", "compress", "word", "excel", "pptx", "text")


def list_pdfs(folder, recursive=True):
    out = []
    if recursive:
        for root, _d, fs in os.walk(folder):
            out += [os.path.join(root, f) for f in fs if f.lower().endswith(".pdf")]
    else:
        out = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".pdf")]
    return sorted(out)


def run_batch(files, action, out_dir, lang="ben+eng", level="medium", progress=None, cancel=None):
    """Apply one action to many PDFs. Returns [(file, ok, message)]."""
    results = []
    for k, f in enumerate(files):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(files))
        base = os.path.splitext(os.path.basename(f))[0]
        try:
            data = open(f, "rb").read()
            doc = fitz.open(stream=data, filetype="pdf")
            if doc.needs_pass:
                raise RuntimeError("password")
            pages = list(range(len(doc)))
            if action == "ocr":
                out, n = ocr.ocr_document(data, pages, lang, 300, True, None, cancel)
                open(os.path.join(out_dir, base + "_ocr.pdf"), "wb").write(out)
            elif action == "compress":
                open(os.path.join(out_dir, base + "_small.pdf"), "wb").write(ops.compress_bytes(data, level))
            elif action == "word":
                convert.pdf_to_word(data, os.path.join(out_dir, base + ".docx"), pages, lang, True, "auto", None, cancel)
            elif action == "excel":
                convert.pdf_to_excel(data, os.path.join(out_dir, base + ".xlsx"), pages, lang, cancel=cancel)
            elif action == "pptx":
                convert.pdf_to_pptx(data, os.path.join(out_dir, base + ".pptx"), pages, lang, "exact", cancel=cancel)
            elif action == "text":
                open(os.path.join(out_dir, base + ".txt"), "w", encoding="utf-8").write(ops.extract_text(doc, pages))
            results.append((f, True, ""))
        except InterruptedError:
            raise
        except Exception as ex:
            results.append((f, False, "%s" % ex))
    return results


# ------------------------------------------------------ search many files
def search_file(path, term, limit=200):
    """Yield (page_no, snippet) for each hit in one PDF (text layer)."""
    hits = []
    doc = fitz.open(path)
    if doc.needs_pass:
        return hits
    for i, page in enumerate(doc):
        for r in page.search_for(term):
            try:
                snip = " ".join(page.get_textbox(fitz.Rect(r.x0 - 80, r.y0 - 2, r.x1 + 100, r.y1 + 2)).split())
            except Exception:
                snip = ""
            hits.append((i + 1, snip[:120]))
            if len(hits) >= limit:
                return hits
    return hits


# ------------------------------------------------------------- dewarp
def _line_curves(gray):
    """Fit y = f(x) through every detected text line. Returns list of (x0, x1, poly)."""
    import cv2
    h, w = gray.shape
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    # join words into one blob per text line
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, w // 18), 3))
    blobs = cv2.dilate(bw, k, iterations=2)
    blobs = cv2.erode(blobs, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3)), iterations=1)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(blobs, connectivity=8)
    curves = []
    for i in range(1, n):
        x, y, bw_, bh, area = stats[i]
        if bw_ < 0.18 * w or bh > 0.09 * h or bh < 6:
            continue
        mask = labels[:, x:x + bw_] == i
        cols = np.where(mask.any(axis=0))[0]
        if len(cols) < 40:
            continue
        ys = np.array([np.where(mask[:, c])[0].mean() for c in cols])
        deg = 3 if len(cols) > 0.3 * w else 2
        poly = np.polyfit(cols + x, ys, deg)
        curves.append((int(x), int(x + bw_), poly))
    return curves


def dewarp_image(rgb):
    """Straighten gently curved text lines (page curl / wavy paper). Returns (image, changed)."""
    import cv2
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    curves = _line_curves(gray)
    if len(curves) < 6:
        return rgb, False
    xs = np.arange(w, dtype=np.float32)
    yref, deltas = [], []
    for x0, x1, poly in curves:
        xc = np.clip(xs, x0, x1 - 1)
        f = np.polyval(poly, xc)
        ym = float(np.polyval(poly, (x0 + x1) / 2.0))
        yref.append(ym)
        deltas.append(f - ym)
    order = np.argsort(yref)
    yref = np.array(yref, dtype=np.float32)[order]
    deltas = np.array(deltas, dtype=np.float32)[order]
    if np.abs(deltas).max() < 6.0:
        return rgb, False
    ygrid = np.arange(h, dtype=np.float32)
    delta_map = np.zeros((h, w), np.float32)
    for x in range(w):
        delta_map[:, x] = np.interp(ygrid, yref, deltas[:, x])
    delta_map = cv2.GaussianBlur(delta_map, (0, 0), sigmaX=max(8, w / 60.0), sigmaY=max(8, h / 80.0))
    map_x = np.tile(xs, (h, 1))
    map_y = ygrid[:, None] + delta_map
    out = cv2.remap(rgb, map_x, map_y.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, True


def dewarp_bytes(data, pages, dpi=200, progress=None, cancel=None):
    import cv2
    src = fitz.open(stream=data, filetype="pdf")
    changed = 0
    for k, i in enumerate(pages):
        if cancel and cancel():
            raise InterruptedError
        if progress:
            progress(k, len(pages))
        page = src[i]
        if not ops.is_scanned_page(page):  # only photographed / scanned pages, never clean digital ones
            continue
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3).copy()
        out, ok = dewarp_image(rgb)
        if not ok:
            continue
        good, buf = cv2.imencode(".jpg", cv2.cvtColor(out, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not good:
            continue
        new = src.new_page(pno=i + 1, width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=buf.tobytes())
        src.delete_page(i)
        changed += 1
    return src.tobytes(garbage=3, deflate=True), changed
