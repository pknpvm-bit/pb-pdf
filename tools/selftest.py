"""Headless sanity test used by the build pipeline."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import pymupdf as fitz
from PySide6.QtWidgets import QApplication

app = QApplication([])
from pbpdf import i18n, ops, textutil
from pbpdf.mainwindow import MainWindow

d = fitz.open()
p = d.new_page()
p.insert_text((72, 100), "Self test", fontsize=18)
data = d.tobytes()
doc = ops.open_bytes(data)
ops.add_textbox(doc[0], fitz.Rect(72, 150, 300, 200), "আমার সোনার বাংলা", 16, (0, 0, 0))
ops.stamp_pages(doc, "{n}/{total}", "bottom-center", 10, (0, 0, 0), 20, [0])
assert len(ops.compress_bytes(ops.doc_bytes(doc), "medium")) > 100
for lang in ("bn", "en"):
    i18n.set_lang(lang)
    w = MainWindow()
    w.set_language(lang)
    w.close()
from pbpdf import convert
import tempfile
td = tempfile.mkdtemp()
src = ops.doc_bytes(doc)
convert.pdf_to_word(src, os.path.join(td, "a.docx"), [0], engine="builtin")
convert.pdf_to_excel(src, os.path.join(td, "a.xlsx"), [0])
convert.pdf_to_pptx(src, os.path.join(td, "a.pptx"), [0])
try:
    import pdf2docx  # noqa: F401
    convert.pdf_to_word(src, os.path.join(td, "b.docx"), [0], engine="pdf2docx")
except ImportError:
    print("pdf2docx missing (builtin engine will be used)")
d2 = ops.open_bytes(src)
blk = ops.find_block_at(d2[0], fitz.Point(80, 95))
if blk:
    ops.replace_block(d2[0], ops.block_info(blk), "edited", None, None)
ops.erase_rects(d2[0], [fitz.Rect(70, 150, 300, 200)])
assert len(ops.enhance_bytes(src, [0], "color", True, 100)[0]) > 100
from pbpdf import extras, gemini, translate, ai_ui, ui_extras  # noqa: F401
import numpy as np
assert extras.dewarp_image(np.full((300, 300, 3), 255, np.uint8))[1] is False
print("selftest OK")
