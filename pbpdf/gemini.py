"""Google Gemini (REST API) helper. Uses the user's own API key; nothing is bundled."""
import base64
import json
import re
import urllib.error
import urllib.request

from .settings import settings

API = "https://generativelanguage.googleapis.com/v1beta"
_transport = None  # tests: fn(method, url, payload|None, key) -> dict


class GeminiError(Exception):
    pass


def set_transport(fn):
    global _transport
    _transport = fn


def get_key():
    from .secret import load_key
    return load_key().strip()


def _call(method, path, payload, key):
    url = API + "/" + path
    if _transport:
        return _transport(method, url, payload, key)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        try:
            msg = json.loads(body)["error"]["message"]
        except Exception:
            msg = body[:200]
        raise GeminiError("%d: %s" % (e.code, msg))
    except urllib.error.URLError as e:
        raise GeminiError("network: %s" % e.reason)


def list_models(key):
    j = _call("GET", "models?pageSize=200", None, key)
    out = []
    for m in j.get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            out.append(m["name"].split("/")[-1])
    return out


def pick_model(key):
    """The model to use: the one saved in settings, else the newest 'flash' model the key can access."""
    saved = (settings().get("gemini_model", "") or "").strip()
    if saved:
        return saved
    cached = settings().get("gemini_model_auto", "")
    if cached:
        return cached
    names = list_models(key)
    best, best_v = None, -1.0
    for n in names:
        m = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash", n)
        if m and float(m.group(1)) > best_v:
            best, best_v = n, float(m.group(1))
    if not best:
        flash = [n for n in names if "flash" in n and "preview" not in n and "lite" not in n]
        best = sorted(flash)[-1] if flash else (names[0] if names else None)
    if not best:
        raise GeminiError("no model available for this key")
    settings().set("gemini_model_auto", best)
    return best


def image_part(img_bytes, mime="image/jpeg"):
    return {"inline_data": {"mime_type": mime, "data": base64.b64encode(img_bytes).decode("ascii")}}


def generate(parts, key=None, system=None, json_mode=False, history=None, temperature=0.2):
    """Send parts (list of {'text':..} / image parts). history = [(role, text)] earlier turns.
    Returns the text of the answer."""
    key = key or get_key()
    if not key:
        raise GeminiError("no key")
    model = pick_model(key)
    contents = []
    for role, content in (history or []):
        contents.append({"role": role, "parts": content if isinstance(content, list) else [{"text": content}]})
    contents.append({"role": "user", "parts": parts})
    payload = {"contents": contents, "generationConfig": {"temperature": temperature}}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    try:
        j = _call("POST", "models/%s:generateContent" % model, payload, key)
    except GeminiError as ex:
        if str(ex).startswith("404") and settings().get("gemini_model_auto", ""):
            settings().set("gemini_model_auto", "")  # model vanished: re-detect next time
        raise
    if j.get("promptFeedback", {}).get("blockReason"):
        raise GeminiError("blocked: " + j["promptFeedback"]["blockReason"])
    cands = j.get("candidates") or []
    if not cands:
        raise GeminiError("empty answer")
    parts_out = cands[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts_out).strip()


# ---------------------------------------------------------------- prompts
LANG_NAMES = {"bn": "Bengali (Bangla)", "en": "English", "hi": "Hindi", "auto": "the language(s) used"}

HANDWRITING = (
    "This is a photo or scan of a handwritten and/or printed document. Transcribe ALL the text exactly as "
    "written, in the original language and script (Bengali, English, Hindi...). Keep the line breaks and the "
    "reading order. Do not translate, correct, summarise or add anything. If a word is unreadable write [?]. "
    "Output only the transcription.")

TABLE = (
    "Extract every table in this image (handwritten or printed). Return JSON only, in this exact shape: "
    '{"tables":[{"title":"","rows":[["cell","cell"],["cell","cell"]]}]}. '
    "Keep the cell text exactly as written, keep empty cells as empty strings, keep the original language and "
    "numerals. Every row must have the same number of cells.")


def transcribe(img_bytes, hint="auto", key=None):
    extra = "" if hint == "auto" else " The main language is %s." % LANG_NAMES.get(hint, hint)
    return generate([{"text": HANDWRITING + extra}, image_part(img_bytes)], key)


def tables_json(img_bytes, key=None):
    txt = generate([{"text": TABLE}, image_part(img_bytes)], key, json_mode=True, temperature=0.0)
    txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip()
    try:
        data = json.loads(txt)
    except ValueError:
        raise GeminiError("could not read the table answer")
    return data.get("tables", []) if isinstance(data, dict) else data


def translate(text, target_name, key=None):
    return generate([{"text": "Translate the following text into %s. Keep numbers, names and line breaks. "
                              "Output only the translation.\n\n%s" % (target_name, text)}], key)


def fix_text(text, key=None):
    return generate([{"text": "Correct the spelling and grammar of this text without changing its meaning or "
                              "language. Keep line breaks. Output only the corrected text.\n\n" + text}], key)


def translate_batch(texts, target_name, key=None):
    """Translate many short texts in one request. Returns a list of the same length (or raises)."""
    prompt = ("Translate each string of this JSON array into %s. Keep numbers and names. Return ONLY a JSON "
              "array of strings with exactly %d items in the same order.\n\n%s"
              % (target_name, len(texts), json.dumps(texts, ensure_ascii=False)))
    txt = generate([{"text": prompt}], key, json_mode=True, temperature=0.0)
    txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip()
    arr = json.loads(txt)
    if not isinstance(arr, list) or len(arr) != len(texts):
        raise GeminiError("batch size mismatch")
    return [str(x) for x in arr]
