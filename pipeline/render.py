#!/usr/bin/env python3
"""render.py - bolumlu bir plan.json'dan yayina hazir uzun video (16:9) ve Shorts (9:16) uretir.

    python3 pipeline/render.py uretim/001-kis/plan.json --preflight   # gorseller + kontrol, SES YOK, ucretsiz
    python3 pipeline/render.py uretim/001-kis/plan.json               # tam uretim

Sira bilerek boyle: once gorseller ve plan kontrolu (ucretsiz), en son seslendirme (ucretli).
Bir sey ters giderse ElevenLabs kotasi bosa gitmez. Ses bolum bolum uretilir ve onbellege alinir:
ayni metin ikinci kez asla para harcamaz.

Kalite kurallari (kanal kurali): kaynak klip >= 1920x1080 (uzun) / >= 1080x1920 (Shorts), asla
buyutme yok. Yapay zeka uretimi, 3D, animasyon ve hayvanat bahcesi etiketli klipler elenir.
Her sahnenin klibi, etiketlerinde sahnenin "must" kelimelerinden birini tasimak zorundadir.
"""
import base64, datetime, hashlib, json, math, os, random, re, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
CACHE = os.path.expanduser("~/.cache/yt-pipeline")
UA = {"User-Agent": "yt-pipeline/2.0"}
FPS = 30
CPS = 16.0          # olculen konusma hizi (karakter/sn), sadece tahmin icin
BAD_TAGS = ("ai generated", "generated", "photorealistic", "3d", "animation", "animated", "render", "cgi",
            "digital art", "artificial intelligence", "cartoon", "zoo", "illustration", "green screen", "anime",
            "manga", "fantasy", "fairy", "toy", "plush", "christmas", "santa", "xmas", "drawing", "sketch", "painting",
            "enclosure", "captive", "aquarium", "pool", "summer", "spring flowers", "blossom", "cherry", "beach",
            "bee", "honey", "pet", "dog", "cat", "hand", "feeding", "street", "city", "lantern", "fairy lights",
            "string lights", "game", "logo", "text", "template", "abstract", "smoke", "ink", "flowers", "flower",
            "plum", "houses", "streets", "hiking", "man", "woman", "people", "person", "human", "snowman", "holidays",
            "sculpture", "statue", "figurine", "horse", "autumn", "green grass", "collar", "bell", "sled", "carrot",
            "cabin", "interior", "cozy", "fireplace", "cinematic", "majestic", "serene", "emotional moment", "tenderness",
            "bonding", "affection", "companionship", "loyalty", "togetherness", "unity", "fluffy")
BAN = set()
TITLE_FONT = "Montserrat"
GRADE = "eq=contrast=1.06:saturation=0.9:gamma=0.98,colorbalance=bs=0.05:bm=0.03:rs=-0.02,vignette=PI/5"

def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"komut basarisiz: {' '.join(map(str, cmd[:8]))}...\n{p.stderr[-2000:]}")
    return p.stdout

def ffprobe_dur(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).strip())

def probe_size(path):
    w, h = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                "-of", "csv=p=0:s=x", path]).strip().split("x")[:2]
    return int(w), int(h)

