"""Online translation (free public endpoints) for selected text and whole PDFs."""
import concurrent.futures as cf
import json
import re
import time
import urllib.parse
import urllib.request

import pymupdf as fitz

from . import convert, gemini, ocr, ops
from .settings import settings

LANGS = [("bn", "বাংলা"), ("en", "English"), ("hi", "हिन्दी"), ("ur", "اردو"), ("as", "অসমীয়া"),
         ("ta", "தமிழ்"), ("te", "తెలుగు"), ("mr", "मराठी"), ("gu", "ગુજરાતી"), ("kn", "ಕನ್ನಡ"),
         ("ml", "മലയാളം"), ("pa", "ਪੰਜਾਬੀ"), ("ne", "नेपाली"), ("ar", "العربية"), ("fr", "Français"),
         ("de", "Deutsch"), ("es", "Español"), ("ru", "Русский"), ("zh-CN", "中文"), ("ja", "日本語")]
LANG_OPTIONS = [(n + "  (" + c + ")", c) for c, n in LANGS]
UA = {"User-Agent": "Mozilla/5.0 (PBPDF)"}
LANG_EN = {"bn": "Bengali", "en": "English", "hi": "Hindi", "ur": "Urdu", "as": "Assamese", "ta": "Tamil",
           "te": "Telugu", "mr": "Marathi", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi",
           "ne": "Nepali", "ar": "Arabic", "fr": "French", "de": "German", "es": "Spanish", "ru": "Russian",
           "zh-CN": "Chinese", "ja": "Japanese"}
_cache = {}


def use_gemini():
    return settings().get("translate_engine", "google") == "gemini" and bool(gemini.get_key())
_backend = None  # tests may replace this with fn(text, target, source) -> str


class TranslateError(Exception):
    pass


def set_backend(fn):
    global _backend
    _backend = fn


def _google(text, target, source):
    url = "https://translate.googleapis.com/translate_a/single?client=gtx&dt=t&sl=%s&tl=%s" % (
        source or "auto", target)
    data = urllib.parse.urlencode({"q": text}).encode()
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        j = json.loads(r.read().decode("utf-8"))
    return "".join(seg[0] for seg in j[0] if seg and seg[0])


def _mymemory(text, target, source):
    src = "en" if source in (None, "", "auto") else source
    url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(
        {"q": text[:480], "langpair": "%s|%s" % (src, target)})
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        j = json.loads(r.read().decode("utf-8"))
    out = j.get("responseData", {}).get("translatedText")
    if not out:
        raise TranslateError("empty")
    return out


def _chunks(text, limit=1800):
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"(?<=[\n.।!?])", text):
        if len(cur) + len(para) > limit and cur:
            parts.append(cur)
            cur = ""
        cur += para
    if cur:
        parts.append(cur)
    return parts


def translate_text(text, target="bn", source="auto"):
    """Translate text; raises TranslateError when offline / blocked."""
    text = text.strip()
    if not text:
        return ""
    key = (text, target, source)
    if key in _cache:
        return _cache[key]
    if use_gemini():
        try:
            res = gemini.translate(text, LANG_EN.get(target, target))
            _cache[key] = res
            return res
        except Exception:
            pass  # fall back to the free service below
    out = []
    for part in _chunks(text):
        last = None
        for attempt in range(3):
            try:
                if _backend:
                    res = _backend(part, target, source)
                else:
                    try:
                        res = _google(part, target, source)
                    except Exception as ex:  # fall back to MyMemory (short texts only)
                        last = ex
                        res = _mymemory(part, target, source)
                out.append(res)
                break
            except Exception as ex:
                last = ex
                time.sleep(1.2 * (attempt + 1))
        else:
            raise TranslateError(str(last))
    res = "".join(out)
    _cache[key] = res
    return res


