#!/usr/bin/env python3
"""video.py - bir senaryo planindan uzun video (16:9) ve Shorts (9:16) uretir.

    python3 pipeline/video.py plan.json --out cikti/
    python3 pipeline/video.py plan.json --out cikti/ --only shorts
    python3 pipeline/video.py plan.json --out cikti/ --audio-file ses.mp3   # ElevenLabs harcamadan dene

plan.json:
    {
      "title": "...",
      "scenes": [ {"text": "seslendirilecek metin", "query": "pixabay arama kelimeleri (ingilizce)"}, ... ],
      "shorts": [ {"title": "...", "scenes": [0, 1, 2]}, ... ]
    }

Adimlar ve ciktilar:
  1. ses      Her sahne ElevenLabs ile seslendirilir (kelime zamanlariyla), +perde ayari uygulanir.
              Ses, metnin ozetiyle onbellege alinir: ayni metin ikinci kez para harcamaz.
  2. gorsel   Her sahneye Pixabay'den video: uzun icin >=1920x1080, Shorts icin >=1080x1920.
              Fotograf kullanilmaz (Pixabay API'de en fazla 1280 px). Asla buyutulmez.
              Ayni klip bir videoda iki kez kullanilmaz.
  3. kurgu    Sahneler kesilir, altyazi basilir, birlestirilir -> uzun.mp4 + uzun.srt
  4. shorts   Secilen sahnelerin AYNI sesinden dikey Shorts -> shorts_1.mp4 ...  (ek ses harcamaz)
  5. rapor    cikti/rapor.json: sureler, kullanilan klipler ve Pixabay kaynaklari, harcanan karakter

Anahtarlar: ElevenLabs anahtari ortamin Network secrets'inda (proxy ekler). Pixabay anahtari
PIXABAY_API_KEY degiskeninden ya da ~/.config/yt/pixabay_key dosyasindan okunur.
Durum: --status dosyasina her adimin baslangic/bitis zamani yazilir (panel bunu okur).
"""
import base64, hashlib, json, math, os, random, re, shutil, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
CACHE = os.path.expanduser("~/.cache/yt-pipeline")
FONT = "DejaVu Sans"
UA = {"User-Agent": "yt-pipeline/1.0"}

# ---------------------------------------------------------------- yardimcilar

def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"komut basarisiz: {' '.join(cmd[:6])}...\n{p.stderr[-1500:]}")
    return p.stdout

def duration(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).strip())

def http_json(url, data=None, headers=None, timeout=90):
    h = dict(UA, **(headers or {}))
    if data is not None:
        data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def download(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=180) as r, open(path + ".part", "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(path + ".part", path)
    return path

class Status:
    """Her adimin durumunu bir JSON dosyasina yazar; panel ve orkestrator bunu okur."""
    def __init__(self, path):
        self.path = path
        self.data = {"started": now(), "finished": None, "current": None, "steps": []}
        self.save()
    def begin(self, key, label, skill=None):
        self.data["current"] = label
        self.data["steps"].append({"key": key, "label": label, "skill": skill, "status": "running",
                                   "started": now(), "finished": None, "note": ""})
        self.save()
    def end(self, note="", ok=True):
        s = self.data["steps"][-1]
        s.update(status="done" if ok else "failed", finished=now(), note=note)
        self.data["current"] = None
        self.save()
    def close(self, ok=True):
        self.data["finished"] = now()
        self.data["result"] = "ok" if ok else "failed"
        self.save()
    def save(self):
        if self.path:
            tmp = self.path + ".tmp"
            json.dump(self.data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

def now():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

# ---------------------------------------------------------------- 1. ses

def tts(text, out_mp3):
    """ElevenLabs, kelime zamanlariyla. Onbellekli. Doner: (mp3 yolu, [(kelime, bas, bit)], harcanan karakter)"""
    v = CONFIG["voice"]
    key = hashlib.sha256(json.dumps([text, v["voice_id"], v["model_id"], v["stability"],
                                     v["similarity_boost"]]).encode()).hexdigest()[:20]
    os.makedirs(CACHE, exist_ok=True)
    raw_mp3, raw_json = os.path.join(CACHE, key + ".mp3"), os.path.join(CACHE, key + ".json")
    spent = 0
    if not (os.path.exists(raw_mp3) and os.path.exists(raw_json)):
        api_key = os.environ.get("ELEVENLABS_API_KEY", "proxy-injected")
        url = (f"https://api.elevenlabs.io/v1/text-to-speech/{v['voice_id']}/with-timestamps"
               "?output_format=mp3_44100_128")
        d = http_json(url, {"text": text, "model_id": v["model_id"],
                            "voice_settings": {"stability": v["stability"],
                                               "similarity_boost": v["similarity_boost"]}},
                      {"xi-api-key": api_key}, timeout=180)
        open(raw_mp3, "wb").write(base64.b64decode(d["audio_base64"]))
        json.dump(d.get("alignment") or d.get("normalized_alignment"), open(raw_json, "w"))
        spent = len(text)
    words = words_from_alignment(json.load(open(raw_json)))
    pitch(raw_mp3, out_mp3)
    return out_mp3, words, spent

def words_from_alignment(al):
    words, cur, start = [], "", None
    for ch, s, e in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch.isspace():
            if cur: words.append((cur, start, last))
            cur, start = "", None
        else:
            if start is None: start = s
            cur += ch
            last = e
    if cur: words.append((cur, start, last))
    return words

def even_words(text, dur):
    """Hazir ses dosyasiyla denerken: kelimeleri harf uzunluguna gore sureye yay."""
    ws = text.split()
    total = sum(len(w) + 1 for w in ws) or 1
    out, t = [], 0.0
    for w in ws:
        d = dur * (len(w) + 1) / total
        out.append((w, t, t + d * 0.92)); t += d
    return out

def pitch(src, dst):
    st = CONFIG["voice"].get("pitch_semitones", 0)
    if not st:
        shutil.copy(src, dst); return
    r = round(2 ** (st / 12), 5)
    run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af", f"rubberband=pitch={r}:pitchq=quality",
         "-ar", "44100", "-ac", "1", "-b:a", "160k", dst])