def http_json(url, data=None, headers=None, timeout=120):
    h = dict(UA, **(headers or {}))
    if data is not None:
        data = json.dumps(data, ensure_ascii=False).encode("utf-8"); h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def download(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0: return path
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(path + ".part", "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(path + ".part", path); return path

class Status:
    def __init__(self, path):
        self.path = path
        self.data = {"started": now(), "finished": None, "current": None, "steps": []}; self.save()
    def begin(self, key, label, skill=None):
        self.data["current"] = label
        self.data["steps"].append({"key": key, "label": label, "skill": skill, "status": "running",
                                   "started": now(), "finished": None, "note": ""}); self.save()
    def end(self, note="", ok=True):
        self.data["steps"][-1].update(status="done" if ok else "failed", finished=now(), note=note)
        self.data["current"] = None; self.save()
    def close(self, ok=True):
        self.data.update(finished=now(), result="ok" if ok else "failed"); self.save()
    def save(self):
        tmp = self.path + ".tmp"; json.dump(self.data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

# ------------------------------------------------------------------ gorseller

def pixabay_key():
    k = os.environ.get("PIXABAY_API_KEY")
    p = os.path.expanduser("~/.config/yt/pixabay_key")
    if not k and os.path.exists(p): k = open(p).read().strip()
    if not k: sys.exit("PIXABAY_API_KEY yok")
    return k

def fits(w, h, mode):
    if not w or not h: return False
    if mode == "long": return w >= h and w >= 1920 and h >= 1080
    if h > w: return w >= 1080 and h >= 1920
    return h >= 1920 and h * 9 / 16 >= 1080

def tag_ok(tags, must, also=None, strict=False):
    # Yapay zeka yukleyicilerinin izi: 20+ etiketli "siirsel" listeler. Pixabay bunlari isaretlemiyor.
    if strict and tags.count(",") >= 19: return False
    t = " " + re.sub(r"[^a-z0-9 ]+", " ", tags.lower()) + " "
    if any(f" {b} " in t for b in BAD_TAGS): return False
    if not any(f" {m.lower()} " in t for m in must): return False
    return not also or any(f" {x.lower()} " in t for x in also)

_search_cache = {}
def search(q):
    if q not in _search_cache:
        k = pixabay_key()
        _search_cache[q] = http_json(f"https://pixabay.com/api/videos/?key={k}&q={urllib.parse.quote_plus(q)}"
                                     f"&per_page=200&safesearch=true").get("hits", [])
    return _search_cache[q]

def find_visual(query, must, need, used, workdir, mode, seed, also=None):
    words = query.split()
    tries = [query] + ([" ".join(words[:2])] if len(words) > 2 else []) + [w for w in must if " " not in w]
    rnd = random.Random(seed)
    for q in tries:
        cands = []
        for h in search(q):
            if h["id"] in used or str(h["id"]) in BAN or not tag_ok(h["tags"], must, also, strict=True): continue
            # uzun video: tam 1920x1080 olan 'medium'i tercih et (disk ve hiz); Shorts: en buyugu
            order = ("medium", "large") if mode == "long" else ("large", "medium")
            for size in order:
                v = h["videos"].get(size) or {}
                if v.get("url") and fits(v.get("width"), v.get("height"), mode):
                    cands.append((h, v)); break
        if not cands: continue
        cands.sort(key=lambda hv: (mode == "short" and hv[1]["height"] <= hv[1]["width"],
                                   hv[0]["duration"] < need, -hv[0].get("likes", 0) - rnd.random()))
        for h, v in cands[:4]:
            path = download(v["url"], os.path.join(workdir, f"pv_{h['id']}_{v['width']}x{v['height']}.mp4"))
            w, hh = probe_size(path)
            if fits(w, hh, mode):
                used.add(h["id"])
                return {"path": path, "id": h["id"], "source": h["pageURL"], "user": h["user"],
                        "size": f"{w}x{hh}", "duration": ffprobe_dur(path), "query": q, "tags": h["tags"]}
    if os.environ.get("PIXABAY_ONLY"): return None
    return (unsplash_photo(query, must, used, workdir, mode, also)
            or commons_photo(query, must, used, workdir, mode, also))

def local_visual(folder, key, mode):
    """Kullanicinin verdigi gorsel: <plan klasoru>/gorseller/<bolum>.<sahne>.(jpg|jpeg|png|webp|mp4|mov).
    Ayni kalite kurali gecerli: video >= 1080p, foto hareket payiyla birlikte buyutmeden cerceveyi doldurmali."""
    if not os.path.isdir(folder): return None
    for f in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(f)
        if stem != key or ext.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"): continue
        path = os.path.join(folder, f); w, h = probe_size(path)
        meta = {}
        mp = os.path.join(folder, "kaynaklar.json")
        if os.path.exists(mp): meta = json.load(open(mp, encoding="utf-8")).get(key, {})
        if ext.lower() in (".mp4", ".mov"):
            if fits(w, h, mode):
                return {"path": path, "id": "local_" + key, "source": meta.get("source", ""), "user": meta.get("user", ""),
                        "size": f"{w}x{h}", "duration": ffprobe_dur(path), "query": "yerel", "tags": "yerel"}
        else:
            W, H = (1920, 1080) if mode == "long" else (1080, 1920)
            if w >= int(W * 1.15) and h >= int(H * 1.15):
                return {"path": path, "id": "local_" + key, "source": meta.get("source", ""), "user": meta.get("user", ""),
                        "size": f"{w}x{h}", "duration": 0, "query": "yerel", "tags": "yerel", "photo": True}
        print(f"  ! {f}: {w}x{h} kalite kuralinin altinda, kullanilmadi")
    return None

COMMONS_UA = {"User-Agent": "yt-pipeline/2.0 (https://github.com/ssefaceylannn/youtube-skills)"}
OK_LICENSES = ("public domain", "cc0", "pdm", "cc by 2.0", "cc by 2.5", "cc by 3.0", "cc by 4.0", "cc-by")

def _strip_html(t): return re.sub(r"<[^>]+>", " ", t or "").strip()

def commons_photo(query, must, used, workdir, mode, also=None):
    if os.environ.get("NO_COMMONS"): return None
    """Son yedek: Wikimedia Commons. Yalnizca kamu mali, CC0 ve CC BY (paylasimli-benzer degil). Buyutme yok."""
    W, H = (1920, 1080) if mode == "long" else (1080, 1920)
    need_w, need_h = int(W * 1.15), int(H * 1.15)
    for q in [query] + [w for w in must if " " not in w]:
        url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 40,
            "gsrsearch": f"filetype:bitmap {q}", "prop": "imageinfo", "iiprop": "url|size|extmetadata|mime"})
        pages = None
        for attempt in range(3):
            try:
                time.sleep(1.5)
                with urllib.request.urlopen(urllib.request.Request(url, headers=COMMONS_UA), timeout=60) as r:
                    pages = json.load(r).get("query", {}).get("pages", {})
                break
            except urllib.error.HTTPError as e:
                if e.code == 429: time.sleep(min(15, int(e.headers.get("Retry-After", "10") or 10))); continue
                print(f"  ! Commons arama hatasi ({q}): {e}"); break
        if pages is None: continue
        for pg in sorted(pages.values(), key=lambda x: x.get("index", 0)):
            ii = (pg.get("imageinfo") or [{}])[0]; md = ii.get("extmetadata", {})
            cid = "c_" + str(pg["pageid"])
            if cid in used or cid in BAN or ii.get("mime") not in ("image/jpeg", "image/png"): continue
            lic = (md.get("LicenseShortName", {}).get("value") or "").lower()
            if "sa" in lic.split() or "by-sa" in lic or not any(k in lic for k in OK_LICENSES): continue
            text = " ".join([pg.get("title", ""), _strip_html(md.get("ImageDescription", {}).get("value")),
                             _strip_html(md.get("Categories", {}).get("value"))])
            if not tag_ok(text, must, also): continue
            w, h = ii.get("width", 0), ii.get("height", 0)
            if mode == "long" and not (w >= h and w >= need_w and h >= need_h): continue
            if mode == "short" and not (w >= need_w and h >= need_h): continue
            path = os.path.join(workdir, f"{cid}.jpg")
            if not (os.path.exists(path) and os.path.getsize(path) > 0):
                for attempt in range(3):
                    try:
                        time.sleep(1.5)
                        with urllib.request.urlopen(urllib.request.Request(ii["url"], headers=COMMONS_UA), timeout=180) as r, open(path, "wb") as f:
                            shutil.copyfileobj(r, f)
                        break
                    except urllib.error.HTTPError as e:
                        if e.code == 429: time.sleep(min(15, int(e.headers.get("Retry-After", "10") or 10))); continue
                        raise
                else:
                    continue
            pw, ph = probe_size(path)
            if pw >= need_w and ph >= need_h:
                used.add(cid)
                artist = _strip_html(md.get("Artist", {}).get("value")) or "Wikimedia Commons"
                return {"path": path, "id": cid, "source": ii.get("descriptionurl"), "size": f"{pw}x{ph}",
                        "user": f"{artist[:60]} ({md.get('LicenseShortName', {}).get('value', '')}, Wikimedia Commons)",
                        "duration": 0, "query": q, "tags": text[:120], "photo": True}
    return None

UNSPLASH_OFF = False
_unsplash_cache = {}

def unsplash_photo(query, must, used, workdir, mode, also=None):
    """Yedek: Unsplash fotografi. Hareket icin %15 pay gerekir; foto asla buyutulmez."""
    p = os.path.expanduser("~/.config/yt/unsplash_key")
    k = os.environ.get("UNSPLASH_ACCESS_KEY") or (open(p).read().strip() if os.path.exists(p) else None)
    if not k: return None
    hdr = {"Authorization": f"Client-ID {k}", "Accept-Version": "v1"}
    W, H = (1920, 1080) if mode == "long" else (1080, 1920)
    need_w, need_h = int(W * 1.15), int(H * 1.15)
    global UNSPLASH_OFF
    if UNSPLASH_OFF: return None
    for q in [query] + [w for w in must if " " not in w]:
        key = (q, mode)
        if key not in _unsplash_cache:
            try:
                _unsplash_cache[key] = http_json("https://api.unsplash.com/search/photos?" + urllib.parse.urlencode(
                    {"query": q, "per_page": 30, "orientation": "landscape" if mode == "long" else "portrait",
                     "content_filter": "high"}), headers=hdr).get("results", [])
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):   # saatlik kota doldu: bu calismada Unsplash'i birak
                    UNSPLASH_OFF = True; print("  ! Unsplash kotasi doldu, yalnizca Pixabay ile devam"); return None
                raise
        for r in _unsplash_cache[key]:
            uid = "u_" + r["id"]
            if uid in used or uid in BAN: continue
            text = " ".join(filter(None, [r.get("alt_description"), r.get("description")] +
                                   [t.get("title") for t in r.get("tags", []) or []]))
            if not tag_ok(text, must, also): continue
            w, h = r["width"], r["height"]
            scale = max(need_w / w, need_h / h)      # cerceveyi payiyla doldurmak icin gereken olcek
            if scale > 1.0: continue                 # buyutme gerekiyorsa reddet
            req_w = min(w, max(need_w, int(need_h * w / h) + 2, 2400))   # cerceve + pay, en fazla orijinal
            url = r["urls"]["raw"] + "&" + urllib.parse.urlencode({"w": req_w, "fm": "jpg", "q": 90})
            path = download(url, os.path.join(workdir, f"{uid}.jpg"))
            try:   # Unsplash API kurali: kullanilan fotografin indirmesini bildir
                http_json(r["links"]["download_location"], headers=hdr)
            except Exception:
                pass
            pw, ph = probe_size(path)
            if pw >= need_w and ph >= need_h:
                used.add(uid)
                return {"path": path, "id": uid, "source": r["links"]["html"], "user": r["user"]["name"] + " (Unsplash)",
                        "size": f"{pw}x{ph}", "duration": 0, "query": q, "tags": text[:120], "photo": True}
    return None

