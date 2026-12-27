"""Write a smaller copy of a PDF; the original is never changed."""
from pathlib import Path
import pymupdf as fitz


def shrink(path, folder=None):
    src = Path(path)
    folder = Path(folder) if folder else src.parent
    folder.mkdir(exist_ok=True)
    out, i = folder / f"{src.stem}_small.pdf", 2
    while out.exists():
        out, i = folder / f"{src.stem}_small{i}.pdf", i + 1
    with fitz.open(src) as d:
        if d.needs_pass or d.get_sigflags() > 0:
            raise ValueError("পাসওয়ার্ড বা সই করা PDF বাদ দেওয়া হলো")
        d.rewrite_images(dpi_threshold=160, dpi_target=120, quality=70)
        d.save(out, garbage=4, deflate=True)
    return out
