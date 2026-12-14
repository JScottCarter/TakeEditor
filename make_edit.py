"""First-pass edit of a take, start to finish: plan, look, both shapes. Edit Take.bat runs this.

    <tts>\\.venv\\Scripts\\python.exe make_edit.py <take.mp4> [<take.mp4> ...] [--cut 45.6-51.1] [--no-grade]
        [--shapes 16x9,9x16] [--redo]

For each take, into <takes>\\..\\edit\\:
1. plan_edit.py: face track, word timings, trim, subtitles (<take>.srt), shot list (<take>_edit.json)
2. depth_take.py (only if the look blurs the background and the depth is not there yet)
3. grade_take.py with the look picked in the Look window (looks\\_active.txt, or --look office) -> <take>_graded.mp4 (made again when the take or the look is newer)
4. edit_take.py --plan: <take>_16x9.mp4 (subtitles beside it as <take>_16x9.srt, for YouTube) and
   <take>_9x16.mp4 (captions burned in, for Shorts, Reels and TikTok), each with an editable .blend.
To change the shots, edit <take>_edit.json and run this again: steps 1-3 are reused.
"""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def active_look():
    """looks\\_active.txt names the look in use (the Look window sets it); default evening"""
    d = os.path.join(HERE, "looks")
    try: name = open(os.path.join(d, "_active.txt"), encoding="utf-8").read().strip() or "evening"
    except OSError: name = "evening"
    return os.path.join(d, (name if name.endswith(".json") else name + ".json"))
ap = argparse.ArgumentParser()
ap.add_argument("takes", nargs="*")
ap.add_argument("--cut", help="stretches to remove, take seconds: 45.6-51.1[,70.2-71.0] (one take only)")
ap.add_argument("--look", help="a look name or file (default: the one picked in the Look window)")
ap.add_argument("--no-grade", action="store_true", help="cut the take as recorded (no look)")
ap.add_argument("--shapes", default="16x9,9x16")
ap.add_argument("--cam2-tweak", default="Sharpening=15,Clarity=8,Shadows=25,Blacks=-4,Contrast=40", help="look sliders changed for the second camera only (Name=value,...); '' for none")
ap.add_argument("--look-tweak", default="", help="look sliders changed for this edit only, every camera (Name=value,...): the review loop's small corrections. The look file is not changed")
ap.add_argument("--cam2-tweak-add", default="", help="more slider changes for the second camera, on top of --cam2-tweak (the review loop)")
ap.add_argument("--cam2-lift", type=float, default=1.0, help="second camera brighter (over 1) or darker before the look, when the check says the two faces differ in brightness")
ap.add_argument("--pickup", action="append", default=[], help="t0-t1=<file.mp4>[@p0-p1]: replace take seconds t0-t1 with the same words from another "
                "recording (a line read again later). The words are found in it, or give its seconds after @. Repeatable; one take only")
