"""Bijoy (SutonnyMJ) text to Unicode. The source document is never changed."""
import re
from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout
from .strings import STR

STR["x.bijoy"] = ("Bijoy to Unicode", "Bijoy থেকে Unicode")

MAP = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ_`abcdefghijklmnopqrstu",
               "অ ই ঈ উ ঊ ঋ এ ঐ ও ঔ ক খ গ ঘ ঙ চ ছ জ ঝ ঞ ট ঠ ড ঢ ণ ত থ দ ধ ন প ফ ব ভ ম য র ল শ ষ স হ ড় ঢ় য় ৎ ং ঃ ঁ".split()))
# the zip above starts at "A" = অ; the other letters follow the keyboard order
MAP.update(zip("0123456789", "০১২৩৪৫৬৭৮৯"))
MAP.update({"v": "া", "w": "ি", "x": "ী", "y": "ু", "z": "ু", "~": "ূ", "„": "ৃ", "†": "ে", "‡": "ে",
            "ˆ": "ৈ", "‰": "ৈ", "Š": "ৗ", "&": "্", "|": "।", "©": "\x01", "ª": "্র", "Ö": "্র", "«": "্র",
            "¨": "্য", "Ô": "‘", "Õ": "’", "Ò": "“", "Ó": "”", "¡": "্ব"})
MAP.update(zip("°±³¶·¸»¼½¾ÁÂÃÄÅÆÇÈÉËÌÎÏ×ØÙÚÛÜÝÞßàáâãäåçèéêëìíîïðòóôõö÷ùûüýþ",
               "ক্ক ক্ট ক্ত ক্ষ ক্স গু গ্ধ ঙ্ক ঙ্গ জ্জ জ্ঞ ঞ্চ ঞ্ছ ঞ্জ ঞ্ঝ ট্ট ড্ড ণ্ট ণ্ঠ ত্ত ত্থ ত্র দ্দ দ্ধ দ্ব দ্ম ন্ঠ ন্ড ন্ধ ন্স প্ট প্ত প্প প্স "
               "ব্জ ব্দ ব্ধ ভ্র ম্ফ ল্ক ল্গ ল্ট ল্ড ল্প ল্ফ শু শ্চ শ্ছ ষ্ণ ষ্ট ষ্ঠ ষ্ফ স্খ স্ট স্ফ হু হৃ হ্ন হ্ম".split()))
CLUSTER = "[ক-হড়ঢ়য়](?:্[ক-হড়ঢ়য়])*"
PLAIN = set(" \n\r\t,.;:?!()[]{}-+=/*%'\"<>")


def convert(text):
    """Return (unicode text, characters that had no mapping)."""
    unknown = sorted({c for c in text if c not in MAP and c not in PLAIN})
    s = "".join(MAP.get(c, c) for c in text.replace("Av", "\x02")).replace("\x02", "আ")
    s = re.sub(f"([িেৈ])({CLUSTER})", r"\2\1", s)
    s = s.replace("ো", "ো").replace("ৌ", "ৌ")
    s = re.sub(f"({CLUSTER})([া-ৌ]*)\x01", "র্\\1\\2", s)
    return s.replace("\x01", "র্"), unknown


class BijoyMixin:
    def bijoy_window(self):
        d = QDialog(self)
        d.resize(600, 520)
        lay = QVBoxLayout(d)
        src, out, note = QPlainTextEdit(), QPlainTextEdit(), QLabel()
        note.setWordWrap(True)
        tab = self._tab()
        if tab:
            src.setPlainText("\n".join(p.get_text() for p in tab.doc))
        button = QPushButton("রূপান্তর করুন")

        def run():
            text, unknown = convert(src.toPlainText())
            out.setPlainText(text)
            note.setText("চেনা যায়নি: " + " ".join(unknown[:30]) if unknown else "মূল লেখার সাথে মিলিয়ে নিন।")

        button.clicked.connect(run)
        for x in (QLabel("Bijoy লেখা (ইংরেজি অংশ বাদ দিন)"), src, button, out, note):
            lay.addWidget(x)
        d.show()
