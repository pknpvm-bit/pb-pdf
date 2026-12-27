"""Gemini key, encrypted with Windows DPAPI (tied to this Windows user)."""
import base64
from .settings import settings


def load_key():
    v = settings().get("gemini_key", "") or ""
    if v.startswith("dpapi:"):
        try:
            import win32crypt
            return win32crypt.CryptUnprotectData(base64.b64decode(v[6:]), None, None, None, 0)[1].decode()
        except Exception:
            return ""
    if v:
        save_key(v)  # upgrade an old plain-text key
    return v


def save_key(key):
    try:
        import win32crypt
        blob = win32crypt.CryptProtectData(key.encode(), "PBPDF", None, None, None, 0)
        key = "dpapi:" + base64.b64encode(blob).decode() if key else ""
    except ImportError:
        pass  # not Windows
    settings().set("gemini_key", key)
