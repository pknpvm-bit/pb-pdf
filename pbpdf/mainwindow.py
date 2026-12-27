"""Main window: menus, tabs, panels, file handling."""
import json
import os
import uuid

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSizePolicy, QSpinBox,
                               QStackedWidget, QTabWidget, QToolBar, QToolButton, QVBoxLayout,
                               QWidget, QDoubleSpinBox)

from . import APP_NAME, APP_VERSION, ops
from . import i18n
from .dialogs import FormDialog, SignatureManager, ask, pick_color
from .doctab import DocTab
from .icons import badge_icon, tool_icon
from .i18n import tr
from .settings import resource_path, settings, sub_dir
from .sidebar import AnnotPanel, OutlinePanel, SearchPanel, ThumbPanel
from .theme import apply_theme, viewer_bg
from .ribbon import Ribbon
from .strings import STR
from .tools_mixin import ToolsMixin
from .tools2_mixin import Tools2Mixin
from .tools3_mixin import Tools3Mixin
from .more_tools import MoreMixin
from .ai_files import AIFilesMixin
from .doc_tools import DocToolsMixin
from .phase5 import Phase5Mixin
from .phase67 import Phase67Mixin
from .library import LibraryMixin
from .phase1011 import Phase1011Mixin
from .photo import PhotoMixin
from .extra_batch import BatchMixin
from .extra_last import LastMixin
from .watch import WatchMixin
from .bijoy import BijoyMixin
from .ui_extras import FavoritesPanel
from .viewer import TOOLS, ToolOptions

OPEN_FILTER = "PDF / Images (*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.epub *.xps *.svg);;PDF (*.pdf);;All (*.*)"
ZOOMS = (50, 75, 100, 125, 150, 200, 300, 400)


