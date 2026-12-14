"""Music, the last step: lay the suggestions you approved under the video's own sound.

    python music_apply.py <edit folder> [--on <video name>] [--no-render]

Reads <edit>\\music\\approved.json (written by the list window, music_window.ps1) and makes a new video beside yours:
<video>_music.mp4. If a b-roll version (<video>_broll.mp4) is there and newer, the music goes on that one and the file
is <video>_broll_music.mp4. The voice is not touched: the music is added under it, at the level approved, with fades.
Also written: MUSIC_CREDITS.txt (source and licence of every track used, and the credit lines to print) and
DESCRIPTION_CREDITS.txt (pictures and music together, ready to paste into the description).
A track whose note has gone missing or changed to a licence that does not allow it is refused here too.
"""
import argparse, glob, json, os, shutil, subprocess, sys
from music_find import read_note, blender_exe

HERE = os.path.dirname(os.path.abspath(__file__))


def description_credits(edit):
    """one file for the description: the pictures' and the music's credits that exist in this folder"""
    parts = [open(p, encoding="utf-8").read().strip() for p in (os.path.join(edit, "BROLL_CREDITS.txt"), os.path.join(edit, "MUSIC_CREDITS.txt")) if os.path.exists(p)]
    if parts: open(os.path.join(edit, "DESCRIPTION_CREDITS.txt"), "w", encoding="utf-8").write("\n\n".join(parts) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("edit"); ap.add_argument("--on"); ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    edit = os.path.abspath(a.edit); mdir = os.path.join(edit, "music")
    try: ap_ = json.load(open(os.path.join(mdir, "approved.json"), encoding="utf-8-sig"))
    except (OSError, ValueError): sys.exit("MUSIC nothing has been approved in %s yet. Open the music list and tick what you want first." % edit)
    cues = []
    for c in ap_.get("approved") or []:
        note, why = read_note(c["file"]) if os.path.exists(c["file"]) else ({}, "the file is gone")
        if why: print("MUSIC refused %s: %s" % (c["track"], why)); continue
        cues.append(dict(c, source=note["source"], license=note["license"], credit=note.get("credit", "")))
    if not cues: sys.exit("MUSIC no approved track can be used, so the video stays as it is.")
    name = ap_["video"]; base = a.on or name
    br = os.path.join(edit, name + "_broll.mp4")
    if not a.on and os.path.exists(br) and os.path.getmtime(br) > os.path.getmtime(os.path.join(edit, name + ".mp4")): base = name + "_broll"
    mp4 = os.path.join(edit, base + ".mp4")
    if not os.path.exists(mp4): sys.exit("MUSIC the video %s is not there." % mp4)
    W, H = (1080, 1920) if "_9x16" in name else (1920, 1080); fps = 30.0
    for ej in glob.glob(os.path.join(edit, "*_edit.json")):
        try: fps = float(json.load(open(ej, encoding="utf-8-sig")).get("fps") or 30.0)
        except (OSError, ValueError): pass
    out = os.path.join(edit, base + "_music.mp4"); work = os.path.join(mdir, "work"); os.makedirs(work, exist_ok=True)
    jp = os.path.join(mdir, "job.json")
    json.dump({"video": mp4, "out": out, "fps": fps, "size": [W, H], "cues": cues, "work": work, "render": not a.no_render}, open(jp, "w", encoding="utf-8"), indent=1)
    print("MUSIC laying %d piece(s) of music under %s (the whole video is written again: a few minutes)..." % (len(cues), base + ".mp4"), flush=True)
    r = subprocess.run([blender_exe(), "-b", "--factory-startup", "-P", os.path.join(HERE, "music_blender.py"), "--", "mix", jp], capture_output=True, text=True, encoding="utf-8", errors="replace")
    open(os.path.join(mdir, "blender_log.txt"), "w", encoding="utf-8").write(r.stdout + "\n" + r.stderr)
    for ln in r.stdout.splitlines():
        if ln.startswith("MUSIC"): print(ln, flush=True)
    if r.returncode or (not a.no_render and not os.path.exists(out)): sys.exit("MUSIC the video was not made. The reason is in %s" % os.path.join(mdir, "blender_log.txt"))
    # the level of the finished sound against the voice alone: music must not have made it louder than the series' level
    try:
        import wave, numpy as np
        sys.path.insert(0, HERE); import voice_chain as vc
        w = wave.open(os.path.join(work, "mix_check.wav")); sr, ch = w.getframerate(), w.getnchannels()
        x = (np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768.0).reshape(-1, ch); w.close()
        l = 10 * np.log10(sum(10 ** (vc.loudness(x[:, i], sr) / 10) for i in range(ch)))          # BS.1770: the channels' powers add
        print("MUSIC the finished sound is %.1f LUFS, peak %.1f dB%s" % (l, 20 * np.log10(np.abs(x).max() + 1e-9), "" if l < -12.5 else ": LOUDER than the series' -14, turn the music down"), flush=True)
    except Exception as e: print("MUSIC the finished level was not measured (%s)" % str(e)[:80])
    srt = os.path.join(edit, name + ".srt")
    if os.path.exists(srt): shutil.copyfile(srt, os.path.join(edit, base + "_music.srt"))
    with open(os.path.join(edit, "MUSIC_CREDITS.txt"), "w", encoding="utf-8") as f:
        f.write("Music and sounds in %s_music.mp4\n\n" % base)
        seen = set()
        for c in cues:
            if c["track"] in seen: continue
            seen.add(c["track"])
            f.write("%s\n       %s\n       Licence: %s\n       Source: %s\n\n" % (os.path.splitext(os.path.basename(c["track"]))[0], c["credit"] or "(no credit line asked for)", c["license"], c["source"]))
        if any(c["credit"] for c in cues): f.write("The credit lines above MUST be printed where you publish.\n")
        f.write("Each licence is what the track's own note says. Music inside a video can still be muted or flagged by an app: test one short first.\n")
    description_credits(edit)
    print("MUSIC wrote %s" % out if not a.no_render else "MUSIC no video was asked for; the timeline is %s" % (os.path.splitext(out)[0] + ".blend"))
    print("MUSIC credits: %s" % os.path.join(edit, "MUSIC_CREDITS.txt"))