# ------------------------------------------------------------------ ses

def subscription():
    d = http_json("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": "proxy-injected"})
    return d["character_count"], d["character_limit"]

def tts_key(text):
    v = CONFIG["voice"]
    return hashlib.sha256(json.dumps([text, v["voice_id"], v["model_id"], v["stability"], v["similarity_boost"]],
                                     ensure_ascii=False).encode()).hexdigest()[:24]

def tts(text):
    """Bolum metnini seslendirir (onbellekli). Doner: (ham mp3, hizalama, harcanan karakter)."""
    v = CONFIG["voice"]; os.makedirs(CACHE, exist_ok=True)
    k = tts_key(text); mp3, js = os.path.join(CACHE, k + ".mp3"), os.path.join(CACHE, k + ".json")
    if os.path.exists(mp3) and os.path.exists(js):
        return mp3, json.load(open(js)), 0
    d = http_json(f"https://api.elevenlabs.io/v1/text-to-speech/{v['voice_id']}/with-timestamps"
                  "?output_format=mp3_44100_192",
                  {"text": text, "model_id": v["model_id"],
                   "voice_settings": {"stability": v["stability"], "similarity_boost": v["similarity_boost"]}},
                  {"xi-api-key": "proxy-injected"}, timeout=300)
    open(mp3, "wb").write(base64.b64decode(d["audio_base64"]))
    al = d.get("alignment") or d.get("normalized_alignment"); json.dump(al, open(js, "w"))
    return mp3, al, len(text)

