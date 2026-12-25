import os
import sys

# make "python main.py" work from anywhere
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from pbpdf import APP_NAME, i18n
    from pbpdf.mainwindow import MainWindow
    from pbpdf.settings import resource_path, settings
    from pbpdf.theme import apply_theme

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PBSoft")
    f = QFont()
    f.setFamilies(["Segoe UI", "Nirmala UI", "Noto Sans", "Noto Sans Bengali", "Arial"])
    f.setPointSize(10)
    app.setFont(f)
    ic = resource_path("assets/pbpdf.png")
    if ic.exists():
        app.setWindowIcon(QIcon(str(ic)))

    i18n.set_lang(settings().get("lang", "bn"))
    apply_theme(app, settings().get("theme", "light"))
    win = MainWindow()
    win.set_language(i18n.get_lang())
    win.show()
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    if args:
        QTimer.singleShot(100, lambda: win.open_paths(args))
    else:
        QTimer.singleShot(500, win.check_recovery)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
