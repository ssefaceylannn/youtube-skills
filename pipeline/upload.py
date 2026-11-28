#!/usr/bin/env python3
"""upload.py - bir videoyu kanala GIZLI (private) olarak yukler, kapagi ekler.

    python3 pipeline/upload.py video.mp4 meta.json [--thumb kapak.jpg]

meta.json: {"title": "...", "description": "...", "tags": [...], "categoryId": "27",
            "defaultLanguage": "tr", "containsSyntheticMedia": true}

Kimlik: ~/.config/yt/youtube_client.json (client_id, client_secret) ve
~/.config/yt/youtube_oauth.json (refresh_token). Hicbir anahtar repoya yazilmaz.
Yukleme her zaman 'private' yapilir; herkese acmak kanal sahibinin karari.
"""
import json, os, sys, urllib.parse, urllib.request

CFG = os.path.expanduser("~/.config/yt")

def token():
    cl = json.load(open(os.path.join(CFG, "youtube_client.json")))
    rt = json.load(open(os.path.join(CFG, "youtube_oauth.json")))["refresh_token"]
    body = urllib.parse.urlencode({"client_id": cl["client_id"], "client_secret": cl["client_secret"],
                                   "refresh_token": rt, "grant_type": "refresh_token"}).encode()
    return json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", body, timeout=30))["access_token"]

def upload(video, meta, tok):
    body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta.get("tags", []),
                        "categoryId": meta.get("categoryId", "27"), "defaultLanguage": meta.get("defaultLanguage", "tr"),
                        "defaultAudioLanguage": meta.get("defaultLanguage", "tr")},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "embeddable": True,
                       "containsSyntheticMedia": bool(meta.get("containsSyntheticMedia", True))}}
    size = os.path.getsize(video)
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    loc = urllib.request.urlopen(req, timeout=60).headers["Location"]
    with open(video, "rb") as f:
        put = urllib.request.Request(loc, data=f.read(), method="PUT",
                                     headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4",
                                              "Content-Length": str(size)})
        return json.load(urllib.request.urlopen(put, timeout=3600))

def set_thumb(vid, thumb, tok):
    data = open(thumb, "rb").read()
    req = urllib.request.Request(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}",
                                 data=data, method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg",
                                          "Content-Length": str(len(data))})
    try:
        urllib.request.urlopen(req, timeout=120); return "ok"
    except urllib.error.HTTPError as e:
        return f"{e.code}: {e.read().decode('utf-8', 'replace')[:300]}"

def main():
    a = sys.argv[1:]
    if len(a) < 2: print(__doc__); sys.exit(1)
    video, meta = a[0], json.load(open(a[1], encoding="utf-8"))
    tok = token()
    r = upload(video, meta, tok)
    out = {"id": r["id"], "url": f"https://youtu.be/{r['id']}", "privacy": r["status"]["privacyStatus"],
           "uploadStatus": r["status"].get("uploadStatus")}
    if "--thumb" in a:
        out["thumbnail"] = set_thumb(r["id"], a[a.index("--thumb") + 1], tok)
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