ap.add_argument("--no-pause-cut", default="", help="passed to plan_edit.py (the fix loop)")
ap.add_argument("--late-add", default="", help="passed to plan_edit.py (the fix loop)")
ap.add_argument("--pick-gain", default="", help="passed to edit_take.py (the fix loop)")
ap.add_argument("--join", default="", help="passed to plan_edit.py (the fix loop): take seconds of cuts the shot is carried through")
ap.add_argument("--shot-fix", default="", help="passed to plan_edit.py (the review loop): 123.4=wide,200.1=cam1")
ap.add_argument("--fixes", help="passed to edit_take.py (the review loop): a JSON file of caption and level fixes")
ap.add_argument("--voice", help="a finished voice track to use as it is (fixed in another program from handoff\\<name>_voice_raw.wav); same length as the edit")
ap.add_argument("--plan-only", action="store_true", help="stop after the plan (the fix loop tries a change on paper before rendering it)")
ap.add_argument("--no-watch", action="store_true", help="do not copy the finished videos to the WATCH folder (trial rounds of the fix loop)")
ap.add_argument("--redo", action="store_true", help="make the plan's steps again (face, words)")
ap.add_argument("--out", help="the edit folder (default: <takes>\\..\\edit). A new folder keeps an earlier edit to compare with")
ap.add_argument("--no-tighten", action="store_true", help="leave every pause as recorded")
ap.add_argument("--no-check", action="store_true", help="skip the quality check at the end")
ap.add_argument("--source", choices=["auto", "teleprompter", "outside"], default="auto", help="where the take comes from. teleprompter: recorded here, so the look, the Sound check's settings for your microphone and the lip sync correction apply. outside: a finished recording from somewhere else (a studio, a phone, another program): no look unless --look names one, no microphone settings, lip sync left alone. auto (default): outside when the file name has no _take_NN in it")
ap.add_argument("--force-wide", action="store_true", help="make the wide video from an upright take anyway (it keeps only a strip across the middle)")
ap.add_argument("--deep-clean", action="store_true", help="a noisy room: take the room noise out of the voice with DeepFilterNet (needs deep-filter.exe in ..\\TakeEditor_tools\\deepfilter)")
a = ap.parse_args()
LOOK_GIVEN = bool(a.look)
if a.look and a.look.lower().startswith("style:"):
    # One of the five starting styles, fitted to this take (fit_look.py): its colour balanced, the style put on, the
    # exposure set from the face. Fitted once for a take and kept, so every round of the fix loop uses the same look.
    _st = a.look.split(":", 1)[1].strip().lower()
    if not a.takes or not os.path.isfile(a.takes[0]): sys.exit("Give me a take: make_edit.py <take.mp4>.")
    _tk = os.path.abspath(a.takes[0])                        # several takes at once: all get the look fitted to the first
    _lf = os.path.join(os.environ.get("LOCALAPPDATA", os.path.dirname(_tk)), "Teleprompter", "fitted_looks", os.path.splitext(os.path.basename(_tk))[0], _st.capitalize() + ".json")
    if not os.path.isfile(_lf) or os.path.getmtime(_lf) < os.path.getmtime(_tk):
        print("LOOK fitting the %s style to this take (about a minute)..." % _st, flush=True)
        _r = subprocess.run([sys.executable, os.path.join(HERE, "fit_look.py"), _tk, "--style", _st, "--out", _lf], capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((_r.stdout or "").strip(), flush=True)
        if _r.returncode != 0 or not os.path.isfile(_lf): sys.exit("LOOK the %s style could not be fitted to this take. %s" % (_st, ((_r.stderr or "") + (_r.stdout or "")).strip()[-600:]))
    a.look = _lf
if not a.look: a.look = active_look()
elif not os.path.isfile(a.look): a.look = os.path.join(HERE, "looks", a.look + ("" if a.look.endswith(".json") else ".json"))
lookname = os.path.splitext(os.path.basename(a.look))[0]

# ---- what was asked for is checked before any work starts: a wrong word ends in one sentence, not minutes later
import re
VIDEO = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm")
if not a.takes: sys.exit("Give me a take: make_edit.py <take.mp4>. For the options, add --help.")
for t_ in a.takes:
    if not os.path.isfile(t_): sys.exit("I cannot find that take: %s. Drag the take's .mp4 onto Edit Take.bat." % os.path.abspath(t_))
    if not t_.lower().endswith(VIDEO): sys.exit("This file is not a video I can read: %s. A take is an .mp4 from the takes folder." % os.path.basename(t_))
for s_ in a.shapes.split(","):
    if s_ not in ("16x9", "9x16"): sys.exit('--shapes: "%s" is not a shape I can make. Use 16x9 (wide), 9x16 (tall), or both: --shapes 16x9,9x16.' % s_)
for part in (a.cut.split(",") if a.cut else []):
    m_ = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", part)
    if not m_ or float(m_.group(1)) >= float(m_.group(2)):
        sys.exit('--cut: "%s" is not a stretch of the take. Give seconds from-to, for example --cut 45.6-51.1 (several: 45.6-51.1,70.2-71.0).' % part.strip())
if len(a.takes) > 1 and (a.cut or a.pickup):
    sys.exit("--cut and --pickup belong to one take: its seconds mean nothing in another. Run one take at a time with them.")
# A take the Teleprompter did not record is a finished recording from somewhere else. Nothing is known about its room,
# camera or microphone, so nothing made for this PC's camera and microphone is put on it (Dec 7: a studio video got the
# webcam's look, the headset's EQ and a lip sync shift, and came out worse than it went in).
OUTSIDE = a.source == "outside" or (a.source == "auto" and all(not re.search(r"_take_\d+", os.path.basename(t_)) for t_ in a.takes))
if OUTSIDE:
    print("SOURCE not recorded with the Teleprompter (no _take_NN in the name): treated as a finished recording from somewhere else.", flush=True)
    print("SOURCE   your microphone's Sound check settings are not applied, and the lip sync is left as it is.", flush=True)
    if not LOOK_GIVEN and not a.no_grade:
        a.no_grade = True; print("SOURCE   no look is applied: the picture stays as it came. Pick a look by name to add one.", flush=True)
if not a.no_grade:
    if not os.path.isfile(a.look):
        try: names = sorted(os.path.splitext(f)[0] for f in os.listdir(os.path.join(HERE, "looks")) if f.endswith(".json"))
        except OSError: names = []
        sys.exit('There is no look named "%s". The looks are: %s. Give one with --look <name>, pick one in the Look window, or use --no-grade for no look.' % (lookname, ", ".join(names) or "(none found)"))
    try:
        if not isinstance(json.load(open(a.look, encoding="utf-8")), dict): raise ValueError("it is not a list of sliders")
    except ValueError as e:
        sys.exit('The look file %s cannot be read (%s). Save the look again from the Look window, or pick another with --look <name>.' % (a.look, e))

blender = next((c for c in (os.environ.get("TELEPROMPTER_BLENDER", ""),
                            os.path.join(HERE, "..", "Blender", "blender-5.2.3", "blender.exe")) if c and os.path.exists(c)), None)
if not blender:
    sys.exit("Blender was not found. It should be in the Blender folder beside the TakeEditor folder (or set TELEPROMPTER_BLENDER to blender.exe).")
blender = os.path.abspath(blender)
fast = os.path.abspath(os.path.join(HERE, "..", "Blender", "tools", "run_fast.ps1"))
tts = next((c for c in (os.environ.get("TELEPROMPTER_TTS", ""), os.path.join(HERE, "tts"), os.path.join(HERE, "..", "tts"),
                        os.path.join(HERE, "..", "Blender", "tts")) if c and os.path.exists(os.path.join(c, "hf-cache"))), None)
env = dict(os.environ, HF_HUB_OFFLINE="1")
if tts: env["HF_HOME"] = os.path.abspath(os.path.join(tts, "hf-cache"))


def blend(*args):
    cmd = [blender, "-b", "--factory-startup", "-P"] + list(args)
    if os.path.exists(fast):
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", fast] + cmd
    return cmd


WARNED = []                              # every "warning:" line a step printed, said again at the end where it is seen
LOG = None                               # <edit>\_build\<take>_log.txt: everything every step printed, so a failure can be read afterwards


def log(text):
    if LOG:
        with open(LOG, "a", encoding="utf-8", errors="replace") as f: f.write(text + "\n")


def run(cmd, show=("PLAN", "  ", "EDIT shot", "EDIT wrote", "EDIT frames", "EDIT sound", "GRADE", "DEPTH", "FOCUS", "QA"), ok_codes=(0,)):
    """run a step, echo its own report lines, keep all of it in the log, stop on failure"""
    log("\n---- %s  %s" % (time.strftime("%H:%M:%S"), " ".join('"%s"' % c if " " in c else c for c in cmd)))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True,
                         encoding="utf-8", errors="replace")
    tail = []
    for line in p.stdout:
        tail = (tail + [line.rstrip()])[-25:]
        if " warning: " in line and line.rstrip() not in WARNED: WARNED.append(line.rstrip())
        if not any(k in line for k in ("append frame", "Append frame", "Fra:", "Saved:", " Time:", "| Rendering", "| Finished")): log(line.rstrip())
        if line.startswith(show) or " not applied" in line:
            print(line.rstrip(), flush=True)
    code = p.wait()
    if code not in ok_codes:
        log("STEP FAILED (exit %d)" % code)
        # the plain sentence goes last: the Teleprompter's window shows the last line
        step = next((os.path.basename(c)[:-3] for c in cmd if c.endswith(".py")), os.path.basename(cmd[0]))
        said = [l.strip() for l in tail if l.strip()]
        crashed = any(l.startswith("Traceback") for l in said)       # a program fault: its last "...Error:" line is the reason
        own = ([l for l in said if "Error" in l] if crashed else []) or \
            [l for l in said if l.startswith(("PLAN ", "EDIT ", "QA ", "GRADE ", "DEPTH ", "FOCUS ", "PREP "))] or said or ["it gave no reason"]
        sys.exit("\n".join(tail) + "\nThe edit stopped at the step '%s'. What went wrong: %s. Details: %s" % (step, re.sub(r"^(PLAN|EDIT|QA|GRADE|DEPTH|FOCUS|PREP) ", "", own[-1])[:300].rstrip("."), LOG))
    return code


