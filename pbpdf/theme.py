"""Light / Dark / Sepia themes."""
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

THEMES = ("light", "dark", "sepia")

_PAL = {
    "light": dict(window="#f3f4f6", base="#ffffff", text="#1f2937", button="#e5e7eb",
                  hl="#2563eb", hltext="#ffffff", alt="#f9fafb", view="#d9dde3", border="#cbd5e1"),
    "dark": dict(window="#25272b", base="#1e1f22", text="#e5e7eb", button="#33363b",
                 hl="#3b82f6", hltext="#ffffff", alt="#2a2c30", view="#17181a", border="#44474d"),
    "sepia": dict(window="#efe6d2", base="#f8f1e1", text="#3b2f1e", button="#e2d5b8",
                  hl="#b45309", hltext="#ffffff", alt="#f3ead6", view="#d8cdb4", border="#c9b995"),
}


def viewer_bg(theme: str) -> QColor:
    return QColor(_PAL.get(theme, _PAL["light"])["view"])


def apply_theme(app: QApplication, theme: str):
    t = _PAL.get(theme, _PAL["light"])
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(t["window"]))
    p.setColor(QPalette.WindowText, QColor(t["text"]))
    p.setColor(QPalette.Base, QColor(t["base"]))
    p.setColor(QPalette.AlternateBase, QColor(t["alt"]))
    p.setColor(QPalette.Text, QColor(t["text"]))
    p.setColor(QPalette.Button, QColor(t["button"]))
    p.setColor(QPalette.ButtonText, QColor(t["text"]))
    p.setColor(QPalette.ToolTipBase, QColor(t["base"]))
    p.setColor(QPalette.ToolTipText, QColor(t["text"]))
    p.setColor(QPalette.Highlight, QColor(t["hl"]))
    p.setColor(QPalette.HighlightedText, QColor(t["hltext"]))
    p.setColor(QPalette.PlaceholderText, QColor(t["text"]).lighter(160))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(t["text"]).lighter(190))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t["text"]).lighter(190))
    app.setPalette(p)
    app.setStyleSheet(f"""
        QToolBar {{ border: none; spacing: 3px; padding: 2px; }}
        QToolButton {{ padding: 4px; border-radius: 5px; }}
        QToolButton:checked {{ background: {t['hl']}; color: {t['hltext']}; }}
        QToolButton:hover:!checked {{ background: {t['button']}; }}
        QTabBar::tab {{ padding: 6px 9px; border: 1px solid {t['border']}; border-bottom: none;
                        border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
                        background: {t['window']}; }}
        QTabBar::tab:selected {{ background: {t['base']}; font-weight: 600; }}
        QDockWidget::title {{ padding: 4px; background: {t['button']}; }}
        QStatusBar {{ border-top: 1px solid {t['border']}; }}
        QListWidget::item:selected {{ background: {t['hl']}; color: {t['hltext']}; }}
    """)
