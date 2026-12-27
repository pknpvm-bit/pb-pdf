"""v1.2 handlers: translate, page picker, multi-PDF search, batch, compress-to-size, auto-crop,
auto-redact, split by text, default PDF app."""
import os

import pymupdf as fitz
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from . import extras, ocr, ops, translate
from .dialogs import ask
from .i18n import tr
from .settings import settings
from .tasks import run_task
from .ui_extras import MultiSearchDialog, PagePickDialog, TranslateDialog


class Tools2Mixin:
    # ----------------------------------------------------------- menus
    def build_v12(self, m_file, m_pages, m_tools):
        A = self.act

        def reg(menu, key, slot, sc=None, free=False):
            a = A(key, slot, sc)
            menu.addAction(a)
            (self._free_acts if free else self._tool_acts).append(a)
            self.cmd[key] = a
            return a

        m_pages.addSeparator()
        reg(m_pages, "pg.pick", self.pick_pages_dialog, "Ctrl+Shift+P")
        reg(m_pages, "pg.autocrop", self.autocrop_dialog)
        reg(m_pages, "tl.split_text", self.split_text_dialog)
        m_tools.addSeparator()
        tm = self.menu(m_tools, "tl.translate")
        reg(tm, "tl.translate_sel", self.translate_selection_dialog, "Ctrl+Shift+T")
        reg(tm, "tl.translate_pdf", self.translate_pdf_dialog)
        reg(m_tools, "tl.multisearch", self.multisearch_dialog, "Ctrl+Shift+F", free=True)
        reg(m_tools, "tl.compress_target", self.compress_target_dialog)
        reg(m_tools, "tl.redact_auto", self.redact_auto_dialog)
        reg(m_tools, "tl.batch", self.batch_dialog, free=True)
        m_file.addSeparator()
        reg(m_file, "act.fav_add", lambda: self.fav_panel.add_current(), free=False)
        reg(m_file, "act.default_app", self.default_app_dialog, free=True)

    # ------------------------------------------------------- translate
    def translate_selection_dialog(self):
        t = self._tab()
        if not t:
            return
        text = t.view.selected_text().strip()
        if not text:
            QMessageBox.information(self, "PB PDF", tr("translate.select_first"))
            return
        self.translate_text_popup(text)

    def translate_text_popup(self, text):
        TranslateDialog(self, text).exec()

    def translate_pdf_dialog(self):
        t = self._tab()
        if not t:
            return
        langs = self._ocr_langs() or [("ben+eng", "ben+eng")]
        r = self.ask_pages(t, tr("tl.translate_pdf"), "all", note=tr("tr.note"), extra=[
            dict(key="target", type="combo", label=tr("tr.to"), options=translate.LANG_OPTIONS,
                 default=settings().get("translate_target", "bn")),
            dict(key="source", type="combo", label=tr("tr.from"),
                 options=[(tr("tr.auto"), "auto")] + translate.LANG_OPTIONS, default="auto"),
            dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=langs,
                 default=settings().get("ocr_lang", None))])
        if not r:
            return
        scanned = [i for i in r["plist"] if not ocr.page_has_text(t.doc[i])]
        if scanned and not self._ocr_ready():
            return
        settings().set("translate_target", r["target"])
        out = self.save_file(tr("tl.translate_pdf"), os.path.splitext(t.title)[0] + "_" + r["target"] + ".pdf",
                             "PDF (*.pdf)")
        if not out:
            return
        data = t.to_bytes()

        def work(w):
            return translate.prepare(data, r["plist"], r["target"], r["source"], r["lang"], w.report, w.is_cancelled)

        def fail(msg):
            QMessageBox.warning(self, "PB PDF", tr("tr.failed") + "\n" + msg)

        def stage2(prep):
            dlg = QProgressDialog(tr("tr.composing"), tr("cancel"), 0, len(prep["sizes"]), self)
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)
            state = {"cancel": False}
            dlg.canceled.connect(lambda: state.update(cancel=True))

            def tick(k, n):
                dlg.setValue(k)
                QApplication.processEvents()
                if state["cancel"]:
                    raise InterruptedError

            try:
                translate.compose(prep, out, tick)
            except InterruptedError:
                dlg.close()
                return
            dlg.close()
            self.done_box(tr("tr.done") + "\n" + tr("tr.done_note"), out)

        run_task(self, tr("tl.translate_pdf"), work, stage2, on_fail=fail, determinate=True)

    # ------------------------------------------------------ page picker
    def pick_pages_dialog(self):
        t = self._tab()
        if not t:
            return
        dlg = PagePickDialog(self, t)
        if dlg.exec() and dlg.pages():
            self.extract_pages(t, dlg.pages())

    # --------------------------------------------------- multi-PDF search
    def multisearch_dialog(self):
        if getattr(self, "_msd", None) is None or not self._msd.isVisible():
            self._msd = MultiSearchDialog(self)
        self._msd.show()
        self._msd.raise_()
        self._msd.activateWindow()

    # -------------------------------------------------- compress to size
    def compress_target_dialog(self):
        t = self._tab()
        if not t:
            return
        size_mb = len(t.to_bytes()) / 1048576.0
        r = ask(self, tr("tl.compress_target"), [
            dict(key="mb", type="float", label=tr("ct.target_mb"), min=0.05, max=500, dec=2,
                 default=round(max(0.2, min(1.0, size_mb / 2)), 2))],
            note=tr("ct.note", round(size_mb, 2)))
        if not r:
            return
        out = self.save_file(tr("tl.compress_target"), os.path.splitext(t.title)[0] + "_small.pdf", "PDF (*.pdf)")
        if not out:
            return
        data = t.to_bytes()
        target = int(r["mb"] * 1048576)

        def work(w):
            res, ok = extras.compress_to_target(data, target, w.report, w.is_cancelled)
            with open(out, "wb") as f:
                f.write(res)
            return len(data), len(res), ok

        def done(x):
            a, b, ok = x
            msg = tr("ct.done", a / 1048576, b / 1048576) + ("" if ok else "\n" + tr("ct.notreached"))
            self.done_box(msg, out)

        run_task(self, tr("tl.compress_target"), work, done, determinate=True)

    # -------------------------------------------------------- auto crop
    def autocrop_dialog(self):
        t = self._tab()
        if not t:
            return
        try:
            import cv2  # noqa: F401
        except Exception:
            QMessageBox.warning(self, "PB PDF", tr("ac.nocv"))
            return
        r = self.ask_pages(t, tr("pg.autocrop"), "all", note=tr("ac.note"))
        if not r:
            return
        data = t.to_bytes()
        run_task(self, tr("pg.autocrop"),
                 lambda w: extras.autocrop_bytes(data, r["plist"], 200, w.report, w.is_cancelled),
                 lambda res: (t.apply_bytes(res[0]) if res[1] else None, self.status(tr("ac.done", res[1]), 8000)),
                 determinate=True)

    # ------------------------------------------------------ auto redact
    def redact_auto_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.redact_auto"), "all", note=tr("ra.note"), extra=[
            dict(key="terms", type="multiline", label=tr("ra.terms"), default=""),
            dict(key="phone", type="check", label=tr("ra.phone"), default=True),
            dict(key="aadhaar", type="check", label=tr("ra.aadhaar"), default=False),
            dict(key="email", type="check", label=tr("ra.email"), default=False),
            dict(key="pan", type="check", label=tr("ra.pan"), default=False),
            dict(key="apply", type="check", label=tr("ra.apply"), default=False)])
        if not r:
            return
        terms = [x.strip() for x in r["terms"].splitlines() if x.strip()]
        presets = [k for k in ("phone", "aadhaar", "email", "pan") if r[k]]
        if not terms and not presets:
            QMessageBox.warning(self, "PB PDF", tr("ra.nothing"))
            return
        box = []

        def fn(d):
            box.append(extras.mark_redactions(d, terms, presets, r["plist"]))
            if r["apply"] and box[0]:
                ops.apply_redactions(d)

        if self.mutate(t, fn):
            n = box[0] if box else 0
            if n == 0:
                t.undo()
                QMessageBox.information(self, "PB PDF", tr("ra.none"))
            else:
                self.status(tr("ra.done_apply" if r["apply"] else "ra.done_mark", n), 12000)

    # --------------------------------------------------- split by text
    def split_text_dialog(self):
        t = self._tab()
        if not t:
            return
        r = ask(self, tr("tl.split_text"), [
            dict(key="mode", type="combo", label=tr("st.mode"),
                 options=[(tr("st.first_line"), "first_line"), (tr("st.keyword"), "keyword"),
                          (tr("st.number"), "number")], default="first_line"),
            dict(key="keyword", type="text", label=tr("st.kw"), default="", hint="Name / নাম"),
            dict(key="per", type="int", label=tr("st.per"), min=1, max=500, default=1),
            dict(key="prefix", type="text", label=tr("st.prefix"), default=""),
            dict(key="dir", type="dir", label=tr("f.folder"), default=os.path.dirname(t.path) if t.path else "")],
            note=tr("st.note"), validate=lambda v: tr("msg.need_folder") if not v["dir"] else None)
        if not r:
            return
        data = t.to_bytes()
        os.makedirs(r["dir"], exist_ok=True)
        run_task(self, tr("tl.split_text"),
                 lambda w: extras.split_by_text(data, r["dir"], r["mode"], r["keyword"], r["per"], r["prefix"],
                                                w.report, w.is_cancelled),
                 lambda files: self.done_box(tr("split.done", len(files)), folder=r["dir"]), determinate=True)

    # ------------------------------------------------------------ batch
    def batch_dialog(self):
        langs = self._ocr_langs() or [("ben+eng", "ben+eng")]
        r = ask(self, tr("tl.batch"), [
            dict(key="src", type="dir", label=tr("ba.src"), default=settings().get("ms_folder", "")),
            dict(key="rec", type="check", label=tr("ms.sub"), default=True),
            dict(key="action", type="combo", label=tr("ba.action"),
                 options=[(tr("ba.ocr"), "ocr"), (tr("ba.compress"), "compress"), (tr("ba.word"), "word"),
                          (tr("ba.excel"), "excel"), (tr("ba.pptx"), "pptx"), (tr("ba.text"), "text")],
                 default="ocr"),
            dict(key="level", type="combo", label=tr("f.level"),
                 options=[(tr("cmp.light"), "light"), (tr("cmp.medium"), "medium"), (tr("cmp.strong"), "strong")],
                 default="medium"),
            dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=langs),
            dict(key="out", type="dir", label=tr("ba.out"), default="")],
            note=tr("ba.note"),
            validate=lambda v: tr("msg.need_folder") if not os.path.isdir(v["src"]) else None)
        if not r:
            return
        files = extras.list_pdfs(r["src"], r["rec"])
        if not files:
            QMessageBox.information(self, "PB PDF", tr("ba.none"))
            return
        if r["action"] in ("ocr", "word", "excel", "pptx") and not self._ocr_ready():
            return
        out_dir = r["out"] or os.path.join(r["src"], "PBPDF_output")
        os.makedirs(out_dir, exist_ok=True)

        def done(res):
            bad = [(f, m) for f, ok, m in res if not ok]
            msg = tr("ba.done", len(res) - len(bad), len(res))
            if bad:
                msg += "\n\n" + "\n".join("• %s — %s" % (os.path.basename(f), m[:80]) for f, m in bad[:8])
            self.done_box(msg, folder=out_dir)

        run_task(self, tr("tl.batch"),
                 lambda w: extras.run_batch(files, r["action"], out_dir, r["lang"], r["level"], w.report,
                                            w.is_cancelled),
                 done, determinate=True)

    # ------------------------------------------------ default PDF reader
    def default_app_dialog(self):
        QMessageBox.information(self, tr("act.default_app"), tr("da.steps"))
        QDesktopServices.openUrl(QUrl("ms-settings:defaultapps"))
