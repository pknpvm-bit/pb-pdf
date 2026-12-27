"""Watch folder and phonetic typing window."""
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout
from .phonetic import to_bangla
from .shrink import shrink
from .strings import STR

STR["x.watch"] = ("Watch folder on/off", "Watch folder চালু/বন্ধ")
STR["x.type"] = ("Bangla phonetic typing", "বাংলা ফোনেটিক টাইপিং")


class WatchMixin:
    def watch_folder(self):
        if getattr(self, "_watch", None):
            self._watch.stop()
            self._watch = None
            QMessageBox.information(self, "PB PDF", "Watch folder বন্ধ হলো।")
            return
        folder = QFileDialog.getExistingDirectory(self, "যে ফোল্ডারে নতুন PDF আসবে")
        if not folder:
            return
        done, sizes = set(Path(folder).glob("*.pdf")), {}

        def scan():
            for f in Path(folder).glob("*.pdf"):
                if f in done:
                    continue
                try:
                    size = f.stat().st_size
                    if sizes.get(f) != size:  # still being copied
                        sizes[f] = size
                        continue
                    done.add(f)
                    out = shrink(f, Path(folder) / "PBPDF_output")
                    self.statusBar().showMessage(f"তৈরি: {out.name}", 10000)
                except Exception as e:
                    done.add(f)
                    self.statusBar().showMessage(f"{f.name}: {e}", 10000)

        self._watch = QTimer(self)
        self._watch.timeout.connect(scan)
        self._watch.start(5000)
        QMessageBox.information(self, "PB PDF", "চালু হলো। নতুন PDF-এর ছোট কপি PBPDF_output ফোল্ডারে যাবে।")

    def phonetic_typing(self):
        d = QDialog(self)
        d.resize(520, 420)
        lay = QVBoxLayout(d)
        roman, bangla = QPlainTextEdit(), QPlainTextEdit()
        roman.setPlaceholderText("ami bangla likhi")
        roman.textChanged.connect(lambda: bangla.setPlainText(to_bangla(roman.toPlainText())))
        copy = QPushButton("কপি করুন")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(bangla.toPlainText()))
        for x in (roman, bangla, copy):
            lay.addWidget(x)
        d.show()
