"""trlang.py - Turkish support shared by the yt-* scripts.

Python's str.lower() gets Turkish wrong: "I" becomes "i" (should be "ı") and "İ" becomes "i" plus a
combining dot, which silently breaks every word match. lower() here fixes that for Turkish text.

is_turkish() decides per line, so a mixed list of English and Turkish hooks or titles is handled
line by line. Pass --lang tr or --lang en to any script to override the guess.
"""
import re

TR_CHARS = set("çğıöşüÇĞİÖŞÜ")
# Common Turkish words that have no English lookalike; two of them is a confident guess.
TR_COMMON = {"bir", "ve", "bu", "için", "ile", "değil", "çok", "ne", "neden", "nasıl", "sen", "siz",
             "ben", "biz", "ama", "gibi", "daha", "kadar", "olan", "var", "yok", "mı", "mi", "mu",
             "mü", "da", "de", "ki", "eğer", "hiç", "her", "şey", "bunu", "şu", "en", "artık",
             "ilk", "iki", "orada", "burada", "sadece", "insan", "neden", "peki", "ama", "olarak",
             "sonra", "önce", "kendi", "bile", "yani", "hem", "veya", "yeni", "büyük", "sonra"}
WORD = r"[a-z0-9çğıöşüâîû'%$.₺]+"
STEM = 5  # Turkish is agglutinative: compare words on their first letters, not whole forms


def lower(t, turkish=True):
    if not turkish:
        return t.lower()
    return t.replace("I", "ı").replace("İ", "i").lower()


def capitalize(w):
    if not w:
        return w
    head = {"i": "İ", "ı": "I"}.get(w[0], w[0].upper())
    return head + w[1:]


def is_turkish(t, force=None):
    if force in ("tr", "en"):
        return force == "tr"
    if any(c in TR_CHARS for c in t):
        return True
    ws = re.findall(r"[a-zA-Z]+", t.lower())
    return sum(1 for w in ws if w in TR_COMMON) >= 2


def pop_lang(argv):
    """Strip --lang X from argv; return (argv, 'tr' | 'en' | None)."""
    if "--lang" in argv:
        i = argv.index("--lang")
        lang = argv[i + 1] if i + 1 < len(argv) else None
        return argv[:i] + argv[i + 2:], lang
    return argv, None


# ---- shared word lists ---------------------------------------------------------------------

STOP_TR = set("""ve veya ya da de ki bir bu şu o bunu şunu onu bunlar şunlar onlar için ile gibi kadar
daha en çok az ama fakat ancak ise mi mı mu mü ne neden niye nasıl hangi kim nerede ne zaman ben sen
o biz siz onlar beni seni bizi sizi bana sana bize size benim senin bizim sizin onun var yok değil
olan olarak oldu olur olsun olmak oluyor yani işte şey hani tamam evet hayır sonra önce şimdi zaten
hep hiç her bazı bütün tüm diye dedi diyor sadece bile çünkü eğer artık böyle şöyle öyle""".split())

FILLER_TR = r"ı+|ıı+|ee+|e+h+|hı+|hmm+|şey|yani|işte|hani|tamam|evet|neyse|aslında|şöyle|" \
            r"nasıl diyeyim|ne diyordum|bir saniye|bi saniye|dur bakalım|şimdi"

VAGUE_TR = {"inanılmaz", "muhteşem", "harika", "çılgın", "çılgınca", "devasa", "efsane", "efsanevi",
            "müthiş", "sır", "sırrı", "sırları", "gizli", "güçlü", "mükemmel", "şok", "şok edici",
            "şaşırtıcı", "olağanüstü", "acayip", "süper", "akılalmaz", "devrimsel", "devrim",
            "eksiksiz", "her şey", "herşey", "nihai", "epik"}
