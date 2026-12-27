"""v1.3 handlers: Gemini AI features and page dewarp."""
import os

from PySide6.QtWidgets import QMessageBox

from . import extras, gemini
from .ai_ui import AiChatDialog, AiResultDialog, AiSettingsDialog, AiTextDialog, error_text
from .i18n import tr
from .settings import settings
from .tasks import run_task

AI_LANGS = [("বাংলা", "bn"), ("English", "en"), ("हिन्दी", "hi")]


class Tools3Mixin:
    def build_v13(self, menubar, m_pages):
        A = self.act

        def reg(menu, key, slot, sc=None, free=False):
            a = A(key, slot, sc)
            menu.addAction(a)
            (self._free_acts if free else self._tool_acts).append(a)
            self.cmd[key] = a
            return a

        reg(m_pages, "pg.dewarp", self.dewarp_dialog)
        m = self.menu(menubar, "menu.ai")
        reg(m, "ai.handwriting", self.ai_handwriting_dialog)
        reg(m, "ai.table", self.ai_table_dialog)
        m.addSeparator()
        reg(m, "ai.summary", self.ai_summary_dialog)
        reg(m, "ai.chat", self.ai_chat_dialog)
        reg(m, "ai.fix", self.ai_fix_selection)
        m.addSeparator()
        reg(m, "ai.settings", self.ai_settings_dialog, free=True)

    # ----------------------------------------------------------- helpers
    def _ai_key(self):
        key = gemini.get_key()
        if not key:
            if QMessageBox.question(self, "PB PDF", tr("ai.need_key")) == QMessageBox.Yes:
                self.ai_settings_dialog()
            key = gemini.get_key()
            if not key:
                return None
        if not settings().get("ai_privacy_ok", False):
            if QMessageBox.question(self, "PB PDF", tr("ai.privacy")) != QMessageBox.Yes:
                return None
            settings().set("ai_privacy_ok", True)
        return key

    def _ai_fail(self, msg):
        QMessageBox.warning(self, "PB PDF", error_text(msg))

    def _jpeg(self, t, i, dpi=170, clip=None):
        pix = t.doc[i].get_pixmap(dpi=dpi, alpha=False, clip=clip) if clip else t.doc[i].get_pixmap(dpi=dpi, alpha=False)
        return pix.tobytes("jpg", jpg_quality=85)

    def ai_settings_dialog(self):
        AiSettingsDialog(self).exec()

    # ----------------------------------------------------- handwriting
    def ai_handwriting_dialog(self):
        t = self._tab()
        if not t or not self._ai_key():
            return
        r = self.ask_pages(t, tr("ai.handwriting"), str(self._page_now(t)), note=tr("ai.hw_note"), extra=[
            dict(key="hint", type="combo", label=tr("ai.lang_hint"),
                 options=[(tr("tr.auto"), "auto")] + AI_LANGS, default="auto")])
        if not r:
            return
        imgs = [(i, self._jpeg(t, i)) for i in r["plist"]]

        def work(w):
            out = []
            for k, (i, img) in enumerate(imgs):
                if w.is_cancelled():
                    raise InterruptedError
                w.report(k, len(imgs))
                out.append((i, gemini.transcribe(img, r["hint"])))
            return out

        def done(res):
            if len(res) == 1:
                text = res[0][1]
            else:
                text = "\n\n".join("--- %s %d ---\n%s" % (tr("f.page"), i + 1, tx) for i, tx in res)
            AiResultDialog(self, tr("ai.handwriting"), text, os.path.splitext(t.title)[0] + "_typed.txt").exec()

        run_task(self, tr("ai.handwriting"), work, done, on_fail=self._ai_fail, determinate=True)

    def ai_region(self, i, rect_disp):
        t = self.cur()
        if not t or not self._ai_key():
            return
        from . import ops
        clip = ops.to_unrot(t.doc[i], rect_disp)
        img = self._jpeg(t, i, 220, clip)
        run_task(self, tr("tool.ai_region"), lambda w: gemini.transcribe(img, "auto"),
                 lambda txt: AiResultDialog(self, tr("tool.ai_region"), txt).exec(), on_fail=self._ai_fail)

    # ------------------------------------------------------------ table
    def ai_table_dialog(self):
        t = self._tab()
        if not t or not self._ai_key():
            return
        r = self.ask_pages(t, tr("ai.table"), str(self._page_now(t)), note=tr("ai.table_note"))
        if not r:
            return
        out = self.save_file(tr("ai.table"), os.path.splitext(t.title)[0] + "_table.xlsx", "Excel (*.xlsx)")
        if not out:
            return
        imgs = [(i, self._jpeg(t, i, 200)) for i in r["plist"]]

        def work(w):
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Border, Side
            wb = Workbook()
            wb.remove(wb.active)
            thin = Side(style="thin", color="000000")
            n = 0
            for k, (i, img) in enumerate(imgs):
                if w.is_cancelled():
                    raise InterruptedError
                w.report(k, len(imgs))
                for ti, tb in enumerate(gemini.tables_json(img), 1):
                    ws = wb.create_sheet(("P%d_T%d" % (i + 1, ti))[:31])
                    for ri, row in enumerate(tb.get("rows", []), 1):
                        for ci, val in enumerate(row, 1):
                            c = ws.cell(row=ri, column=ci, value=str(val))
                            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                            c.alignment = Alignment(wrap_text=True, vertical="center")
                    for col in ws.columns:
                        ws.column_dimensions[col[0].column_letter].width = min(
                            45, max(10, max(len(str(c.value or "")) for c in col) * 1.3))
                    n += 1
            if not n:
                raise RuntimeError(tr("ai.no_table"))
            wb.save(out)
            return n

        run_task(self, tr("ai.table"), work,
                 lambda n: self.done_box(tr("xl.done", n) + "\n" + tr("ai.check_note"), out, folder=os.path.dirname(out)),
                 on_fail=self._ai_fail, determinate=True)

    # --------------------------------------------------------- summary
    def ai_summary_dialog(self):
        t = self._tab()
        if not t or not self._ai_key():
            return
        r = self.ask_pages(t, tr("ai.summary"), "all", extra=[
            dict(key="lang", type="combo", label=tr("ai.out_lang"), options=AI_LANGS, default="bn"),
            dict(key="size", type="combo", label=tr("ai.length"),
                 options=[(tr("ai.short"), "short"), (tr("ai.medium"), "medium"), (tr("ai.long"), "detailed")],
                 default="medium")])
        if not r:
            return
        texts = []
        for i in r["plist"]:
            tx = t.doc[i].get_text("text").strip()
            texts.append("--- Page %d ---\n%s" % (i + 1, tx))
        body = "\n".join(texts)
        if len(body.replace("-", "").strip()) > 300:
            parts = [{"text": body[:150000]}]
        else:
            parts = [{"text": "Scanned pages follow as images."}] + [
                gemini.image_part(self._jpeg(t, i, 110)) for i in r["plist"][:12]]
        lang = dict((c, n) for n, c in AI_LANGS)[r["lang"]]
        prompt = {"text": "Write a %s summary of this document in %s, with the key points as short bullet lines. "
                          "Keep names, dates and numbers exact." % (r["size"], lang)}
        run_task(self, tr("ai.summary"), lambda w: gemini.generate([prompt] + parts),
                 lambda txt: AiResultDialog(self, tr("ai.summary"), txt, os.path.splitext(t.title)[0] + "_summary.txt").exec(),
                 on_fail=self._ai_fail)

    # -------------------------------------------------------- chat / fix
    def ai_chat_dialog(self):
        t = self._tab()
        if not t or not self._ai_key():
            return
        self._chat = AiChatDialog(self, t)
        self._chat.show()

    def ai_fix_selection(self):
        t = self._tab()
        if not t:
            return
        text = t.view.selected_text().strip()
        if not text:
            QMessageBox.information(self, "PB PDF", tr("translate.select_first"))
            return
        self.ai_fix_text(text)

    def ai_fix_text(self, text):
        if text.strip() and self._ai_key():
            AiTextDialog(self, text).exec()

    # ------------------------------------------------------------ dewarp
    def dewarp_dialog(self):
        t = self._tab()
        if not t:
            return
        try:
            import cv2  # noqa: F401
        except Exception:
            QMessageBox.warning(self, "PB PDF", tr("ac.nocv"))
            return
        r = self.ask_pages(t, tr("pg.dewarp"), "all", note=tr("dw.note"))
        if not r:
            return
        data = t.to_bytes()
        run_task(self, tr("pg.dewarp"),
                 lambda w: extras.dewarp_bytes(data, r["plist"], 200, w.report, w.is_cancelled),
                 lambda res: (t.apply_bytes(res[0]) if res[1] else None,
                              self.status(tr("dw.done", res[1]) if res[1] else tr("dw.none"), 9000)),
                 determinate=True)