class WelcomeWidget(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        self.title = QLabel(APP_NAME)
        self.title.setStyleSheet("font-size:40px; font-weight:700;")
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = QLabel()
        self.sub.setAlignment(Qt.AlignCenter)
        self.btn = QPushButton()
        self.btn.setMinimumHeight(42)
        self.btn.setMaximumWidth(260)
        self.btn.clicked.connect(main.act_open)
        self.recent_lbl = QLabel()
        self.recent = QListWidget()
        self.recent.setMaximumWidth(520)
        self.recent.setMaximumHeight(220)
        self.recent.itemDoubleClicked.connect(lambda it: main.open_path(it.data(Qt.UserRole)))
        self.hint = QLabel()
        self.hint.setAlignment(Qt.AlignCenter)
        for w in (self.title, self.sub):
            lay.addWidget(w)
        lay.addSpacing(14)
        lay.addWidget(self.btn, 0, Qt.AlignCenter)
        lay.addSpacing(18)
        lay.addWidget(self.recent_lbl, 0, Qt.AlignCenter)
        lay.addWidget(self.recent, 0, Qt.AlignCenter)
        lay.addSpacing(8)
        lay.addWidget(self.hint)
        self.retranslate()

    def retranslate(self):
        self.sub.setText(tr("welcome.sub"))
        self.btn.setText(tr("act.open"))
        self.recent_lbl.setText(tr("welcome.recent"))
        self.hint.setText(tr("welcome.drop"))
        self.recent.clear()
        for p in settings().recent():
            from PySide6.QtWidgets import QListWidgetItem
            it = QListWidgetItem(os.path.basename(p) + "    —    " + os.path.dirname(p))
            it.setData(Qt.UserRole, p)
            self.recent.addItem(it)
        self.recent_lbl.setVisible(self.recent.count() > 0)
        self.recent.setVisible(self.recent.count() > 0)


class MainWindow(Tools3Mixin, Tools2Mixin, ToolsMixin, MoreMixin, AIFilesMixin, DocToolsMixin, Phase5Mixin, Phase67Mixin, LibraryMixin, Phase1011Mixin, PhotoMixin, BatchMixin, LastMixin, WatchMixin, BijoyMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        ic = resource_path("assets/pbpdf.png")
        if ic.exists():
            self.setWindowIcon(QIcon(str(ic)))
        self.resize(1320, 840)
        self.setAcceptDrops(True)
        self.tool_opts = ToolOptions()
        self.current_tool = "select"
        self._tr = []
        self._tool_actions = {}
        self._tts = None
        self._tts_reading = False
        self._busy = False
        self.presenting = False
        self.cmd = {}
        self.theme = settings().get("theme", "light")
        self.page_mode = settings().get("page_mode", "normal")

        # central
        self.stack = QStackedWidget()
        self.welcome = WelcomeWidget(self)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)

        self._build_sidebar()
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_status()
        self._refresh_icons()
        self.retranslate()
        self._update_state()

        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        mins = settings().get("autosave_min", 2)
        if mins > 0:
            self.autosave_timer.start(int(mins * 60 * 1000))
        geo = settings().get("geometry", None)
        if geo:
            try:
                self.restoreGeometry(geo)
            except Exception:
                pass

    # ===================================================== i18n helpers
    def T(self, setter, key):
        self._tr.append((setter, key))
        setter(tr(key))

    def retranslate(self):
        for setter, key in self._tr:
            setter(tr(key))
        self.side.setTabText(0, tr("side.thumbs"))
        self.side.setTabText(1, tr("side.bookmarks"))
        self.side.setTabText(2, tr("side.search"))
        self.side.setTabText(3, tr("side.annots"))
        self.side.setTabText(4, tr("side.favs"))
        self.fav_panel.retranslate()
        self.search_panel.retranslate()
        self.annot_panel.retranslate()
        self.welcome.retranslate()
        for name, act in self._tool_actions.items():
            act.setText(tr("tool." + name))
            act.setToolTip(tr("tool." + name))
        self._sync_tool_options()
        self.setLayoutDirection(Qt.LeftToRight)
        self._update_state()
        self._update_title()
        for i in range(self.tabs.count()):
            self._update_tab_title(self.tabs.widget(i))

    def act(self, key, slot=None, shortcut=None, checkable=False, checked=False):
        a = QAction(self)
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
        if slot:
            (a.toggled if checkable else a.triggered).connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.pb_key = key
        self.T(a.setText, key)
        return a

    def menu(self, parent, key):
        m = parent.addMenu("")
        self.T(m.setTitle, key)
        return m

    # ========================================================= building
    def _build_sidebar(self):
        self.side = QTabWidget()
        self.thumbs = ThumbPanel()
        self.outline = OutlinePanel()
        self.search_panel = SearchPanel()
        self.annot_panel = AnnotPanel()
        self.fav_panel = FavoritesPanel(self)
        for w in (self.thumbs, self.outline, self.search_panel, self.annot_panel, self.fav_panel):
            self.side.addTab(w, "")
        self.dock = QDockWidget(self)
        self.dock.setTitleBarWidget(QWidget())
        self.dock.setWidget(self.side)
        self.dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        self.dock.setMinimumWidth(190)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)
        self.resizeDocks([self.dock], [280], Qt.Horizontal)
        self.side.tabBar().setExpanding(False)
        self.side.setUsesScrollButtons(False)
        self.thumbs.pageActivated.connect(self._goto)
        self.thumbs.reordered.connect(self.reorder_pages_to)
        self.thumbs.action.connect(self.thumb_action)
        self.outline.pageActivated.connect(self._goto)
        self.outline.action.connect(self.bookmark_action)
        self.search_panel.hitsReady.connect(lambda h: self._with_view(lambda v: v.set_hits(h, 0 if h else -1)))
        self.search_panel.gotoHit.connect(lambda i: self._with_view(lambda v: v.goto_hit(i)))
        self.annot_panel.pageActivated.connect(self._goto)
        self.annot_panel.deleteRequested.connect(self.delete_annot)

    def _build_actions(self):
        A = self.act
        self.a_open = A("act.open", self.act_open, QKeySequence.Open)
        self.a_save = A("act.save", self.act_save, QKeySequence.Save)
        self.a_saveas = A("act.saveas", self.act_save_as, "Ctrl+Shift+S")
        self.a_close = A("act.close", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        self.a_print = A("act.print", self.act_print, QKeySequence.Print)
        self.a_props = A("act.props", self.act_metadata)
        self.a_exit = A("act.exit", self.close, "Ctrl+Q")
        self.a_undo = A("act.undo", self.act_undo, QKeySequence.Undo)
        self.a_redo = A("act.redo", self.act_redo, "Ctrl+Y")
        self.a_copy = A("act.copy", self.act_copy)
        self.a_find = A("act.find", self.act_find, QKeySequence.Find)
        self.a_findnext = A("act.findnext", lambda: self.search_panel.step(1), "F3")
        self.a_findprev = A("act.findprev", lambda: self.search_panel.step(-1), "Shift+F3")
        self.a_zin = A("act.zoomin", lambda: self._with_view(lambda v: v.zoom_in()), "Ctrl+=")
        self.a_zout = A("act.zoomout", lambda: self._with_view(lambda v: v.zoom_out()), "Ctrl+-")
        self.a_fitw = A("act.fitw", lambda: self._with_view(lambda v: v.set_fit("width")), "Ctrl+1")
        self.a_fitp = A("act.fitp", lambda: self._with_view(lambda v: v.set_fit("page")), "Ctrl+2")
        self.a_z100 = A("act.z100", lambda: self._with_view(lambda v: v.set_zoom(1.0)), "Ctrl+0")
        self.a_two = A("act.twopage", lambda on: self._with_view(lambda v: v.set_two_page(on)), None, True)
        self.a_side = A("act.sidebar", lambda on: self.dock.setVisible(on), "F4", True, True)
        self.a_full = A("act.fullscreen", self.toggle_fullscreen, "F11")
        self.a_next = A("act.nextpage", lambda: self._with_view(lambda v: v.next_page()), "Ctrl+Right")
        self.a_prev = A("act.prevpage", lambda: self._with_view(lambda v: v.prev_page()), "Ctrl+Left")
        self.a_settings = A("act.settings", self.act_settings)
        self.a_help = A("act.shortcuts", self.show_shortcuts, "F1")
        self.a_about = A("act.about", self.show_about)
        self.a_signs = A("act.signatures", self.open_signature_manager)
        self.a_lang = A("act.lang_toggle", self.toggle_language, "Ctrl+L")
        self.a_present = A("act.presentation", self.toggle_presentation, "F5")
        self.a_saveas.pb_key = "act.saveas"

    def _build_menus(self):
        mb = self.menuBar()
        f = self.menu(mb, "menu.file")
        self.menu_file = f
        f.addActions([self.a_open])
        self.recent_menu = self.menu(f, "act.recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        f.addActions([self.a_save, self.a_saveas])
        f.addSeparator()
        f.addActions([self.a_print, self.a_props, self.a_close])
        f.addSeparator()

        e = self.menu(mb, "menu.edit")
        e.addActions([self.a_undo, self.a_redo])
        e.addSeparator()
        e.addActions([self.a_copy, self.a_find, self.a_findnext, self.a_findprev])
        e.addSeparator()
        e.addAction(self.a_signs)

        v = self.menu(mb, "menu.view")
        v.addActions([self.a_zin, self.a_zout, self.a_z100, self.a_fitw, self.a_fitp, self.a_two])
        v.addSeparator()
        v.addActions([self.a_prev, self.a_next])
        v.addSeparator()
        pm = self.menu(v, "view.pagemode")
        g = QActionGroup(self)
        for mode in ("normal", "night", "sepia"):
            a = self.act("pm." + mode, lambda _=False, m=mode: self.set_page_mode(m), None, True, self.page_mode == mode)
            g.addAction(a)
            pm.addAction(a)
        tm = self.menu(v, "view.theme")
        g2 = QActionGroup(self)
        for th in ("light", "dark", "sepia"):
            a = self.act("th." + th, lambda _=False, t=th: self.set_theme(t), None, True, self.theme == th)
            g2.addAction(a)
            tm.addAction(a)
        lm = self.menu(v, "view.language")
        g3 = QActionGroup(self)
        for code, name in (("bn", "বাংলা"), ("en", "English")):
            a = QAction(name, self)
            a.setCheckable(True)
            a.setChecked(i18n.get_lang() == code)
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
            g3.addAction(a)
            lm.addAction(a)
        self._lang_actions = g3.actions()
        v.addSeparator()
        v.addActions([self.a_side, self.a_full, self.a_settings])

        self.menu_pages = self.menu(mb, "menu.pages")
        self.build_pages_menu(self.menu_pages)
        self.menu_tools = self.menu(mb, "menu.tools")
        self.build_tools_menu(self.menu_tools)
        self.build_v12(self.menu_file, self.menu_pages, self.menu_tools)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.a_exit)
        self.build_v13(mb, self.menu_pages)

        h = self.menu(mb, "menu.help")
        h.addActions([self.a_help, self.a_about])

    def _build_toolbars(self):
        st = self.style()
        self.a_open.setIcon(st.standardIcon(st.StandardPixmap.SP_DialogOpenButton))
        self.a_save.setIcon(st.standardIcon(st.StandardPixmap.SP_DialogSaveButton))
        self.a_undo.setIcon(st.standardIcon(st.StandardPixmap.SP_ArrowBack))
        self.a_redo.setIcon(st.standardIcon(st.StandardPixmap.SP_ArrowForward))
        # drawing / editing tools (checkable, exclusive)
        grp = QActionGroup(self)
        grp.setExclusive(True)
        for name in TOOLS:
            a = QAction(self)
            a.setCheckable(True)
            a.pb_key = "tool." + name
            a.triggered.connect(lambda _=False, n=name: self.set_tool(n))
            grp.addAction(a)
            self._tool_actions[name] = a
        self._tool_actions["select"].setChecked(True)
        self._build_ribbon()
        rb = QToolBar()
        rb.setMovable(False)
        self.ribbon.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.ribbon.setMinimumWidth(900)
        rb.addWidget(self.ribbon)
        self.addToolBar(Qt.TopToolBarArea, rb)
        self.ribbon_toolbar = rb

        # --- slim navigation bar
        tb = QToolBar()
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        self.addToolBarBreak(Qt.TopToolBarArea)
        self.addToolBar(Qt.TopToolBarArea, tb)
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setMinimumWidth(64)
        self.page_spin.valueChanged.connect(self._spin_changed)
        self.page_total = QLabel(" / 0")
        b_prev = QToolButton()
        b_prev.setArrowType(Qt.UpArrow)
        b_prev.clicked.connect(lambda: self._with_view(lambda v: v.prev_page()))
        b_next = QToolButton()
        b_next.setArrowType(Qt.DownArrow)
        b_next.clicked.connect(lambda: self._with_view(lambda v: v.next_page()))
        for w in (b_prev, self.page_spin, self.page_total, b_next):
            tb.addWidget(w)
        tb.addSeparator()
        bz = QToolButton()
        bz.setText("−")
        bz.clicked.connect(lambda: self._with_view(lambda v: v.zoom_out()))
        bp = QToolButton()
        bp.setText("+")
        bp.clicked.connect(lambda: self._with_view(lambda v: v.zoom_in()))
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        self.zoom_combo.setMinimumWidth(110)
        self.zoom_combo.activated.connect(self._zoom_chosen)
        self.zoom_combo.lineEdit().editingFinished.connect(self._zoom_typed)
        self._fill_zoom_combo()
        tb.addWidget(bz)
        tb.addWidget(self.zoom_combo)
        tb.addWidget(bp)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.lang_btn = QToolButton()
        self.lang_btn.setDefaultAction(self.a_lang)
        tb.addWidget(self.lang_btn)
        self.top_toolbar = tb

        # --- options bar (appears for tools that have settings)
        ot = QToolBar()
        ot.setMovable(False)
        self.addToolBarBreak(Qt.TopToolBarArea)
        self.addToolBar(Qt.TopToolBarArea, ot)
        self.color_btn = QToolButton()
        self.color_btn.setFixedSize(34, 24)
        self.color_btn.clicked.connect(self._pick_tool_color)
        self.lbl_color = QLabel()
        self.T(self.lbl_color.setText, "opt.color")
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 30)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(self.tool_opts.width)
        self.width_spin.valueChanged.connect(lambda v: setattr(self.tool_opts, "width", v))
        self.lbl_width = QLabel()
        self.T(self.lbl_width.setText, "opt.width")
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(5, 100)
        self.opacity_spin.setSuffix("%")
        self.opacity_spin.setValue(100)
        self.opacity_spin.valueChanged.connect(lambda v: setattr(self.tool_opts, "opacity", v / 100.0))
        self.lbl_opacity = QLabel()
        self.T(self.lbl_opacity.setText, "opt.opacity")
        self.fill_chk = QCheckBox()
        self.T(self.fill_chk.setText, "opt.fill")
        self.fill_chk.toggled.connect(lambda v: setattr(self.tool_opts, "fill", v))
        self.stamp_combo = QComboBox()
        self.stamp_combo.setEditable(True)
        for s in ("APPROVED", "PAID", "DRAFT", "CONFIDENTIAL", "COPY", "REJECTED", "URGENT", "{date}",
                  "অনুমোদিত", "পরিশোধিত", "গোপনীয়"):
            self.stamp_combo.addItem(s)
        self.stamp_combo.setMinimumWidth(130)
        self.stamp_combo.currentTextChanged.connect(lambda s: setattr(self.tool_opts, "stamp_text", s or "APPROVED"))
        self.btn_image = QPushButton()
        self.T(self.btn_image.setText, "opt.choose_image")
        self.btn_image.clicked.connect(self._choose_image)
        self.btn_sign = QPushButton()
        self.T(self.btn_sign.setText, "opt.choose_signature")
        self.btn_sign.clicked.connect(self.open_signature_manager)
        self.tool_hint = QLabel()
        self.tool_hint.setStyleSheet("color: gray;")
        self.opt_widgets = {}
        for key, w in (("color", self.lbl_color), ("colorbtn", self.color_btn), ("wl", self.lbl_width),
                       ("width", self.width_spin), ("ol", self.lbl_opacity), ("opacity", self.opacity_spin),
                       ("fill", self.fill_chk), ("stamp", self.stamp_combo), ("image", self.btn_image),
                       ("sign", self.btn_sign), ("hint", self.tool_hint)):
            self.opt_widgets[key] = ot.addWidget(w)
        self.opt_toolbar = ot

    def _build_ribbon(self):
        from .icons import badge_icon
        self.ribbon = Ribbon(self)
        c = self.cmd
        t = self._tool_actions
        BADGES = {
            "act.saveas": ("SA", "#2563eb"), "act.print": ("PR", "#475569"), "act.copy": ("CP", "#475569"),
            "act.find": ("FD", "#475569"), "tl.replace": ("RP", "#475569"), "act.zoomin": ("+", "#0f766e"),
            "act.zoomout": ("−", "#0f766e"), "act.fitw": ("FW", "#0f766e"), "act.fitp": ("FP", "#0f766e"),
            "act.twopage": ("2P", "#0f766e"), "act.presentation": ("PL", "#be123c"),
            "tl.read_aloud": ("TTS", "#b45309"), "act.signatures": ("SIG", "#7c3aed"),
            "pg.rotate_cw": ("↻", "#7c3aed"), "pg.rotate_ccw": ("↺", "#7c3aed"), "pg.rotate_range": ("R", "#7c3aed"),
            "pg.delete": ("DEL", "#be123c"), "pg.insert_blank": ("+P", "#7c3aed"), "pg.insert_pdf": ("+PDF", "#7c3aed"),
            "pg.extract": ("EX", "#7c3aed"), "pg.duplicate": ("2x", "#7c3aed"), "pg.crop": ("CR", "#7c3aed"),
            "pg.remove_blank": ("BL", "#7c3aed"), "pg.impose": ("NU", "#7c3aed"), "pg.enhance": ("EN", "#0891b2"), "pg.deskew": ("DK", "#0891b2"),
            "bm.add": ("BM", "#7c3aed"),
            "tl.pdf2word": ("W", "#2b579a"), "tl.pdf2xlsx": ("X", "#1d6f42"), "tl.pdf2pptx": ("P", "#c43e1c"),
            "tl.pdf2img": ("IMG", "#b45309"), "tl.extract_text": ("TXT", "#475569"),
            "tl.extract_images": ("IMG", "#b45309"), "tl.img2pdf": ("PDF", "#be123c"),
            "tl.office2pdf": ("PDF", "#be123c"), "tl.ocr": ("OCR", "#0891b2"), "tl.ocr_text": ("Aa", "#0891b2"),
            "tl.merge": ("MG", "#0f766e"), "tl.split": ("SP", "#0f766e"), "tl.compress": ("ZIP", "#0f766e"),
            "tl.protect": ("PW", "#be123c"), "tl.unprotect": ("OPN", "#be123c"), "tl.flatten": ("FL", "#475569"),
            "tl.redact_apply": ("RD", "#be123c"), "tl.watermark": ("WM", "#7c3aed"),
            "tl.header_footer": ("#", "#7c3aed"), "tl.compare": ("CMP", "#0f766e"), "act.props": ("INF", "#475569"),
            "tl.translate_sel": ("Tr", "#0ea5e9"), "tl.translate_pdf": ("Tr", "#0369a1"), "tl.multisearch": ("FD+", "#b45309"),
            "pg.pick": ("PK", "#7c3aed"), "pg.autocrop": ("AC", "#0891b2"), "tl.split_text": ("ST", "#7c3aed"),
            "ai.handwriting": ("Hw", "#7c3aed"), "ai.table": ("XL", "#1d6f42"), "ai.summary": ("Sum", "#0ea5e9"),
            "ai.chat": ("Q&A", "#0369a1"), "ai.fix": ("Fix", "#b45309"), "ai.settings": ("KEY", "#475569"),
            "pg.dewarp": ("DW", "#0891b2"),
            "tl.compress_target": ("MB", "#0f766e"), "tl.batch": ("BT", "#0f766e"), "tl.redact_auto": ("AR", "#be123c"),
        }
        for key, (lab, col) in BADGES.items():
            a = c.get(key) or next((x for x in (self.a_saveas, self.a_print, self.a_copy, self.a_find, self.a_zin,
                                                self.a_zout, self.a_fitw, self.a_fitp, self.a_two, self.a_present,
                                                self.a_signs, self.a_props)
                                    if getattr(x, "pb_key", "") == key), None)
            if a is not None:
                a.setIcon(badge_icon(lab, col))
        rb = self.ribbon
        g = rb.group
        # Home
        lay = rb.add_tab("rb.home")
        g(lay, "grp.file", [self.a_open, self.a_save, self.a_saveas, self.a_print])
        g(lay, "grp.edit", [self.a_undo, self.a_redo, self.a_copy, self.a_find, c["tl.replace"]])
        g(lay, "grp.view", [self.a_zin, self.a_zout, self.a_fitw, self.a_fitp, self.a_two, self.a_present])
        g(lay, "grp.read", [c["tl.read_aloud"], c["tl.ocr_text"]])
        g(lay, "grp.translate", [c["tl.translate_sel"], c["tl.translate_pdf"]])
        g(lay, "grp.search", [c["tl.multisearch"]])
        # Annotate
        lay = rb.add_tab("rb.annotate")
        g(lay, "grp.markup", [t["highlight"], t["underline"], t["strike"], t["squiggly"]])
        g(lay, "grp.draw", [t["note"], t["ink"], t["rect"], t["ellipse"], t["line"], t["arrow"]])
        g(lay, "grp.other", [t["eraser"], t["stamp"], t["signature"], self.a_signs])
        # Edit
        lay = rb.add_tab("rb.edit")
        g(lay, "grp.select", [t["select"], t["hand"]])
        g(lay, "grp.text", [t["edit_text"], t["text"], t["whiteout"], t["replace_area"], c["tl.replace"]])
        g(lay, "grp.insert", [t["image"], t["signature"], t["stamp"]])
        g(lay, "grp.secure", [t["redact"], c["tl.redact_apply"]])
        g(lay, "grp.scanned", [t["ocr_region"], c["tl.ocr"], c["pg.enhance"]])
        # Pages
        lay = rb.add_tab("rb.pages")
        g(lay, "grp.rotate", [c["pg.rotate_ccw"], c["pg.rotate_cw"], c["pg.rotate_range"]])
        g(lay, "grp.organize", [c["pg.pick"], c["pg.delete"], c["pg.insert_blank"], c["pg.insert_pdf"], c["pg.extract"], c["pg.duplicate"]])
        g(lay, "grp.clean", [c["pg.autocrop"], c["pg.dewarp"], c["pg.crop"], c["pg.remove_blank"], c["pg.impose"], c["pg.enhance"], c["pg.deskew"]])
        g(lay, "grp.split", [c["tl.split_text"]])
        g(lay, "grp.nav", [c["bm.add"]])
        # Convert
        lay = rb.add_tab("rb.convert")
        g(lay, "grp.from_pdf", [c["tl.pdf2word"], c["tl.pdf2xlsx"], c["tl.pdf2pptx"], c["tl.pdf2img"], c["tl.extract_text"]])
        g(lay, "grp.to_pdf", [c["tl.img2pdf"], c["tl.office2pdf"]])
        g(lay, "grp.ocr", [c["tl.ocr"], c["tl.ocr_text"], t["ocr_region"]])
        g(lay, "grp.translate", [c["tl.translate_sel"], c["tl.translate_pdf"]])
        g(lay, "grp.batch", [c["tl.batch"]])
        # AI (Gemini)
        lay = rb.add_tab("rb.ai")
        g(lay, "grp.ai_read", [t["ai_region"], c["ai.handwriting"], c["ai.table"]])
        g(lay, "grp.ai_understand", [c["ai.summary"], c["ai.chat"], c["ai.fix"]])
        g(lay, "grp.ai_set", [c["ai.settings"], c["tl.translate_pdf"]])
        # Tools
        lay = rb.add_tab("rb.tools")
        g(lay, "grp.organize2", [c["tl.merge"], c["tl.split"], c["tl.compress"], c["tl.compress_target"], c["tl.batch"]])
        g(lay, "grp.security", [c["tl.protect"], c["tl.unprotect"], c["tl.flatten"], c["tl.redact_auto"]])
        g(lay, "grp.mark", [c["tl.watermark"], c["tl.header_footer"]])
        g(lay, "grp.info", [c["tl.compare"], self.a_props])

    def _build_status(self):
        sb = self.statusBar()
        self.status_lbl = QLabel("")
        sb.addWidget(self.status_lbl, 1)
        self.size_lbl = QLabel("")
        sb.addPermanentWidget(self.size_lbl)

    # ========================================================== icons
    def _refresh_icons(self):
        col = QApplication.palette().color(self.palette().ColorRole.WindowText)
        for name, a in self._tool_actions.items():
            a.setIcon(tool_icon(name, col))

    def _sync_tool_options(self):
        t = self.current_tool
        o = self.tool_opts
        c = QColor.fromRgbF(*o.color(t))
        self.color_btn.setStyleSheet("background:%s; border:1px solid #777; border-radius:4px;" % c.name())
        show = lambda k, v: self.opt_widgets[k].setVisible(v)
        has_color = t in o.colors
        show("color", has_color)
        show("colorbtn", has_color)
        wid = t in ("ink", "rect", "ellipse", "line", "arrow")
        show("wl", wid)
        show("width", wid)
        op = t in ("highlight", "underline", "strike", "squiggly", "ink", "rect", "ellipse", "line", "arrow")
        show("ol", op)
        show("opacity", op)
        show("fill", t in ("rect", "ellipse"))
        show("stamp", t == "stamp")
        show("image", t == "image")
        show("sign", t == "signature")
        hint = tr("hint." + t) if ("hint." + t) in STR else ""
        self.tool_hint.setText(hint)
        show("hint", bool(hint))
        any_opt = has_color or wid or op or t in ("rect", "ellipse", "stamp", "image", "signature") or bool(hint)
        self.opt_toolbar.setVisible(any_opt and self.cur() is not None)

    def _pick_tool_color(self):
        t = self.current_tool
        c = pick_color(self, self.tool_opts.color(t))
        if c:
            self.tool_opts.colors[t] = c
            self._sync_tool_options()

    def _choose_image(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("tool.image"), "",
                                           "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff)")
        if p:
            self.tool_opts.image_path = p
            self.status(os.path.basename(p))

    def open_signature_manager(self):
        dlg = SignatureManager(self, self.tool_opts.signature_path)
        if dlg.exec() and dlg.chosen:
            self.tool_opts.signature_path = dlg.chosen
            self.set_tool("signature")

    def set_tool(self, name):
        self.current_tool = name
        self._tool_actions[name].setChecked(True)
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.set_tool(name)
        self._sync_tool_options()

    # ====================================================== tab handling
    def cur(self):
        w = self.tabs.currentWidget()
        return w if isinstance(w, DocTab) else None

    def _with_view(self, fn):
        t = self.cur()
        if t:
            fn(t.view)

    def status(self, msg, ms=5000):
        self.statusBar().showMessage(msg, ms)

    def _goto(self, p):
        self._with_view(lambda v: v.go_to_page(p))

    def _on_tab_changed(self, idx):
        t = self.cur()
        self.stack.setCurrentIndex(1 if self.tabs.count() else 0)
        self.thumbs.set_tab(t)
        self.outline.set_tab(t)
        self.search_panel.set_tab(t)
        self.annot_panel.set_tab(t)
        if t:
            t.view.set_tool(self.current_tool)
            t.view.set_page_mode(self.page_mode)
            t.view.set_background(viewer_bg(self.theme))
            self.a_two.blockSignals(True)
            self.a_two.setChecked(t.view.two_page)
            self.a_two.blockSignals(False)
            self._page_changed(t.view.current_page())
            self._zoom_changed(t.view.zoom)
        self._update_state()
        self._update_title()

    def _update_state(self):
        t = self.cur()
        has = t is not None
        for a in (self.a_save, self.a_saveas, self.a_print, self.a_props, self.a_close, self.a_find,
                  self.a_zin, self.a_zout, self.a_fitw, self.a_fitp, self.a_z100, self.a_two,
                  self.a_next, self.a_prev, self.a_findnext, self.a_findprev, self.a_copy):
            a.setEnabled(has)
        self.a_undo.setEnabled(bool(t and t.can_undo()))
        self.a_redo.setEnabled(bool(t and t.can_redo()))
        for a in self._tool_actions.values():
            a.setEnabled(has)
        self.set_tools_enabled(has)
        self.page_spin.setEnabled(has)
        if has:
            self.size_lbl.setText(tr("status.pages", len(t.doc)))
        else:
            self.size_lbl.setText("")

    def _update_title(self):
        t = self.cur()
        if t:
            self.setWindowTitle("%s%s — %s" % (t.title, " •" if t.modified else "", APP_NAME))
        else:
            self.setWindowTitle(APP_NAME)

    def _update_tab_title(self, t):
        i = self.tabs.indexOf(t)
        if i >= 0:
            self.tabs.setTabText(i, ("• " if t.modified else "") + t.title)
            self.tabs.setTabToolTip(i, t.path or t.title)

    def _on_modified(self, t):
        self._update_tab_title(t)
        if t is self.cur():
            self.a_undo.setEnabled(t.can_undo())
            self.a_redo.setEnabled(t.can_redo())
            self._update_title()

    def _on_doc_changed(self, t, pages):
        if t is not self.cur():
            return
        self.thumbs.refresh_pages(pages)
        if pages is None:
            self.outline.set_tab(t)
            self.page_spin.setRange(1, max(1, len(t.doc)))
            self.page_total.setText(" / %d" % len(t.doc))
            self.size_lbl.setText(tr("status.pages", len(t.doc)))
        self._on_modified(t)

    def _page_changed(self, p):
        t = self.cur()
        if not t:
            return
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(1, len(t.doc)))
        self.page_spin.setValue(p + 1)
        self.page_spin.blockSignals(False)
        self.page_total.setText(" / %d" % len(t.doc))
        self.thumbs.highlight_page(p)

    def _spin_changed(self, v):
        self._with_view(lambda view: view.go_to_page(v - 1))

    def _fill_zoom_combo(self):
        self.zoom_combo.clear()
        self.zoom_combo.addItem(tr("act.fitw"), "fitw")
        self.zoom_combo.addItem(tr("act.fitp"), "fitp")
        for z in ZOOMS:
            self.zoom_combo.addItem("%d%%" % z, z)

    def _zoom_chosen(self, idx):
        d = self.zoom_combo.itemData(idx)
        if d == "fitw":
            self._with_view(lambda v: v.set_fit("width"))
        elif d == "fitp":
            self._with_view(lambda v: v.set_fit("page"))
        elif d:
            self._with_view(lambda v: v.set_zoom(d / 100.0))

    def _zoom_typed(self):
        txt = self.zoom_combo.lineEdit().text().replace("%", "").strip()
        try:
            z = float(txt)
            self._with_view(lambda v: v.set_zoom(max(10, min(400, z)) / 100.0))
        except ValueError:
            pass

    def _zoom_changed(self, z):
        self.zoom_combo.lineEdit().setText("%d%%" % round(z * 100))

    def toggle_presentation(self):
        if self.cur() is None and not self.presenting:
            return
        if not self.presenting:
            self.presenting = True
            self._pres_state = (self.isFullScreen(), self.dock.isVisible(), self.ribbon_toolbar.isVisible(),
                                self.top_toolbar.isVisible(), self.opt_toolbar.isVisible(),
                                self.statusBar().isVisible(), self.menuBar().isVisible())
            self.showFullScreen()
            for w in (self.dock, self.ribbon_toolbar, self.top_toolbar, self.opt_toolbar, self.statusBar(), self.menuBar()):
                w.setVisible(False)
            self._with_view(lambda v: v.set_fit("page"))
            self.set_tool("hand")
        else:
            self.presenting = False
            fs, d, r, t, o, sb, mb = self._pres_state
            if not fs:
                self.showNormal()
            self.dock.setVisible(d)
            self.ribbon_toolbar.setVisible(r)
            self.top_toolbar.setVisible(t)
            self.statusBar().setVisible(sb)
            self.menuBar().setVisible(mb)
            self.set_tool("select")

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # ====================================================== open / save
    def act_open(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("act.open"), settings().get("last_dir", ""), OPEN_FILTER)
        if files:
            settings().set("last_dir", os.path.dirname(files[0]))
            self.open_paths(files)

    def open_paths(self, paths):
        for p in paths:
            self.open_path(p)

    def open_path(self, path, data=None, title=None, modified=False, orig_path=None):
        apath = os.path.abspath(path) if path else orig_path
        if path and data is None:
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).path == apath:
                    self.tabs.setCurrentIndex(i)
                    return self.tabs.widget(i)
        save_path = apath
        try:
            if data is None:
                if apath.lower().endswith(".pdf"):
                    with open(apath, "rb") as f:
                        data = f.read()
                else:
                    data = ops.open_any_as_pdf_bytes(apath)
                    save_path = None
                    title = os.path.splitext(os.path.basename(apath))[0] + ".pdf"
        except Exception as ex:
            QMessageBox.critical(self, APP_NAME, tr("msg.open_fail", str(ex)))
            return None
        pw = None
        tab = None
        for attempt in range(4):
            try:
                tab = DocTab(self, data, save_path, pw, title)
                break
            except PermissionError:
                pw, ok = QInputDialog.getText(self, tr("pw.title"), tr("pw.prompt", os.path.basename(apath or title or "")),
                                              QLineEdit.Password)
                if not ok:
                    return None
            except Exception as ex:
                QMessageBox.critical(self, APP_NAME, tr("msg.open_fail", str(ex)))
                return None
        if tab is None:
            return None
        if len(tab.doc) == 0:
            QMessageBox.warning(self, APP_NAME, tr("msg.empty_pdf"))
        tab.modifiedChanged.connect(lambda t=tab: self._on_modified(t))
        tab.docChanged.connect(lambda pages, t=tab: self._on_doc_changed(t, pages))
        tab.view.pageChanged.connect(lambda p, t=tab: self._page_changed(p) if t is self.cur() else None)
        tab.view.zoomChanged.connect(lambda z, t=tab: self._zoom_changed(z) if t is self.cur() else None)
        tab.view.statusMessage.connect(self.status)
        tab.view.set_tool(self.current_tool)
        tab.view.set_page_mode(self.page_mode)
        tab.view.set_background(viewer_bg(self.theme))
        if settings().get("default_zoom", "fitw") == "fitp":
            tab.view.fit = "page"
        i = self.tabs.addTab(tab, tab.title)
        self.tabs.setCurrentIndex(i)
        self._update_tab_title(tab)
        if modified:
            tab.set_modified(True)
        if apath and save_path:
            settings().add_recent(apath)
            last = settings().last_page(apath)
            if last:
                QTimer.singleShot(80, lambda: tab.view.go_to_page(last))
        self._update_state()
        return tab

    def act_save(self):
        t = self.cur()
        return self.save_tab(t) if t else False

    def save_tab(self, t):
        if not t.path:
            return self.save_tab_as(t)
        try:
            t.save_to(t.path)
        except Exception as ex:
            QMessageBox.critical(self, APP_NAME, tr("msg.save_fail", str(ex)))
            return self.save_tab_as(t)
        self._remove_recovery(t)
        self.status(tr("msg.saved", t.title))
        return True

    def act_save_as(self):
        t = self.cur()
        return self.save_tab_as(t) if t else False

    def save_tab_as(self, t):
        start = t.path or os.path.join(settings().get("last_dir", ""), t.title)
        p, _ = QFileDialog.getSaveFileName(self, tr("act.saveas"), start, "PDF (*.pdf)")
        if not p:
            return False
        if not p.lower().endswith(".pdf"):
            p += ".pdf"
        try:
            t.save_to(p)
        except Exception as ex:
            QMessageBox.critical(self, APP_NAME, tr("msg.save_fail", str(ex)))
            return False
        settings().set("last_dir", os.path.dirname(p))
        settings().add_recent(p)
        self._update_tab_title(t)
        self._update_title()
        self._remove_recovery(t)
        self.status(tr("msg.saved", t.title))
        return True

    def close_tab(self, idx):
        t = self.tabs.widget(idx)
        if not isinstance(t, DocTab):
            return True
        if t.modified:
            r = QMessageBox.question(self, APP_NAME, tr("msg.unsaved", t.title),
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return False
            if r == QMessageBox.Save and not self.save_tab(t):
                return False
        if t.path:
            settings().set_last_page(t.path, t.view.current_page())
        self._remove_recovery(t)
        self.tabs.removeTab(idx)
        t.deleteLater()
        self._on_tab_changed(self.tabs.currentIndex())
        return True

    def closeEvent(self, e):
        while self.tabs.count():
            if not self.close_tab(self.tabs.count() - 1):
                e.ignore()
                return
        settings().set("geometry", self.saveGeometry())
        e.accept()

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        items = settings().recent()
        for p in items:
            m.addAction(os.path.basename(p), lambda p=p: self.open_path(p)).setToolTip(p)
        if items:
            m.addSeparator()
            m.addAction(tr("act.clear_recent"), lambda: (settings().clear_recent(), self.welcome.retranslate()))
        else:
            m.addAction(tr("act.no_recent")).setEnabled(False)

    # drag & drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.open_paths(paths)

    # ============================================================ edit
    def act_undo(self):
        t = self.cur()
        if t:
            t.undo()

    def act_redo(self):
        t = self.cur()
        if t:
            t.redo()

    def act_copy(self):
        self._with_view(lambda v: v.copy_selection())

    def act_find(self):
        self.dock.setVisible(True)
        self.a_side.setChecked(True)
        self.side.setCurrentWidget(self.search_panel)
        self.search_panel.focus_search()

    # ============================================================ view
    def set_page_mode(self, mode):
        self.page_mode = mode
        settings().set("page_mode", mode)
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.set_page_mode(mode)

    def set_theme(self, theme):
        self.theme = theme
        settings().set("theme", theme)
        apply_theme(QApplication.instance(), theme)
        self._refresh_icons()
        for i in range(self.tabs.count()):
            self.tabs.widget(i).view.set_background(viewer_bg(theme))
        self._sync_tool_options()

    def set_language(self, code):
        i18n.set_lang(code)
        settings().set("lang", code)
        self._fill_zoom_combo()
        for a in self._lang_actions:
            a.setChecked(a.text() == ("বাংলা" if code == "bn" else "English"))
        self.retranslate()

    def toggle_language(self):
        self.set_language("en" if i18n.get_lang() == "bn" else "bn")

    def act_settings(self):
        v = ask(self, tr("act.settings"), [
            dict(key="lang", type="combo", label=tr("set.language"), options=[("বাংলা", "bn"), ("English", "en")],
                 default=i18n.get_lang()),
            dict(key="theme", type="combo", label=tr("view.theme"),
                 options=[(tr("th.light"), "light"), (tr("th.dark"), "dark"), (tr("th.sepia"), "sepia")],
                 default=self.theme),
            dict(key="zoom", type="combo", label=tr("set.default_zoom"),
                 options=[(tr("act.fitw"), "fitw"), (tr("act.fitp"), "fitp")],
                 default=settings().get("default_zoom", "fitw")),
            dict(key="auto", type="int", label=tr("set.autosave"), min=0, max=60,
                 default=int(settings().get("autosave_min", 2))),
            dict(key="trlang", type="combo", label=tr("set.tr_lang"),
                 options=__import__("pbpdf.translate", fromlist=["LANG_OPTIONS"]).LANG_OPTIONS,
                 default=settings().get("translate_target", "bn")),
            dict(key="ocrlang", type="combo", label=tr("set.ocr_lang"),
                 options=self._ocr_langs() or [("ben+eng", "ben+eng")], default=settings().get("ocr_lang", "ben+eng")),
        ])
        if not v:
            return
        settings().set("default_zoom", v["zoom"])
        settings().set("autosave_min", v["auto"])
        settings().set("ocr_lang", v["ocrlang"])
        settings().set("translate_target", v["trlang"])
        self.autosave_timer.stop()
        if v["auto"] > 0:
            self.autosave_timer.start(v["auto"] * 60000)
        if v["theme"] != self.theme:
            self.set_theme(v["theme"])
        if v["lang"] != i18n.get_lang():
            self.set_language(v["lang"])

    def show_shortcuts(self):
        QMessageBox.information(self, tr("act.shortcuts"), tr("shortcuts.html"))

    def show_about(self):
        QMessageBox.about(self, tr("act.about"), tr("about.html", APP_NAME, APP_VERSION))

    # ======================================================= autosave
    def _autosave(self):
        d = sub_dir("recovery")
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            if isinstance(t, DocTab) and t.modified:
                try:
                    if not t.recovery_id:
                        t.recovery_id = uuid.uuid4().hex
                    with open(d / (t.recovery_id + ".pdf"), "wb") as f:
                        f.write(t.to_bytes())
                    with open(d / (t.recovery_id + ".json"), "w", encoding="utf-8") as f:
                        json.dump({"path": t.path, "title": t.title}, f)
                except Exception:
                    pass

    def _remove_recovery(self, t):
        if getattr(t, "recovery_id", None):
            d = sub_dir("recovery")
            for ext in (".pdf", ".json"):
                try:
                    os.remove(d / (t.recovery_id + ext))
                except OSError:
                    pass
            t.recovery_id = None

    def check_recovery(self):
        d = sub_dir("recovery")
        for pdf in sorted(d.glob("*.pdf")):
            meta = {}
            try:
                with open(pdf.with_suffix(".json"), encoding="utf-8") as f:
                    meta = json.load(f)
            except Exception:
                pass
            title = meta.get("title") or pdf.name
            r = QMessageBox.question(self, APP_NAME, tr("msg.recover", title))
            try:
                if r == QMessageBox.Yes:
                    data = pdf.read_bytes()
                    self.open_path(None, data=data, title=title, modified=True, orig_path=meta.get("path"))
            finally:
                for ext in (".pdf", ".json"):
                    try:
                        os.remove(pdf.with_suffix(ext))
                    except OSError:
                        pass
