"""Settings, paths and small persistence helpers."""
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings

ORG = "PBSoft"
APP = "PBPDF"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder that contains the executable (installed app) or the project root."""
    if is_frozen():
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def resource_path(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / rel


def user_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".local", "share")
    p = Path(base) / "PBPDF"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sub_dir(name: str) -> Path:
    p = user_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


class Settings:
    def __init__(self):
        self.q = QSettings(ORG, APP)

    def get(self, key, default=None):
        v = self.q.value(key, default)
        if isinstance(default, bool):
            return v in (True, "true", "1", 1)
        if isinstance(default, int):
            try:
                return int(v)
            except (TypeError, ValueError):
                return default
        if isinstance(default, float):
            try:
                return float(v)
            except (TypeError, ValueError):
                return default
        return v

    def set(self, key, value):
        self.q.setValue(key, value)

    # recent files ---------------------------------------------------------
    def recent(self):
        try:
            data = json.loads(self.q.value("recent", "[]"))
            return [p for p in data if os.path.exists(p)]
        except Exception:
            return []

    def add_recent(self, path):
        items = [p for p in self.recent() if p != path]
        items.insert(0, path)
        self.q.setValue("recent", json.dumps(items[:15]))

    def clear_recent(self):
        self.q.setValue("recent", "[]")

    # last page per file ---------------------------------------------------
    def last_page(self, path):
        try:
            return json.loads(self.q.value("lastpages", "{}")).get(path, 0)
        except Exception:
            return 0

    def set_last_page(self, path, page):
        try:
            d = json.loads(self.q.value("lastpages", "{}"))
        except Exception:
            d = {}
        d[path] = page
        if len(d) > 200:
            d = dict(list(d.items())[-200:])
        self.q.setValue("lastpages", json.dumps(d))


_settings = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