def words_from_alignment(al):
    out, cur, start, last = [], "", None, 0.0
    for ch, s, e in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch.isspace():
            if cur: out.append((cur, start, last))
            cur, start = "", None
        else:
            if start is None: start = s
            cur += ch; last = e
    if cur: out.append((cur, start, last))
    return out

def pitch_to_wav(src, dst):
    st = CONFIG["voice"].get("pitch_semitones", 0); r = round(2 ** (st / 12), 5)
    af = f"rubberband=pitch={r}:pitchq=quality:formant=preserved" if st else "anull"
    run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af", af, "-ar", "48000", "-ac", "1", dst])

# ------------------------------------------------------------------ kurgu

def ass_time(t):
    t = max(0.0, t); return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

def srt_time(t):
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

def ass_header(w, h, styles):
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n" + "\n".join(styles) +
            "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")

def esc(t): return t.replace("{", "(").replace("}", ")").replace("\n", " ")

def tr_upper(t): return t.replace("i", "İ").replace("ı", "I").upper()

def clip_segment(vis, need, w, h, out, seed, fade_in=False, fade_out=False):
    """Klipten 'need' saniyelik parca: uygun bir yerden kes; kisa kalirsa hafif yavaslat, yine olmazsa dongu."""
    rnd = random.Random(seed)
    if vis.get("photo"):
        frames = max(1, int(math.ceil(need * FPS))); cw, ch_ = int(w * 1.15), int(h * 1.15)
        z = (f"'1+0.13*on/{frames}'" if rnd.random() < 0.6 else f"'1.13-0.13*on/{frames}'")
        vf = [f"scale={cw}:{ch_}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={cw}:{ch_}",
              f"zoompan=z={z}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS}", GRADE,
              "setsar=1", "format=yuv420p"]
        if fade_in: vf.append("fade=t=in:st=0:d=0.5")
        if fade_out: vf.append(f"fade=t=out:st={max(0, need - 0.5):.3f}:d=0.5")
        run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", vis["path"], "-t", f"{need:.3f}", "-vf", ",".join(vf),
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-r", str(FPS), out])
        return out
    D = vis["duration"]; pre, speed = [], 1.0
    if D >= need + 0.6:
        ss = rnd.uniform(0.3, max(0.3, D - need - 0.3)); pre = ["-ss", f"{ss:.2f}"]
    elif D >= need / 1.35:
        speed = need / D
    else:
        pre = ["-stream_loop", "-1"]
    vf = [f"setpts={speed:.4f}*PTS"] if speed != 1.0 else []
    vf += [f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}", f"fps={FPS}", GRADE,
           "setsar=1", "format=yuv420p"]
    if fade_in: vf.append("fade=t=in:st=0:d=0.5")
    if fade_out: vf.append(f"fade=t=out:st={max(0, need - 0.5):.3f}:d=0.5")
    run(["ffmpeg", "-v", "error", "-y", *pre, "-i", vis["path"], "-t", f"{need:.3f}", "-vf", ",".join(vf), "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-r", str(FPS), out])
    return out

