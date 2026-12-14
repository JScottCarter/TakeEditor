"""Quality check of a finished edit: looks at the video the way a viewer would and passes or fails it.

    <tts>\\.venv\\Scripts\\python.exe qa_edit.py <video.mp4> [--plan <take>_edit.json]

make_edit.py runs this at the end of every build. It pulls a frame from the middle of every shot and one either
side of every cut, finds the face in each (Windows' detector), reads the sound, and writes beside the video:
  <video>_QA.txt   PASS / WARN / FAIL lines with times, and the numbers behind them
  <video>_QA.jpg   every shot's middle frame with its numbers, failures boxed in red; then each cut, before | after
Exit code 0 = no FAIL, 2 = at least one FAIL.

What fails a video (the faults found in the first Declaration edit, Dec 4):
  face missing, dark, bright or soft in a shot; the two cameras' faces differing in brightness or colour;
  the head touching the top of the frame; a cut landing on a turned head; a shot under 3 s; dead air over 1.8 s;
  clipped sound; loudness off -14 LUFS; captions overlapping or for a time before the video starts;
  more than 35% of the picture crushed to black.
It cannot hear. Sound is judged by numbers only: listen once before publishing.
"""
import argparse, glob, json, os, re, subprocess, sys, wave
import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("video"); ap.add_argument("--plan")
ap.add_argument("--out-dir", help="where the report, the numbers and the sheet go (default: beside the video). Used to evaluate a source without writing beside it")
ap.add_argument("--source-check", help="the <source>_QA.json of the recording this video was edited from: the edit is compared with it (colour, sharpness, framing, tone of the sound)")
ap.add_argument("--intended", default="", help="look,sound: changes that were asked for, so a difference from the source there is reported and not warned about")
ap.add_argument("--keep", action="store_true", help="keep the frames it pulled (in %%LOCALAPPDATA%%\\TakeEditor\\work)")
a = ap.parse_args()
video = os.path.abspath(a.video)
if not os.path.isfile(video): sys.exit("QA I cannot find that video: %s. Give the finished video, <take>_16x9.mp4 or <take>_9x16.mp4 in the edit folder." % video)
if not video.lower().endswith((".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm")):
    sys.exit("QA This file is not a video I can read: %s. Give the finished video, <take>_16x9.mp4 or <take>_9x16.mp4 in the edit folder." % os.path.basename(video))
if a.plan and not os.path.isfile(a.plan): sys.exit("QA I cannot find the plan %s. It is <take>_edit.json in the edit folder; leave --plan out to check the video without one." % os.path.abspath(a.plan))
name = os.path.splitext(os.path.basename(video))[0]
folder = os.path.dirname(video)
OUT = os.path.abspath(a.out_dir) if a.out_dir else folder
os.makedirs(OUT, exist_ok=True)
# The few hundred frames the check pulls and removes again stay out of the edit folder: in a synced folder (OneDrive)
# writing and removing that many files brings up "Delete these items?" (seen Dec 6). They go to this PC's own app data.
import hashlib, tempfile
work = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "TakeEditor", "work",
                    "qa_%s_%s" % (name[:60], hashlib.sha1(folder.lower().encode("utf-8")).hexdigest()[:8]))
os.makedirs(work, exist_ok=True)
# our own working files from the last check. All of them: a face list or lip-sync figure left by an earlier check
# was read again when this run's step failed, and the old video's numbers went out under the new video's name.
for f in glob.glob(os.path.join(work, "*.jpg")) + glob.glob(os.path.join(work, "*.json")) + glob.glob(os.path.join(work, "*.wav")): os.remove(f)

blender = next((c for c in (os.environ.get("TELEPROMPTER_BLENDER", ""),
                            os.path.join(HERE, "..", "Blender", "blender-5.2.3", "blender.exe")) if c and os.path.exists(c)), None)
if not blender: sys.exit("QA Blender was not found. It should be in the Blender folder beside the TakeEditor folder (or set TELEPROMPTER_BLENDER to blender.exe).")