def graded(picture, stamp, make):
    """Reuse a graded picture only if it was made from the same take, look, focus and stretches (its .json says)."""
    side = picture + ".json"

    def spans(v): return [[float(x) for x in p.split("-")] for p in v.split(",") if "-" in p]
    try:
        old = json.load(open(side, encoding="utf-8"))
        # the same take, look and settings, and every stretch wanted now lies inside one graded then
        same = os.path.exists(picture) and {k: v for k, v in old.items() if k != "only"} == {k: v for k, v in stamp.items() if k != "only"} and             all(any(o0 <= n0 + 0.05 and n1 - 0.05 <= o1 for o0, o1 in spans(old.get("only", ""))) for n0, n1 in spans(stamp["only"]))
    except (OSError, ValueError, KeyError): same = False
    if same:
        print("GRADE reusing", picture, flush=True); return
    make()
    json.dump(stamp, open(side, "w", encoding="utf-8"))


def used(pl, cam, shift=0.0, pad=0.75):
    """the stretches of a camera's file the edit shows, as grade_take's --only (seconds in that file)"""
    spans = []
    for s in pl["shots"]:
        if (s.get("cam", 1) == 2) != (cam == 2) or "pick" in s: continue
        t0, t1 = max(0.0, s["t0"] - shift - pad), s["t1"] - shift + pad
        if spans and t0 <= spans[-1][1]: spans[-1][1] = t1
        else: spans.append([t0, t1])
    return ",".join("%.2f-%.2f" % tuple(s) for s in spans)


