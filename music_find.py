"""Music and sound under the talk: a re-recording mixer (your AI, text only) suggests where, from YOUR music folder.

    python music_find.py <edit folder> [--video <name>] [--folder <music folder>] [--ai claude_code|manual] [--yes]
    python music_find.py --make-folder [--folder <music folder>]      makes the folder, its mood folders and a READ ME

Three steps, as with the pictures. Nothing is put in the video until you approve it.
  1. music_find.py (this)  Lists the tracks in the music folder that carry a licence note. The mixer reads the captions
                           and that list and suggests where music or a sound would help, which track, and how far
                           under the voice. It may suggest none. Writes <edit>\\music\\music.json.
  2. music_window.ps1      The list of suggestions. You can play each track. You tick what you want.
  3. music_apply.py        Lays the ticked music under the video's own sound: <video>_music.mp4, MUSIC_CREDITS.txt.

The music folder (default: Music\\Video Music in your user folder; "music_folder" in editor_settings.json):
  calm\\  upbeat\\  intro\\  ending\\  effects\\     one folder per mood; the folder's name is all the mixer knows of a track's mood
  Beside every track a note with the same name and .txt:   My Track.mp3  ->  My Track.txt
      source: where it came from (the page's address, or "my own recording")
      license: what the source says (CC0, CC BY 4.0, Pixabay Content License, "I own it", ...)
      credit: the line to print in the description, when the licence asks for one (else leave it empty)
  A track with no note, or a note with no source or no license, is REFUSED: it is never offered and never mixed in.
  So is a licence that forbids commercial use or changes (NC, ND). The note is your statement; the editor cannot
  check it. It only refuses to use music nobody has vouched for.
This program downloads nothing. You put the tracks there.

What leaves this PC: the captions and the tracks' names, moods and lengths go to your AI (it asks first). No sound.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time
from broll_find import srt_cues, parse

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = (".mp3", ".wav", ".flac", ".ogg", ".m4a")
MOODS = ("calm", "upbeat", "intro", "ending", "effects")
README = """Video Music: the only place the Take Editor's "Add music" looks for music and sounds.