def ambience(dur, out):
    """Hafif kis ruzgari: kahverengi gurultu, alcak geciren filtre, yavas esinti dalgalanmasi."""
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=color=brown:amplitude=0.5:duration={dur + 2:.2f}:seed=7",
         "-af", "lowpass=f=700,highpass=f=70,volume='0.55+0.30*sin(2*PI*t/11)+0.15*sin(2*PI*t/4.3)':eval=frame,"
                "afade=t=in:d=2,aformat=channel_layouts=stereo", "-ar", "48000", "-t", f"{dur:.3f}", out])

def mix(voice_wav, dur, out_audio, workdir, tag):
    amb = os.path.join(workdir, f"{tag}_amb.wav"); ambience(dur, amb)
    # ruzgar konusma sirasinda geri cekilir (ducking), aralarda duyulur
    run(["ffmpeg", "-v", "error", "-y", "-i", voice_wav, "-i", amb, "-filter_complex",
         "[0:a]aformat=channel_layouts=stereo,asplit=2[v][sc];"
         "[1:a]volume=-21dB[a];[a][sc]sidechaincompress=threshold=0.02:ratio=8:attack=80:release=700[ad];"
         "[v][ad]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11",
         "-ar", "48000", "-c:a", "pcm_s16le", out_audio])

def chunk_words(words, max_words, max_chars):
    out, cur = [], []
    for w in words:
        cur.append(w)
        txt = " ".join(x[0] for x in cur)
        if len(cur) >= max_words or len(txt) >= max_chars or re.search(r"[.!?,;:]$", w[0]):
            out.append(cur); cur = []
    if cur: out.append(cur)
    return [(" ".join(x[0] for x in c), c[0][1], c[-1][2]) for c in out]

def concat(files, out, workdir, tag, audio=False):
    lst = os.path.join(workdir, f"{tag}_{'a' if audio else 'v'}list.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(f)}'\n" for f in files))
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out]); return out

# ------------------------------------------------------------------ ana akis

