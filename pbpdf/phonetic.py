"""Basic Avro-style Bangla phonetic typing (not the full Avro rule set)."""
import re

C = dict(zip("k kh g gh Ng c ch j jh NG T Th D Dh N t th d dh n p ph f b bh v m z r l sh S Sh s h R y Y".split(),
             "ক খ গ ঘ ঙ চ ছ জ ঝ ঞ ট ঠ ড ঢ ণ ত থ দ ধ ন প ফ ফ ব ভ ভ ম য র ল শ শ ষ স হ ড় য় য়".split()))
V = {"o": ("অ", ""), "a": ("আ", "া"), "i": ("ই", "ি"), "I": ("ঈ", "ী"), "u": ("উ", "ু"), "U": ("ঊ", "ূ"),
     "rri": ("ঋ", "ৃ"), "e": ("এ", "ে"), "OI": ("ঐ", "ৈ"), "O": ("ও", "ো"), "OU": ("ঔ", "ৌ")}
OTHER = {"ng": "ং", ":": "ঃ", "^": "ঁ", ".": "।"}
JOIN = set("kk kt kr kl ks gr gl cc cch jj tt tr dd dr dhr nt nd ndh nn pr pl pt br bl bd mp mb mm ll lp lk "
           "st sth sk sp sn sm str shc shr ShT ShTh ShN hm hn".split())
TOKEN = re.compile("|".join(map(re.escape, sorted({*C, *V, *OTHER}, key=len, reverse=True))) + "|.", re.S)


def to_bangla(text):
    out, prev = "", ""  # prev: the consonant token just written
    for t in TOKEN.findall(text):
        if t in C:
            if prev + t in JOIN:
                out += "্"
            out, prev = out + C[t], t
        elif t in V:
            out, prev = out + (V[t][1] if prev else V[t][0]), ""
        else:
            out, prev = out + OTHER.get(t, t), ""
    return out