look = json.load(open(a.look, encoding="utf-8")) if os.path.isfile(a.look) and not a.no_grade else {}


def tweaks(*parts):
    """Name=value lists joined; a later one wins on the same slider"""
    d = {}
    for p in parts:
        for kv in (p or "").split(","):
            if "=" in kv: d[kv.split("=")[0].strip()] = kv.split("=")[1].strip()
    return ",".join("%s=%s" % kv for kv in d.items())


a.cam2_tweak = tweaks(a.look_tweak, a.cam2_tweak, a.cam2_tweak_add) if (a.look_tweak or a.cam2_tweak_add) else a.cam2_tweak
# depth frames live outside OneDrive (a 12-minute take is 22,000 of them); TELEPROMPTER_DEPTH moves them (tests)
DEPTH = os.environ.get("TELEPROMPTER_DEPTH") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Teleprompter", "depth")
for take in a.takes:
    t_start = time.time()
    take = os.path.abspath(take)
    base = os.path.splitext(os.path.basename(take))[0]
    edit = os.path.abspath(a.out) if a.out else os.path.join(os.path.dirname(os.path.dirname(take)), "edit")
    work = os.path.join(edit, "_build", base)
    os.makedirs(work, exist_ok=True)
    LOG = os.path.join(edit, "_build", base + "_log.txt")
    log("\n\n======== %s  %s  look %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), take, a.look))
    print("\n==== %s" % base, flush=True)

    # First: what is this recording like as it came? The same check the finished video gets, run on the source. It says
    # what needs correcting, and the edit is then held against it (qa_edit.py --source-check): nothing may come out worse.
    src_dir = os.path.join(work, "source"); src_q = os.path.join(src_dir, base + "_QA.json")
    if not a.no_check and not a.plan_only:
        if not (os.path.exists(src_q) and os.path.getmtime(src_q) >= os.path.getmtime(take)):
            print("EVALUATE looking at the recording as it came (about a minute)...", flush=True)
            subprocess.run([sys.executable, os.path.join(HERE, "qa_edit.py"), take, "--out-dir", src_dir], capture_output=True, text=True, env=env)
        try:
            for lv_, tx_ in json.load(open(src_q, encoding="utf-8"))["results"]:
                if "checked without a plan" in tx_ or "captions" in tx_ or "caption" in tx_: continue
                print("EVALUATE %-4s %s" % ({"FAIL": "FIX", "WARN": "NOTE", "PASS": "good", "INFO": ""}.get(lv_, lv_), tx_), flush=True)
        except (OSError, ValueError, KeyError): print("EVALUATE the recording could not be evaluated, so the edit will not be compared with it", flush=True)
    cmd = [sys.executable, os.path.join(HERE, "plan_edit.py"), "--take", take, "--out", edit]
    # A correction chosen from the evaluation: a face that already fills the recording leaves no room to go closer
    # (Dec 8: the studio video's "medium" shot put the hair on the top edge and softened the eyes, 3.9 to 3.2).
    try: face_ = float((json.load(open(src_q, encoding="utf-8")).get("pic") or {}).get("size") or 0)
    except (OSError, ValueError, TypeError): face_ = 0.0
    if face_ > 0.42:
        cmd += ["--max-size", "wide"]
        print("EVALUATE FIX  the face already fills %.0f%% of the picture's height, so no closer shots are made: the whole video keeps the recording's framing" % (100 * face_), flush=True)
    WARNED.clear()
    if a.cut and len(a.takes) == 1: cmd += ["--cut", a.cut]
    if a.redo: cmd += ["--redo"]
    if a.no_tighten: cmd += ["--no-tighten"]
    if a.no_pause_cut: cmd += ["--no-pause-cut=" + a.no_pause_cut]
    if a.late_add: cmd += ["--late-add=" + a.late_add]
    if a.shot_fix: cmd += ["--shot-fix=" + a.shot_fix]
    if a.join: cmd += ["--join=" + a.join]
    if OUTSIDE: cmd += ["--no-sync"]
    if len(a.takes) == 1:
        for p_ in a.pickup: cmd += ["--pickup", p_]
    run(cmd)
    plan = os.path.join(edit, base + "_edit.json")
    pl = json.load(open(plan, encoding="utf-8"))
    if a.plan_only: continue
    shapes_ = a.shapes.split(","); size_ = pl.get("size") or [0, 0]
    if size_[1] > size_[0] * 1.15 and "16x9" in shapes_ and not a.force_wide:
        # an upright picture in a wide frame keeps a strip across the face and loses the rest (seen Dec 7: forehead and chin cut off)
        shapes_ = [s_ for s_ in shapes_ if s_ != "16x9"] or ["9x16"]
        print("SHAPE this take is upright (%d x %d). A wide video would keep only a strip across the middle and cut off the head, so the wide one is not made; the tall one is." % tuple(size_), flush=True)
    blur = look.get("Background Blur", 0) > 0
    minutes = lambda secs: "about %d min" % max(1, round(secs / 60.0))     # callers pass render seconds (about 14 frames a second here)

    def focus_for(face_json, depth_dir, out_json):
        """the focus follows his face (focus_track.py); None if it cannot be worked out"""
        if not (blur and os.path.isdir(depth_dir) and os.path.exists(face_json)): return None
        head = os.path.normpath(depth_dir) + "_head"
        newer = lambda p, q: os.path.exists(p) and os.path.exists(q) and os.path.getmtime(p) >= os.path.getmtime(q)
        if newer(out_json, face_json) and os.path.isdir(head) and len(os.listdir(head)) >= len(os.listdir(depth_dir)) and                 json.load(open(out_json)).get("head") == head:
            return out_json
        code = run([sys.executable, os.path.join(HERE, "focus_track.py"), "--face", face_json, "--depth", depth_dir, "--out", out_json,
                    "--head", head], ok_codes=(0, 1))
        return out_json if code == 0 else None

    picture = None
    if not a.no_grade:
        depth = os.path.join(DEPTH, base + "_depth")
        if blur and not os.path.isdir(depth):
            print("DEPTH finding depth for the background blur (about as long as the take itself)...", flush=True)
            run([sys.executable, os.path.join(HERE, "depth_take.py"), "--take", take, "--out", DEPTH])
        picture = os.path.join(edit, base + "_graded_" + lookname + ".mp4")
        only = used(pl, 1, -pl.get("picture_late", 0.0))          # a late picture: the frames shown come later in the file
        stamp = {"take": [take, os.path.getmtime(take)], "look": {k: v for k, v in look.items() if not k.startswith("Vignette")}, "only": only, "focus": bool(blur), "v": 4}
        if a.look_tweak: stamp["tweak"] = a.look_tweak

        def make():
            fj = focus_for(os.path.join(work, "face.json"), depth, os.path.join(work, "focus.json"))
            secs = sum(float(p.split("-")[1]) - float(p.split("-")[0]) for p in only.split(","))
            print("GRADE applying the look '%s' to the %d s of the take the edit uses (%s)..." % (lookname, secs, minutes(secs * 30 / 14)), flush=True)
            cmd = [os.path.join(HERE, "grade_take.py"), "--", "--take", take, "--look", a.look, "--out", edit, "--only", only, "--depth", depth + "_head" if fj else depth]
            if fj: cmd += ["--focus", fj]
            if a.look_tweak: cmd += ["--tweak", a.look_tweak]
            run(blend(*cmd))
            os.replace(os.path.join(edit, base + "_graded.mp4"), picture)
        graded(picture, stamp, make)

    # the second camera gets the same look, if the plan cuts to it: matched to the main camera first, its own focus
    picture2 = None
    if picture and pl.get("cam2") and any(s.get("cam") == 2 for s in pl["shots"]):
        c2 = pl["cam2"]["file"]; b2 = os.path.join(work, "cam2")
        os.makedirs(b2, exist_ok=True)
        picture2 = os.path.join(edit, base + "_cam2_graded_" + lookname + ".mp4")
        d2 = os.path.join(DEPTH, "cam2")
        only2 = used(pl, 2, pl["cam2"]["lag"] - pl["cam2"].get("picture_late", 0.0))
        gain = [round(v * a.cam2_lift, 3) for v in pl["cam2"].get("gain", [1, 1, 1])]
        stamp2 = {"take": [c2, os.path.getmtime(c2)], "look": {k: v for k, v in look.items() if not k.startswith("Vignette")}, "only": only2, "focus": False, "gain": gain, "sat": pl["cam2"].get("sat"), "tweak": a.cam2_tweak, "v": 4}

        def make2():
            # no background blur on the second camera: it is a side angle with a plain wall behind him, the blur gained
            # nothing there and its edge ate his hair, ear and hands (review, Dec 5)
            secs = sum(float(p.split("-")[1]) - float(p.split("-")[0]) for p in only2.split(","))
            print("GRADE applying the look '%s' to the second camera's %d s (%s)..." % (lookname, secs, minutes(secs * 30 / 45)), flush=True)
            cmd = [os.path.join(HERE, "grade_take.py"), "--", "--take", c2, "--look", a.look, "--out", b2, "--no-blur",
                   "--only", only2, "--gain", ",".join("%g" % v for v in gain)]
            if pl["cam2"].get("sat"): cmd += ["--sat", "%g" % pl["cam2"]["sat"]]
            if a.cam2_tweak: cmd += ["--tweak", a.cam2_tweak]
            run(blend(*cmd))
            os.replace(os.path.join(b2, base + "_graded.mp4"), picture2)
        graded(picture2, stamp2, make2)

    # pickups get the same look as the main camera, each from its own file (its own depth and focus)
    pick_pics = []
    for n_, pk in enumerate(pl.get("pickups", []) if picture else []):
        pf = pk["file"]; pb = os.path.splitext(os.path.basename(pf))[0]; wkp = os.path.join(work, "pick_" + pb)
        depth_p = os.path.join(DEPTH, pb + "_depth")
        if blur and not os.path.isdir(depth_p):
            print("DEPTH finding depth for the pickup's background blur...", flush=True)
            run([sys.executable, os.path.join(HERE, "depth_take.py"), "--take", pf, "--out", DEPTH])
        pic = os.path.join(edit, "%s_pickup%d_graded_%s.mp4" % (base, n_ + 1, lookname))
        late = pk.get("picture_late", 0.0)
        only_p = "%.2f-%.2f" % (max(0.0, pk["p0"] + late - 0.75), pk["p1"] + late + 0.75)
        stamp_p = {"take": [pf, os.path.getmtime(pf)], "look": {k: v for k, v in look.items() if not k.startswith("Vignette")}, "only": only_p, "focus": bool(blur), "v": 4}
        if a.look_tweak: stamp_p["tweak"] = a.look_tweak

        def make_p(pf=pf, pb=pb, wkp=wkp, depth_p=depth_p, pic=pic, only_p=only_p):
            fj = focus_for(os.path.join(wkp, "face.json"), depth_p, os.path.join(wkp, "focus.json"))
            print("GRADE applying the look '%s' to the pickup %s..." % (lookname, only_p), flush=True)
            cmd = [os.path.join(HERE, "grade_take.py"), "--", "--take", pf, "--look", a.look, "--out", wkp, "--only", only_p, "--depth", depth_p + "_head" if fj else depth_p]
            if fj: cmd += ["--focus", fj]
            if a.look_tweak: cmd += ["--tweak", a.look_tweak]
            run(blend(*cmd))
            os.replace(os.path.join(wkp, pb + "_graded.mp4"), pic)
        graded(pic, stamp_p, make_p)
        pick_pics.append(pic)

    made = []
    for shape in shapes_:
        print("EDIT %s..." % shape, flush=True)
        cmd = [os.path.join(HERE, "edit_take.py"), "--", "--take", take, "--plan", plan, "--shape", shape, "--out", edit]
        if picture: cmd += ["--picture", picture]
        if picture2: cmd += ["--picture2", picture2]
        for p_ in pick_pics: cmd += ["--pick-picture", p_]
        if a.pick_gain: cmd += ["--pick-gain=" + a.pick_gain]
        if a.fixes: cmd += ["--fixes", os.path.abspath(a.fixes)]
        if a.voice: cmd += ["--voice", os.path.abspath(a.voice)]
        if picture and look.get("Vignette", 0):   # the grade leaves the vignette out: it belongs on the framed shot
            cmd += ["--vignette=%g,%g" % (look["Vignette"], look.get("Vignette Feather", 50))]
        if shape == "9x16": cmd += ["--burn"]
        # No look means the picture as it came: without this edit_take.py lifts the mid-tones by 1.15 (a help for a dim
        # webcam once, and the reason a studio video came out brighter and less warm than its source, Dec 7).
        if a.no_grade: cmd += ["--gamma", "1.0"]
        if OUTSIDE: cmd += ["--max-squash", "3"]           # a finished recording keeps its dynamics
        # the Sound check's settings for this mic and room (EQ, compression, air), saved beside the takes
        if a.deep_clean: cmd += ["--deep-clean"]        # a noisy room: DeepFilterNet first, then the usual clean-up
        elif not OUTSIDE and os.path.exists(os.path.join(os.path.dirname(take), "voice_profile.json")): cmd += ["--clean"]
        run(blend(*cmd))
        made.append(os.path.join(edit, base + "_" + shape + ".mp4"))
    if not a.no_check:
        for mp4 in made:
            print("QA checking %s..." % os.path.basename(mp4), flush=True)
            meant_ = ",".join(([] if a.no_grade else ["look"]) + (["sound"] if (a.deep_clean or a.voice or (a.fixes and json.load(open(a.fixes, encoding="utf-8")).get("polish")) or (not OUTSIDE and os.path.exists(os.path.join(os.path.dirname(take), "voice_profile.json")))) else []))
            code = run([sys.executable, os.path.join(HERE, "qa_edit.py"), mp4, "--plan", plan] + (["--source-check", src_q, "--intended=" + meant_] if os.path.exists(src_q) else []), ok_codes=(0, 2))
            print("QA %s: %s (read %s)" % (os.path.basename(mp4), "PASS" if code == 0 else "FAIL", os.path.splitext(mp4)[0] + "_QA.txt"), flush=True)
    # The videos to watch, alone in one folder with names that say which is which. The edit folder is full of working
    # files with long names that OneDrive's phone app cuts off in the middle (the owner, Dec 6: "extremely difficult to know
    # which video to watch").
    for w_ in WARNED: print("CHECK THIS before you publish: " + re.sub(r"^[A-Z]+ warning: ", "", w_), flush=True)
    if a.no_watch:
        print("DONE %s in %.0f s  (log: %s)" % (base, time.time() - t_start, LOG), flush=True); continue
    import shutil
    watch = os.path.join(os.path.dirname(os.path.abspath(edit)), "WATCH"); os.makedirs(watch, exist_ok=True)
    ver = os.path.basename(os.path.abspath(edit)); ver = ver[5:] if ver.startswith("edit_") else "latest"
    for mp4 in made:
        kind = "TALL (phone)" if mp4.endswith("_9x16.mp4") else "WIDE (YouTube)"
        try:
            shutil.copy2(mp4, os.path.join(watch, "%s %s - %s.mp4" % (ver, kind, base)))
            srt_ = mp4[:-4] + ".srt"
            if os.path.exists(srt_): shutil.copy2(srt_, os.path.join(watch, "%s %s - %s.srt" % (ver, kind, base)))
        except OSError as e: print("WATCH copy failed: %s" % e, flush=True)
    print("WATCH the videos to watch are in %s" % watch, flush=True)
    print("DONE %s in %.0f s  (log: %s)" % (base, time.time() - t_start, LOG), flush=True)
