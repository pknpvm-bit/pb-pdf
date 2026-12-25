"""Tabbed ribbon: groups of big icon buttons (Home / Annotate / Edit / Pages / Convert / Tools)."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)


class Ribbon(QTabWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setDocumentMode(True)
        self.setFixedHeight(122)
        self._short = set()

    def add_tab(self, title_key):
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(6, 3, 6, 2)
        lay.setSpacing(2)
        lay.addStretch(1)
        sc = QScrollArea()
        sc.setWidget(page)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        idx = self.addTab(sc, "")
        self.main.T(lambda s, i=idx: self.setTabText(i, s), title_key)
        return lay

    def group(self, lay, title_key, actions):
        frame = QFrame()
        v = QVBoxLayout(frame)
        v.setContentsMargins(4, 0, 4, 0)
        v.setSpacing(1)
        row = QHBoxLayout()
        row.setSpacing(1)
        for a in actions:
            if a is None:
                continue
            key = getattr(a, "pb_key", None)
            if key and a not in self._short:
                self._short.add(a)
                self.main.T(a.setIconText, key + ".s")
            b = QToolButton()
            b.setDefaultAction(a)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(28, 28))
            b.setMinimumWidth(62)
            b.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            b.setAutoRaise(True)
            row.addWidget(b)
        v.addLayout(row)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("font-size:9pt; color:gray;")
        self.main.T(lbl.setText, title_key)
        v.addWidget(lbl)
        lay.insertWidget(lay.count() - 1, frame)
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setFrameShadow(QFrame.Sunken)
        lay.insertWidget(lay.count() - 1, sep)