results = []                       # (level, text)
Q = {}                             # the numbers behind the lines, for the fix loop (agent_edit.py): <video>_QA.json
def say(level, text): results.append((level, text))
mmss = lambda t: "%d:%04.1f" % (t // 60, t % 60)

# ---- the shots, in the video's own time
try: plan = json.load(open(a.plan, encoding="utf-8")) if a.plan else None
except ValueError as e: sys.exit("QA the plan %s cannot be read (%s). Mend it, or leave --plan out." % (a.plan, e))
shots = []                         # (t0, t1, cam, size) in edit seconds
soft = []                          # per shot: it carries on from the shot before through a cut (no change of picture)
picks = []                         # per shot: the pickup it shows (index), or None
joins = []                         # (pickup index, edit second it starts, edit second it ends)
if plan:
    cuts = plan.get("cuts", [])
    PKS = plan.get("pickups", [])
    segs = None
    sj = os.path.join(folder, "_build", name + "_segs.json")
    if PKS and os.path.exists(sj): segs = json.load(open(sj))["segs"]     # edit_take.py's own account of the pieces (a pickup changes the length)
    def et(t):
        if not segs: return t - plan["start"] - sum(min(c1, t) - c0 for c0, c1 in cuts if c0 < t)
        for kind, s0, s1, i_, gap, e0 in segs:
            if kind == "take":
                if t < s0: return e0                                  # inside a removed stretch: where the video picks up again
                if t <= s1: return e0 + t - s0
            elif gap[0] < t < gap[1]:
                m = PKS[i_].get("map") or []
                xs = [gap[0]] + [q[0] for q in m] + [gap[1]]; ys = [s0] + [q[1] for q in m] + [s1]
                return e0 + min(max(float(np.interp(t, xs, ys)) - s0, 0.0), s1 - s0)
        return segs[-1][5] + segs[-1][2] - segs[-1][1]
    for s in plan["shots"]:
        if "pick" in s:
            sg = next((g for g in (segs or []) if g[0] == "pick" and g[3] == s["pick"]), None)
            if not sg: continue
            shots.append((sg[5], sg[5] + sg[2] - sg[1], 1, s["size"])); picks.append(s["pick"]); soft.append(False); joins.append((s["pick"], sg[5], sg[5] + sg[2] - sg[1]))
        else:
            shots.append((et(s["t0"]), et(s["t1"]), s.get("cam", 1), s["size"])); picks.append(None); soft.append(bool(s.get("join")))

# ---- frames and sound out of the video (Blender reads it)
grab = os.path.join(work, "_grab.py")
open(grab, "w").write(r'''
import bpy, sys, json
src, out, times, fit = sys.argv[sys.argv.index("--") + 1:]
times = json.loads(times)
sc = bpy.context.scene; sed = sc.sequence_editor_create()
clip = bpy.data.movieclips.load(src); fps = clip.fps or 30.0; w, h = clip.size; bpy.data.movieclips.remove(clip)
st = sed.strips.new_movie("m", src, channel=2, frame_start=1); sed.strips.new_sound("s", src, channel=1, frame_start=1)
W = 960 if w >= h else 540
sc.render.fps, sc.render.fps_base = int(round(fps)), 1
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, int(W * h / w) // 2 * 2, 100
st.transform.scale_x = st.transform.scale_y = W / w
n = st.frame_final_duration
sc.frame_start, sc.frame_end = 1, n
sc.view_settings.view_transform = "Standard"
bpy.ops.sound.mixdown(filepath=out + "/sound.wav", container="WAV", codec="PCM", format="S16", mixrate=48000, channels="STEREO")
sc.render.image_settings.media_type = "IMAGE"; sc.render.image_settings.file_format = "JPEG"; sc.render.image_settings.quality = 92
if fit == "1": times = [t for t in times if t < n / fps - 1.0] or [n / fps / 2]     # no plan: only the times inside the video
for k, t in enumerate(times):
    sc.frame_set(max(1, min(n, int(round(t * fps)) + 1))); sc.render.filepath = "%s/%04d.jpg" % (out, k + 1); bpy.ops.render.render(write_still=True)
print("QAINFO %g %d %d %d %d" % (fps, w, h, n, len(times)))
''')
if not shots:                      # no plan: a frame every 10 s, as far as the video goes (the grab leaves out the rest)
    mids = [5 + 10 * k for k in range(360)]
    pairs = []
else:
    mids = [(t0 + t1) / 2 for t0, t1, _, _ in shots]
    pairs = [(shots[i][1] - 0.10, shots[i + 1][0] + 0.10) for i in range(len(shots) - 1)]
times = mids + [t for p in pairs for t in p]
r = subprocess.run([blender, "-b", "--factory-startup", "-P", grab, "--", video, work, json.dumps([round(t, 3) for t in times]), "0" if shots else "1"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
m = re.search(r"QAINFO ([\d.]+) (\d+) (\d+) (\d+) (\d+)", r.stdout or "")
if not m or not float(m.group(1)) > 0 or int(m.group(2)) < 16 or int(m.group(4)) < 2 or not os.path.exists(os.path.join(work, "sound.wav")):
    why = [l.strip() for l in ((r.stdout or "") + (r.stderr or "")).splitlines() if "Error" in l]
    sys.exit("QA I cannot open this video: %s%s" % (video, " (%s)" % why[-1][:200] if why else ""))
fps, VW, VH, nframes = float(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
length = nframes / fps
if not shots: mids = mids[:int(m.group(5))]; times = mids
fj = os.path.join(work, "face.json")
rf = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "track_face.ps1"), work, fj],
                    capture_output=True, text=True)
if not os.path.exists(fj): sys.exit("QA the face finder did not run, so the video was not checked: %s" % ((rf.stderr or rf.stdout or "no reason given").strip().splitlines() or ["no reason given"])[-1][:300])
faces = {f["f"]: f for f in json.load(open(fj, encoding="utf-8-sig"))}


def look_at(k):
    """numbers for frame k (1-based): face box, skin level and colour, headroom, crushed share, sharpness"""
    im = np.asarray(Image.open(os.path.join(work, "%04d.jpg" % k)).convert("RGB"), np.float32) / 255.0
    y = im @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    d = {"crushed": float((y < 0.04).mean()), "face": faces.get(k), "mean": float(y.mean())}
    f = d["face"]
    if f:
        x0, y0 = int(f["x"] + f["w"] * 0.25), int(f["y"] + f["h"] * 0.30)
        box = im[y0:int(y0 + f["h"] * 0.45), x0:int(x0 + f["w"] * 0.5)]
        yb = y[y0:int(y0 + f["h"] * 0.45), x0:int(x0 + f["w"] * 0.5)]
        if box.size:
            d["skin"] = float(np.median(yb)); d["top"] = float(np.percentile(yb, 98))
            rgb = box.reshape(-1, 3).mean(axis=0); d["rb"] = float(rgb[0] / max(1e-3, rgb[2])); d["rg"] = float(rgb[0] / max(1e-3, rgb[1]))
            # Sharpness: fine detail against coarse detail around the eyes and glasses. The old measure (edge energy
            # of the whole face box) scored a blurred face HIGHER, because blur keeps the big dark frames of his glasses.
            from scipy.ndimage import uniform_filter
            ey = y[int(f["y"] + f["h"] * 0.28):int(f["y"] + f["h"] * 0.58), int(f["x"] + f["w"] * 0.15):int(f["x"] + f["w"] * 0.85)]
            if ey.size > 400:
                b3, b9 = uniform_filter(ey, 3), uniform_filter(ey, 9)
                d["sharp"] = float(np.abs(ey - b3).mean() / (np.abs(b3 - b9).mean() + 1e-4)) * 10
                # The same measure with the eyes brought to one size first, so a recording and an enlarged edit of it can
                # be compared (Dec 8: an upright video enlarged 1.76x read "softer" by pixel count alone, 3.9 to 2.8).
                eyn = np.asarray(Image.fromarray((np.clip(ey, 0, 1) * 255).astype(np.uint8)).resize((160, max(8, int(160 * ey.shape[0] / ey.shape[1]))), Image.BILINEAR), np.float32) / 255.0
                n3, n9 = uniform_filter(eyn, 3), uniform_filter(eyn, 9)
                d["sharp_n"] = float(np.abs(eyn - n3).mean() / (np.abs(n3 - n9).mean() + 1e-4)) * 10
            else: d["sharp"] = 0.0
        d["headroom"] = f["y"] / im.shape[0]
        d["size"] = f["h"] / im.shape[0]
    return d


M = [look_at(k + 1) for k in range(len(mids))]
P = [(look_at(len(mids) + 2 * i + 1), look_at(len(mids) + 2 * i + 2)) for i in range(len(pairs))]
bad = set()                        # mid frames to box in red

# ---- lip sync: the lips against the sound, in the finished video, per camera (lip_sync.py)
sync = []
if plan and shots:
    wj = os.path.join(folder, "_build", os.path.splitext(os.path.basename(plan["take"]))[0], "words.json")
    words = json.load(open(wj, encoding="utf-8"))["words"] if os.path.exists(wj) else []
    gk = VW / float(960 if VW >= VH else 540)                            # grabbed frames -> video pixels
    for cam in (1, 2):
        ev = []
        for x in words:
            if x["w"][:1].lower() not in "pbm": continue
            t = et(x["t0"])
            for i, (t0, t1, c, _) in enumerate(shots):
                f = M[i].get("face") if i < len(M) else None
                if c == cam and f and t0 + 1.1 < t < t1 - 1.1 and not any(c0 - 1.1 < x["t0"] < c1 + 1.1 for c0, c1 in cuts):
                    ev.append([round(t, 3), (f["x"] + f["w"] / 2) * gk, (f["y"] + f["h"] * 0.78) * gk, f["h"] * 0.75 * gk])
        if len(ev) < 12:
            if ev or cam == 1: sync.append((cam, None, len(ev), 0.0))
            continue
        ej, rj = os.path.join(work, "sync%d_events.json" % cam), os.path.join(work, "sync%d.json" % cam)
        json.dump(ev, open(ej, "w"))
        subprocess.run([blender, "-b", "--factory-startup", "-P", os.path.join(HERE, "lip_sync.py"), "--", "--video", video, "--events", ej,
                        "--out", rj, "--sheet", os.path.join(folder, "%s_lips_cam%d.jpg" % (name, cam))], capture_output=True, text=True)
        try: r = json.load(open(rj, encoding="utf-8")); sync.append((cam, r["late"] if r["depth"] >= 2.5 else None, r["words"], r["depth"]))
        except (OSError, ValueError, KeyError): sync.append((cam, None, 0, 0.0))
    # A reading on few words with a clarity just over the line is not evidence (Dec 9: the same take read "cannot measure"
    # at clarity 2.35 to 2.48 in eight builds and "+413 ms, FAIL" at 2.51 in the ninth). Under 20 words it needs clarity 3.
    weak = {c_: l_ for c_, l_, n_, d_ in sync if l_ is not None and n_ < 20 and d_ < 3.0}
    sync = [(c_, None if c_ in weak else l_, n_, d_) for c_, l_, n_, d_ in sync]
    Q["sync"] = [[c_, l_, n_, d_] for c_, l_, n_, d_ in sync]
    for cam, late, n, depth in sync:
        if late is None and cam in weak: say("WARN", "lip sync on camera %d could not be measured well enough to trust (%d words, clarity %.1f; the weak reading was %+.0f ms): watch it" % (cam, n, depth, weak[cam] * 1000))
        elif late is None: say("WARN", "lip sync on camera %d could not be measured (%d words, clarity %.1f): watch it" % (cam, n, depth))
        elif abs(late) > 0.07 and not __import__("re").search(r"_take_\d+", os.path.basename(plan.get("take", "_take_0"))):
            # a finished recording from somewhere else: its sync is its maker's. A dozen words is thin evidence to move it on.
            say("WARN", "the lips measure %+.0f ms %s the sound (%d words). This take was not recorded here, so nothing was moved: "
                "watch a word that starts with P or B, and say if it is off" % (late * 1000, "behind" if late > 0 else "ahead of", n))
        else: say("FAIL" if abs(late) > 0.12 else "WARN" if abs(late) > 0.07 else "PASS",
                  "lip sync camera %d: picture %+.0f ms %s the sound (%d words; over 70 ms shows)" % (cam, late * 1000, "behind" if late > 0 else "ahead of", n))
    for l in plan.get("sync", []): say("INFO", "as recorded, " + l)

# ---- picture
say("INFO", "%s  %dx%d, %s long, %s" % (os.path.basename(video), VW, VH, mmss(length), "%d shots" % len(shots) if shots else
    "checked without a plan: a frame every 10 s is looked at; shots, cuts and lip sync are not checked (give --plan <take>_edit.json for those)"))
vertical = VH > VW
if shots:
    lens = [t1 - t0 for t0, t1, _, _ in shots]
    grp = []                                                             # shots carried through a cut count as one for length
    for i in range(len(shots)): grp.append(grp[-1] if i and soft[i] else i)
    run = [sum(l for l, g in zip(lens, grp) if g == grp[i]) for i in range(len(shots))]
    say("INFO", "shots: average %.1f s, shortest %.1f s, longest %.1f s" % (np.mean(lens), min(lens), max(lens)))
    for c_, w_ in zip(plan.get("cuts", []), plan.get("cut_why", [])) if plan else []:
        if w_ == "restart":
            t_ = c_[0] - plan["start"] - sum(min(k[1], c_[0]) - k[0] for k in plan["cuts"] if k[0] < c_[0])
            say("INFO", "a line was started again in the recording: the first try (%.1f s) is cut out at %d:%04.1f. Listen to that join" % (c_[1] - c_[0], t_ // 60, t_ % 60))
    short = [(i, s) for i, s in enumerate(shots) if run[i] < 3.0 and i < len(shots) - 1 and picks[i] is None]   # a pickup is as long as its words
    for i, s in short: bad.add(i)
    Q["short"] = [[s[0], s[1]] for _, s in short]
    # Two shots of the same size on the same camera either side of a cut: the picture barely changes, so the cut shows
    # as a jump (Dec 13: a size a reviewer asked for made close | close at 1:05 and the check said nothing).
    _same = [shots[i][0] for i in range(1, len(shots)) if shots[i][2] == shots[i - 1][2] and shots[i][3] == shots[i - 1][3] and shots[i][0] - shots[i - 1][1] < 0.1
             and picks[i] is None and picks[i - 1] is None and not soft[i]]
    Q["same_size_cuts"] = [round(t_, 2) for t_ in _same]
    say("FAIL" if _same else "PASS", "every cut changes the size of the shot or the camera" if not _same
        else "jump cut: the same size of shot on both sides of the cut at " + ", ".join(mmss(t_) for t_ in _same) + " (one of the two shots needs another size)")
    say("FAIL" if short else "PASS", "no shot under 3 s" if not short else "shots under 3 s at " + ", ".join(mmss(s[0]) for _, s in short))
    brisk = [s for i, s in enumerate(shots) if 3.0 <= run[i] < 4.0 and not soft[i] and s[2] == 1 and i < len(shots) - 1 and picks[i] is None]
    if brisk: say("WARN", "main-camera shots under 4 s (choppy) at " + ", ".join(mmss(s[0]) for s in brisk))
    longs = [s for s in shots if s[1] - s[0] > 30]
    if longs and len(shots) == 1: say("INFO", "one framing for the whole video: the face already fills the recording, so there is no room for a closer shot")
    elif longs: say("WARN", "shots over 30 s at " + ", ".join(mmss(s[0]) for s in longs))
# A shot that missed the look: brighter and flatter than every other shot of its camera (Dec 5: two graded stretches
# one frame apart switched each other off and 19 s went out as recorded; nothing here noticed).
if shots and len(shots) == len(M):
    odd = []
    for cam_ in (1, 2):
        idx = [i for i in range(len(M)) if shots[i][2] == cam_]
        if len(idx) < 3: continue
        mid_ = float(np.median([M[i]["mean"] for i in idx]))
        # A shot's whole picture also changes when he leans in or the shot is wider (more of the bright ceiling), so
        # where the face was measured it must be off too (Dec 13: a lean toward the camera was called ungraded).
        sk_ = [M[i]["skin"] for i in idx if M[i].get("skin") is not None]
        smid_ = float(np.median(sk_)) if len(sk_) >= 3 else None
        odd += [i for i in idx if abs(M[i]["mean"] / max(1e-3, mid_) - 1) > 0.22
                and (smid_ is None or M[i].get("skin") is None or abs(M[i]["skin"] - smid_) > 0.05)]
    for i in odd: bad.add(i)
    say("FAIL" if odd else "PASS", "every shot carries the look (no shot much brighter or darker than its camera's others)" if not odd
        else "shots that look ungraded (brightness far from the camera's other shots) at " + ", ".join(mmss(mids[i]) for i in sorted(odd)[:12]))
missing = [i for i, d in enumerate(M) if not d["face"]]
for i in missing: bad.add(i)
say("FAIL" if len(missing) > max(1, len(M) // 10) else "WARN" if missing else "PASS",
    ("a face in every shot" if shots else "a face in every frame looked at") if not missing else "no face found in the middle of %d shot(s): %s" % (len(missing), ", ".join(mmss(mids[i]) for i in missing[:12])))
seen = [(i, d) for i, d in enumerate(M) if d.get("skin") is not None]
if seen:
    sk = np.array([d["skin"] for _, d in seen])
    dark = [i for i, d in seen if d["skin"] < 0.36]; hot = [i for i, d in seen if d["skin"] > 0.62 or d["top"] > 0.92]
    try: _s00 = (json.load(open(a.source_check, encoding="utf-8")).get("pic") or {}).get("skin") if a.source_check else None
    except (OSError, ValueError): _s00 = None
    if not (_s00 is not None and abs(float(np.median([d["skin"] for _, d in seen])) - _s00) < 0.04):      # as in the recording: not marked red on the sheet
        for i in dark + hot: bad.add(i)
    say("INFO", "face brightness: middle %.2f, from %.2f to %.2f (good is 0.42 to 0.52)" % (np.median(sk), sk.min(), sk.max()))
    # A face as bright as it is in the recording is not the edit's fault: it is said, and left to the owner (a look can lift it).
    try: _s0 = (json.load(open(a.source_check, encoding="utf-8")).get("pic") or {}).get("skin") if a.source_check else None
    except (OSError, ValueError): _s0 = None
    asis = _s0 is not None and abs(float(np.median(sk)) - _s0) < 0.04
    tail_ = " (the same as in the recording: the edit did not change it. A look can)" if asis else ""
    say("INFO" if (dark and asis) else "FAIL" if len(dark) > len(seen) // 10 else "WARN" if dark else "PASS",
        "no dark faces" if not dark else "face on the dark side (under 0.36) at " + ", ".join(mmss(mids[i]) for i in dark[:12]) + tail_)
    say("INFO" if (hot and asis) else "FAIL" if len(hot) > len(seen) // 10 else "WARN" if hot else "PASS",
        "no blown-out faces" if not hot else "face too bright at " + ", ".join(mmss(mids[i]) for i in hot[:12]) + tail_)
    if shots and any(s[2] == 2 for s in shots):
        c1 = [d for i, d in seen if shots[i][2] == 1]; c2 = [d for i, d in seen if shots[i][2] == 2]
        if c1 and c2:
            b1, b2 = np.median([d["skin"] for d in c1]), np.median([d["skin"] for d in c2])
            r1, r2 = np.median([d["rb"] for d in c1]), np.median([d["rb"] for d in c2])
            off = abs(b1 - b2) > 0.07; col = abs(r1 / r2 - 1) > 0.10
            Q["cams"] = {"b1": float(b1), "b2": float(b2), "off": bool(off)}
            say("FAIL" if off else "PASS", "the two cameras' faces match in brightness (%.2f and %.2f)" % (b1, b2) if not off
                else "the two cameras' faces differ in brightness: camera 1 %.2f, camera 2 %.2f" % (b1, b2))
            say("FAIL" if abs(r1 / r2 - 1) > 0.25 else "WARN" if col else "PASS",
                "the two cameras' skin colour %s (red to blue %.2f and %.2f)" % ("matches" if not col else "differs", r1, r2))
            s1, s2 = np.median([d["sharp"] for d in c1]), np.median([d["sharp"] for d in c2])
            soft = min(s1, s2) < 0.75 * max(s1, s2)
            say("FAIL" if min(s1, s2) < 0.6 * max(s1, s2) else "WARN" if soft else "PASS", "face sharpness (eyes and glasses): camera 1 %.1f, camera 2 %.1f%s" % (
                s1, s2, ": one camera's face is out of focus or much softer" if soft else ""))
            k1 = np.median([d["crushed"] for i, d in enumerate(M) if shots[i][2] == 1]); k2_ = np.median([d["crushed"] for i, d in enumerate(M) if shots[i][2] == 2])
            say("FAIL" if max(k1, k2_) > 0.30 else "PASS", "black in the picture: camera 1 %.0f%%, camera 2 %.0f%% (over 30%% on either fails)" % (100 * k1, 100 * k2_))
            Q["black"] = float(max(k1, k2_))
    tight = [i for i, d in seen if d["headroom"] < 0.055]             # the face finder's box stops below the top of his hair
    for i in tight: bad.add(i)
    def _src_cut(i):
        # in the recording itself: the face box of that shot reaches the top of its camera's own picture
        try:
            s_ = plan["shots"][i]; H_ = (plan["cam2"]["size"] if s_.get("cam") == 2 else plan["size"])[1]
            return len(plan["shots"]) == len(shots) and s_["face"][1] - s_["face"][2] / 2 < 0.03 * H_
        except (TypeError, KeyError, IndexError): return False
    src_ = sorted(set(shots[i][2] for i in tight if _src_cut(i))) if shots else []
    if src_: Q["head_cut_in_recording"] = src_
    say("FAIL" if tight else "PASS", "room above the head in every shot" if not tight
        else "the head touches the top of the frame at " + ", ".join(mmss(mids[i]) for i in tight[:12])
        + ("" if not src_ else ": on camera %s the recording itself cuts the head off (the camera pointed too low). No edit can put it back; "
           "tilt that camera up before the next take" % " and ".join(str(c_) for c_ in src_)))
    big = [i for i, d in seen if d["size"] > (0.50 if vertical else 0.66)]
    if big: say("WARN", "the head fills most of the frame at " + ", ".join(mmss(mids[i]) for i in big[:12]))
    # The middle of a shot can be fine while he leans in toward its end. The frames either side of every cut are looked
    # at too (Dec 13: hair off the top of the frame before the cut at 0:37.8; one review saw it, the next did not).
    _edge = []
    for i_ in range(len(pairs)):
        for off_, side_ in ((1, "the last frame before"), (2, "the first frame after")):
            d_ = look_at(len(mids) + 2 * i_ + off_)
            if d_.get("face") and (d_.get("headroom", 1) < 0.055 or d_.get("size", 0) > (0.50 if vertical else 0.66)):
                _edge.append((pairs[i_][0] if off_ == 1 else pairs[i_][1], side_, shots[i_ + (off_ - 1)][3] if shots else ""))
    if _edge:
        Q["head_at_cuts"] = [{"t": round(t_, 2), "frame": s_, "shot_size": z_} for t_, s_, z_ in _edge]
        say("WARN", "he moves within a shot: the head touches the top of the frame or fills it in " + "; ".join(
            "%s the cut at %s (a %s shot)" % (s_, mmss(t_), z_) for t_, s_, z_ in _edge[:8])
            + ". The middle of the shot can still be fine. "
            + ("A new, wider shot from where he starts to move (split_shot) would hold him" if any(z_ != "wide" for _, _, z_ in _edge) else "")
            + (". Where the shot is already wide, he is leaning in to the camera and no framing holds that: it is in the recording" if any(z_ == "wide" for _, _, z_ in _edge) else ""))
# a pickup beside the take: another day's light and seat. Its face against the main camera's shots either side.
for pi_, e0_, e1_ in joins:
    i = next((k_ for k_ in range(len(shots)) if picks[k_] == pi_), None)
    near = [M[k_] for k_ in range(max(0, i - 3), min(len(M), i + 4)) if k_ != i and picks[k_] is None and shots[k_][2] == 1 and M[k_].get("skin") is not None] if i is not None else []
    d = M[i] if i is not None and i < len(M) else {}
    if d.get("skin") is None or not near:
        say("WARN", "pickup %d at %s: its face could not be compared with the take's (no face found)" % (pi_ + 1, mmss(e0_))); bad.add(i); continue
    b0, r0, s0_ = np.median([n_["skin"] for n_ in near]), np.median([n_["rb"] for n_ in near]), np.median([n_["sharp"] for n_ in near])
    db_, dr_, z_ = abs(d["skin"] - b0), abs(d["rb"] / r0 - 1), abs(d["size"] - np.median([n_["size"] for n_ in near]))
    lvl = "FAIL" if db_ > 0.07 or dr_ > 0.25 else "WARN" if db_ > 0.04 or dr_ > 0.10 or d["sharp"] < 0.75 * s0_ else "PASS"
    if lvl != "PASS": bad.add(i)
    say(lvl, "pickup %d at %s, picture against the take around it: face brightness %.2f against %.2f, red to blue %.2f against %.2f, sharpness %.1f against %.1f" % (
        pi_ + 1, mmss(e0_), d["skin"], b0, d["rb"], r0, d["sharp"], s0_))
cr = np.array([d["crushed"] for d in M])
try: _k0 = (json.load(open(a.source_check, encoding="utf-8")).get("pic") or {}).get("crushed") if a.source_check else None
except (OSError, ValueError): _k0 = None
Q["black_all"] = float(np.median(cr))
say("FAIL" if np.median(cr) > 0.35 else "WARN" if np.median(cr) > 0.25 else "PASS",
    "%.0f%% of the picture is pure black with no detail (more than 35%% is too dark)%s" % (100 * np.median(cr),
    "" if _k0 is None or np.median(cr) <= 0.25 else (": the recording itself has %.0f%%, so the look does this. A lighter look, or No look, suits this recording better" % (100 * _k0)
                                                    if np.median(cr) > _k0 + 0.10 else ": the recording itself has %.0f%%, so it was recorded this dark" % (100 * _k0))))
turned = [i for i, (b, f) in enumerate(P) if not b["face"] or not f["face"]]
if shots:
    say("FAIL" if turned else "PASS", "every cut has a face on both sides" if not turned
        else "a cut lands on a turned or hidden face at " + ", ".join(mmss(pairs[i][1]) for i in turned[:12]))
# a pickup that starts or ends in the middle of a word (plan_edit.py found the take's voice not silent there): a piece
# of the old word is left in the sound. The plan only said so on the console and this check passed it (Dec 7).
for pi_, pk_ in enumerate(plan.get("pickups", []) if plan else []):
    for nm_, t_ in pk_.get("in_word", []):
        say("WARN", "pickup %d %s at %.2f s of the take, in the middle of a word: a piece of the old word may be heard there. Listen to that join; to mend it, move that end of the pickup into a pause" % (pi_ + 1, nm_, t_))

# ---- sound
w = wave.open(os.path.join(work, "sound.wav")); xs = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768.0
FS = w.getframerate(); xs = xs.reshape(-1, w.getnchannels()); w.close()
x = xs.mean(axis=1)                    # for pauses and tone; loudness and clipping are measured per channel, as a player does
if len(x) > FS:
    from scipy.signal import lfilter
    import math
    def kweight(v, fs):
        f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
        K = math.tan(math.pi * f0 / fs); Vh = 10 ** (G / 20); Vb = Vh ** 0.4996667741545416; a0 = 1 + K / Q + K * K
        v = lfilter([(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0], [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0], v)
        f0, Q = 38.13547087602444, 0.5003270373238773; K = math.tan(math.pi * f0 / fs); a0 = 1 + K / Q + K * K
        return lfilter([1, -2, 1], [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0], v)
    blk, hop = int(0.4 * FS), int(0.1 * FS); st_ = np.arange(0, len(x) - blk + 1, hop); z = 0
    for c in range(xs.shape[1]):       # BS.1770: the channels' powers add
        yk = kweight(xs[:, c], FS); p2 = np.concatenate([[0.0], np.cumsum(yk * yk)])
        z = z + (p2[st_ + blk] - p2[st_]) / blk
    l = -0.691 + 10 * np.log10(z + 1e-12); z1 = z[l > -70]
    rel = -0.691 + 10 * np.log10(z1.mean()) - 10
    lufs = float(-0.691 + 10 * np.log10(z1[(-0.691 + 10 * np.log10(z1 + 1e-12)) > rel].mean()))
    peak = 20 * np.log10(np.abs(xs).max() + 1e-9); clipped = int((np.abs(xs) > 0.999).sum())
    _x = x[:FS * 300]; _sp = np.abs(np.fft.rfft(_x * np.hanning(len(_x)))) ** 2; _fq = np.fft.rfftfreq(len(_x), 1.0 / FS); _tot = _sp[(_fq >= 100) & (_fq < 8000)].sum() + 1e-20
    BANDS = [(100, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 8000)]
    Q["snd"] = {"lufs": lufs, "peak": float(peak), "bands": [float(10 * np.log10(_sp[(_fq >= lo) & (_fq < hi)].sum() / _tot + 1e-12)) for lo, hi in BANDS]}
    _lvl = os.path.join(os.path.dirname(os.path.abspath(a.video)), "_build", os.path.splitext(os.path.basename(a.video))[0] + "_level.json")
    try: _held = json.load(open(_lvl)) if os.path.exists(_lvl) else None
    except ValueError: _held = None
    if _held and abs(lufs - _held["lufs"]) < 1.0 and lufs < -15:
        say("INFO", "loudness %.1f LUFS, on purpose below the -14 YouTube expects: raising this recording further would press its loud moments down "
                    "and change the tone of the voice. It plays %.0f dB quieter than most videos" % (lufs, -14 - lufs))
    else:
        say("FAIL" if abs(lufs + 14) > 1.0 else "PASS", "loudness %.1f LUFS (should be -14, the level YouTube expects); the loudest moment is %.1f dB below the limit" % (lufs, -peak))
    say("FAIL" if clipped > 20 else "PASS", "the sound never hits the limit (no distortion from loudness)" if clipped <= 20 else "the sound is too loud and distorts: %d samples are at the limit" % clipped)
    seg = [l[i:i + 300] for i in range(0, len(l) - 300, 300)]                # 30 s stretches
    lv = [np.percentile(s, 80) for s in seg if (s > -50).mean() > 0.3]
    if len(lv) > 1:
        say("WARN" if max(lv) - min(lv) > 4 else "PASS", "level across the video stays within %.1f dB" % (max(lv) - min(lv)))
    n10 = FS // 100
    db = 20 * np.log10(np.sqrt((x[:len(x) // n10 * n10].reshape(-1, n10) ** 2).mean(axis=1)) + 1e-7)
    floor, top = np.percentile(db, 5), np.percentile(db, 95)
    on = db > floor + 0.35 * (top - floor)
    quiet, i, voiced = [], 0, np.flatnonzero(on)
    while i < len(on):
        j = i
        while j < len(on) and on[j] == on[i]: j += 1
        if not on[i] and len(voiced) and voiced[0] < i and j < voiced[-1]: quiet.append((i * 0.01, j * 0.01))
        i = j
    longest = max(quiet, key=lambda q: q[1] - q[0]) if quiet else (0, 0)
    dead = [q for q in quiet if q[1] - q[0] > 1.8]
    Q["dead"] = [[float(q[0]), float(q[1])] for q in dead]
    Q["pauses"] = [[float(q[0]), float(q[1])] for q in quiet if q[1] - q[0] >= 0.9]      # a reviewer may order any of these shortened
    # a pause held for effect can run two seconds; past 2.5 s nobody is holding it
    say("FAIL" if longest[1] - longest[0] > 2.5 else "WARN" if dead else "PASS", "no dead air (longest pause %.1f s at %s)" % (longest[1] - longest[0], mmss(longest[0])) if not dead
        else "dead air: %d pause(s) over 1.8 s, the longest %.1f s at %s; also at %s" % (
            len(dead), longest[1] - longest[0], mmss(longest[0]), ", ".join(mmss(q[0]) for q in dead[:8])))
    for pi_, e0_, e1_ in joins:
        # the pickup's voice and room against the 6 s of take either side: speech level, room noise, and a click at each join
        def lv_(t0_, t1_):
            v = db[max(0, int(t0_ * 100)):max(0, int(t1_ * 100))]
            return (float(np.percentile(v, 85)), float(np.percentile(v, 8))) if len(v) >= 20 else (None, None)
        (sa, na), (sb, nb), (sc_, nc) = lv_(e0_ - 6, e0_), lv_(e0_, e1_), lv_(e1_, e1_ + 6)
        if sb is None or (sa is None and sc_ is None):
            say("WARN", "pickup %d at %s: too short to compare its sound with the take's" % (pi_ + 1, mmss(e0_))); continue
        out_s = np.mean([v for v in (sa, sc_) if v is not None]); out_n = np.mean([v for v in (na, nc) if v is not None])
        step, room = sb - out_s, nb - out_n
        Q.setdefault("pick", []).append({"i": pi_, "step": float(step), "room": float(room)})
        clicks = []
        for tj in (e0_, e1_):
            k0_ = int(tj * FS); w_ = x[max(0, k0_ - FS // 100):k0_ + FS // 100]; around = x[max(0, k0_ - FS // 5):k0_ + FS // 5]
            if len(w_) and len(around) and np.abs(np.diff(w_)).max() > 0.25 and np.abs(np.diff(w_)).max() > 6 * (np.abs(np.diff(around)).std() + 1e-6): clicks.append(tj)
        lvl = "FAIL" if abs(step) > 4 or clicks else "WARN" if abs(step) > 2 or abs(room) > 6 else "PASS"
        say(lvl, "pickup %d at %s to %s, sound against the take around it: speech %+.1f dB (over 2 shows), room noise %+.1f dB (over 6 shows)%s" % (
            pi_ + 1, mmss(e0_), mmss(e1_), step, room, "; a click at " + ", ".join(mmss(t) for t in clicks) if clicks else ""))
    lead = voiced[0] * 0.01 if len(voiced) else 0; tail = length - voiced[-1] * 0.01 if len(voiced) else 0
    say("FAIL" if lead > 1.2 or tail > 2.0 else "PASS", "starts %.1f s before the first word, ends %.1f s after the last" % (lead, tail))
    say("INFO", "speech sits %.0f dB above the room noise" % (top - floor))
    mid = x[len(x) // 4:len(x) // 4 + FS * 60]
    if len(mid) > FS * 5:
        sp = np.abs(np.fft.rfft(mid * np.hanning(len(mid)))) ** 2; fq = np.fft.rfftfreq(len(mid), 1 / FS)
        # A microphone that stops at 8 kHz shows as a cliff there: the sound just above it far below the sound just
        # under it. The old measure (the share of all sound above 8 kHz) moved with the editor's own clean-up, which
        # adds a little "air": the same take passed with a voice profile and warned without one (Dec 7).
        dens = lambda f0_, f1_: 10 * np.log10(sp[(fq >= f0_) & (fq < f1_)].sum() / (f1_ - f0_) + 1e-20)
        cliff = dens(6000, 7500) - dens(8500, 11000)
        Q["mic_cliff"] = float(cliff)
        say("WARN" if cliff > 28 else "PASS", "the sound has almost nothing above 8 kHz (%.0f dB drop there): the top of the voice is missing from the recording itself, "
            "so it is a little less crisp. This is a fact about the file, whatever made it; no processing brings that part back" % cliff if cliff > 28
            else "the sound carries the full voice (%.0f dB drop at 8 kHz; over 28 means the top of the voice is missing)" % cliff)

# ---- captions
srt = os.path.join(folder, name + ".srt")
if not os.path.exists(srt) and vertical: srt = os.path.join(folder, name.replace("_9x16", "_16x9") + ".srt")   # the same cues, burned in
if os.path.exists(srt):
    secs = lambda t: (lambda h, m_, s: int(h) * 3600 + int(m_) * 60 + float(s))(*t.strip().replace(",", ".").split(":"))
    cues = []
    for b in re.split(r"\n\s*\n", open(srt, encoding="utf-8").read().strip()):
        ls = b.strip().splitlines()
        if len(ls) >= 3 and "-->" in ls[1]:
            t0, t1 = [secs(v) for v in ls[1].split("-->")]; cues.append((t0, t1, " ".join(ls[2:])))
    # words cut from the sound on request must be gone from the captions too (until Dec 7 they stayed, and this passed)
    asked_ = [c for c, w in zip(plan.get("cuts", []), plan.get("cut_why", [])) if w == "asked"] if plan else []
    wj_ = os.path.join(folder, "_build", os.path.splitext(os.path.basename(plan["take"]))[0], "words.json") if plan else ""
    if asked_ and os.path.exists(wj_):
        ws_ = json.load(open(wj_, encoding="utf-8"))["words"]
        vo_ = lambda w: (w["t0"], max(min(w["t1"], w["t0"] + 0.7), w["t0"] + 0.05))            # the voiced part of a word
        gone_ = [w for w in ws_ if any(min(vo_(w)[1], c1) - max(vo_(w)[0], c0) > 0.5 * (vo_(w)[1] - vo_(w)[0]) for c0, c1 in asked_)]
        extra_ = sum(len(c[2].split()) for c in cues) - (len(ws_) - len(gone_))
        if gone_:
            say("FAIL" if extra_ > 0 else "PASS", "the %d word(s) cut from the sound are out of the captions" % len(gone_) if extra_ <= 0 else
                "the captions show %d word(s) that were cut from the sound (the cut at take %s)" % (extra_, ", ".join("%.1f-%.1f s" % tuple(c) for c in asked_[:6])))
    over = [c for p, c in zip(cues, cues[1:]) if c[0] < p[1] - 0.01]
    brief = [c for c in cues if c[1] - c[0] < 0.5]
    late = [c for c in cues if c[1] > length + 0.5]
    wide = [c for c in cues if max(len(v) for v in c[2].split("\n")) > 90]
    say("FAIL" if over else "PASS", "%d captions, none overlapping" % len(cues) if not over else "captions overlap at " + ", ".join(mmss(c[0]) for c in over[:10]))
    if brief: say("FAIL" if len(brief) > 2 else "WARN", "captions on screen under half a second at " + ", ".join(mmss(c[0]) for c in brief[:10]))
    if late: say("FAIL", "captions timed after the video ends")
    # reading speed: nobody reads 9 words in under a second, and 3 words should not sit for 7
    nw = lambda c: len(c[2].split())
    fast = [c for c in cues if nw(c) >= 4 and nw(c) / max(0.05, c[1] - c[0]) > 5.5]
    slow = [c for c in cues if c[1] - c[0] > 6.5 and nw(c) / (c[1] - c[0]) < 0.8]
    say("FAIL" if fast else "PASS", "every caption can be read in its time" if not fast else
        "captions too fast to read (over 5.5 words a second) at " + ", ".join("%s (%d words in %.1f s)" % (mmss(c[0]), nw(c), c[1] - c[0]) for c in fast[:10]))
    if slow: say("WARN", "captions that sit too long for their words at " + ", ".join(mmss(c[0]) for c in slow[:10]))
    # speech with no caption over it
    try:
        cov = np.zeros(int(length * 100) + 2, bool)
        for c in cues: cov[int(c[0] * 100):int(c[1] * 100) + 1] = True
        vz = np.zeros(len(cov), bool); vz[voiced[voiced < len(cov)]] = True
        bare, i, runs = vz & ~cov, 0, []
        while i < len(bare):
            if bare[i]:
                j = i
                while j < len(bare) and (bare[j] or (j + 30 < len(bare) and bare[j:j + 30].any() and not cov[j:j + 30].any())): j += 1
                if (j - i) >= 150: runs.append((i / 100.0, (j - i) / 100.0))
                i = j
            else: i += 1
        # What is said there? Without the words a reader of this check can only guess (Dec 11: a line said twice was
        # reported as "a caption that starts late", by the check and by every reviewer). Heard on this PC, a few seconds.
        heard_ = {}
        try:
            if runs:
                from math import gcd
                from scipy.signal import resample_poly
                from transformers import pipeline as _pl
                import torch as _t
                _asr = _pl("automatic-speech-recognition", model="openai/whisper-small.en", device=0 if _t.cuda.is_available() else -1)
                g_ = gcd(FS, 16000); _w = lambda s_: re.sub(r"[^a-z0-9' ]", "", s_.lower()).split()
                for t_, d_ in runs[:6]:
                    c0_, c1_ = max(0.0, t_ - 0.3), min(length, t_ + d_ + 0.3)
                    clip_ = resample_poly(x[int(c0_ * FS):int(c1_ * FS)], 16000 // g_, FS // g_).astype(np.float32)
                    txt_ = _asr({"raw": clip_, "sampling_rate": 16000})["text"].strip()
                    hw_ = _w(txt_)
                    if len(hw_) < 2: continue
                    again_ = None; late_ = None
                    for c in cues:                              # the same words in a caption within half a minute
                        cw_ = _w(c[2])
                        if abs(c[0] - t_) < 30 and len(hw_) >= 3 and any(cw_[i_:i_ + 3] == hw_[j_:j_ + 3] for i_ in range(len(cw_) - 2) for j_ in range(len(hw_) - 2)):
                            # A caption right beside this speech that is on screen too briefly for its words is the SAME
                            # words shown at the wrong time, not a second try (Dec 13: said once, reported as said twice).
                            if -1.0 <= t_ - c[1] <= 2.5 and len(cw_) / max(0.05, c[1] - c[0]) > 5.5: late_ = c[0]
                            else: again_ = c[0]
                            break
                    heard_[t_] = (txt_, again_, late_)
        except Exception as e_: print("QA could not listen to the speech with no caption (%s)" % str(e_).splitlines()[0][:120])
        if heard_: Q["heard_with_no_caption"] = [{"t": t_, "heard": h_[0], "same_words_in_caption_at": h_[1], "caption_ends_too_soon_at": h_[2]} for t_, h_ in heard_.items()]
        def _run(t_, d_):
            h_ = heard_.get(t_)
            return "%.1f s at %s" % (d_, mmss(t_)) + ("" if not h_ else ' (heard there: "%s"%s)' % (h_[0][:90],
                "; these are the words of the caption at %s, which leaves the screen too soon: that caption should stay up through this speech" % mmss(h_[2]) if h_[2] is not None
                else "" if h_[1] is None else "; the caption at %s has the same words, so the line is most likely said twice and one try should be cut" % mmss(h_[1])))
        say("FAIL" if runs else "PASS", "no speech without a caption" if not runs else
            "speech with no caption: " + ", ".join(_run(t_, d_) for t_, d_ in runs[:10]))
    except NameError: pass
elif not vertical:
    say("WARN", "no captions file beside the video (%s.srt)" % name)

# ---- the sound as a mastering engineer would judge it (sound_facts.py): tone, S sounds, thumps, sentences, the gaps
try:
    import sound_facts as _sf
    _cues = cues if os.path.exists(srt) else None
    Q["sound"] = _sf.facts(xs.mean(axis=1), FS, _cues)
    _bad = _sf.faults(Q["sound"]); Q["sound_faults"] = [k_ for k_, _ in _bad]
    for _, s_ in _bad: say("WARN", "sound: " + s_)
    if not _bad: say("PASS", "sound: tone, S sounds, sentence levels and the gaps are inside the limits for a spoken voice")
except Exception as e_:
    say("INFO", "the finer sound measurements could not be made (%s)" % str(e_)[:120])

# ---- the picture's own numbers, and the edit against the recording it came from
_med = lambda key: (float(np.median([d[key] for d in M if d.get(key) is not None])) if any(d.get(key) is not None for d in M) else None)
Q["pic"] = {k_: _med(k_) for k_ in ("skin", "rb", "rg", "sharp", "sharp_n", "size", "headroom", "crushed")}
Q["frame"] = [VW, VH]
if a.source_check:
    # An edit must not leave the video worse than it came (Dec 7: a studio video came out blue, cropped and re-equalised,
    # and the check passed it, because it only ever looked at the edit).
    try: S0 = json.load(open(a.source_check, encoding="utf-8"))
    except (OSError, ValueError): S0 = None
    meant = {w_.strip() for w_ in a.intended.split(",") if w_.strip()}
    if not S0: say("WARN", "the edit could not be compared with its source (%s is missing or unreadable)" % a.source_check)
    else:
        p0, p1 = S0.get("pic") or {}, Q["pic"]
        if p0.get("rb") and p1.get("rb"):
            drb, drg, dbr = p1["rb"] / p0["rb"] - 1, p1["rg"] / p0["rg"] - 1, p1["skin"] - p0["skin"]
            big = abs(drb) > 0.08 or abs(drg) > 0.06 or abs(dbr) > 0.07
            how = "%s%s" % ("cooler (bluer)" if drb < -0.08 else "warmer (redder)" if drb > 0.08 else "the same in colour",
                            ", %s" % ("brighter" if dbr > 0 else "darker") if abs(dbr) > 0.07 else "")
            say("PASS" if not big else "INFO" if "look" in meant else "FAIL",
                "against the source, the face is %s: red to blue %.2f (source %.2f), brightness %.2f (source %.2f)%s" % (
                    how, p1["rb"], p0["rb"], p1["skin"], p0["skin"],
                    "" if not big else ": that is the look you picked" if "look" in meant else ": nobody asked for that, so the edit changed the picture"))
        if p0.get("sharp_n") and p1.get("sharp_n"):
            say("WARN" if p1["sharp_n"] < 0.75 * p0["sharp_n"] else "PASS", "against the source, sharpness around the eyes is %.1f (source %.1f, both measured at the same size)%s" % (
                p1["sharp_n"], p0["sharp_n"], ": the edit is softer than the recording" if p1["sharp_n"] < 0.75 * p0["sharp_n"] else ""))
        if p0.get("size") and p1.get("size"):
            grow = p1["size"] / p0["size"]
            say("FAIL" if p1["size"] > 0.72 and grow > 1.5 else "WARN" if grow > 2.2 else "PASS",
                "against the source, the face is %.1f times as large in the frame (it fills %d%% of the height; in the source %d%%)%s" % (
                    grow, round(p1["size"] * 100), round(p0["size"] * 100), ": the edit crops into the head" if p1["size"] > 0.72 and grow > 1.5 else ""))
        b0, b1 = (S0.get("snd") or {}).get("bands"), (Q.get("snd") or {}).get("bands")
        if b0 and b1:
            dif = [y_ - x_ for x_, y_ in zip(b0, b1)]; i_ = int(np.argmax(np.abs(dif))); lo_, hi_ = [(100, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 8000)][i_]
            big = abs(dif[i_]) > 3.0
            say("PASS" if not big else "INFO" if "sound" in meant else "WARN",
                "against the source, the tone of the sound %s" % ("is the same (within %.1f dB in every band)" % abs(dif[i_]) if not big else
                "changed: %+.1f dB between %d and %d Hz%s" % (dif[i_], lo_, hi_, " (the clean-up you asked for)" if "sound" in meant else
                                                              ". Nobody asked for that. Raising a quiet recording to full level can do it: listen")))

# ---- the sheet
TW = 320
def thumb(k, label, red=False):
    im = Image.open(os.path.join(work, "%04d.jpg" % k)).convert("RGB")
    im = im.resize((TW, int(TW * im.size[1] / im.size[0])), Image.LANCZOS); d = ImageDraw.Draw(im)
    f = faces.get(k)
    if f:
        s = TW / (960 if not vertical else 540)
        d.rectangle([f["x"] * s, f["y"] * s, (f["x"] + f["w"]) * s, (f["y"] + f["h"]) * s], outline=(90, 255, 120))
    d.rectangle([0, 0, TW, 13], fill=(0, 0, 0)); d.text((3, 1), label, fill=(255, 230, 80))
    if red: d.rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], outline=(255, 40, 40), width=4)
    return im
tiles = []
for i, d in enumerate(M):
    s = shots[i] if shots else (mids[i], mids[i], 1, "")
    lab = "%s %s %s %.0fs" % (mmss(mids[i]), "PICKUP" if shots and picks[i] is not None else "c%d" % s[2], s[3], s[1] - s[0])
    if d.get("skin") is not None: lab += " face %.2f sh %.1f" % (d["skin"], d["sharp"])
    tiles.append(thumb(i + 1, lab, i in bad))
cols = 5 if not vertical else 8
th = tiles[0].size[1]
rows = -(-len(tiles) // cols)
prow = -(-len(pairs) // (cols // 2 if not vertical else cols // 2)) if pairs else 0
pc = max(1, cols // 2)
sheet = Image.new("RGB", (cols * TW, (rows + prow) * th + (24 if pairs else 0)), (20, 20, 20))
for i, t in enumerate(tiles): sheet.paste(t, ((i % cols) * TW, (i // cols) * th))
if pairs:
    ImageDraw.Draw(sheet).text((6, rows * th + 6), "EVERY CUT: the last frame before | the first frame after", fill=(255, 255, 255))
    for i in range(len(pairs)):
        k = len(mids) + 2 * i + 1; y0 = rows * th + 24 + (i // pc) * th; x0 = (i % pc) * 2 * TW
        sheet.paste(thumb(k, "cut %s  before" % mmss(pairs[i][1]), i in turned), (x0, y0))
        sheet.paste(thumb(k + 1, "after", i in turned), (x0 + TW, y0))
sheet_path = os.path.join(OUT, name + "_QA.jpg")
sheet.save(sheet_path, quality=88)

fails = sum(1 for lv_, _ in results if lv_ == "FAIL"); warns = sum(1 for lv_, _ in results if lv_ == "WARN")
head = "QA %s: %s  (%d fail, %d warn)" % (name, "FAIL" if fails else "PASS", fails, warns)
lines = [head] + ["  %-4s  %s" % r_ for r_ in results] + ["", "This check cannot hear. Listen once before publishing.", "Sheet: " + sheet_path]
open(os.path.join(OUT, name + "_QA.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
Q.update({"fails": fails, "warns": warns, "length": length, "results": [list(r_) for r_ in results]})
json.dump(Q, open(os.path.join(OUT, name + "_QA.json"), "w", encoding="utf-8"), indent=1)
print("\n".join("QA " + ln if not ln.startswith("QA") else ln for ln in lines[:-2]))
if not a.keep:
    for f in glob.glob(os.path.join(work, "*.jpg")) + [os.path.join(work, "sound.wav"), grab]:
        try: os.remove(f)
        except OSError: pass
sys.exit(2 if fails else 0)