# ---------------------------------------------------------------- 2. gorsel

def pixabay_key():
    k = os.environ.get("PIXABAY_API_KEY")
    if not k:
        p = os.path.expanduser("~/.config/yt/pixabay_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    if not k:
        sys.exit("PIXABAY_API_KEY yok: ortam degiskenine ya da ~/.config/yt/pixabay_key dosyasina ekleyin")
    return k

# Kanal kurali: kaynak goruntu en az 1920x1080 (yatay) / 1080x1920 (dikey). Asla buyutulmez.
# Pixabay fotograflari standart API'de en fazla 1280 px geldigi icin KULLANILMAZ; yalnizca video.
LONG_MIN = (1920, 1080)
SHORT_MIN = (1080, 1920)

def fits(w, h, mode):
    if not w or not h: return False
    if mode == "long":   # yatay, kirpmadan once en az 1920x1080
        return w >= h and w >= LONG_MIN[0] and h >= LONG_MIN[1]
    # shorts: dogal dikey en az 1080x1920, ya da yataydan 9:16 kesit en az 1080x1920 (yani h >= 1920)
    if h > w: return w >= SHORT_MIN[0] and h >= SHORT_MIN[1]
    return h >= SHORT_MIN[1] and h * 9 / 16 >= SHORT_MIN[0]

def probe_size(path):
    w, h = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                "stream=width,height", "-of", "csv=p=0:s=x", path]).strip().split("x")[:2]
    return int(w), int(h)

def find_visual(query, need, used, workdir, mode="long"):
    """Pixabay video, kalite kuralina uyan. Bulamazsa sorguyu sadelestirerek tekrar dener."""
    k = pixabay_key()
    words = query.split()
    tries = [query] + ([" ".join(words[:2])] if len(words) > 2 else []) + ([words[0]] if len(words) > 1 else [])
    for q0 in tries:
        q = urllib.parse.quote_plus(q0)
        d = http_json(f"https://pixabay.com/api/videos/?key={k}&q={q}&per_page=100&safesearch=true")
        cands = []
        for h in d.get("hits", []):
            if h["id"] in used: continue
            for size in ("large", "medium"):
                v = h["videos"].get(size) or {}
                if v.get("url") and fits(v.get("width"), v.get("height"), mode):
                    cands.append((h, v)); break
        # shorts: dogal dikey klipler once; sonra yeterince uzun olanlar; sonra begeni
        cands.sort(key=lambda hv: (mode == "short" and hv[1]["height"] <= hv[1]["width"],
                                   hv[0]["duration"] < need, -hv[0].get("likes", 0)))
        for h, v in cands[:3]:
            path = download(v["url"], os.path.join(workdir, f"pv_{h['id']}_{v['width']}x{v['height']}.mp4"))
            w, hh = probe_size(path)          # API'nin soyledigine guvenme, dosyayi olc
            if fits(w, hh, mode):
                used.add(h["id"])
                return {"kind": "video", "path": path, "id": h["id"], "source": h["pageURL"],
                        "user": h["user"], "size": f"{w}x{hh}", "query": q0}
    lim = "1920x1080 yatay" if mode == "long" else "1080x1920 dikey (ya da 4K yatay)"
    raise RuntimeError(f"Pixabay'de '{query}' icin en az {lim} video bulunamadi - sahnenin query'sini degistirin")