def translate_many(texts, target, source="auto", workers=4, progress=None, cancel=None):
    """Translate a list of strings (skips numbers / empty), concurrently."""
    out = [None] * len(texts)
    todo = []
    for i, t in enumerate(texts):
        if not t.strip() or re.fullmatch(r"[\d\s.,:/%+\-–()]+", t.strip()):
            out[i] = t
        else:
            todo.append(i)
    done = [0]
    if use_gemini() and todo:
        try:
            names = LANG_EN.get(target, target)
            groups, cur, size = [], [], 0
            for i in todo:
                if cur and (size + len(texts[i]) > 5000 or len(cur) >= 40):
                    groups.append(cur)
                    cur, size = [], 0
                cur.append(i)
                size += len(texts[i])
            if cur:
                groups.append(cur)
            for g in groups:
                if cancel and cancel():
                    raise InterruptedError
                try:
                    res = gemini.translate_batch([texts[i] for i in g], names)
                except InterruptedError:
                    raise
                except Exception:
                    res = [translate_text(texts[i], target, source) for i in g]
                for i, r in zip(g, res):
                    out[i] = r
                done[0] += len(g)
                if progress:
                    progress(done[0], max(1, len(todo)))
            return out
        except InterruptedError:
            raise
        except Exception:
            pass

    def job(i):
        if cancel and cancel():
            raise InterruptedError
        r = translate_text(texts[i], target, source)
        done[0] += 1
        if progress:
            progress(done[0], max(1, len(todo)))
        return i, r

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for i, r in ex.map(job, todo):
            out[i] = r
    return out


# ------------------------------------------------------------ whole PDF
def _align_for(b, page_w):
    cx = (b.x0 + b.x1) / 2
    return 1 if (abs(cx - page_w / 2) < 8 and b.x0 > 20) else 0


def collect(models):
    """Flatten page models into text items [(page_idx, rect, text, size, color, bold, italic, align)]."""
    items = []
    for pi, m in enumerate(models):
        for b in m.blocks:
            text = " ".join(l.text.strip() for l in b.lines)
            s0 = b.lines[0].spans[0]
            items.append(dict(page=pi, rect=(b.x0, b.y0, b.x1, b.y1), text=text, size=s0.size,
                              color=tuple(c / 255 for c in s0.color), bold=s0.bold, italic=s0.italic,
                              align=_align_for(b, m.w), nlines=len(b.lines)))
        for t in m.tables:
            for cd in t.cells.values():
                if not cd["lines"]:
                    continue
                text = " ".join(l.text.strip() for l in cd["lines"])
                s0 = cd["lines"][0].spans[0]
                bb = cd["bbox"]
                items.append(dict(page=pi, rect=(bb[0] + 2, bb[1] + 2, bb[2] - 2, bb[3] - 2), text=text,
                                  size=s0.size, color=tuple(c / 255 for c in s0.color), bold=s0.bold,
                                  italic=s0.italic, align={"center": 1, "right": 2}.get(cd["align"], 0),
                                  nlines=len(cd["lines"])))
    return items


def prepare(data, pages, target, source, ocr_lang, progress=None, cancel=None):
    """Worker-thread stage: layout models, text-free page backgrounds, translations."""
    doc = fitz.open(stream=data, filetype="pdf")
    for p in doc:
        if p.rotation:
            p.set_rotation(0)
    flat = doc.tobytes()
    models = convert.build_models(flat, pages, ocr_lang,
                                  (lambda k, n: progress(k * 0.3, n)) if progress else None, cancel)
    tmp = fitz.open(stream=flat, filetype="pdf")
    backs = []
    for k, (i, m) in enumerate(zip(pages, models)):
        if cancel and cancel():
            raise InterruptedError
        backs.append(convert._page_background(tmp, i, m, dpi=150))
    items = collect(models)
    texts = translate_many([it["text"] for it in items], target, source, 4,
                           (lambda k, n: progress(0.3 * 1 + 0.7 * k / n, 1)) if progress else None, cancel)
    for it, t in zip(items, texts):
        it["translated"] = t
    sizes = [(m.w, m.h) for m in models]
    return dict(backs=backs, items=items, sizes=sizes)


def compose(prep, out_path, tick=None):
    """GUI-thread stage: draw translated text over text-free backgrounds."""
    out = fitz.open()
    by_page = {}
    for it in prep["items"]:
        by_page.setdefault(it["page"], []).append(it)
    for pi, ((w, h), (bg, ext)) in enumerate(zip(prep["sizes"], prep["backs"])):
        page = out.new_page(width=w, height=h)
        page.insert_image(page.rect, stream=bg)
        for it in by_page.get(pi, []):
            txt = it["translated"]
            if not txt.strip():
                continue
            ops.write_text_in_rect(page, fitz.Rect(it["rect"]), txt, it["size"], it["color"], it["bold"],
                                   it["italic"], "sans", it["align"], 0, fit=True)
        if tick:
            tick(pi + 1, len(prep["sizes"]))
    out.save(out_path, garbage=3, deflate=True)
    out.close()
