"""OCR through a bundled (or installed) Tesseract. Supports Bangla (ben) + English (eng)."""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pymupdf as fitz

from .settings import app_dir

_NOWIN = 0x08000000 if sys.platform == "win32" else 0


def find_tesseract():
    exe = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    cands = [app_dir() / "tesseract" / exe,
             app_dir() / "tools" / "tesseract" / exe]
    for c in cands:
        if c.exists():
            return str(c)
    w = shutil.which("tesseract")
    if w:
        return w
    for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
              r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(c):
            return c
    return None


def tessdata_dir(exe=None):
    exe = exe or find_tesseract()
    if not exe:
        return None
    d = os.path.join(os.path.dirname(exe), "tessdata")
    if os.path.isdir(d):
        return d
    for c in ("/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
              "/usr/share/tessdata", "/usr/local/share/tessdata"):
        if os.path.isdir(c):
            return c
    return None


def available_languages():
    d = tessdata_dir()
    if not d:
        return []
    return sorted(f[:-12] for f in os.listdir(d) if f.endswith(".traineddata") and f[:-12] != "osd")


def _run(args, timeout=300):
    exe = find_tesseract()
    if not exe:
        raise RuntimeError("no-tesseract")
    env = dict(os.environ)
    td = tessdata_dir(exe)
    if td:
        env["TESSDATA_PREFIX"] = td
    cmd = [exe] + args + (["--tessdata-dir", td] if td else [])
    return subprocess.run(cmd, capture_output=True, timeout=timeout, env=env, creationflags=_NOWIN)


def _ocr_one(png_path, out_base, lang, dpi, as_pdf, psm=None, textonly=False):
    args = [png_path, out_base, "-l", lang, "--dpi", str(dpi)]
    if psm:
        args += ["--psm", str(psm)]
    if textonly:
        args += ["-c", "textonly_pdf=1"]
    if as_pdf:
        args.append("pdf")
    r = _run(args)
    ext = ".pdf" if as_pdf else ".txt"
    if not os.path.exists(out_base + ext):
        raise RuntimeError(r.stderr.decode("utf-8", "ignore")[:400] or "ocr failed")
    return out_base + ext


def page_has_text(page, min_chars=8):
    return len(page.get_text("text").strip()) >= min_chars


def ocr_document(data: bytes, pages, lang="ben+eng", dpi=300, skip_text=True,
                 progress=None, cancel=None):
    """Return PDF bytes where chosen pages are replaced by a searchable (image + hidden
    text) version. Pages that already contain text are kept when skip_text is True."""
    src = fitz.open(stream=data, filetype="pdf")
    work = [i for i in pages if not (skip_text and page_has_text(src[i]))]
    rots = {i: src[i].rotation for i in work}
    results = {}
    with tempfile.TemporaryDirectory() as td:
        # render sequentially (PyMuPDF objects stay in this thread)
        imgs = {}
        for k, i in enumerate(work):
            if cancel and cancel():
                raise InterruptedError
            pix = src[i].get_pixmap(dpi=dpi, alpha=False)
            f = os.path.join(td, "p%05d.png" % i)
            pix.save(f)
            imgs[i] = f
            if progress:
                progress(k, len(work) * 2)
        done = [0]

        def job(i):
            if cancel and cancel():
                return i, None
            # upright pages: text-only layer is laid *under* the untouched original page
            out = _ocr_one(imgs[i], os.path.join(td, "o%05d" % i), lang, dpi, True, None, rots[i] == 0)
            done[0] += 1
            if progress:
                progress(len(work) + done[0], len(work) * 2)
            return i, out

        workers = max(1, min(4, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for i, out in ex.map(job, work):
                if out:
                    results[i] = out
        if cancel and cancel():
            raise InterruptedError
        out_doc = fitz.open()
        out_doc.insert_pdf(src)
        for i, path in results.items():
            r = fitz.open(path)
            if rots[i] == 0:
                pg = out_doc[i]
                pg.show_pdf_page(pg.rect, r, 0, overlay=False)
            else:  # rotated page: swap in the OCR page (looks identical, rotation is baked in)
                out_doc.insert_pdf(r, from_page=0, to_page=0, start_at=i + 1)
                out_doc.delete_page(i)
            r.close()
        try:
            out_doc.set_metadata(src.metadata)
            out_doc.set_toc(src.get_toc())
        except Exception:
            pass
        return out_doc.tobytes(garbage=3, deflate=True), len(results)


def ocr_text(png_path, lang="ben+eng", dpi=300, psm=None):
    with tempfile.TemporaryDirectory() as td:
        f = _ocr_one(png_path, os.path.join(td, "t"), lang, dpi, False, psm)
        with open(f, encoding="utf-8", errors="ignore") as fh:
            return fh.read()


def ocr_page_text(doc, index, lang="ben+eng", dpi=300):
    with tempfile.TemporaryDirectory() as td:
        f = os.path.join(td, "p.png")
        doc[index].get_pixmap(dpi=dpi, alpha=False).save(f)
        return ocr_text(f, lang, dpi)


def ocr_words(png_path, lang="ben+eng", dpi=300):
    """Run Tesseract in TSV mode. Returns a list of word dicts (pixel coordinates)."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, "t")
        args = [png_path, base, "-l", lang, "--dpi", str(dpi), "tsv"]
        r = _run(args)
        f = base + ".tsv"
        if not os.path.exists(f):
            raise RuntimeError(r.stderr.decode("utf-8", "ignore")[:400] or "ocr failed")
        words = []
        with open(f, encoding="utf-8", errors="ignore") as fh:
            next(fh, None)
            for line in fh:
                p = line.rstrip("\n").split("\t")
                if len(p) < 12 or p[0] != "5":
                    continue
                txt = p[11].strip()
                try:
                    conf = float(p[10])
                except ValueError:
                    conf = -1
                if not txt or conf < 0:
                    continue
                words.append(dict(block=int(p[2]), par=int(p[3]), line=int(p[4]), x=int(p[6]), y=int(p[7]),
                                  w=int(p[8]), h=int(p[9]), text=txt, conf=conf))
        return words