# ---------------------------------------------------------------- 3. kurgu

def ass_time(t):
    t = max(0, t); h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def srt_time(t):
    t = max(0, t); ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

def chunks(words, max_words, max_chars):
    """Kelimeleri ekranda okunacak kucuk parcalara bol; noktalama isaretinde parcayi kapat."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        text = " ".join(x[0] for x in cur)
        if len(cur) >= max_words or len(text) >= max_chars or re.search(r"[.!?,;:]$", w[0]):
            out.append(cur); cur = []
    if cur: out.append(cur)
    return [(" ".join(x[0] for x in c), c[0][1], c[-1][2]) for c in out]

def write_ass(lines, path, w, h, vertical):
    size = 74 if vertical else 58
    margin = int(h * (0.30 if vertical else 0.08))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{FONT},{size},&H00FFFFFF,&H0000E5FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,{5 if vertical else 4},2,2,60,60,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for text, s, e in lines:
        t = text.replace("{", "(").replace("}", ")")
        if vertical: t = t.replace("i", "İ").replace("ı", "I").upper()  # Türkçe büyük harf
        ev.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Default,,0,0,0,,{t}")
    open(path, "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")

def scene_clip(vis, dur, w, h, out):
    """Tek sahne: gorseli sureye uydur, cerceveye kirp. Video kisa kalirsa dongu; resimse yavas zoom."""
    fps = 30
    if vis["kind"] == "video":
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
              f"fps={fps},setsar=1,format=yuv420p")
        run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", vis["path"], "-t", f"{dur:.3f}",
             "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out])
    else:
        raise RuntimeError("Fotoğraf kullanımı kapalı: kanal kuralı gereği yalnızca ≥1080p video")
        frames = max(1, int(math.ceil(dur * fps)))
        zin = random.choice([True, False])
        z = f"'min(1+0.12*on/{frames},1.12)'" if zin else f"'max(1.12-0.12*on/{frames},1)'"
        vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
              f"zoompan=z={z}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={fps},"
              f"setsar=1,format=yuv420p")
        run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", vis["path"], "-t", f"{dur:.3f}",
             "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out])
    return out

def assemble(scene_ids, scenes, w, h, vertical, out_mp4, out_srt, workdir, tag):
    """Sahneleri birlestir, sesi ekle, altyazi bas."""
    parts, audios, lines, t0 = [], [], [], 0.0
    pad = 0.25  # sahneler arasi nefes
    for i in scene_ids:
        sc = scenes[i]
        dur = sc["audio_dur"] + pad
        vis = sc["visual_v"] if vertical else sc["visual"]
        clip = scene_clip(vis, dur, w, h, os.path.join(workdir, f"{tag}_s{i:02d}.mp4"))
        parts.append(clip)
        a = os.path.join(workdir, f"{tag}_a{i:02d}.wav")
        run(["ffmpeg", "-v", "error", "-y", "-i", sc["audio"], "-af", f"apad=pad_dur={pad}",
             "-t", f"{dur:.3f}", "-ar", "44100", "-ac", "1", a])
        audios.append(a)
        mw, mc = (3, 22) if vertical else (6, 42)
        for text, s, e in chunks(sc["words"], mw, mc):
            lines.append((text, t0 + s, t0 + e + 0.05))
        t0 += dur
    lst = os.path.join(workdir, f"{tag}_list.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    alst = os.path.join(workdir, f"{tag}_alist.txt")
    open(alst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in audios))
    vid = os.path.join(workdir, f"{tag}_video.mp4"); aud = os.path.join(workdir, f"{tag}_audio.wav")
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid])
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", alst, "-c", "copy", aud])
    ass = os.path.join(workdir, f"{tag}.ass")
    write_ass(lines, ass, w, h, vertical)
    run(["ffmpeg", "-v", "error", "-y", "-i", vid, "-i", aud,
         "-vf", f"ass={ass}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
         "-movflags", "+faststart", "-shortest", out_mp4])
    with open(out_srt, "w", encoding="utf-8") as f:
        for n, (text, s, e) in enumerate(lines, 1):
            f.write(f"{n}\n{srt_time(s)} --> {srt_time(e)}\n{text}\n\n")
    return t0

# ---------------------------------------------------------------- ana akis

def main():
    a = sys.argv[1:]
    if not a or not os.path.exists(a[0]):
        print(__doc__); sys.exit(1)
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    plan = json.load(open(a[0], encoding="utf-8"))
    out = opt("--out", "cikti"); only = opt("--only"); audio_file = opt("--audio-file")
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, "_is"); os.makedirs(work, exist_ok=True)
    st = Status(opt("--status", os.path.join(out, "durum.json")))
    scenes = plan["scenes"]; spent = 0; report = {"title": plan.get("title"), "scenes": []}
    try:
        st.begin("voice", "Seslendirme (Sefa, +%.1f ton)" % CONFIG["voice"].get("pitch_semitones", 0))
        for i, sc in enumerate(scenes):
            mp3 = os.path.join(work, f"ses_{i:02d}.mp3")
            if audio_file:  # deneme: hazir ses, para harcamaz
                pitch(audio_file, mp3) if i == 0 else shutil.copy(os.path.join(work, "ses_00.mp3"), mp3)
                sc["words"] = even_words(sc["text"], duration(mp3))
            else:
                _, sc["words"], s = tts(sc["text"], mp3); spent += s
            sc["audio"], sc["audio_dur"] = mp3, duration(mp3)
        total = sum(s["audio_dur"] for s in scenes)
        st.end(f"{len(scenes)} sahne, {total:.0f} sn ses, {spent} karakter harcandı")

        st.begin("visuals", "Görseller (Pixabay)")
        used = set()
        short_ids = {i for sh in plan.get("shorts", []) for i in sh["scenes"]}
        for i, sc in enumerate(scenes):
            if only != "shorts":
                sc["visual"] = find_visual(sc["query"], sc["audio_dur"], used, work, "long")
            if i in short_ids and only != "long":
                sc["visual_v"] = find_visual(sc.get("query_v", sc["query"]), sc["audio_dur"], used, work, "short")
        nl = sum(1 for s in scenes if "visual" in s); nv = sum(1 for s in scenes if "visual_v" in s)
        st.end(f"{nl} yatay klip (≥1920×1080), {nv} dikey klip (≥1080×1920)")

        if only != "shorts":
            st.begin("edit", "Kurgu: uzun video (16:9)", "yt-edit")
            L = assemble(range(len(scenes)), scenes, 1920, 1080, False,
                         os.path.join(out, "uzun.mp4"), os.path.join(out, "uzun.srt"), work, "uzun")
            st.end(f"uzun.mp4 - {L:.0f} sn")
            report["long"] = {"file": "uzun.mp4", "srt": "uzun.srt", "seconds": round(L, 1)}

        report["shorts"] = []
        if only != "long":
            for n, sh in enumerate(plan.get("shorts", []), 1):
                st.begin(f"shorts{n}", f"Shorts {n}: {sh.get('title', '')}", "yt-shorts")
                S = assemble(sh["scenes"], scenes, 1080, 1920, True,
                             os.path.join(out, f"shorts_{n}.mp4"), os.path.join(out, f"shorts_{n}.srt"),
                             work, f"shorts{n}")
                st.end(f"shorts_{n}.mp4 - {S:.0f} sn" + ("  (60 sn üstü!)" if S > 60 else ""))
                report["shorts"].append({"file": f"shorts_{n}.mp4", "title": sh.get("title"), "seconds": round(S, 1)})

        pick = lambda v: {k: v[k] for k in ("id", "source", "user", "size")} if v else None
        report["scenes"] = [{"text": s["text"], "query": s["query"], "seconds": round(s["audio_dur"], 2),
                             "visual": pick(s.get("visual")), "visual_vertical": pick(s.get("visual_v"))}
                            for s in scenes]
        report["credits"] = sorted({f"{v['user']} (Pixabay) {v['source']}" for s in scenes
                                    for v in (s.get("visual"), s.get("visual_v")) if v})
        report["characters_spent"] = spent
        json.dump(report, open(os.path.join(out, "rapor.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        st.close(True)
        print(json.dumps({k: report.get(k) for k in ("long", "shorts", "characters_spent")}, ensure_ascii=False, indent=1))
    except Exception as e:
        if st.data["steps"] and st.data["steps"][-1]["status"] == "running":
            st.end(str(e)[:300], ok=False)
        st.close(False)
        raise

if __name__ == "__main__":
    main()
