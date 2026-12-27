"""Page / tool menu handlers for the main window."""
import os

import pymupdf as fitz
from PySide6.QtCore import QLocale, QUrl
from PySide6.QtGui import QDesktopServices, QPainter
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QMessageBox

from .impose import ImposeDialog, build
from . import convert, ocr, ops, textutil
from .dialogs import FileListDialog, TextViewDialog, ask, FormDialog
from .i18n import tr
from .settings import settings
from .tasks import run_task

LANGNAMES = {"ben": "বাংলা", "eng": "English", "hin": "हिन्दी", "asm": "অসমীয়া", "urd": "اردو"}


def _mm(v):
    return v * 72.0 / 25.4


class ToolsMixin:
    # ------------------------------------------------------------ menus
    def build_pages_menu(self, m):
        A = self.act
        self._tool_acts = []
        self._free_acts = []

        def add(menu, key, slot, sc=None):
            a = A(key, slot, sc)
            menu.addAction(a)
            self._tool_acts.append(a)
            self.cmd[key] = a
            return a

        add(m, "pg.rotate_cw", lambda: self.rotate_sel(90), "Ctrl+Shift+R")
        add(m, "pg.rotate_ccw", lambda: self.rotate_sel(-90), "Ctrl+Shift+L")
        add(m, "pg.rotate_range", self.rotate_dialog)
        m.addSeparator()
        add(m, "pg.delete", self.delete_dialog)
        add(m, "pg.insert_blank", self.insert_blank_dialog)
        add(m, "pg.insert_pdf", self.insert_pdf_dialog)
        add(m, "pg.extract", self.extract_dialog)
        add(m, "pg.duplicate", self.duplicate_dialog)
        m.addSeparator()
        add(m, "pg.crop", self.crop_dialog)
        add(m, "pg.remove_blank", self.remove_blank)
        add(m, "pg.impose", self.impose_dialog)
        add(m, "pg.enhance", self.enhance_dialog)
        add(m, "pg.deskew", self.deskew_dialog)
        m.addSeparator()
        add(m, "bm.add", lambda: self.bookmark_action("add", -1))

    def build_tools_menu(self, m):
        A = self.act

        def add(menu, key, slot, sc=None, free=False):
            a = A(key, slot, sc)
            menu.addAction(a)
            if free:
                self._free_acts.append(a)
            else:
                self._tool_acts.append(a)
            self.cmd[key] = a
            return a

        for key, slot in (("x.id", self.id_card), ("x.photo", self.passport)):
            add(m, key, slot, free=True)
        add(m, "x.rename", self.smart_rename, free=True)
        add(m, "x.bills", self.bills_to_excel, free=True)
        add(m, "x.notes", self.export_comments)
        add(m, "x.study", self.study)
        add(m, "x.toc", self.auto_toc)
        add(m, "x.link", self.add_link)
        add(m, "x.field", self.form_field)
        add(m, "x.agent", self.agent)
        add(m, "x.audio", self.audiobook)
        add(m, "x.pdfa", self.export_pdfa)
        add(m, "x.update", self.check_update, free=True)
        add(m, "x.library", self.library_chat, free=True)
        add(m, "x.pic", self.photo_editor, free=True)
        add(m, "x.scan", self.scan_pages, free=True)
        add(m, "x.batch", self.batch_resize, free=True)
        add(m, "x.merge_mail", self.merge_letters, free=True)
        add(m, "x.qr", self.add_qr)
        add(m, "x.collage", self.make_collage, free=True)
        add(m, "x.convert", self.convert_photos, free=True)
        add(m, "x.bill", self.make_bill, free=True)
        add(m, "x.watch", self.watch_folder, free=True)
        add(m, "x.type", self.phonetic_typing, free=True)
        add(m, "x.bijoy", self.bijoy_window, free=True)
        add(m, "x.sign", self.digital_sign)
        add(m, "x.marks", self.check_script)
        add(m, "x.local", self.offline_ai)
        add(m, "x.diff", self.diff_summary, free=True)
        add(m, "x.draft", self.draft_letter, free=True)
        m.addSeparator()

        add(m, "tl.merge", self.merge_dialog, free=True)
        add(m, "tl.split", self.split_dialog)
        add(m, "tl.compress", self.compress_dialog)
        m.addSeparator()
        add(m, "tl.protect", self.protect_dialog)
        add(m, "tl.unprotect", self.unprotect)
        m.addSeparator()
        add(m, "tl.replace", self.replace_dialog, "Ctrl+H")
        add(m, "tl.watermark", self.watermark_dialog)
        add(m, "tl.header_footer", self.header_footer_dialog)
        add(m, "tl.redact_apply", self.apply_redactions)
        add(m, "tl.flatten", self.flatten_dialog)
        m.addSeparator()
        add(m, "tl.ocr", self.ocr_dialog)
        add(m, "tl.ocr_text", self.ocr_text_dialog)
        add(m, "tl.read_aloud", self.toggle_tts, "Ctrl+Shift+A")
        m.addSeparator()
        conv = self.menu(m, "tl.convert")
        add(conv, "tl.pdf2img", self.pdf2img_dialog)
        add(conv, "tl.img2pdf", self.img2pdf_dialog, free=True)
        add(conv, "tl.pdf2word", self.pdf2word_dialog)
        add(conv, "tl.pdf2xlsx", self.pdf2xlsx_dialog)
        add(conv, "tl.pdf2pptx", self.pdf2pptx_dialog)
        add(conv, "tl.office2pdf", self.office2pdf_dialog, free=True)
        add(conv, "tl.extract_text", self.extract_text_dialog)
        add(conv, "tl.extract_images", self.extract_images_dialog)
        add(m, "tl.compare", self.compare_dialog)
        add(m, "act.props", self.act_metadata)

    def set_tools_enabled(self, has):
        for a in self._tool_acts:
            a.setEnabled(has)
        for a in self._free_acts:
            a.setEnabled(True)

    # --------------------------------------------------------- helpers
    def _tab(self):
        t = self.cur()
        if t is None:
            QMessageBox.information(self, "PB PDF", tr("msg.no_doc"))
        return t

    def _page_now(self, t):
        return t.view.current_page() + 1

    def ask_pages(self, t, title, default="all", extra=None, note=None, ok_text=None):
        n = len(t.doc)
        fields = [dict(key="pages", type="range", label=tr("f.pages"), default=default,
                       hint=tr("f.pages.hint", n))] + (extra or [])

        def val(v):
            try:
                ops.parse_ranges(v["pages"], n)
            except ValueError:
                return tr("msg.bad_range", n)
            return None

        r = ask(self, title, fields, note=note, validate=val, ok_text=ok_text)
        if r is None:
            return None
        r["plist"] = ops.parse_ranges(r["pages"], n)
        return r

    def save_file(self, title, name, flt):
        d = settings().get("last_dir", "")
        p, _ = QFileDialog.getSaveFileName(self, title, os.path.join(d, name) if d else name, flt)
        if p:
            settings().set("last_dir", os.path.dirname(p))
        return p or None

    def pick_dir(self, start=""):
        p = QFileDialog.getExistingDirectory(self, tr("pick.folder"), start or settings().get("last_dir", ""))
        return p or None

    def done_box(self, text, path=None, folder=None):
        box = QMessageBox(self)
        box.setWindowTitle("PB PDF")
        box.setText(text)
        box.setIcon(QMessageBox.Information)
        b_open = b_dir = None
        if path and path.lower().endswith(".pdf"):
            b_open = box.addButton(tr("done.open"), QMessageBox.AcceptRole)
        if folder or path:
            b_dir = box.addButton(tr("done.folder"), QMessageBox.ActionRole)
        box.addButton(tr("close"), QMessageBox.RejectRole)
        box.exec()
        c = box.clickedButton()
        if b_open is not None and c is b_open:
            self.open_path(path)
        elif b_dir is not None and c is b_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder or os.path.dirname(path)))

    def mutate(self, t, fn, pages=None):
        try:
            t.mutate(fn, pages)
            return True
        except Exception as ex:
            QMessageBox.warning(self, "PB PDF", "%s" % ex)
            return False

    def sel_or_current(self, t):
        if self.side.currentWidget() is self.thumbs:
            s = self.thumbs.selected_pages()
            if s:
                return s
        return [t.view.current_page()]

    # ---------------------------------------------------------- pages
    def rotate_sel(self, angle):
        t = self._tab()
        if t:
            pages = self.sel_or_current(t)
            self.mutate(t, lambda d: ops.rotate_pages(d, pages, angle))

    def rotate_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.rotate_range"), str(self._page_now(t)), extra=[
            dict(key="angle", type="combo", label=tr("f.angle"),
                 options=[(tr("rot.cw"), 90), (tr("rot.ccw"), -90), ("180°", 180)], default=90)])
        if r:
            self.mutate(t, lambda d: ops.rotate_pages(d, r["plist"], r["angle"]))

    def delete_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.delete"), str(self._page_now(t)))
        if r:
            if len(set(r["plist"])) >= len(t.doc):
                QMessageBox.warning(self, "PB PDF", tr("msg.cant_delete_all"))
                return
            self.mutate(t, lambda d: ops.delete_pages(d, r["plist"]))

    def insert_blank_dialog(self):
        t = self._tab()
        if not t:
            return
        n = len(t.doc)
        r = ask(self, tr("pg.insert_blank"), [
            dict(key="after", type="int", label=tr("f.after_page"), min=0, max=n, default=self._page_now(t)),
            dict(key="count", type="int", label=tr("f.count"), min=1, max=200, default=1)],
            note=tr("f.after_hint"))
        if r:
            def fn(d):
                if r["after"] > 0:
                    ops.insert_blank(d, r["after"] - 1, r["count"])
                else:
                    self._blank_at_start(d, r["count"])

            self.mutate(t, fn)

    @staticmethod
    def _blank_at_start(d, count):
        w, h = d[0].rect.width, d[0].rect.height
        for _ in range(count):
            d.new_page(pno=0, width=w, height=h)

    def insert_pdf_dialog(self):
        t = self._tab()
        if not t:
            return
        p, _ = QFileDialog.getOpenFileName(self, tr("pg.insert_pdf"), settings().get("last_dir", ""), "PDF (*.pdf)")
        if not p:
            return
        data = open(p, "rb").read()
        pw = None
        try:
            probe = ops.open_bytes(data)
        except PermissionError:
            pw, ok = QInputDialog.getText(self, tr("pw.title"), tr("pw.prompt", os.path.basename(p)), QLineEdit.Password)
            if not ok:
                return
            try:
                probe = ops.open_bytes(data, pw)
            except Exception:
                QMessageBox.warning(self, "PB PDF", tr("pw.wrong"))
                return
        n_src = len(probe)
        n = len(t.doc)
        r = ask(self, tr("pg.insert_pdf"), [
            dict(key="src", type="range", label=tr("f.src_pages"), default="all", hint=tr("f.pages.hint", n_src)),
            dict(key="after", type="int", label=tr("f.after_page"), min=0, max=n, default=self._page_now(t))],
            validate=lambda v: None if self._range_ok(v["src"], n_src) else tr("msg.bad_range", n_src))
        if not r:
            return
        src = ops.parse_ranges(r["src"], n_src)
        self.mutate(t, lambda d: ops.insert_pdf_pages(d, data, pw, r["after"] - 1, src))

    @staticmethod
    def _range_ok(spec, n):
        try:
            ops.parse_ranges(spec, n)
            return True
        except ValueError:
            return False

    def extract_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.extract"), str(self._page_now(t)))
        if r:
            self.extract_pages(t, r["plist"])

    def extract_pages(self, t, pages):
        out = self.save_file(tr("pg.extract"), os.path.splitext(t.title)[0] + "_extract.pdf", "PDF (*.pdf)")
        if out:
            with open(out, "wb") as f:
                f.write(ops.extract_pages_bytes(t.to_bytes(), pages))
            self.done_box(tr("msg.done"), out)

    def duplicate_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.duplicate"), str(self._page_now(t)))
        if r:
            self.mutate(t, lambda d: ops.duplicate_pages(d, r["plist"]))

    def crop_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.crop"), "all", extra=[
            dict(key="top", type="float", label=tr("f.top_mm"), max=500, default=0),
            dict(key="bottom", type="float", label=tr("f.bottom_mm"), max=500, default=0),
            dict(key="left", type="float", label=tr("f.left_mm"), max=500, default=0),
            dict(key="right", type="float", label=tr("f.right_mm"), max=500, default=0)])
        if r:
            self.mutate(t, lambda d: ops.crop_pages(d, r["plist"], _mm(r["top"]), _mm(r["right"]),
                                                    _mm(r["bottom"]), _mm(r["left"])))

    def impose_dialog(self):
        t = self._tab()
        if not t:
            return
        dlg = ImposeDialog(len(t.doc), self)
        if not dlg.exec():
            return
        try:
            data = build(ops.doc_bytes(t.doc), dlg.sides(), dlg.rows.value(), dlg.cols.value(),
                         dlg.land.isChecked(), dlg.border.isChecked(), getattr(t, "password", None))
        except Exception as e:
            QMessageBox.warning(self, "PB PDF", str(e))
            return
        self.open_path(None, data=data, title="N-up.pdf", modified=True)

    def remove_blank(self):
        t = self._tab()
        if not t:
            return
        blanks = ops.blank_pages(t.doc)
        if not blanks:
            QMessageBox.information(self, "PB PDF", tr("msg.no_blank"))
            return
        if len(blanks) >= len(t.doc):
            QMessageBox.warning(self, "PB PDF", tr("msg.cant_delete_all"))
            return
        s = ", ".join(str(b + 1) for b in blanks[:40])
        if QMessageBox.question(self, "PB PDF", tr("msg.blank_found", len(blanks), s)) == QMessageBox.Yes:
            self.mutate(t, lambda d: ops.delete_pages(d, blanks))

    def deskew_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.deskew"), "all", note=tr("deskew.note"))
        if not r:
            return
        data = t.to_bytes()
        pages = [i for i in r["plist"] if not ocr.page_has_text(t.doc[i])]
        if not pages:
            QMessageBox.information(self, "PB PDF", tr("deskew.none"))
            return

        def work(w):
            return ops.deskew_bytes(data, pages, w.report, w.is_cancelled)

        def done(res):
            new, n = res
            if n:
                t.apply_bytes(new)
            self.status(tr("deskew.done", n))

        run_task(self, tr("pg.deskew"), work, done, determinate=True)

    # ------------------------------------------------ thumbnails / bookmarks
    def reorder_pages_to(self, order):
        t = self.cur()
        if t and sorted(order) == list(range(len(t.doc))):
            self.mutate(t, lambda d: ops.reorder_pages(d, order))
        elif t:
            self.thumbs.rebuild()

    def thumb_action(self, key, pages):
        t = self.cur()
        if not t:
            return
        n = len(t.doc)
        if key == "rotate_cw":
            self.mutate(t, lambda d: ops.rotate_pages(d, pages, 90))
        elif key == "rotate_ccw":
            self.mutate(t, lambda d: ops.rotate_pages(d, pages, -90))
        elif key == "delete":
            if len(set(pages)) >= n:
                QMessageBox.warning(self, "PB PDF", tr("msg.cant_delete_all"))
            elif QMessageBox.question(self, "PB PDF", tr("msg.confirm_delete", len(pages))) == QMessageBox.Yes:
                self.mutate(t, lambda d: ops.delete_pages(d, pages))
        elif key == "duplicate":
            self.mutate(t, lambda d: ops.duplicate_pages(d, pages))
        elif key == "extract":
            self.extract_pages(t, pages)
        elif key == "insert_blank":
            last = max(pages)
            self.mutate(t, lambda d: ops.insert_blank(d, last, 1))
        elif key in ("move_up", "move_down"):
            order, sel = list(range(n)), set(pages)
            if key == "move_up":
                for i in range(1, n):
                    if order[i] in sel and order[i - 1] not in sel:
                        order[i - 1], order[i] = order[i], order[i - 1]
            else:
                for i in range(n - 2, -1, -1):
                    if order[i] in sel and order[i + 1] not in sel:
                        order[i + 1], order[i] = order[i], order[i + 1]
            if order != list(range(n)):
                self.mutate(t, lambda d: ops.reorder_pages(d, order))

    def bookmark_action(self, action, idx):
        t = self.cur()
        if not t:
            return
        toc = t.doc.get_toc(simple=True)
        if action == "add":
            p = t.view.current_page() + 1
            title, ok = QInputDialog.getText(self, tr("bm.add"), tr("bm.title"), text=tr("bm.default", p))
            if not ok or not title.strip():
                return
            pos = len(toc)
            for k, e in enumerate(toc):
                if e[2] > p:
                    pos = k
                    break
            toc.insert(pos, [1, title.strip(), p])
        elif action == "rename" and 0 <= idx < len(toc):
            title, ok = QInputDialog.getText(self, tr("bm.rename"), tr("bm.title"), text=toc[idx][1])
            if not ok or not title.strip():
                return
            toc[idx][1] = title.strip()
        elif action == "delete" and 0 <= idx < len(toc):
            del toc[idx]
        else:
            return
        if toc and toc[0][0] != 1:
            toc[0][0] = 1
        for k in range(1, len(toc)):
            if toc[k][0] > toc[k - 1][0] + 1:
                toc[k][0] = toc[k - 1][0] + 1
        if self.mutate(t, lambda d: d.set_toc(toc), pages=[]):
            self.outline.set_tab(t)
            self.side.setCurrentWidget(self.outline)

    def delete_annot(self, page, xref):
        t = self.cur()
        if not t:
            return

        def fn(d):
            pg = d[page]
            a = pg.load_annot(xref)
            if a is not None:
                pg.delete_annot(a)

        if self.mutate(t, fn, [page]):
            self.annot_panel.refresh()

    # ------------------------------------------------------------ tools
    def merge_dialog(self):
        t = self.cur()
        init = [t.path] if (t and t.path) else []
        dlg = FileListDialog(self, tr("tl.merge"), "PDF (*.pdf)", initial=init, note=tr("merge.note"))
        if not dlg.exec():
            return
        files = dlg.files()
        items = []
        for f in files:
            pw = None
            try:
                ops.open_bytes(open(f, "rb").read())
            except PermissionError:
                pw, ok = QInputDialog.getText(self, tr("pw.title"), tr("pw.prompt", os.path.basename(f)), QLineEdit.Password)
                if not ok:
                    return
            except Exception as ex:
                QMessageBox.warning(self, "PB PDF", "%s: %s" % (os.path.basename(f), ex))
                return
            items.append((f, pw))
        out = self.save_file(tr("tl.merge"), "merged.pdf", "PDF (*.pdf)")
        if not out:
            return
        run_task(self, tr("tl.merge"), lambda w: ops.merge_files(items, out, w.report),
                 lambda _: self.done_box(tr("msg.done"), out), determinate=True)

    def split_dialog(self):
        t = self._tab()
        if not t:
            return
        n = len(t.doc)
        base = os.path.splitext(t.title)[0]
        r = ask(self, tr("tl.split"), [
            dict(key="mode", type="combo", label=tr("f.mode"),
                 options=[(tr("split.every"), "every"), (tr("split.ranges"), "ranges")], default="every"),
            dict(key="every", type="int", label=tr("f.every_n"), min=1, max=max(1, n), default=1),
            dict(key="ranges", type="text", label=tr("f.ranges"), default="", hint="1-3; 4-6; 7-"),
            dict(key="dir", type="dir", label=tr("f.folder"), default=os.path.dirname(t.path) if t.path else "")],
            note=tr("split.note"),
            validate=lambda v: tr("msg.need_folder") if not v["dir"] else None)
        if not r:
            return
        data = t.to_bytes()
        out_dir = r["dir"]
        os.makedirs(out_dir, exist_ok=True)

        def work(w):
            if r["mode"] == "every":
                return ops.split_every(data, r["every"], out_dir, base)
            groups = [g.strip() for g in r["ranges"].split(";") if g.strip()]
            return ops.split_ranges(data, groups, out_dir, base)

        run_task(self, tr("tl.split"), work,
                 lambda files: self.done_box(tr("split.done", len(files)), folder=out_dir),
                 on_fail=lambda m: QMessageBox.warning(self, "PB PDF", tr("msg.bad_range", n) + "\n" + m))

    def compress_dialog(self):
        t = self._tab()
        if not t:
            return
        r = ask(self, tr("tl.compress"), [
            dict(key="level", type="combo", label=tr("f.level"),
                 options=[(tr("cmp.light"), "light"), (tr("cmp.medium"), "medium"), (tr("cmp.strong"), "strong")],
                 default="medium")], note=tr("cmp.note"))
        if not r:
            return
        out = self.save_file(tr("tl.compress"), os.path.splitext(t.title)[0] + "_small.pdf", "PDF (*.pdf)")
        if not out:
            return
        data = t.to_bytes()

        def work(w):
            res = ops.compress_bytes(data, r["level"])
            with open(out, "wb") as f:
                f.write(res)
            return len(data), len(res)

        def done(sz):
            a, b = sz
            pct = (1 - b / a) * 100 if a else 0
            self.done_box(tr("cmp.done", a / 1024 / 1024, b / 1024 / 1024, pct), out)

        run_task(self, tr("tl.compress"), work, done)

    def protect_dialog(self):
        t = self._tab()
        if not t:
            return
        r = ask(self, tr("tl.protect"), [
            dict(key="pw", type="password", label=tr("f.password")),
            dict(key="pw2", type="password", label=tr("f.password2")),
            dict(key="owner", type="password", label=tr("f.owner_pw")),
            dict(key="print", type="check", label=tr("f.allow_print"), default=True),
            dict(key="copy", type="check", label=tr("f.allow_copy"), default=True),
            dict(key="edit", type="check", label=tr("f.allow_edit"), default=False)],
            note=tr("protect.note"),
            validate=lambda v: tr("msg.pw_empty") if not v["pw"] else (tr("msg.pw_mismatch") if v["pw"] != v["pw2"] else None))
        if not r:
            return
        out = self.save_file(tr("tl.protect"), os.path.splitext(t.title)[0] + "_protected.pdf", "PDF (*.pdf)")
        if not out:
            return
        data = t.to_bytes()
        run_task(self, tr("tl.protect"),
                 lambda w: open(out, "wb").write(ops.encrypt_bytes(data, r["pw"], r["owner"] or None,
                                                                   r["print"], r["copy"], r["edit"])),
                 lambda _: self.done_box(tr("msg.done"), out))

    def unprotect(self):
        t = self._tab()
        if not t:
            return
        if t.password:
            t.password = None
            t.set_modified(True)
            QMessageBox.information(self, "PB PDF", tr("unprotect.done"))
        else:
            QMessageBox.information(self, "PB PDF", tr("unprotect.none"))

    def watermark_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.watermark"), "all", extra=[
            dict(key="kind", type="combo", label=tr("f.kind"),
                 options=[(tr("wm.text"), "text"), (tr("wm.image"), "image")], default="text"),
            dict(key="text", type="text", label=tr("f.text"), default="CONFIDENTIAL"),
            dict(key="size", type="int", label=tr("f.font_size"), min=8, max=300, default=64),
            dict(key="color", type="color", label=tr("f.color"), default=(0.6, 0.6, 0.6)),
            dict(key="angle", type="int", label=tr("f.angle_deg"), min=-90, max=90, default=45),
            dict(key="image", type="file_open", label=tr("f.image_file"),
                 filter="Images (*.png *.jpg *.jpeg *.bmp *.webp)"),
            dict(key="scale", type="int", label=tr("f.scale_pct"), min=5, max=400, default=60),
            dict(key="opacity", type="int", label=tr("f.opacity_pct"), min=5, max=100, default=30),
            dict(key="mode", type="combo", label=tr("f.layout"),
                 options=[(tr("wm.center"), "center"), (tr("wm.tile"), "tile")], default="center")])
        if not r:
            return
        op = r["opacity"] / 100.0

        def fn(d):
            if r["kind"] == "text":
                if not r["text"].strip():
                    raise ValueError(tr("msg.text_empty"))
                ops.watermark_text(d, r["text"], r["size"], r["color"], op, r["angle"], r["plist"], r["mode"])
            else:
                if not r["image"]:
                    raise ValueError(tr("msg.need_image"))
                ops.watermark_image(d, r["image"], r["scale"], op, r["plist"], r["mode"])

        self.mutate(t, fn)

    def header_footer_dialog(self):
        t = self._tab()
        if not t:
            return
        POS = [(tr("pos." + p), p) for p in ops.POSITIONS]
        r = self.ask_pages(t, tr("tl.header_footer"), "all", note=tr("hf.note"), extra=[
            dict(key="preset", type="combo", label=tr("f.preset"),
                 options=[(tr("hf.pagenum"), "num"), (tr("hf.header"), "head"), (tr("hf.footer"), "foot"),
                          (tr("hf.bates"), "bates")], default="num"),
            dict(key="template", type="text", label=tr("f.template"), default="{n} / {total}"),
            dict(key="pos", type="combo", label=tr("f.position"), options=POS, default="bottom-center"),
            dict(key="size", type="int", label=tr("f.font_size"), min=6, max=48, default=10),
            dict(key="color", type="color", label=tr("f.color"), default=(0.1, 0.1, 0.1)),
            dict(key="margin", type="int", label=tr("f.margin_pt"), min=4, max=150, default=28),
            dict(key="start", type="int", label=tr("f.start_no"), min=0, max=999999, default=1),
            dict(key="pad", type="int", label=tr("f.zero_pad"), min=0, max=10, default=0),
            dict(key="bn", type="check", label=tr("f.bangla_digits"), default=False)])
        if not r:
            return
        fn_name = os.path.splitext(t.title)[0]
        self.mutate(t, lambda d: ops.stamp_pages(d, r["template"], r["pos"], r["size"], r["color"], r["margin"],
                                                 r["plist"], r["start"], r["pad"], r["bn"], fn_name))

    def apply_redactions(self):
        t = self._tab()
        if not t:
            return
        n = ops.count_redactions(t.doc)
        if not n:
            QMessageBox.information(self, "PB PDF", tr("redact.none"))
            return
        if QMessageBox.warning(self, "PB PDF", tr("redact.confirm", n), QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.mutate(t, lambda d: ops.apply_redactions(d))

    def flatten_dialog(self):
        t = self._tab()
        if not t:
            return
        if QMessageBox.question(self, "PB PDF", tr("flatten.confirm")) == QMessageBox.Yes:
            self.mutate(t, lambda d: ops.flatten(d))

    def act_metadata(self):
        t = self._tab()
        if not t:
            return
        m = t.doc.metadata or {}
        r = ask(self, tr("act.props"), [
            dict(key="title", type="text", label=tr("meta.title"), default=m.get("title", "")),
            dict(key="author", type="text", label=tr("meta.author"), default=m.get("author", "")),
            dict(key="subject", type="text", label=tr("meta.subject"), default=m.get("subject", "")),
            dict(key="keywords", type="text", label=tr("meta.keywords"), default=m.get("keywords", ""))])
        if r:
            self.mutate(t, lambda d: ops.set_metadata(d, r), pages=[])

    # -------------------------------------------------------------- OCR
    def _ocr_langs(self):
        langs = ocr.available_languages()
        opts = []
        if "ben" in langs and "eng" in langs:
            opts.append((LANGNAMES["ben"] + " + English", "ben+eng"))
        if "hin" in langs and "eng" in langs:
            opts.append((LANGNAMES["hin"] + " + English", "hin+eng"))
        for l in langs:
            opts.append((LANGNAMES.get(l, l), l))
        return opts

    def _ocr_ready(self):
        if not ocr.find_tesseract() or not ocr.available_languages():
            QMessageBox.warning(self, "PB PDF", tr("ocr.missing"))
            return False
        return True

    def ocr_dialog(self):
        t = self._tab()
        if not t or not self._ocr_ready():
            return
        r = self.ask_pages(t, tr("tl.ocr"), "all", note=tr("ocr.note"), extra=[
            dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=self._ocr_langs()),
            dict(key="dpi", type="combo", label=tr("f.dpi"), options=[("200", 200), ("300", 300), ("400", 400)], default=300),
            dict(key="skip", type="check", label=tr("f.skip_text"), default=True)])
        if not r:
            return
        data = t.to_bytes()

        def work(w):
            return ocr.ocr_document(data, r["plist"], r["lang"], r["dpi"], r["skip"], w.report, w.is_cancelled)

        def done(res):
            new, n = res
            if n:
                t.apply_bytes(new)
            self.done_box(tr("ocr.done", n)) if not n else self.status(tr("ocr.done", n), 9000)

        run_task(self, tr("tl.ocr"), work, done, determinate=True)

    def ocr_text_dialog(self):
        t = self._tab()
        if not t or not self._ocr_ready():
            return
        r = ask(self, tr("tl.ocr_text"), [
            dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=self._ocr_langs()),
            dict(key="page", type="int", label=tr("f.page"), min=1, max=len(t.doc), default=self._page_now(t))])
        if not r:
            return
        idx = r["page"] - 1
        data = t.to_bytes()

        def work(w):
            d = ops.open_bytes(data)
            return ocr.ocr_page_text(d, idx, r["lang"], 300)

        run_task(self, tr("tl.ocr_text"), work,
                 lambda txt: TextViewDialog(self, tr("tl.ocr_text"), txt, save_name="ocr.txt").exec())

    # ---------------------------------------------------------- convert
    def extract_text_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.extract_text"), "all")
        if r:
            txt = ops.extract_text(t.doc, r["plist"])
            if not txt.replace("-", "").strip():
                QMessageBox.information(self, "PB PDF", tr("msg.no_text"))
            TextViewDialog(self, tr("tl.extract_text"), txt,
                           save_name=os.path.splitext(t.title)[0] + ".txt").exec()

    def extract_images_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.extract_images"), "all", extra=[
            dict(key="dir", type="dir", label=tr("f.folder"), default=os.path.dirname(t.path) if t.path else "")],
            ok_text=None)
        if not r or not r["dir"]:
            return
        data, base = t.to_bytes(), os.path.splitext(t.title)[0]
        run_task(self, tr("tl.extract_images"), lambda w: ops.extract_images(data, r["plist"], r["dir"], base),
                 lambda n: self.done_box(tr("img.extracted", n), folder=r["dir"]))

    def pdf2img_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.pdf2img"), "all", extra=[
            dict(key="dpi", type="combo", label=tr("f.dpi"), options=[("96", 96), ("150", 150), ("200", 200), ("300", 300), ("600", 600)], default=150),
            dict(key="fmt", type="combo", label=tr("f.format"), options=[("PNG", "png"), ("JPG", "jpg")], default="png"),
            dict(key="dir", type="dir", label=tr("f.folder"), default=os.path.dirname(t.path) if t.path else "")])
        if not r or not r["dir"]:
            return
        data, base = t.to_bytes(), os.path.splitext(t.title)[0]
        run_task(self, tr("tl.pdf2img"),
                 lambda w: ops.pdf_to_images(data, r["plist"], r["dir"], base, r["dpi"], r["fmt"], w.report, w.is_cancelled),
                 lambda files: self.done_box(tr("img.saved", len(files)), folder=r["dir"]), determinate=True)

    def img2pdf_dialog(self):
        langs = self._ocr_langs() or [("ben+eng", "ben+eng")]
        dlg = FileListDialog(self, tr("tl.img2pdf"), "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)", extra=[
            dict(key="size", type="combo", label=tr("f.page_size"),
                 options=[("A4", "a4"), (tr("size.fit"), "fit"), ("A5", "a5"), ("Letter", "letter")], default="a4"),
            dict(key="margin", type="int", label=tr("f.margin_pt"), min=0, max=100, default=0),
            dict(key="enh", type="combo", label=tr("f.enhance"),
                 options=[(tr("enh.none"), "none"), (tr("enh.color"), "color"), (tr("enh.gray"), "gray"),
                          (tr("enh.bw"), "bw")], default="color"),
            dict(key="ocr", type="check", label=tr("f.ocr_after"), default=True),
            dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=langs)], note=tr("img2pdf.note"))
        if not dlg.exec():
            return
        v, files = dlg.values(), dlg.files()
        if v["ocr"] and not self._ocr_ready():
            return
        out = self.save_file(tr("tl.img2pdf"), "images.pdf", "PDF (*.pdf)")
        if not out:
            return

        def work(w):
            ops.images_to_pdf(files, out, v["size"], v["margin"], w.report, w.is_cancelled)
            if v["enh"] != "none" or v["ocr"]:
                data = open(out, "rb").read()
                pages = list(range(len(fitz.open(stream=data, filetype="pdf"))))
                if v["enh"] != "none":
                    data, _ = ops.enhance_bytes(data, pages, v["enh"], True, 200, w.report, w.is_cancelled)
                if v["ocr"]:
                    data, _ = ocr.ocr_document(data, pages, v["lang"], 300, False, w.report, w.is_cancelled)
                with open(out, "wb") as f:
                    f.write(data)

        run_task(self, tr("tl.img2pdf"), work, lambda _: self.done_box(tr("msg.done"), out), determinate=True)

    def _conv_prepare(self, title, extra, note=None):
        """Common dialog for the PDF -> Word / Excel / PowerPoint converters."""
        t = self._tab()
        if not t:
            return None
        langs = self._ocr_langs() or [("ben+eng", "ben+eng")]
        r = self.ask_pages(t, title, "all", note=(note + "\n" if note else "") + tr("conv.note"),
                           extra=extra + [dict(key="lang", type="combo", label=tr("f.ocr_lang"), options=langs,
                                               default=settings().get("ocr_lang", None))])
        if not r:
            return None
        scanned = [i for i in r["plist"] if not ocr.page_has_text(t.doc[i])]
        if scanned and not self._ocr_ready():
            return None
        r["tab"] = t
        return r

    def pdf2word_dialog(self):
        r = self._conv_prepare(tr("tl.pdf2word"), [
            dict(key="engine", type="combo", label=tr("f.engine"),
                 options=[(tr("eng.auto"), "auto"), (tr("eng.builtin"), "builtin")], default="auto"),
            dict(key="breaks", type="check", label=tr("f.keep_breaks"), default=True)])
        if not r:
            return
        t = r["tab"]
        out = self.save_file(tr("tl.pdf2word"), os.path.splitext(t.title)[0] + ".docx", "Word (*.docx)")
        if not out:
            return
        data = t.to_bytes()

        def work(w):
            return convert.pdf_to_word(data, out, r["plist"], r["lang"], r["breaks"], r["engine"],
                                       w.report, w.is_cancelled)

        run_task(self, tr("tl.pdf2word"), work,
                 lambda eng: self.done_box(tr("msg.done") + "  (" + eng + ")", out, folder=os.path.dirname(out)),
                 determinate=True)

    def pdf2xlsx_dialog(self):
        r = self._conv_prepare(tr("tl.pdf2xlsx"), [
            dict(key="mode", type="combo", label=tr("f.xl_mode"),
                 options=[(tr("xl.per_table"), "per_table"), (tr("xl.one_sheet"), "one_sheet")], default="per_table"),
            dict(key="text", type="check", label=tr("f.xl_text"), default=True),
            dict(key="num", type="check", label=tr("f.xl_numbers"), default=True)], note=tr("xl.note"))
        if not r:
            return
        t = r["tab"]
        out = self.save_file(tr("tl.pdf2xlsx"), os.path.splitext(t.title)[0] + ".xlsx", "Excel (*.xlsx)")
        if not out:
            return
        data = t.to_bytes()
        run_task(self, tr("tl.pdf2xlsx"),
                 lambda w: convert.pdf_to_excel(data, out, r["plist"], r["lang"], r["mode"], r["text"], r["num"],
                                                w.report, w.is_cancelled),
                 lambda n: self.done_box(tr("xl.done", n), out, folder=os.path.dirname(out)), determinate=True)

    def pdf2pptx_dialog(self):
        r = self._conv_prepare(tr("tl.pdf2pptx"), [
            dict(key="mode", type="combo", label=tr("f.pp_mode"),
                 options=[(tr("pp.exact"), "exact"), (tr("pp.native"), "native"), (tr("pp.picture"), "picture")],
                 default="exact")], note=tr("pp.note"))
        if not r:
            return
        t = r["tab"]
        out = self.save_file(tr("tl.pdf2pptx"), os.path.splitext(t.title)[0] + ".pptx", "PowerPoint (*.pptx)")
        if not out:
            return
        data = t.to_bytes()
        run_task(self, tr("tl.pdf2pptx"),
                 lambda w: convert.pdf_to_pptx(data, out, r["plist"], r["lang"], r["mode"], w.report, w.is_cancelled),
                 lambda _: self.done_box(tr("msg.done"), out, folder=os.path.dirname(out)), determinate=True)

    # ------------------------------------------------ v1.1 editing helpers
    def ocr_region(self, i, rect_disp):
        t = self.cur()
        if not t or not self._ocr_ready():
            return
        page = t.doc[i]
        clip = ops.to_unrot(page, rect_disp)
        png = page.get_pixmap(clip=clip, dpi=300, alpha=False).tobytes("png")
        lang = settings().get("ocr_lang", "") or (self._ocr_langs() or [("", "ben+eng")])[0][1]

        def work(w):
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                f = os.path.join(td, "r.png")
                with open(f, "wb") as fh:
                    fh.write(png)
                return ocr.ocr_text(f, lang, 300)

        def done(txt):
            from PySide6.QtGui import QGuiApplication
            txt = txt.strip()
            if txt:
                QGuiApplication.clipboard().setText(txt)
            TextViewDialog(self, tr("tool.ocr_region"), txt or tr("msg.no_text"), save_name="ocr.txt").exec()

        run_task(self, tr("tool.ocr_region"), work, done)

    def replace_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("tl.replace"), "all", note=tr("replace.note"), extra=[
            dict(key="find", type="text", label=tr("f.find")),
            dict(key="repl", type="text", label=tr("f.replace_with"))])
        if not r:
            return
        if not r["find"].strip():
            QMessageBox.warning(self, "PB PDF", tr("msg.text_empty"))
            return
        box = []
        if self.mutate(t, lambda d: box.append(ops.replace_text(d, r["find"], r["repl"], r["plist"]))):
            n = box[0] if box else 0
            if n == 0:
                t.undo()
                QMessageBox.information(self, "PB PDF", tr("replace.none"))
            else:
                self.status(tr("replace.done", n), 8000)

    def enhance_dialog(self):
        t = self._tab()
        if not t:
            return
        r = self.ask_pages(t, tr("pg.enhance"), "all", note=tr("enhance.note"), extra=[
            dict(key="mode", type="combo", label=tr("f.enhance"),
                 options=[(tr("enh.color"), "color"), (tr("enh.gray"), "gray"), (tr("enh.bw"), "bw")], default="color"),
            dict(key="straight", type="check", label=tr("f.straighten"), default=True)])
        if not r:
            return
        data = t.to_bytes()

        def work(w):
            return ops.enhance_bytes(data, r["plist"], r["mode"], r["straight"], 200, w.report, w.is_cancelled)

        def done(res):
            t.apply_bytes(res[0])
            self.status(tr("enhance.done", res[1]), 8000)

        run_task(self, tr("pg.enhance"), work, done, determinate=True)

    def office2pdf_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("tl.office2pdf"), settings().get("last_dir", ""),
                                           "Office (*.doc *.docx *.xls *.xlsx *.ppt *.pptx *.odt *.rtf *.txt *.csv)")
        if not p:
            return
        out = self.save_file(tr("tl.office2pdf"), os.path.splitext(os.path.basename(p))[0] + ".pdf", "PDF (*.pdf)")
        if not out:
            return
        run_task(self, tr("tl.office2pdf"), lambda w: ops.office_to_pdf(p, out),
                 lambda _: self.done_box(tr("msg.done"), out),
                 on_fail=lambda m: QMessageBox.warning(self, "PB PDF", tr("msg.no_office") if "no-office" in m else m))

    def compare_dialog(self):
        t = self._tab()
        if not t:
            return
        p, _ = QFileDialog.getOpenFileName(self, tr("tl.compare"), settings().get("last_dir", ""), "PDF (*.pdf)")
        if not p:
            return
        try:
            other = open(p, "rb").read()
            ops.open_bytes(other)
        except Exception as ex:
            QMessageBox.warning(self, "PB PDF", str(ex))
            return
        data = t.to_bytes()
        run_task(self, tr("tl.compare"), lambda w: ops.compare_html(data, other, t.title, os.path.basename(p)),
                 lambda res: TextViewDialog(self, tr("tl.compare"), html=res[0]).exec())

    # ------------------------------------------------------------ print
    def act_print(self):
        t = self._tab()
        if not t:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        from PySide6.QtGui import QImage
        from PySide6.QtCore import QRect, Qt
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        dlg.setOption(QPrintDialog.PrintPageRange, True)
        dlg.setMinMax(1, len(t.doc))
        if not dlg.exec():
            return
        a, b = printer.fromPage(), printer.toPage()
        pages = list(range(a - 1, b)) if a and b else list(range(len(t.doc)))
        dpi = min(300, max(150, printer.resolution()))
        painter = QPainter(printer)
        try:
            for k, i in enumerate(pages):
                if k:
                    printer.newPage()
                pix = t.doc[i].get_pixmap(dpi=dpi, alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                area = painter.viewport()
                scaled = img.size().scaled(area.size(), Qt.KeepAspectRatio)
                painter.setViewport(area.x(), area.y(), scaled.width(), scaled.height())
                painter.setWindow(img.rect())
                painter.drawImage(0, 0, img)
                painter.setViewport(area)
                painter.setWindow(area)
        finally:
            painter.end()

    # -------------------------------------------------------------- TTS
    def toggle_tts(self):
        t = self._tab()
        if not t:
            return
        if self._tts_reading:
            self._tts_stop()
            return
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech
        except Exception:
            QMessageBox.warning(self, "PB PDF", tr("tts.unavailable"))
            return
        if self._tts is None:
            self._tts = QTextToSpeech(self)
            self._tts.stateChanged.connect(self._tts_state)
        self._tts_reading = True
        self._tts_page = t.view.current_page()
        self._tts_speak()

    def _tts_stop(self):
        self._tts_reading = False
        if self._tts:
            self._tts.stop()
        self.status(tr("tts.stopped"))

    def _tts_speak(self):
        t = self.cur()
        if not t or self._tts_page >= len(t.doc):
            self._tts_stop()
            return
        txt = t.doc[self._tts_page].get_text("text").strip()
        if not txt:
            self._tts_page += 1
            self._tts_speak()
            return
        t.view.go_to_page(self._tts_page)
        has_bn = any("\u0980" <= c <= "\u09ff" for c in txt)
        want = QLocale.Bengali if has_bn else QLocale.English
        voices = [v for v in self._tts.availableVoices() if v.locale().language() == want]
        if voices:
            self._tts.setVoice(voices[0])
        elif has_bn:
            QMessageBox.information(self, "PB PDF", tr("tts.no_bn_voice"))
        self.status(tr("tts.reading", self._tts_page + 1))
        self._tts.say(txt)

    def _tts_state(self, state):
        from PySide6.QtTextToSpeech import QTextToSpeech
        if self._tts_reading and state == QTextToSpeech.State.Ready:
            self._tts_page += 1
            self._tts_speak()