def main():
    a = sys.argv[1:]
    if not a or not os.path.exists(a[0]): print(__doc__); sys.exit(1)
    plan_path = a[0]; preflight = "--preflight" in a
    plan = json.load(open(plan_path, encoding="utf-8"))
    BAN.update(map(str, plan.get("ban", [])))
    base = os.path.join("cikti", plan["id"]); work = os.path.join(base, "_is"); os.makedirs(work, exist_ok=True)
    st = Status(os.path.join(base, "durum.json"))
    chapters = plan["chapters"]; P = float(plan.get("pause_after_chapter", 2.5))
    short_scenes = {(s["chapter"], k) for s in plan.get("shorts", []) for k in s["scenes"]}
    report = {"id": plan["id"], "chapters": [], "shorts": []}
    try:
        # ---- 1. gorseller (ucretsiz)
        st.begin("visuals", "Görseller (Pixabay, ≥1080p, gerçek çekim)")
        used, used_v, missing, chosen, reused = set(), set(), [], [], []
        def reuse(sc, pos, mode):
            """Son care: ayni turden, en uzak sahnede kullanilmis bir klibi baska bir bolumuyle kullan."""
            uses = {}
            for p_, m, v in chosen: uses[v["id"]] = uses.get(v["id"], 0) + 1
            same_ch = {v["id"] for p_, m, v in chosen if chap_of.get(p_) == chap_of.get(pos)}
            ok = [(abs(pos - p_), v) for p_, m, v in chosen
                  if m == mode and tag_ok(v["tags"], sc["must"], sc.get("also")) and v["duration"] >= 6 and p_ != pos
                  and uses.get(v["id"], 0) < 2 and v["id"] not in same_ch]
            if not ok: return None
            far = max(ok, key=lambda x: x[0])
            if far[0] < 4: return None            # cok yakin sahnede tekrar goze batar
            reused.append(pos); return dict(far[1])
        # Kilit: onceki temiz secim yasaklanmadiysa ve dosyasi duruyorsa yeniden aranmaz (kota ve zaman korunur)
        lock = {}
        lp = os.path.join(base, "kilit.json")
        if os.path.exists(lp):
            for c_, row in enumerate(json.load(open(lp, encoding="utf-8")).get("visuals", [])):
                for s_, v in enumerate(row):
                    if v.get("path") and os.path.exists(v["path"]) and str(v["id"]) not in BAN \
                       and (str(v["id"]).startswith(("u_", "c_", "local_")) or tag_ok(v["tags"], ["a"] if False else [v["tags"].split(",")[0].strip() or "x"], None, strict=True)):
                        lock[(v.get("q"), c_, s_)] = v
        def from_lock(ci, si, q):
            v = lock.get((q, ci, si))
            if not v: return None
            used.add(v["id"] if not str(v["id"]).isdigit() else int(v["id"]))
            photo = v["path"].endswith(".jpg")
            return {"path": v["path"], "id": v["id"], "source": v.get("source", ""), "user": v.get("user", ""),
                    "size": v["size"], "duration": 0 if photo else ffprobe_dur(v["path"]), "query": q, "tags": v["tags"],
                    **({"photo": True} if photo else {})}
        chap_of, k_ = {}, 0
        for ci_, ch_ in enumerate(chapters):
            for _ in ch_["scenes"]: chap_of[k_] = ci_; k_ += 1
        pos = 0
        for ci, ch in enumerate(chapters):
            for si, sc in enumerate(ch["scenes"]):
                need = len(sc["text"]) / CPS + (P if si == 0 and ci > 0 else 0) + 0.6
                sc["visual"] = (local_visual(os.path.join(os.path.dirname(plan_path), "gorseller"), f"{ci}.{si}", "long")
                                or from_lock(ci, si, sc["query"])
                                or find_visual(sc["query"], sc["must"], need, used, work, "long", f"{ci}-{si}", sc.get("also"))
                                or reuse(sc, pos, "long"))
                if sc["visual"]: chosen.append((pos, "long", sc["visual"]))
                else: missing.append(f"uzun {ci}.{si} '{sc['query']}'")
                if (ci, si) in short_scenes:
                    sc["visual_v"] = (find_visual(sc.get("query_v", sc["query"]), sc["must"], need, used_v, work, "short", f"v{ci}-{si}", sc.get("also"))
                                      or reuse(sc, pos, "short"))
                    if sc["visual_v"]: chosen.append((pos, "short", sc["visual_v"]))
                    else: missing.append(f"dikey {ci}.{si} '{sc.get('query_v', sc['query'])}'")
                pos += 1
        if reused: print(f"  yeniden kullanilan klip: {len(reused)} sahne")
        n = sum(1 for c in chapters for s in c["scenes"])
        if missing:
            st.end("Eksik: " + "; ".join(missing), ok=False); st.close(False)
            print("EKSIK GORSEL:\n  " + "\n  ".join(missing)); sys.exit(2)
        st.end(f"{n} yatay + {len(short_scenes)} dikey klip, hepsi ≥1080p ve etiket uyumlu")
        chars = sum(len(" ".join(s["text"] for s in c["scenes"])) for c in chapters)
        used_q, limit_q = subscription()
        cached = sum(len(t) for t in (" ".join(s["text"] for s in c["scenes"]) for c in chapters)
                     if os.path.exists(os.path.join(CACHE, tts_key(t) + ".mp3")))
        need_chars = chars - cached
        print(f"plan: {len(chapters)} bolum, {n} sahne, {chars} karakter ({cached} onbellekte) -> harcanacak {need_chars}; "
              f"kota {limit_q - used_q} kaldi; tahmini sure {(chars / CPS + P * (len(chapters) - 1)) / 60:.1f} dk")
        json.dump({"chars": chars, "to_spend": need_chars, "quota_left": limit_q - used_q,
                   "visuals": [[{"q": s["query"], "id": s["visual"]["id"], "size": s["visual"]["size"], "tags": s["visual"]["tags"],
                                 "v": (s.get("visual_v") or {}).get("size"), "vid": (s.get("visual_v") or {}).get("id"),
                                 "path": s["visual"]["path"], "vpath": (s.get("visual_v") or {}).get("path"),
                                 "source": s["visual"].get("source"), "user": s["visual"].get("user")} for s in c["scenes"]] for c in chapters]},
                  open(os.path.join(base, "preflight.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if need_chars > (limit_q - used_q) - 200:
            st.begin("voice", "Seslendirme"); st.end(f"Kota yetersiz: {need_chars} gerekli, {limit_q - used_q} var", ok=False)
            st.close(False); sys.exit("kota yetersiz")
        if preflight:
            st.close(True); print("preflight tamam: ses uretilmedi"); return

        # ---- 2. ses (ucretli, tek sefer, bolum bolum)
        st.begin("voice", f"Seslendirme ({CONFIG['voice']['voice_name']}, {CONFIG['voice']['model_id']}, +{CONFIG['voice']['pitch_semitones']} ton)", "ElevenLabs")
        spent = 0
        for ci, ch in enumerate(chapters):
            text = " ".join(s["text"] for s in ch["scenes"])
            mp3, al, s_ = tts(text); spent += s_
            wav = os.path.join(work, f"ses_{ci:02d}.wav"); pitch_to_wav(mp3, wav)
            ch["wav"], ch["dur"] = wav, ffprobe_dur(wav)
            words = words_from_alignment(al); ch["words"] = words
            k = 0
            for si, sc in enumerate(ch["scenes"]):
                nw = len(sc["text"].split()); sc["w"] = words[k:k + nw]; k += nw
            if k != len(words):
                raise RuntimeError(f"bolum {ci}: kelime eslesmesi tutmadi ({k} / {len(words)})")
            for si, sc in enumerate(ch["scenes"]):
                s0 = 0.0 if si == 0 else (ch["scenes"][si - 1]["w"][-1][2] + sc["w"][0][1]) / 2
                s1 = ch["dur"] if si == len(ch["scenes"]) - 1 else (sc["w"][-1][2] + ch["scenes"][si + 1]["w"][0][1]) / 2
                sc["a0"], sc["a1"] = s0, s1
        total_voice = sum(c["dur"] for c in chapters)
        st.end(f"{len(chapters)} bölüm, {total_voice:.0f} sn ses, {spent} karakter harcandı")
        report["characters_spent"] = spent

        # ---- 3. uzun video
        st.begin("edit", "Kurgu: uzun video 1920×1080", "yt-edit")
        vparts, aparts, t, events, srt, chapter_marks = [], [], 0.0, [], [], []
        for ci, ch in enumerate(chapters):
            lead = P if ci > 0 else 0.0
            if lead:
                sil = os.path.join(work, f"sil_{ci:02d}.wav")
                run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", f"{lead:.3f}", sil])
                aparts.append(sil)
            aparts.append(ch["wav"]); chapter_marks.append((t, ch["title"]))
            if ci > 0:
                events.append(f"Dialogue: 1,{ass_time(t + 0.3)},{ass_time(t + lead + 2.2)},Chapter,,0,0,0,,"
                              f"{{\\fad(400,500)}}{esc(tr_upper(ch['title']))}")
            for si, sc in enumerate(ch["scenes"]):
                d = (sc["a1"] - sc["a0"]) + (lead if si == 0 else 0)
                last = si == len(ch["scenes"]) - 1
                vparts.append(clip_segment(sc["visual"], d, 1920, 1080, os.path.join(work, f"L_{ci:02d}_{si:02d}.mp4"),
                                           f"L{ci}{si}", fade_in=(si == 0 and ci > 0), fade_out=(last and ci < len(chapters) - 1)))
                start = t + (lead if si == 0 else 0) - (0 if si == 0 else 0)
                vo = t + lead  # bolumun ses baslangici
                if sc.get("overlay"):
                    events.append(f"Dialogue: 2,{ass_time(vo + sc['a0'] + 0.1)},{ass_time(vo + sc['a1'])},Big,,0,0,0,,"
                                  f"{{\\fad(250,300)}}{esc(sc['overlay'])}")
                for text, a, b in chunk_words(sc["w"], 7, 44):
                    srt.append((vo + a, vo + b + 0.05, text))
            t += lead + ch["dur"]
        L = t
        styles = [f"Style: Chapter,{TITLE_FONT},54,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,3,0,1,3,2,1,120,120,110,1",
                  f"Style: Big,{TITLE_FONT},190,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,2,0,1,6,4,5,60,60,60,1"]
        ass = os.path.join(work, "uzun.ass"); open(ass, "w", encoding="utf-8").write(ass_header(1920, 1080, styles) + "\n".join(events) + "\n")
        vid = concat(vparts, os.path.join(work, "uzun_v.mp4"), work, "uzun")
        voice = concat(aparts, os.path.join(work, "uzun_voice.wav"), work, "uzun", audio=True)
        audio = os.path.join(work, "uzun_mix.wav"); mix(voice, L, audio, work, "uzun")
        run(["ffmpeg", "-v", "error", "-y", "-i", vid, "-i", audio, "-vf", f"ass={ass}", "-c:v", "libx264", "-preset", "slow",
             "-crf", "17", "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
             "-shortest", os.path.join(base, "uzun.mp4")])
        with open(os.path.join(base, "uzun.srt"), "w", encoding="utf-8") as f:
            for i, (a_, b_, tx) in enumerate(srt, 1): f.write(f"{i}\n{srt_time(a_)} --> {srt_time(b_)}\n{tx}\n\n")
        report["long"] = {"file": "uzun.mp4", "srt": "uzun.srt", "seconds": round(L, 1),
                          "chapters": [{"t": round(x, 2), "title": y} for x, y in chapter_marks]}
        st.end(f"uzun.mp4 · {L / 60:.1f} dk · 1920×1080 · altyazı ayrı dosyada")

        # ---- 4. Shorts (ayni sesten, ek harcama yok)
        for n_, sh in enumerate(plan.get("shorts", []), 1):
            st.begin(f"shorts{n_}", f"Shorts {n_}: {sh['title']}", "yt-shorts")
            ch = chapters[sh["chapter"]]; ids = sh["scenes"]
            a0 = ch["scenes"][ids[0]]["a0"]; a1 = ch["scenes"][ids[-1]]["a1"]
            # sahneler bitisik olmayabilir: her sahnenin sesi ayri kesilip birlestirilir
            vp, ap, tt, ev = [], [], 0.0, []
            for k in ids:
                sc = ch["scenes"][k]; d = sc["a1"] - sc["a0"]
                seg = os.path.join(work, f"S{n_}_a{k:02d}.wav")
                run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sc['a0']:.3f}", "-t", f"{d:.3f}", "-i", ch["wav"], seg]); ap.append(seg)
                vp.append(clip_segment(sc["visual_v"], d, 1080, 1920, os.path.join(work, f"S{n_}_v{k:02d}.mp4"), f"S{n_}{k}"))
                for text, a, b in chunk_words(sc["w"], 3, 20):
                    ev.append(f"Dialogue: 1,{ass_time(tt + a - sc['a0'])},{ass_time(tt + b - sc['a0'] + 0.05)},Cap,,0,0,0,,{esc(tr_upper(text))}")
                tt += d
            ev.append(f"Dialogue: 2,{ass_time(0)},{ass_time(2.8)},Top,,0,0,0,,{{\\fad(0,400)}}{esc(tr_upper(sh['title']))}")
            styles = [f"Style: Cap,{TITLE_FONT},84,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,1,0,1,6,3,2,70,70,560,1",
                      f"Style: Top,{TITLE_FONT},64,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,1,0,1,5,3,8,80,80,240,1"]
            sass = os.path.join(work, f"shorts_{n_}.ass"); open(sass, "w", encoding="utf-8").write(ass_header(1080, 1920, styles) + "\n".join(ev) + "\n")
            sv = concat(vp, os.path.join(work, f"S{n_}_v.mp4"), work, f"S{n_}")
            sa = concat(ap, os.path.join(work, f"S{n_}_voice.wav"), work, f"S{n_}", audio=True)
            sm = os.path.join(work, f"S{n_}_mix.wav"); mix(sa, tt, sm, work, f"S{n_}")
            run(["ffmpeg", "-v", "error", "-y", "-i", sv, "-i", sm, "-vf", f"ass={sass}", "-c:v", "libx264", "-preset", "slow",
                 "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest",
                 os.path.join(base, f"shorts_{n_}.mp4")])
            report["shorts"].append({"file": f"shorts_{n_}.mp4", "title": sh["title"], "seconds": round(tt, 1)})
            st.end(f"shorts_{n_}.mp4 · {tt:.0f} sn · 1080×1920" + (" · 60 sn üstü!" if tt > 60 else ""))

        credits = {}
        for c in chapters:
            for s in c["scenes"]:
                for v in (s.get("visual"), s.get("visual_v")):
                    if v: credits[v["source"]] = v["user"]
        report["credits"] = [{"user": u, "url": url} for url, u in credits.items()]
        json.dump(report, open(os.path.join(base, "rapor.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        st.close(True)
        print(json.dumps({k: report.get(k) for k in ("long", "shorts", "characters_spent")}, ensure_ascii=False, indent=1))
    except SystemExit:
        raise
    except Exception as e:
        if st.data["steps"] and st.data["steps"][-1]["status"] == "running": st.end(str(e)[:400], ok=False)
        st.close(False); raise

if __name__ == "__main__":
    main()
