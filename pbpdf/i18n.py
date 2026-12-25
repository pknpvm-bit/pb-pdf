"""Bangla / English strings. tr(key, *args) formats {0} {1} placeholders."""
_lang = "bn"


def set_lang(code):
    global _lang
    _lang = code if code in ("bn", "en") else "bn"


def get_lang():
    return _lang


def tr(key, *args):
    v = STR.get(key)
    if v is None:
        s = key
    else:
        s = v[1] if _lang == "bn" else v[0]
    if args:
        try:
            return s.format(*args)
        except Exception:
            return s
    return s


from .strings import STR  # noqa: E402
