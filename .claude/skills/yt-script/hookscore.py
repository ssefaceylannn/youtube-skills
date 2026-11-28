#!/usr/bin/env python3
"""hookscore.py - score a YouTube hook before you waste a take on it.

Five properties, 0-100 each, and a verdict that is 60% the mean and 40% the weakest one. The
weakest-link weighting is deliberate: a hook with four strong properties and one dead one is a hook
that leaks at the dead one, and averaging hides that.

    python3 hookscore.py hooks.txt            # one hook per line, ranked
    python3 hookscore.py --hook "one line"    # score a single hook
    python3 hookscore.py --json hooks.txt     # machine-readable
    python3 hookscore.py --lang tr hooks.txt  # force Turkish (default: detected per line)

TURKISH. Each line is checked for Turkish and scored with Turkish word lists, Turkish lowercasing
(I->ı, İ->i), Turkish second-person suffixes (-sın, -sınız, -ınız), question particles (mı/mi) and
a shorter word band, because Turkish packs more into each word. Output is in Turkish too.

WHAT THIS CAN AND CANNOT TELL YOU. Measured against 74 real short-form hooks (first 15 seconds of
auto-captions, top-8 and bottom-8 by views across five channels): it separates deliberately bad
hooks from real ones well, and it separates a creator's own hits from their own misses barely at
all. Treat a low score as a reason to look again, never a high score as a promise.
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import trlang  # noqa: E402

FORMULAS = json.load(open(os.path.join(HERE, "hooks.json"), encoding="utf-8"))["hooks"]

FILLER = {"basically","actually","literally","just","really","very","so","kind","sort","like",
          "guys","hey","welcome","today","video","subscribe","channel"}
VAGUE = {"amazing","incredible","insane","crazy","huge","massive","game","changer","secret",
         "powerful","ultimate","best","revolutionary","mind","blowing","unbelievable"}
CONCRETE = re.compile(r"\b(\d[\d,.]*\s?(%|k|m|x|s|m|h)?|\$\d|\d+\s?(second|minute|hour|day|week|month|year)s?)\b", re.I)
YOU = re.compile(r"\b(you|your|you're|youre|yourself)\b", re.I)
STAKE = re.compile(r"\b(lose|lost|wasting|waste|quit|fail|broke|cost|risk|before|stop|never|die|dying|dead)\b", re.I)
CURIOSITY = re.compile(r"\b(why|how|what|which|until|before|but|nobody|almost|except|reason|actually)\b", re.I)
CLOSED = re.compile(r"\b(because|so that|which means)\b", re.I)

# Turkish. Text is lowercased with trlang.lower() first, so the patterns are lowercase.
FILLER_TR = {"yani","şey","işte","hani","gerçekten","cidden","resmen","çok","sadece","bayağı","falan",
             "filan","arkadaşlar","merhaba","selam","selamlar","bugün","hoş","geldiniz"}
FILLER_TR_STEMS = ("abone", "kanal", "video")
CONCRETE_TR = re.compile(r"(%\s?\d[\d.,]*|\d[\d.,]*\s?%?|₺\s?\d)")
YOU_TR_WORDS = {"sen","seni","sana","senin","sende","senden","seninle","siz","sizi","size","sizin",
                "sizde","sizden","sizinle","senin","sizin"}
# second person endings: -sın/-sınız (verbs), -ınız (your, plural), -ın/-ını/-ına (your, singular)
YOU_TR_END = re.compile(r"^(kendin\w*|\w{2,}(sın|sin|sun|sün)(ız|iz|uz|üz)?|\w{2,}(ınız|iniz|unuz|ünüz|nız|niz|nuz|nüz)"
                        r"(ı|i|u|ü|a|e|da|de|dan|den)?|\w{3,}(ın|in|un|ün)(ı|i|u|ü|a|e|da|de|dan|den)?)$")
# words that only look second person
YOU_TR_NOT = {"için","bin","din","kadın","yakın","altın","dün","gün","bugün","sonun","ün","geldiniz",
              "hoşgeldiniz","haberin","herkesin","kimsenin","birinin","bunun","şunun","onun","kanalın",
              "çoğunun","hepsinin","sizin","senin","insan","insanın","hakkın"}
YOU_TR_NOT.discard("kanalın")  # "kanalın" = "your channel" far more often than "of the channel"

# "açanların", "izleyenlerin": participle + genitive ("of those who ..."), not "your"
PARTICIPLE_GEN = re.compile(r"(y?an|y?en)(ların|lerin|ın|in)$"
                            # "metrenin", "tabanının": genitive after a vowel (-nın/-nin), never "your"
                            r"|[aeıioöuü]n(ın|in|un|ün)$")

def you_tr(text):
    """Count second-person hits in Turkish-lowercased text."""
    n = 0
    for w in re.findall(r"[a-zçğıöşü]+", text):
        if w in YOU_TR_WORDS: n += 1
        elif w in YOU_TR_NOT or PARTICIPLE_GEN.search(w): continue
        elif YOU_TR_END.match(w): n += 1
    return n

STAKE_TR = re.compile(r"\b(kaybet\w*|kaybed\w*|kayıp\w*|boşa|israf\w*|bırak\w*|vazgeç\w*|başarısız\w*|"
                      r"batır\w*|maliyet\w*|pahalı\w*|risk\w*|önce\w*|dur|durun|durdur\w*|asla|hiç|"
                      r"ölü\w*|ölüm\w*|öldür\w*|zarar\w*|hata\w*|yanlış\w*|kaçır\w*|ceza\w*|çöp\w*)\b")
CURIOSITY_TR = re.compile(r"\b(neden|niye|niçin|nasıl\w*|ne|neyi|neler\w*|hangi\w*|kadar|ama|fakat|ancak|"
                          r"kimse\w*|neredeyse|hariç|dışında|sebep\w*|aslında|meğer|gerçekte|mı|mi|mu|mü)\b")
CLOSED_TR = re.compile(r"\b(çünkü|bu yüzden|bu nedenle|demek ki|bu sayede)\b")

def words(t, tr=False):
    return re.findall(trlang.WORD if tr else r"[a-z0-9'%$.]+", trlang.lower(t, tr))

def specificity(t, tr=False):
    w = words(t, tr)
    if not w: return 0
    if tr:
        low = trlang.lower(t)
        nums = len(CONCRETE_TR.findall(t))
        vague = sum(1 for x in w if x in trlang.VAGUE_TR) + sum(1 for p in trlang.VAGUE_TR if " " in p and p in low)
        filler = sum(1 for x in w if x in FILLER_TR or x.startswith(FILLER_TR_STEMS))
    else:
        nums = len(CONCRETE.findall(t))
        vague = sum(1 for x in w if x in VAGUE)
        filler = sum(1 for x in w if x in FILLER)
    s = 34 + nums * 22 - vague * 16 - filler * 5
    # proper nouns that are not sentence-initial read as named things
    s += min(18, 6 * sum(1 for x in t.split()[1:] if x[:1].isupper()))
    return max(0, min(100, s))

def address(t, tr=False):
    if tr:
        text = trlang.lower(t)
        n, first = you_tr(text), (30 if you_tr(" ".join(text.split()[:6])) else 0)
    else:
        n = len(YOU.findall(t))
        first = 30 if YOU.search(" ".join(t.split()[:6])) else 0
    return max(0, min(100, 26 + n * 20 + first))

def stakes(t, tr=False):
    rx, conc = (STAKE_TR, CONCRETE_TR) if tr else (STAKE, CONCRETE)
    n = len(rx.findall(trlang.lower(t) if tr else t))
    return max(0, min(100, 22 + n * 26 + (14 if conc.search(t) else 0)))

def curiosity(t, tr=False):
    rx, closed_rx = (CURIOSITY_TR, CLOSED_TR) if tr else (CURIOSITY, CLOSED)
    text = trlang.lower(t) if tr else t
    n = len(rx.findall(text))
    q = 18 if t.strip().endswith("?") else 0
    # a hook that resolves itself has no gap left
    closed = -18 if closed_rx.search(text) else 0
    return max(0, min(100, 24 + n * 17 + q + closed))

def brevity(t, tr=False):
    n = len(words(t, tr))
    if n == 0: return 0
    # English: 9-24 words lands inside 10 seconds at ~150wpm. Turkish words carry suffixes that
    # English spells as separate words, so the same spoken length is roughly 7-18 words.
    lo, hi = (7, 18) if tr else (9, 24)
    if lo <= n <= hi: return 100
    if n < lo:  return max(30, 100 - (lo - n) * 11)
    return max(10, 100 - (n - hi) * 7)

PROPS = [("SPECIFICITY", specificity), ("ADDRESS", address), ("STAKES", stakes),
         ("CURIOSITY", curiosity), ("BREVITY", brevity)]

def classify(t, tr=False):
    best, hits = None, 0
    text = trlang.lower(t) if tr else t
    for f in FORMULAS:
        pats = f.get("match_tr", []) if tr else f["match"]
        n = sum(1 for p in pats if re.search(p, text, re.I))
        if n > hits: best, hits = f, n
    if not best: return ("Sınıflandırılamadı" if tr else "Unclassified"), 0
    return (f'{best["name_tr"]} ({best["name"]})' if tr else best["name"]), hits

def score(t, tr=False):
    parts = {n: fn(t, tr) for n, fn in PROPS}
    vals = list(parts.values())
    verdict = round(0.6 * (sum(vals) / len(vals)) + 0.4 * min(vals))
    name, hits = classify(t, tr)
    return parts, verdict, name, hits

def band(v, tr=False):
    if tr: return "GÜÇLÜ" if v >= 72 else "İDARE EDER" if v >= 55 else "ZAYIF"
    return "STRONG" if v >= 72 else "WORKABLE" if v >= 55 else "WEAK"

LABEL_TR = {"SPECIFICITY": "ÖZGÜLLÜK", "ADDRESS": "HİTAP", "STAKES": "BEDEL",
            "CURIOSITY": "MERAK", "BREVITY": "KISALIK"}

def report(t, parts, verdict, name, hits, tr=False):
    L = (lambda k: LABEL_TR[k]) if tr else (lambda k: k)
    print(f"\n  {t.strip()}")
    print(f"  {'-' * min(72, max(20, len(t.strip())))}")
    for k, v in parts.items():
        print(f"    {L(k):<12} {v:3d}  {'#' * (v // 5)}")
    print(f"    {'SONUÇ' if tr else 'VERDICT':<12} {verdict:3d}  {band(verdict, tr)}")
    if tr:
        print(f"    {'formül':<12} {name}" + (f"  ({hits} kalıp eşleşti)" if hits else "  (hiçbir formül eşleşmedi - bu genelde kanca değil, özettir)"))
    else:
        print(f"    formula      {name}" + (f"  ({hits} pattern{'s' if hits != 1 else ''} matched)" if hits else "  (no formula matched - that is usually a summary, not a hook)"))
    low = min(parts, key=parts.get)
    print(f"    {'en zayıf' if tr else 'weakest':<12} {L(low)} - {(FIX_TR if tr else FIX)[low]}")

FIX = {
 "SPECIFICITY": "swap one adjective for a number, a name or a date",
 "ADDRESS": "say 'you' in the first six words",
 "STAKES": "name what it costs them to keep doing it the current way",
 "CURIOSITY": "cut the half of the sentence that answers itself",
 "BREVITY": "9 to 24 words. Read it out loud and stop where you run out of breath",
}
FIX_TR = {
 "SPECIFICITY": "bir sıfatı bir sayıyla, isimle ya da tarihle değiştir",
 "ADDRESS": "ilk altı kelimede izleyiciye 'sen/siz' diye seslen",
 "STAKES": "mevcut yöntemle devam etmenin ona neye mal olduğunu söyle",
 "CURIOSITY": "cümlenin kendi sorusunu cevaplayan yarısını kes",
 "BREVITY": "7-18 kelime. Sesli oku, nefesin bittiği yerde dur",
}

def main():
    a = sys.argv[1:]
    a, force = trlang.pop_lang(a)
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]
    if "--hook" in a:
        lines = [a[a.index("--hook") + 1]]
    elif a and os.path.exists(a[0]):
        lines = [l for l in open(a[0], encoding="utf-8").read().splitlines() if l.strip()]
    else:
        print(__doc__); sys.exit(1 if not a else 0)
    out = []
    for t in lines:
        tr = trlang.is_turkish(t, force)
        parts, verdict, name, hits = score(t, tr)
        out.append({"hook": t.strip(), "lang": "tr" if tr else "en", "properties": parts,
                    "verdict": verdict, "band": band(verdict, tr), "formula": name, "matched": hits})
    out.sort(key=lambda r: -r["verdict"])
    if as_json:
        print(json.dumps([{k: v for k, v in r.items() if k != "matched"} for r in out], indent=1, ensure_ascii=False)); return
    for r in out:
        report(r["hook"], r["properties"], r["verdict"], r["formula"], r["matched"], r["lang"] == "tr")
    if len(out) > 1:
        tr = out[0]["lang"] == "tr"
        print(f"\n  {'kazanan' if tr else 'winner'}: {out[0]['hook'].strip()}  ({out[0]['verdict']}, {out[0]['band']})\n")

if __name__ == "__main__":
    main()
