import os
import sys

# make "python main.py" work from anywhere
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SERVER_NAME = "PBPDF-single-instance-%s" % (os.environ.get("USERNAME") or os.environ.get("USER") or "user")


def _send_to_running(paths):
    """If PB PDF is already running, hand it the files and return True."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtNetwork import QLocalSocket
    import json
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(400):
        return False
    sock.write(QByteArray(json.dumps(paths).encode("utf-8")))
    sock.flush()
    sock.waitForBytesWritten(1500)
    sock.disconnectFromServer()
    return True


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
    if len(sys.argv) == 3 and sys.argv[1] == "--compress":  # Explorer right-click
        from PySide6.QtWidgets import QMessageBox
        from pbpdf.shrink import shrink
        try:
            QMessageBox.information(None, "PB PDF", "তৈরি: " + str(shrink(sys.argv[2])))
        except Exception as e:
            QMessageBox.warning(None, "PB PDF", str(e))
        return
    args = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]

    # one window for everything: a second launch (e.g. double-clicking another PDF) opens a new tab
    if _send_to_running(args):
        return
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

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

    def on_connection():
        import json
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(1500)
        raw = bytes(conn.readAll()).decode("utf-8", "ignore")
        conn.disconnectFromServer()
        try:
            paths = json.loads(raw) if raw else []
        except ValueError:
            paths = []
        if win.isMinimized():
            win.showNormal()
        win.raise_()
        win.activateWindow()
        if paths:
            win.open_paths([p for p in paths if os.path.exists(p)])

    server.newConnection.connect(on_connection)
    if args:
        QTimer.singleShot(100, lambda: win.open_paths(args))
    else:
        QTimer.singleShot(500, win.check_recovery)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