Put each track in the folder for its mood:  calm, upbeat, intro, ending, effects.
(You can add more folders. The folder's name is what the mixer is told about the track.)

EVERY track needs a note beside it, with the same name and .txt.
  For "Morning Walk.mp3" make "Morning Walk.txt" with these three lines:

      source: https://the page you got it from   (or: my own recording)
      license: what that page says, for example CC0, CC BY 4.0, Pixabay Content License, I own it
      credit: the line the licence asks you to print, or leave empty

A track without a note is refused. So is a licence marked NC (non-commercial) or ND (no changes).
"_EXAMPLE note.txt" in this folder is a note you can copy.
The credit lines of the music you use are written to MUSIC_CREDITS.txt beside the video, for the description.
"""
BRIEF = """You are the re-recording mixer on a talking-head video. Your job: decide where music or a sound would help the
viewer, and where it would only get in the way. You suggest; the owner approves each suggestion.
A program lays in exactly what the owner approves, at exactly the level you give. It does not think. You are the expert.
You cannot hear the tracks. You know each one's folder (its mood), its name and its length, nothing more. Say so.

## The video
Length: %(length).1f s. He speaks from %(first).1f s to %(last).1f s. The captions, with the second each is on screen:

%(captions)s

## The tracks the owner has (use these names exactly; there are no others)
%(tracks)s

## Rules
- This is a spoken video. The voice is the content. No music is a good answer, and for a short, serious or formal
  piece it is often the right one. Say why in "note".
- Music under speech sits well under it: db_under_voice 22 to 30. Only where nobody speaks (before the first word,
  after the last) may it come up, to 12 to 18.
- Usual places: a few seconds in under the opening, then out; under the ending, held through the last words and the
  close. A bed under the whole talk only when the piece is light and long enough to want it.
- Start and stop on a caption's start or end, never mid-sentence. fade_in 0.5 to 2 s, fade_out 1.5 to 4 s.
- At most one track playing at a time. No more than about a third of the video under music unless it is one bed.
- A sound from "effects" is short and marks one moment. Use one only where the words name the thing.
- Pick by mood folder: intro for openings, ending for closes, calm or upbeat for beds. If no track fits, suggest none.

## Reply
Reply with this JSON object and nothing else:
{"cues": [{"t0": 0.0, "t1": 9.5, "track": "intro/Name.mp3", "role": "opening | bed | ending | effect",
           "db_under_voice": 24, "fade_in": 1.0, "fade_out": 3.0, "why": "one sentence the owner can judge it by"}],
 "note": "one or two sentences to the owner: what you chose and what you left silent, and that you could not hear the tracks"}
"""


def music_folder(arg=None, SET=None):
    return os.path.abspath(arg or (SET or {}).get("music_folder") or os.path.join(os.path.expanduser("~"), "Music", "Video Music"))


def read_note(track):
    """(note dict, reason it is refused or None)"""
    np_ = os.path.splitext(track)[0] + ".txt"
    if not os.path.exists(np_): return {}, "no note beside it (%s)" % os.path.basename(np_)
    n = {}
    for ln in open(np_, encoding="utf-8-sig", errors="replace").read().splitlines():
        m = re.match(r"\s*(source|license|licence|credit)\s*:\s*(.*)", ln, re.I)
        if m: n[m.group(1).lower().replace("licence", "license")] = m.group(2).strip()
    if not n.get("source"): return n, "its note names no source"
    if not n.get("license"): return n, "its note names no license"
    if re.search(r"\b(NC|ND)\b|non-?commercial|no-?deriv|all rights reserved|unknown", n["license"], re.I): return n, "its license does not allow this use (%s)" % n["license"]
    return n, None


def scan(folder):
    """every track under the folder: {rel, file, mood, note, refused}"""
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "**", "*"), recursive=True)):
        if os.path.splitext(p)[1].lower() not in KINDS or not os.path.isfile(p): continue
        rel = os.path.relpath(p, folder).replace("\\", "/"); note, why = read_note(p)
        out.append({"rel": rel, "file": p, "mood": rel.split("/")[0] if "/" in rel else "(no mood folder)", "note": note, "refused": why})
    return out


def blender_exe():
    b = os.environ.get("TELEPROMPTER_BLENDER")
    if b and os.path.exists(b): return b
    for p in glob.glob(os.path.join(os.path.dirname(HERE), "Blender", "blender-*", "blender.exe")) + [shutil.which("blender") or ""]:
        if p and os.path.exists(p): return p
    sys.exit("MUSIC Blender was not found. Set TELEPROMPTER_BLENDER to blender.exe (see INSTALL.md).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("edit", nargs="?"); ap.add_argument("--video"); ap.add_argument("--folder"); ap.add_argument("--ai", choices=["claude_code", "manual"]); ap.add_argument("--model")
    ap.add_argument("--yes", action="store_true"); ap.add_argument("--make-folder", action="store_true")
    ap.add_argument("--reply", help="a saved reply (JSON) to use instead of asking the AI: for --ai manual, and for tests")
    a = ap.parse_args()
    SET = {}
    for sp_ in [os.path.join(HERE, "editor_settings.json")] + ([os.path.join(os.path.dirname(os.path.abspath(a.edit)), "editor_settings.json")] if a.edit else []):
        try: SET.update(json.load(open(sp_, encoding="utf-8-sig")))
        except (OSError, ValueError): pass
    folder = music_folder(a.folder, SET)
    if a.make_folder:
        for m in MOODS: os.makedirs(os.path.join(folder, m), exist_ok=True)
        for fn, text in (("READ ME.txt", README), ("_EXAMPLE note.txt", "source: https://example.org/the-page-of-the-track\nlicense: CC BY 4.0\ncredit: \"Track Name\" by Artist Name, CC BY 4.0\n")):
            if not os.path.exists(os.path.join(folder, fn)): open(os.path.join(folder, fn), "w", encoding="utf-8").write(text)
        print("MUSIC the folder is ready: %s" % folder); sys.exit(0)
    if not a.edit: sys.exit("MUSIC name the edit folder.")
    edit = os.path.abspath(a.edit)
    srts = [os.path.join(edit, a.video + ".srt")] if a.video and os.path.exists(os.path.join(edit, a.video + ".srt")) else sorted(glob.glob(os.path.join(edit, "*_16x9.srt")) + glob.glob(os.path.join(edit, "*_9x16.srt")))
    if not srts: sys.exit("MUSIC there is no finished video with captions in %s. Make the video first." % edit)
    cues = srt_cues(srts[0]); name = os.path.basename(srts[0])[:-4]
    mp4 = os.path.join(edit, name + ".mp4")
    if not os.path.isdir(folder): sys.exit("MUSIC there is no music folder yet (%s). Make it with: music_find.py --make-folder, then put tracks in it, each with its note." % folder)
    tracks = scan(folder)
    good = [t for t in tracks if not t["refused"]]
    for t in tracks:
        if t["refused"]: print("MUSIC refused %s: %s" % (t["rel"], t["refused"]), flush=True)
    if not good:
        sys.exit("MUSIC no track in %s can be used%s. Nothing was sent. Each track needs a note beside it: see READ ME.txt in that folder." % (
            folder, " (%d refused)" % len(tracks) if tracks else ": the folder is empty"))
    out = os.path.join(edit, "music"); os.makedirs(out, exist_ok=True)
    pj = os.path.join(out, "probe_job.json"); po = os.path.join(out, "probe.json")
    json.dump({"tracks": [t["file"] for t in good], "out": po}, open(pj, "w", encoding="utf-8"))
    subprocess.run([blender_exe(), "-b", "--factory-startup", "-P", os.path.join(HERE, "music_blender.py"), "--", "probe", pj], capture_output=True)
    try: secs = json.load(open(po, encoding="utf-8"))
    except (OSError, ValueError): secs = {}
    good = [dict(t, seconds=secs.get(t["file"])) for t in good if secs.get(t["file"])]
    if not good: sys.exit("MUSIC none of the tracks could be opened as sound. Nothing was sent.")
    # the video's real length: the last caption is not the end when there is a closing hold
    length = cues[-1][1]
    for ej in glob.glob(os.path.join(edit, "*_QA.json")):
        try: length = max(length, float(json.load(open(ej, encoding="utf-8-sig")).get("length") or 0))
        except (OSError, ValueError): pass
    prompt = BRIEF % {"length": length, "first": cues[0][0], "last": cues[-1][1], "captions": "\n".join("%6.1f - %6.1f  %s" % c for c in cues),
                      "tracks": "\n".join("- %s   (%s, %d:%02d%s)" % (t["rel"], t["mood"], t["seconds"] // 60, t["seconds"] % 60, ", must be credited" if t["note"].get("credit") else "") for t in good)}
    open(os.path.join(out, "PASTE_music.md"), "w", encoding="utf-8").write(prompt)
    ai = a.ai or (SET.get("ai") if SET.get("ai") in ("claude_code", "manual") else None) or ("claude_code" if shutil.which("claude") else "manual")
    model = a.model or SET.get("ai_model") or "sonnet"
    if a.reply:
        try: d = parse(open(a.reply, encoding="utf-8-sig").read())
        except (OSError, ValueError) as e: sys.exit("MUSIC the saved reply %s cannot be read (%s)." % (a.reply, e))
    elif ai == "manual":
        print("MUSIC nothing was sent. Paste %s into any AI chat, save its reply to a file, then run this again with --reply <that file>." % os.path.join(out, "PASTE_music.md")); sys.exit(0)
    else:
        if not shutil.which("claude"): sys.exit("MUSIC the Claude Code program (\"claude\") is not installed or not on the path. Use --ai manual to paste the question into any AI yourself.")
        print("MUSIC will send to Claude Code (model %s): the captions and the names, moods and lengths of %d track(s), about %d words. No sound, no picture." % (model, len(good), len(prompt.split())), flush=True)
        if not a.yes:
            try: ok = input("MUSIC send it? (y/n) ").strip().lower().startswith("y")
            except EOFError: ok = False
            if not ok: print("MUSIC nothing was sent."); sys.exit(0)
        cmd = [shutil.which("claude"), "-p", "--output-format", "json", "--model", model, "--tools", "Read", "--allowedTools", "Read", "--permission-prompts", "none",
               "--strict-mcp-config", "--setting-sources", "user", "--no-session-persistence"]
        d = None
        for attempt in (1, 2):
            t = time.time()
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=out)
            try: R = json.loads(p.stdout); d = parse(R.get("result") or "")
            except ValueError: d = None; prompt += "\n\nYour last reply was not the JSON object. Reply with the JSON object only."; continue
            print("MUSIC the mixer answered in %d s ($%.2f)" % (time.time() - t, R.get("total_cost_usd") or 0), flush=True)
            if isinstance(d, dict) and "cues" in d: break
            d = None
        if d is None: sys.exit("MUSIC the mixer gave no usable answer, so there are no suggestions. Nothing was changed.")
    json.dump(d, open(os.path.join(out, "reply.json"), "w", encoding="utf-8"), indent=1)

    # ---- the PC keeps what the rules allow, exactly as told
    by = {t["rel"].lower(): t for t in good}
    edges = sorted(set([0.0, length] + [c[0] for c in cues] + [c[1] for c in cues]))
    snap = lambda t: min(edges, key=lambda e: abs(e - t))
    keep, last = [], -1.0
    for c in sorted((c for c in d.get("cues") or [] if isinstance(c, dict)), key=lambda c: float(c.get("t0", 0) or 0)):
        t = by.get(str(c.get("track", "")).replace("\\", "/").lower())
        try: t0, t1 = snap(float(c["t0"])), snap(float(c["t1"]))
        except (KeyError, TypeError, ValueError): continue
        why = ("\"%s\" is not a track in the folder with a note" % c.get("track") if not t else "it is under a second long" if t1 - t0 < 1.0 else
               "it starts before the one before it ends" if t0 < last - 0.01 else None)
        if why: print("MUSIC left out the suggestion at %.1f s: %s" % (float(c.get("t0", 0) or 0), why)); continue
        speech = any(q[0] < t1 - 0.2 and q[1] > t0 + 0.2 for q in cues)
        lo, hi = (20.0, 34.0) if speech else (10.0, 34.0)             # under speech it never comes closer than 20 dB
        num = lambda k, dflt, a_, b_: max(a_, min(b_, float(c.get(k)) if isinstance(c.get(k), (int, float)) else dflt))
        keep.append({"t0": round(t0, 2), "t1": round(t1, 2), "track": t["rel"], "file": t["file"], "mood": t["mood"], "seconds": t["seconds"],
                     "role": str(c.get("role", ""))[:20], "db_under_voice": num("db_under_voice", 26.0, lo, hi), "fade_in": num("fade_in", 1.0, 0.1, 4.0),
                     "fade_out": num("fade_out", 2.5, 0.3, 6.0), "why": str(c.get("why", ""))[:300], "under_speech": speech,
                     "source": t["note"]["source"], "license": t["note"]["license"], "credit": t["note"].get("credit", "")})
        last = t1
    json.dump({"video": name, "length": round(length, 2), "folder": folder, "note": str(d.get("note", ""))[:600], "cues": keep,
               "refused": [{"track": t["rel"], "why": t["refused"]} for t in tracks if t["refused"]]}, open(os.path.join(out, "music.json"), "w", encoding="utf-8"), indent=1)
    for c in keep: print("MUSIC %d:%04.1f to %d:%04.1f  %s, %g dB under the voice: %s" % (c["t0"] // 60, c["t0"] % 60, c["t1"] // 60, c["t1"] % 60, c["track"], c["db_under_voice"], c["why"][:90]), flush=True)
    print("MUSIC %d suggestion(s). Nothing is in the video yet: open the list to approve (music_window.ps1)." % len(keep))
