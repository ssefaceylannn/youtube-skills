#!/usr/bin/env python3
"""shorts.py - yt-shorts'un sectigi parcalardan dikey Shorts (1080x1920) uretir.

    python3 pipeline/shorts.py uretim/001-kis/shorts.json

shorts.json: [{"id": "s1", "title": "...", "top_text": "UC KELIME",
               "segments": [{"tts": "yeni ilk cumle", "query": "...", "must": [...]},
                            {"chapter": 5, "scene": 2, "query": "...", "must": [...]}, ...]}]

Uzun videonun seslendirmesi yeniden kullanilir (onbellekten, ucretsiz); yalnizca "tts" parcalari
yeni seslendirilir. Gorseller: once <plan klasoru>/gorseller_v/<id>.<n>.(jpg|mp4), sonra Pixabay
dikey (>=1080x1920 ya da 4K yatay), asla buyutme yok. Ayni kalite ve yasak kurallari gecerlidir.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import render as R

def main():
    spec_path = sys.argv[1]
    folder = os.path.dirname(spec_path)
    plan = json.load(open(os.path.join(folder, "plan.json"), encoding="utf-8"))
    R.BAN.update(map(str, plan.get("ban", [])))
    shorts = json.load(open(spec_path, encoding="utf-8"))
    base = os.path.join("cikti", plan["id"]); work = os.path.join(base, "_is")
    # bolum seslerinin kelime zamanlari (onbellekten) ve sahne sinirlari
    chap = []
    for ci, ch in enumerate(plan["chapters"]):
        text = " ".join(s["text"] for s in ch["scenes"])
        mp3, al, spent = R.tts(text)
        assert spent == 0, "uzun videonun sesi onbellekte olmaliydi"
        words = R.words_from_alignment(al); wav = os.path.join(work, f"ses_{ci:02d}.wav")
        dur = R.ffprobe_dur(wav); k = 0; sc = []
        for s in ch["scenes"]:
            n = len(s["text"].split()); sc.append(words[k:k + n]); k += n
        bounds = []
        for si, w in enumerate(sc):
            a0 = 0.0 if si == 0 else (sc[si - 1][-1][2] + w[0][1]) / 2
            a1 = dur if si == len(sc) - 1 else (w[-1][2] + sc[si + 1][0][1]) / 2
            bounds.append((a0, a1))
        chap.append({"wav": wav, "words": sc, "bounds": bounds})
    used = set(); spent_total = 0; out = []
    for sh in shorts:
        vp, ap, ev, t = [], [], [], 0.0
        for n, seg in enumerate(sh["segments"]):
            seg_wav = os.path.join(work, f"{sh['id']}_a{n:02d}.wav")
            if "tts" in seg:
                mp3, al, spent = R.tts(seg["tts"]); spent_total += spent
                R.pitch_to_wav(mp3, seg_wav); words = R.words_from_alignment(al); off = 0.0
                d = R.ffprobe_dur(seg_wav)
            else:
                c = chap[seg["chapter"]]; a0, a1 = c["bounds"][seg["scene"]]; d = a1 - a0
                R.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a0:.3f}", "-t", f"{d:.3f}", "-i", c["wav"], seg_wav])
                words = c["words"][seg["scene"]]; off = a0
            ap.append(seg_wav)
            vis = (R.local_visual(os.path.join(folder, "gorseller_v"), f"{sh['id']}.{n}", "short")
                   or R.find_visual(seg["query"], seg["must"], d + 0.5, used, work, "short", f"{sh['id']}{n}", seg.get("also")))
            if not vis: raise SystemExit(f"{sh['id']} parca {n}: dikey gorsel bulunamadi ({seg['query']})")
            if not str(vis["id"]).startswith("local"): used.add(vis["id"])
            vp.append(R.clip_segment(vis, d, 1080, 1920, os.path.join(work, f"{sh['id']}_v{n:02d}.mp4"), f"{sh['id']}{n}"))
            for text, a, b in R.chunk_words(words, 3, 20):
                ev.append(f"Dialogue: 1,{R.ass_time(t + a - off)},{R.ass_time(t + b - off + 0.05)},Cap,,0,0,0,,{R.esc(R.tr_upper(text))}")
            t += d
        ev.append(f"Dialogue: 2,{R.ass_time(0)},{R.ass_time(2.2)},Top,,0,0,0,,{{\\fad(0,300)}}{R.esc(sh['top_text'])}")
        styles = [f"Style: Cap,{R.TITLE_FONT},84,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,1,0,1,6,3,2,70,70,560,1",
                  f"Style: Top,{R.TITLE_FONT},96,&H00FFFFFF,&H00FFFFFF,&H00101820,&H64000000,-1,0,0,0,100,100,1,0,1,7,3,8,70,70,300,1"]
        ass = os.path.join(work, f"{sh['id']}.ass"); open(ass, "w", encoding="utf-8").write(R.ass_header(1080, 1920, styles) + "\n".join(ev) + "\n")
        sv = R.concat(vp, os.path.join(work, f"{sh['id']}_v.mp4"), work, sh["id"])
        sa = R.concat(ap, os.path.join(work, f"{sh['id']}_voice.wav"), work, sh["id"], audio=True)
        sm = os.path.join(work, f"{sh['id']}_mix.wav"); R.mix(sa, t, sm, work, sh["id"])
        dst = os.path.join(base, f"{sh['id']}.mp4")
        R.run(["ffmpeg", "-v", "error", "-y", "-i", sv, "-i", sm, "-vf", f"ass={ass}", "-c:v", "libx264", "-preset", "slow",
               "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", dst])
        out.append({"id": sh["id"], "file": dst, "seconds": round(t, 1), "title": sh["title"]})
        print(f"{dst}: {t:.1f} sn" + ("  (60 sn ustu!)" if t > 60 else ""))
    print(json.dumps({"shorts": out, "characters_spent": spent_total}, ensure_ascii=False))

if __name__ == "__main__":
    main()
