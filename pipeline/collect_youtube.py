#!/usr/bin/env python3
"""collect_youtube.py - yt-viral icin herkese acik YouTube verisi toplar (YouTube Data API v3).

    python3 pipeline/collect_youtube.py --out collected.json "uzay belgesel" "okyanus derinlikleri" ...

1. Her sorgu icin son 12 ayin uzun videolari aranir (Turkce, TR bolgesi).
2. Bulunan kanallarin son 50 yuklemesi okunur; Shorts (<= 3 dk) ve 14 gunden genc videolar
   atlanir, cunku izlenmeleri henuz oturmamistir.
3. Basliklarinin cogu Turkce olmayan kanallar elenir.
Cikti swipe.py'nin bekledigi bicimdedir. Anahtar: YOUTUBE_API_KEY ya da ~/.config/yt/youtube_key.
Kota: sorgu basina 100 birim, kanal basina ~3 birim (gunluk ucretsiz kota 10.000).
"""
import datetime, json, os, re, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".claude", "skills", "yt-script"))
import trlang  # noqa: E402

API = "https://www.googleapis.com/youtube/v3/"

def key():
    k = os.environ.get("YOUTUBE_API_KEY")
    p = os.path.expanduser("~/.config/yt/youtube_key")
    if not k and os.path.exists(p): k = open(p).read().strip()
    if not k: sys.exit("YOUTUBE_API_KEY yok")
    return k

def get(path, **params):
    params["key"] = key()
    url = API + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "yt-pipeline"}), timeout=30) as r:
        return json.load(r)

def iso_dur(s):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m: return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se

def main():
    a = sys.argv[1:]
    out = a[a.index("--out") + 1] if "--out" in a else "collected.json"
    max_ch = int(a[a.index("--channels") + 1]) if "--channels" in a else 30
    queries = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] not in ("--out", "--channels"))]
    now = datetime.datetime.now(datetime.timezone.utc)
    since = (now - datetime.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    channels, units = {}, 0
    for q in queries:
        for dur in ("medium", "long"):
            d = get("search", part="snippet", q=q, type="video", regionCode="TR", relevanceLanguage="tr",
                    publishedAfter=since, order="viewCount", videoDuration=dur, maxResults=25)
            units += 100
            for it in d.get("items", []):
                cid = it["snippet"]["channelId"]
                channels.setdefault(cid, {"name": it["snippet"]["channelTitle"], "hits": 0, "queries": set()})
                channels[cid]["hits"] += 1; channels[cid]["queries"].add(q)
    ranked = sorted(channels.items(), key=lambda kv: -kv[1]["hits"])[:max_ch]
    ids = [c for c, _ in ranked]
    info = {}
    for i in range(0, len(ids), 50):
        d = get("channels", part="contentDetails,statistics,snippet", id=",".join(ids[i:i + 50])); units += 1
        for it in d.get("items", []):
            info[it["id"]] = it
    rows, skipped = [], []
    for cid in ids:
        it = info.get(cid)
        if not it: continue
        name = it["snippet"]["title"]
        up = it["contentDetails"]["relatedPlaylists"]["uploads"]
        try:
            pl = get("playlistItems", part="contentDetails", playlistId=up, maxResults=50); units += 1
        except Exception as e:
            skipped.append((name, f"liste okunamadi: {e}")); continue
        vids = [x["contentDetails"]["videoId"] for x in pl.get("items", [])]
        if not vids: continue
        vd = get("videos", part="snippet,statistics,contentDetails", id=",".join(vids)); units += 1
        mine = []
        for v in vd.get("items", []):
            secs = iso_dur(v["contentDetails"].get("duration"))
            pub = datetime.datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
            if secs <= 180 or (now - pub).days < 14: continue
            if "viewCount" not in v.get("statistics", {}): continue
            mine.append({"channel": name, "title": v["snippet"]["title"], "views": int(v["statistics"]["viewCount"]),
                         "url": f"https://www.youtube.com/watch?v={v['id']}", "duration": secs,
                         "published": v["snippet"]["publishedAt"][:10],
                         "subscribers": int(it["statistics"].get("subscriberCount", 0) or 0)})
        tr_share = sum(1 for r in mine if trlang.is_turkish(r["title"])) / len(mine) if mine else 0
        if tr_share < 0.6:
            skipped.append((name, f"Turkce baslik orani %{tr_share * 100:.0f}")); continue
        rows.extend(mine)
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(rows)} video, {len({r['channel'] for r in rows})} kanal -> {out}  (~{units} kota birimi)")
    for n, why in skipped: print(f"  atlandi: {n} ({why})")

if __name__ == "__main__":
    main()
