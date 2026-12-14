"""The fix loop: build an edit, read the quality check, apply the fixes a computer can make, build again.

    <tts>\\.venv\\Scripts\\python.exe agent_edit.py <take.mp4> [--out <folder base>] [--from <an existing edit folder>]
        [--rounds 3] [--shapes 16x9,9x16] [-- <anything make_edit.py takes: --look, --cut, --pickup, --cam2-lift ...>]

No AI is used here: everything is measured on this PC (qa_edit.py's numbers, <video>_QA.json).
Each round is its own folder, <base>_r0, <base>_r1, ...: an earlier round is never changed (graded pictures are
copied into the next round, the other working pictures are shared and checked after every build). If <base>_r0 is
there from an earlier run, this run uses <base>_2, <base>_3 ... A round is kept only if the
check is strictly better than the round before (fewer FAIL, then fewer WARN); otherwise it is renamed ..._dropped.
A dropped round that held several fixes is tried again in halves, so one bad fix does not take the others (or your
yes answers) with it; a fix dropped on its own is not tried again. The kept round gets every shape and is copied to <project>\\WATCH with a REVIEW
file: what was fixed, what was tried and dropped, what is left for a person.

Fixes it makes (never a spoken word: cuts go inside silence only):
  the two cameras' faces differ in brightness   -> the second camera lifted or lowered to the main one
  lip sync still over 70 ms in the finished video -> that camera's picture moved by what was measured
  dead air (a pause over 1.8 s)                 -> the silence trimmed to 0.65 s. Where the cut would leave a shot under
                                                   3 s, the shot is carried through the cut instead: same camera and
                                                   framing, a 5 frame dissolve, no change of size (plan_edit --join)
  a shot under 3 s                              -> the pause cut beside it given back
  a pickup over 2 dB louder or softer than the take -> its level moved by that step
A change to the cuts is tried on paper first (the plan only, seconds): one that would make a new shot under 3 s is
dropped without rendering.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
extra = argv[argv.index("--") + 1:] if "--" in argv else []
argv = argv[:argv.index("--")] if "--" in argv else argv
if len([v for v in argv if v.lower().endswith((".mp4", ".mov", ".mkv", ".wav"))]) > 1:
    sys.exit("AGENT one take at a time here. Drag a single take, or use Edit Take.bat for several. Nothing was done.")
ap = argparse.ArgumentParser()
ap.add_argument("take")
ap.add_argument("--out", help="folder base; rounds are <base>_r0, _r1 ... (default: <project>\\edit_auto)")
ap.add_argument("--from", dest="start", help="an edit folder already built with the same settings: used as round 0, not changed except for its check files")
ap.add_argument("--rounds", type=int, default=3)
ap.add_argument("--shapes", default="16x9,9x16")
ap.add_argument("--review", help="a review round folder (<edit>\\review\\round_1, after review_run.py): the experts' fixes the editor can make are applied to "
                                  "that edit (give it as --from). Nothing that changes words is applied")
ap.add_argument("--ai-default", help="the provider to use when neither --ai nor editor_settings.json names one (the with-review .bat)")
ap.add_argument("--ask", action="store_true", help="when the experts ask for something that changes the words, open the yes/no window and apply what you tick")
ap.add_argument("--ai-command", help="for --ai command: see review_run.py --command")
ap.add_argument("--ai", choices=["off", "claude_code", "anthropic_api", "openai_api", "command"], help="when the local fixes are done, send the kept edit to the expert reviewers with this "
                "provider (review_run.py) and apply the fixes they ask for that change no words. Default: off, or \"ai\" in editor_settings.json")
ap.add_argument("--ai-model"); ap.add_argument("--ai-url"); ap.add_argument("--ai-tier", choices=["text", "pictures"]); ap.add_argument("--ai-experts")
ap.add_argument("--ai-rounds", type=int, help="1: one review. 2: after its fixes, the gate alone looks again at what changed (default 1)")
ap.add_argument("--token-budget", type=int)
ap.add_argument("--yes", action="store_true", help="do not ask before sending to the AI (for a run nobody is watching: you have already decided)")
a = ap.parse_args(argv)
AIS = ["off", "claude_code", "anthropic_api", "openai_api", "command"]
SET = {}
for sp_ in (os.path.join(HERE, "editor_settings.json"), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(a.take))), "editor_settings.json")):
    if not os.path.exists(sp_): continue
    try: SET.update(json.load(open(sp_, encoding="utf-8-sig")))                           # the project's file wins over the editor's
    except (ValueError, TypeError) as e_: sys.exit("AGENT the settings file %s cannot be read (%s). Fix it or move it away. Nothing was done." % (sp_, e_))
if SET.get("ai", "off") not in AIS:
    sys.exit("AGENT \"ai\" in editor_settings.json is \"%s\", which is not one of: %s. Nothing was done and nothing was sent." % (SET.get("ai"), ", ".join(AIS)))
if isinstance(SET.get("ai_experts"), list): SET["ai_experts"] = ",".join(str(e_) for e_ in SET["ai_experts"])
for k_ in ("rounds", "ai_rounds", "token_budget"):
    if k_ in SET and not str(SET[k_]).lstrip("-").isdigit(): sys.exit("AGENT \"%s\" in editor_settings.json must be a whole number, not %r. Nothing was done." % (k_, SET[k_]))
for k_, d_ in (("ai", "off"), ("ai_model", None), ("ai_url", None), ("ai_command", None), ("ai_tier", "pictures"), ("ai_experts", None), ("ai_rounds", 1), ("token_budget", 200000)):
    if getattr(a, k_) is None: setattr(a, k_, SET.get(k_, d_))
if "rounds" in SET and "--rounds" not in argv: a.rounds = int(SET["rounds"])
if a.ai == "off" and a.ai_default and "ai" not in SET and "--ai" not in argv: a.ai = a.ai_default
# Nothing goes to an AI without a yes. Asked once, here, before any work, so the run can then be left alone.
# (Until Dec 7 a copied example settings file was enough to send, with no question.)
if a.ai != "off" and not a.yes:
    who_ = {"claude_code": "Claude Code, signed in as you", "anthropic_api": "the Claude API (your key)", "openai_api": a.ai_url or "the OpenAI API (your key)",
            "command": "the program named as ai_command (where it sends it is up to that program)"}[a.ai]
    print("AGENT this run would use your AI. After the edit is built and checked on this PC, it would send:")
    print("AGENT   to:        %s" % who_)
    print("AGENT   what:      the captions and the measurements%s. No video or sound file." % (
          ", and small still frames of the video (and up to 6 full-size frames for each picture reviewer that cannot judge from the small ones)" if a.ai_tier == "pictures" else ""))
    print("AGENT   how much:  at most %d tokens of reading a review%s (your AI plan or bill counts these)" % (int(a.token_budget), ", and a second smaller look" if int(a.ai_rounds) > 1 else ""))
    try:
        if os.environ.get("TAKEEDITOR_WINDOW"):          # the Take Editor window asks with a Yes / No box and answers on this program's input
            print("AGENT ASK send it when the time comes?", flush=True); ans_ = sys.stdin.readline().strip().lower()
        else: ans_ = input("AGENT send it when the time comes? Type y and Enter for yes, or n and Enter to go on with no AI: ").strip().lower()
    except EOFError: ans_ = ""
    if ans_ != "y":
        a.ai = "off"; print("AGENT no AI will be used in this run: nothing leaves this PC.", flush=True)
take = os.path.abspath(a.take)
base = os.path.splitext(os.path.basename(take))[0]
project = os.path.dirname(os.path.dirname(take))
out = os.path.abspath(a.out or os.path.join(project, "edit_auto"))
shapes = a.shapes.split(",")
try:
    import render_common as _rc
    _sz = _rc.video_size(a.take) if "--force-wide" not in extra else None
except Exception: _sz = None
if _sz and _sz[1] > _sz[0] * 1.15 and "16x9" in shapes:        # make_edit.py makes no wide video from an upright take
    shapes = [s_ for s_ in shapes if s_ != "16x9"] or ["9x16"]
    print("AGENT this take is upright (%d x %d), so there is no wide video: the tall one is made, checked and fixed." % _sz, flush=True)
first = shapes[0]
if not os.path.isfile(take): sys.exit("AGENT there is no take at %s. Nothing was done." % take)
if a.rounds < 0: sys.exit("AGENT --rounds must be 0 or more. Nothing was done.")
if a.start and not os.path.isdir(a.start): sys.exit("AGENT --from must be an edit folder that is there; %s is not. Nothing was done." % a.start)


def taken(o):
    """round folders an earlier run left under this name (the edit this run starts from does not count)"""
    me = os.path.normcase(os.path.abspath(a.start)) if a.start else None
    return [p for p in glob.glob(glob.escape(o) + "_r*") if re.match(r"_r\d+(_dropped)?$", p[len(o):]) and os.path.normcase(p) != me]


if taken(out):                                       # a second run on the same take: its own names, nothing of the first run is touched
    first_out, k_ = out, 2
    while taken("%s_%d" % (first_out, k_)): k_ += 1
    out = "%s_%d" % (first_out, k_)
    print("AGENT %s_r... is there from an earlier run, so this run's rounds are %s_r0, _r1 ... (the earlier run is not touched)" % (os.path.basename(first_out), os.path.basename(out)), flush=True)
# Windows stops at 260 characters for a whole path. Checked now, before anything is made, so no half-made folder is left.
longest = max(len(out) + len("_r9_dropped\\_build\\qa_16x9\\") + len(base) + 40, len(os.path.dirname(out)) + len("\\WATCH\\") + len(os.path.basename(out)) + 2 * len(base) + 40)
if longest > 255:
    sys.exit("AGENT the folder names are too long for Windows: the files of this run would need about %d characters and Windows stops at 260.\n"
             "AGENT Give a shorter place with --out (for example --out C:\\edits\\%s), or shorten the take's file name. Nothing was done." % (longest, base[:12]))


def pull(args, name, default=None):
    """take --name value (or --name=value) out of the make_edit arguments"""
    for i, v in enumerate(args):
        if v == name and i + 1 < len(args):
            val = args[i + 1]; del args[i:i + 2]; return val
        if v.startswith(name + "="):
            del args[i]; return v.split("=", 1)[1]
    return default


state = {"cut": [c for c in (pull(extra, "--cut") or "").split(",") if c.strip()],
         "lift": float(pull(extra, "--cam2-lift", "1.0")), "nopc": [], "late": {}, "pick": {}, "shot": [], "gain": [], "polish": {}, "caps": [], "join": [], "ltweak": {}, "c2tweak": {}}
for n_ in ("--out", "--shapes", "--no-watch", "--plan-only"):
    if n_ in extra: sys.exit("AGENT %s is set by the loop itself; leave it out" % n_)
if a.start and os.path.exists(os.path.join(a.start, "agent_state.json")):          # a round this loop kept: carry on from what it had decided
    state = json.load(open(os.path.join(a.start, "agent_state.json"), encoding="utf-8"), object_hook=lambda d: {(int(k) if k.lstrip("-").isdigit() else k): v for k, v in d.items()})
state.setdefault("orig", {})             # a slider's value before the loop first moved it: the limit is counted from there, in every run
state.setdefault("no", [])               # fixes a run tried alone and dropped: not tried again in a later run from this edit
state.setdefault("done", [])             # the fixes already in this edit (their keys): never applied a second time
done0 = list(state["done"])
LOG = []                                 # everything decided, in order


def say(text):
    print("AGENT " + text, flush=True); LOG.append(time.strftime("%H:%M:%S ") + text)


def make_args(st, folder=None):
    args = list(extra)
    if st["shot"]: args += ["--shot-fix=" + ",".join(st["shot"])]
    if st.get("join"): args += ["--join=" + ",".join("%.2f" % t for t in st["join"])]
    if (st["gain"] or st["caps"] or st.get("polish")) and folder:
        fx = os.path.join(folder, "review_fixes.json"); os.makedirs(folder, exist_ok=True)
        json.dump({"gain": st["gain"], "captions": st["caps"], "polish": st.get("polish") or {}}, open(fx, "w", encoding="utf-8"), indent=1); args += ["--fixes", fx]
    if st["cut"]: args += ["--cut", ",".join(st["cut"])]
    if abs(st["lift"] - 1.0) > 1e-6: args += ["--cam2-lift", "%.3f" % st["lift"]]
    if st.get("ltweak"): args += ["--look-tweak=" + ",".join("%s=%g" % kv for kv in sorted(st["ltweak"].items()))]
    if st.get("c2tweak"): args += ["--cam2-tweak-add=" + ",".join("%s=%g" % kv for kv in sorted(st["c2tweak"].items()))]
    if st["nopc"]: args += ["--no-pause-cut=" + ",".join("%.2f" % t for t in st["nopc"])]
    if st["late"]: args += ["--late-add=" + ",".join("%d=%.3f" % (int(k_), v_) for k_, v_ in sorted(st["late"].items(), key=lambda kv: int(kv[0])))]
    if st["pick"]: args += ["--pick-gain=" + ",".join("%d=%+.1f" % kv for kv in sorted(st["pick"].items()))]
    return args


key_of = {}
# How far the colorist may move a slider from where the look has it, without asking. The look is the owner's: these are
# corrections, not a new look. Sliders not listed (blur, focus, tint colours, vignette) are the owner's alone.
TWEAK = {"Exposure": 0.3, "Contrast": 15, "Highlights": 20, "Shadows": 20, "Whites": 15, "Blacks": 15, "Clarity": 10, "Vibrance": 15,
         "Saturation": 10, "Temperature": 400, "Tint": 8, "Sharpening": 15, "Noise Reduction": 10}
REFUSED = []                                           # fixes the build itself turned down, as it printed them
FAILED = []                                            # why the last build that was allowed to fail did


def run_make(folder, st, shape_list, plan_only=False, fatal=True):
    cmd = [sys.executable, os.path.join(HERE, "make_edit.py"), take, "--out", folder, "--shapes", ",".join(shape_list), "--no-watch"] + make_args(st, folder)
    if plan_only: cmd += ["--plan-only"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    tail = []
    for line in p.stdout:
        tail = (tail + [line.rstrip()])[-30:]
        if not plan_only and line.startswith("EDIT") and "not applied" in line: REFUSED.append(line.rstrip()[5:])
        if not plan_only and line.startswith(("GRADE", "EDIT wrote", "QA ", "STEP")) and not line.startswith("QA   "): print("  " + line.rstrip()[:200], flush=True)
    if p.wait() != 0:
        why = next((l for l in reversed(tail) if l.strip() and not l.startswith((" ", "Traceback", "Blender quit"))), "no reason was printed")
        if not fatal: FAILED[:] = [why[:300]]; return False
        lp = os.path.join(folder, "agent_build_failed.txt")
        try: open(lp, "w", encoding="utf-8").write("\n".join(tail) + "\n")
        except OSError: lp = None
        sys.exit("AGENT the edit could not be made: %s\nAGENT Nothing of yours was changed.%s" % (why[:300], " The last lines the build printed are in %s" % lp if lp else ""))
    return True


MEDIA = (".mp4", ".jpg", ".png", ".wav")


def carry(src, dst):
    """the working files of one round into the next. Finished videos and checks stay behind. Small files are copied.
    Graded pictures are copied too: a later round may grade again into the same file name, and a hard link written in
    place would change the old round's file as well (found Dec 7). The other working media (_build) are hard links, and
    guard() checks after each build that none of them changed. The transcript (a hand-corrected one on a take with no
    script) and house_rules.md are the owner's: they go along, or round 1 would be planned from the raw hearing again."""
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        dirs[:] = [d for d in dirs if not d.startswith("qa_")]
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in files:
            if rel == "." and "_graded" not in f and not f.endswith("_transcript.txt") and f != "house_rules.md": continue    # finished videos, plans, notes, checks
            if "_voice" in f or f.endswith(("_log.txt", "_segs.json")) or f.startswith("vignette_"): continue
            s_, d_ = os.path.join(root, f), os.path.join(dst, rel, f)
            if os.path.exists(d_): continue
            if f.lower().endswith(MEDIA) and rel != ".":
                try: os.link(s_, d_); continue
                except OSError: pass
            shutil.copy2(s_, d_)


def stamp_of(folder):
    """size and time of every working media file of a round: to see afterwards that a later build left them alone"""
    got = {}
    for root, dirs, fs in os.walk(folder):
        for f in fs:
            if f.lower().endswith(MEDIA):
                try: st_ = os.stat(os.path.join(root, f)); got[os.path.join(root, f)] = (st_.st_size, st_.st_mtime_ns)
                except OSError: pass
    return got


def guard(before, n):
    """after a build: did it write into an earlier round through a shared file?"""
    bad = [p for p, v in before.items() if not os.path.exists(p) or (os.stat(p).st_size, os.stat(p).st_mtime_ns) != v]
    if bad: say("WARNING: round %d's build changed %d working file(s) of the round before (first: %s). That round's finished videos are whole, "
                "but building it again would make those files again" % (n, len(bad), bad[0]))


def set_aside(folder):
    """a round folder that was not finished: out of the way (never deleted), so the next run starts clean"""
    if not os.path.isdir(folder): return
    td = os.path.join(os.path.dirname(folder), "_to_delete"); os.makedirs(td, exist_ok=True)
    dst = os.path.join(td, os.path.basename(folder) + time.strftime("_unfinished_%H%M%S"))
    try: os.rename(folder, dst); say("the unfinished round folder was moved to %s" % dst)
    except OSError: pass


def files(folder, shape=None):
    stem = os.path.join(folder, base + "_" + (shape or first))
    return {"mp4": stem + ".mp4", "qa": stem + "_QA.json", "txt": stem + "_QA.txt", "plan": os.path.join(folder, base + "_edit.json"),
            "segs": os.path.join(folder, "_build", base + "_" + (shape or first) + "_segs.json")}


def check(folder):
    f = files(folder)
    if not os.path.exists(f["qa"]):
        subprocess.run([sys.executable, os.path.join(HERE, "qa_edit.py"), f["mp4"], "--plan", f["plan"]], capture_output=True, text=True)
    return json.load(open(f["qa"], encoding="utf-8"))


score = lambda q: (q["fails"], q["warns"], len(q.get("dead", [])) + len(q.get("short", [])))     # one warning line can hold several pauses: fixing one of them counts
def shorts(pl):
    """shots under 3 s, counting shots carried through a cut as one"""
    runs = []
    for s in pl["shots"]:
        if s.get("join") and runs: runs[-1][0] += s["t1"] - s["t0"]
        else: runs.append([s["t1"] - s["t0"], "pick" in s])
    return sum(1 for i, (l, pk) in enumerate(runs) if l < 3.0 and not pk and i < len(runs) - 1)


def to_take(e, segs):
    """a second of the finished video -> (take second, piece number), None inside a pickup"""
    for n, (kind, s0, s1, i_, gap, e0) in enumerate(segs):
        if kind == "take" and e0 - 1e-6 <= e <= e0 + (s1 - s0) + 1e-6: return s0 + (e - e0), n
    return None


def dead_fix(e0, e1, segs):
    """the take seconds to cut for a silence e0-e1 of the finished video, leaving 0.65 s; None when it cannot be done"""
    A, B = to_take(e0 + 0.02, segs), to_take(e1 - 0.02, segs)
    if not A: return None
    if B and B[1] == A[1]: c0, c1 = A[0] + 0.30, B[0] - 0.35
    else:                                         # the silence runs into an existing cut: that cut starts earlier
        kind, s0, s1, i_, gap, es = segs[A[1]]
        after = e1 - (es + s1 - s0)
        c0, c1 = A[0] + max(0.10, 0.65 - after), s1
    return (c0, c1) if c1 - c0 >= 0.3 else None


def facts_of(rnd): return json.load(open(os.path.join(rnd, "facts.json"), encoding="utf-8"))


def propose_review(rnd, q, folder):
    """the experts' findings the editor can act on without a yes -> the same kind of list as propose(); and what it left"""
    f = files(folder); segs = json.load(open(f["segs"]))["segs"]
    acts, left = [], []
    mm = lambda t: "%d:%04.1f" % (t // 60, t % 60)
    for fd in json.load(open(os.path.join(rnd, "findings.json"), encoding="utf-8"))["findings"]:
        if fd.get("group") != "auto": continue
        ac = fd["action"]; ty = ac["type"]; who = "+".join(fd["by"]); note = None
        try:
            if ty in ("shot_size", "shot_camera"):
                T = to_take(float(ac["t"]) + 0.05, segs)
                v = str(ac.get("size", "")).lower() if ty == "shot_size" else ("cam1" if "1" in str(ac.get("camera")) else "")
                # The reviewer is the expert and has seen the frames: its order is carried out. (Until Dec 11 a move to the main
                # camera was refused here because one such move failed the check on Dec 6. The check after the build still
                # throws the round away if the face turns out to be turned.)
                if not T or v not in ("wide", "medium", "close", "cam1"): note = "not a shot the editor can change that way"
                else: acts.append(("rv shot %.1f %s" % (T[0], v), "%s: the shot at %s -> %s" % (who, mm(float(ac["t"])), "main camera" if v == "cam1" else v), "render",
                                   lambda st, e="%.2f=%s" % (T[0], v): st.update(shot=st["shot"] + [e])))
            elif ty == "split_shot":
                T = to_take(float(ac["t"]), segs); v = str(ac.get("size", "")).lower()
                if not T or v not in ("wide", "medium", "close"): note = "not a place or a size the editor can start a shot with"
                else: acts.append(("rv split %.1f %s" % (T[0], v), "%s: a new %s shot from %s" % (who, v, mm(float(ac["t"]))), "render",
                                   lambda st, e="%.2f=split:%s" % (T[0], v): st.update(shot=st["shot"] + [e])))
            elif ty == "caption_break":
                T = to_take(float(ac["t"]) + 0.05, segs); lines = [l.strip() for l in str(ac["text"]).replace(" / ", "\n").split("\n") if l.strip()]
                if not T or not lines or len(lines) > 2: note = "could not place that caption"
                else: acts.append(("rv cap %.1f" % T[0], "%s: caption at %s broken as \"%s\"" % (who, mm(float(ac["t"])), " / ".join(lines)), "render",
                                   lambda st, e={"t": round(T[0], 2), "lines": lines}: st.update(caps=st["caps"] + [e])))
            elif ty == "caption_time":
                T, A, B = to_take(float(ac["t"]) + 0.05, segs), to_take(float(ac["t0"]), segs), to_take(float(ac["t1"]), segs)
                if not (T and A and B): note = "those times fall in a cut or a pickup"
                else: acts.append(("rv capt %.1f" % T[0], "%s: caption at %s shown %s to %s" % (who, mm(float(ac["t"])), mm(float(ac["t0"])), mm(float(ac["t1"]))), "render",
                                   lambda st, e={"t": round(T[0], 2), "t0": round(A[0], 2), "t1": round(B[0], 2)}: st.update(caps=st["caps"] + [e])))
            elif ty in ("look_tweak", "cam2_tweak"):
                c2 = ty == "cam2_tweak"; fx = facts_of(rnd); now = dict(fx.get("look_sliders") or {})
                if c2: now.update((fx.get("second_camera") or {}).get("tweak") or {})
                name = next((k for k in TWEAK if k.lower() == str(ac.get("slider", "")).strip().lower()), None)
                if c2 and not fx.get("second_camera"): note = "this edit has no second camera"
                elif not name or name not in now: note = "not a slider the editor may change (it may change: %s)" % ", ".join(TWEAK)
                else:
                    ok_ = ("cam2 " if c2 else "") + name; first_ = state["orig"].get(ok_, now[name])     # where the look had it before any run of the loop
                    want = float(ac["value"]); v = max(first_ - TWEAK[name], min(first_ + TWEAK[name], want))
                    if abs(v - now[name]) < 1e-6: note = "that is the value it has" + (" (the loop has already moved it from %g, and %g either way is as far as it goes)" % (first_, TWEAK[name]) if abs(want - v) > 1e-6 else "")
                    else: acts.append(("rv %s %s" % ("cam2look" if c2 else "look", name), "%s: %s %s %g -> %g%s%s" % (who, "second camera," if c2 else "the look, every camera,", name, now[name], v,
                                        " (asked for %g: over the limit of %g either way)" % (want, TWEAK[name]) if abs(v - want) > 1e-6 else "", "" if c2 else "; the whole take is graded again"), "render",
                                       lambda st, k_=name, v_=v, key_="c2tweak" if c2 else "ltweak", ok_=ok_, f_=first_: (st[key_].update({k_: v_}), st["orig"].setdefault(ok_, f_))))
            elif ty == "gain_span":
                A, B = to_take(float(ac["t0"]), segs), to_take(float(ac["t1"]), segs); db = max(-6.0, min(6.0, float(ac["db"])))
                if not (A and B) or A[1] != B[1]: note = "the span crosses a cut"
                else: acts.append(("rv gain %.1f" % A[0], "%s: %+.1f dB on %s to %s" % (who, db, mm(float(ac["t0"])), mm(float(ac["t1"]))), "render",
                                   lambda st, e=[round(A[0], 2), round(B[0], 2), db]: st.update(gain=st["gain"] + [e])))
            elif ty in ("voice_tone", "voice_low_cut", "voice_de_ess", "voice_gaps", "voice_even"):
                # The mastering engineer's orders: one setting each, kept in the state and put on the finished voice by
                # voice_polish.py. A tone order adds to what earlier rounds set (the reviewer saw the sound with those on it).
                LIM_ = {"low_cut": (60.0, 140.0), "de_ess": (0.0, 8.0), "gaps": (0.0, 12.0), "even": (0.0, 4.0)}
                now_ = state.get("polish") or {}
                try:
                    if ty == "voice_tone":
                        part = str(ac.get("part", "")).lower().strip(); key_ = "tone_" + part
                        if part not in ("boom", "box", "nasal", "presence", "s"): raise ValueError("\"%s\" is not a part of the voice the editor can change" % part)
                        v = max(-4.0, min(4.0, now_.get(key_, 0.0) + float(ac["db"])))
                    else:
                        key_ = ty[6:]; v = float(ac.get("hz") if ty == "voice_low_cut" else ac.get("db"))
                        v = max(LIM_[key_][0], min(LIM_[key_][1], v))
                    if abs(v - now_.get(key_, 0.0)) < 0.05: note = "that is what the voice already has (%s %g, and that is as far as it goes)" % (key_, v)
                    else: acts.append(("rv polish " + key_, "%s: the voice, %s %g -> %g" % (who, key_.replace("_", " "), now_.get(key_, 0.0), v), "render",
                                       lambda st, k_=key_, v_=v: st.update(polish=dict(st.get("polish") or {}, **{k_: v_}))))
                except (TypeError, ValueError, KeyError) as e_: note = "the order has no usable number (%s)" % str(e_)[:80]
            elif ty == "trim_pause":
                # The reviewer's order is enough: any pause the check measured (0.9 s and up) is shortened when asked, down
                # to the 0.65 s every trimmed pause keeps. Until Dec 11 only dead air over 1.8 s was touched.
                t = float(ac["t"]); d = next(((e0, e1) for e0, e1 in q.get("dead", []) if e0 - 1.5 <= t <= e1 + 1.5), None) or \
                    min([(e0, e1) for e0, e1 in q.get("pauses", []) if e0 - 1.0 <= t <= e1 + 1.0], key=lambda p_: abs((p_[0] + p_[1]) / 2 - t), default=None)
                c = dead_fix(d[0], d[1], segs) if d else None
                if c and c[1] - c[0] < 0.15: c = None
                if not c: note = "the check measured no pause of 0.9 s or more there, so there is nothing to shorten"
                else: acts.append(("dead %.1f" % to_take(d[0] + 0.02, segs)[0], "%s: dead air at %s trimmed: take %.2f-%.2f cut, silence only" % (who, mm(d[0]), c[0], c[1]), "plan",
                                   lambda st, c0=c[0], c1=c[1]: st.update(cut=st["cut"] + ["%.2f-%.2f" % (c0, c1)])))
            elif ty == "uncut":
                T = to_take(float(ac["t"]) + 0.05, segs)
                if not T: note = "no cut found there"
                else: acts.append(("rv uncut %.1f" % T[0], "%s: the pause cut at %s given back" % (who, mm(float(ac["t"]))), "plan", lambda st, t=T[0]: st.update(nopc=st["nopc"] + [t])))
            elif ty == "move_shot_change":
                # a change of shot that sits on a cut can be taken away: the shot before carries through the cut (plan --join).
                # That is what "move it" comes to when the change leaves a short shot. A change inside an uncut stretch cannot be moved yet.
                T = to_take(float(ac["t"]) + 0.05, segs); pl = json.load(open(f["plan"], encoding="utf-8"))
                c = next((c for c in pl.get("cuts", []) if T and abs(c[1] - T[0]) < 0.4), None)
                i = next((i for i, s in enumerate(pl["shots"]) if c and abs(s["t0"] - c[1]) < 0.05), None)
                if not c or not i:
                    # not on a cut: the change is moved to where the reviewer said
                    T2 = to_take(float(ac.get("to", ac["t"])), segs)
                    if not T or not T2 or T[1] != T2[1] or abs(T2[0] - T[0]) < 0.3: note = "that change of shot cannot be moved there (a cut lies between, or it is already there)"
                    else: acts.append(("rv move %.1f" % T[0], "%s: the change of shot at %s moved to %s" % (who, mm(float(ac["t"])), mm(float(ac["to"]))), "render",
                                       lambda st, e="%.2f=move:%.2f" % (T[0] - 0.05, T2[0]): st.update(shot=st["shot"] + [e])))
                elif pl["shots"][i].get("cam", 1) != pl["shots"][i - 1].get("cam", 1):
                    # A turn to the other camera stays, but it can start sooner: the reviewer saw the head already turning in
                    # the last frames before the change (real review, Dec 8). The cut-out turn is made longer at its start,
                    # inside the silence after the last word only.
                    want = float(ac["t"]) - float(ac.get("to", ac["t"]))
                    try: wl = json.load(open(pl["words"], encoding="utf-8"))["words"]
                    except (OSError, ValueError, KeyError, TypeError): wl = None
                    last = max([w_["t1"] for w_ in wl if w_["t1"] <= c[0] + 0.02] or [pl["shots"][i - 1]["t0"]]) if wl else None
                    new0 = None if last is None else round(max(last + 0.08, c[0] - min(0.5, want)), 2)
                    if want <= 0.05: note = "that change is a turn to the other camera: it stays where it is (it can only be made to come sooner)"
                    elif new0 is None or new0 > c[0] - 0.08: note = "that turn cannot start sooner: the last word ends right before it"
                    else: acts.append(("rv turn %.1f" % c[0], "%s: the turn at %s starts %.2f s sooner, so the head is not seen turning away: take %.2f-%.2f cut, silence only" % (
                                       who, mm(float(ac["t"])), c[0] - new0, new0, c[0]), "plan", lambda st, a0=new0, a1=c[0]: st.update(cut=st["cut"] + ["%.2f-%.2f" % (a0, a1)])))
                else: acts.append(("rv join %.1f" % c[1], "%s: the change of shot at %s taken away: the shot before carries through the cut (a short dissolve)" % (who, mm(float(ac["t"]))), "plan",
                                   lambda st, m=round((c[0] + c[1]) / 2, 2): st.update(join=st["join"] + [m])))
            else: note = "the editor has no control for \"%s\" yet" % ty
        except (KeyError, ValueError, TypeError): note = "the finding's numbers could not be read"
        if note: left.append("%s %s (%s): %s. %s" % (mm(fd["t0"]), ty, who, note, fd["what"][:160]))
    dp = os.path.join(rnd, "decisions.json")                 # the owner's yes/no on what changes words (review_decide.ps1)
    for d in (json.load(open(dp, encoding="utf-8-sig"))["decisions"] if os.path.exists(dp) else []):
        if d.get("answer") != "yes": continue
        ac = d["action"]; ty = ac["type"]; note = None
        try:
            if ty == "cut":
                A, B = to_take(float(ac["t0"]), segs), to_take(float(ac["t1"]), segs)
                if not (A and B) or A[1] != B[1] or B[0] - A[0] < 0.1: note = "the stretch crosses a cut already there"
                else: acts.append(("yes cut %.1f" % A[0], "you said yes: %s to %s cut (take %.2f-%.2f)" % (mm(float(ac["t0"])), mm(float(ac["t1"])), A[0], B[0]), "plan",
                                   lambda st, c0=A[0], c1=B[0]: st.update(cut=st["cut"] + ["%.2f-%.2f" % (c0, c1)])))
            elif ty == "caption_text":
                T = to_take(float(ac["t"]) + 0.05, segs); lines = [l.strip() for l in str(ac["text"]).replace(" / ", "\n").split("\n") if l.strip()]
                if not T or not lines or len(lines) > 2: note = "could not place that caption"
                else: acts.append(("yes cap %.1f" % T[0], "you said yes: caption at %s now reads \"%s\"" % (mm(float(ac["t"])), " / ".join(lines)), "render",
                                   lambda st, e={"t": round(T[0], 2), "lines": lines, "words": True}: st.update(caps=st["caps"] + [e])))
            else: note = "it is yours to do (record the line again, then use --pickup)"
        except (KeyError, ValueError, TypeError): note = "its numbers could not be read"
        if note: left.append("%s (you said yes): %s" % (d.get("ask", ty), note))
    seen_ = set(); acts = [x for x in acts if not (x[0] in seen_ or seen_.add(x[0]))]      # two reviewers, the same fix: once
    return acts, left
NO_DECIDE = bool(os.environ.get("TAKEEDITOR_NO_DECIDE"))    # tests: never open the yes / no window (it waits for a person)


def propose(q, folder):
    """the fixes this check asks for: [(key, what it is in plain words, kind, function that changes a state)]"""
    f = files(folder); pl = json.load(open(f["plan"], encoding="utf-8"))
    segs = json.load(open(f["segs"]))["segs"] if os.path.exists(f["segs"]) else None
    acts = []
    # The look turns too much of the picture solid black (a check FAIL): on a copy of the look, lift Blacks and Shadows a
    # step a round until it passes, at most 50 above the look's own values and never above 0. The look file is not
    # changed. (Dec 9, real review: the colorist asked for Blacks -70 to -35; the reviewers' limit of 15 left the fault.)
    blk = max(q.get("black") or 0, (q.get("black_all") or 0) * 0.30 / 0.35)      # two cameras fail over 30%, the whole picture over 35%
    if blk > 0.30 and "--no-grade" not in extra:
        try:
            lk_ = next((extra[i_ + 1] for i_, v_ in enumerate(extra[:-1]) if v_ == "--look"), None) or next((v_.split("=", 1)[1] for v_ in extra if v_.startswith("--look=")), None)
            if lk_ and not os.path.isfile(lk_): lk_ = os.path.join(HERE, "looks", lk_ if lk_.endswith(".json") else lk_ + ".json")
            if not lk_:
                try: nm_ = open(os.path.join(HERE, "looks", "_active.txt"), encoding="utf-8").read().strip() or "evening"
                except OSError: nm_ = "evening"
                lk_ = os.path.join(HERE, "looks", nm_ + ".json")
            lj_ = json.load(open(lk_, encoding="utf-8-sig"))
            own = {k_: float(lj_.get(k_, 0)) for k_ in ("Blacks", "Shadows")}
            now_ = {k_: float(state["ltweak"].get(k_, own[k_])) for k_ in own}
            step_ = 50 if blk > 0.40 else 20                   # far over: the whole allowance at once, not three renders
            new_ = {k_: min(now_[k_] + step_, own[k_] + 50, max(0.0, now_[k_])) for k_ in own}
            if any(new_[k_] > now_[k_] + 0.5 for k_ in own):
                def fn(st, new_=new_, own=own):
                    st["ltweak"] = dict(st["ltweak"], **new_)
                    for k_ in own: st["orig"].setdefault(k_, own[k_])
                acts.append(("black %d %d" % (round(new_["Blacks"]), round(new_["Shadows"])),
                             "the look turns %.0f%% of the picture solid black (too much fails the check): on a copy of the look, Blacks %g -> %g and Shadows %g -> %g. Your look file is not changed; the whole take is graded again"
                             % (100 * max(q.get("black") or 0, q.get("black_all") or 0), now_["Blacks"], new_["Blacks"], now_["Shadows"], new_["Shadows"]), "render", fn))
        except (OSError, ValueError, TypeError): pass
    c = q.get("cams")
    if c and c["off"] and c["b2"] > 0.05:
        new = round(min(1.4, max(0.8, state["lift"] * c["b1"] / c["b2"])), 3)
        if abs(new - state["lift"]) > 0.02:
            acts.append(("lift %.2f" % new, "second camera's brightness x%.2f (faces %.2f and %.2f)" % (new, c["b1"], c["b2"]), "render",
                         lambda st, new=new: st.update(lift=new)))
    # A recording from somewhere else keeps its lip sync as it came (make_edit.py's rule): the check says what it measured
    # and the owner decides. Only a take recorded here is moved.
    outside_ = "teleprompter" not in extra and ("outside" in extra or not re.search(r"_take_\d+", os.path.basename(a.take)))
    for cam, late, n, depth in ([] if outside_ else q.get("sync", [])):
        if late is not None and abs(late) > 0.07:
            def fn(st, cam=cam, late=late):         # keys are numbers here and text after a trip through a file
                d_ = {int(k_): v_ for k_, v_ in st["late"].items()}; d_[int(cam)] = round(d_.get(int(cam), 0.0) + late, 3); st["late"] = d_
            acts.append(("sync %d %+.0f" % (cam, late * 1000), "camera %d's picture moved %+.0f ms (lip sync in the finished video)" % (cam, late * 1000), "render", fn))
    for p in q.get("pick", []):
        if abs(p["step"]) > 2.0:
            def fn(st, i=p["i"] + 1, d=-p["step"]): st["pick"] = dict(st["pick"], **{i: round(st["pick"].get(i, 0.0) + d, 1)})
            acts.append(("pick %d %+.1f" % (p["i"] + 1, -p["step"]), "pickup %d's level %+.1f dB" % (p["i"] + 1, -p["step"]), "render", fn))
    if segs:
        for e0, e1 in q.get("dead", []):
            c = dead_fix(e0, e1, segs)
            if not c: continue
            A = to_take(e0 + 0.02, segs); c0, c1 = c
            acts.append(("dead %.1f" % A[0], "dead air at %d:%04.1f (%.1f s) trimmed: take %.2f-%.2f cut, silence only" % (e0 // 60, e0 % 60, e1 - e0, c0, c1), "plan",
                         lambda st, c0=c0, c1=c1: st.update(cut=st["cut"] + ["%.2f-%.2f" % (c0, c1)])))
        for e0, e1 in q.get("short", []):
            A, B = to_take(e0 + 0.02, segs), to_take(e1 - 0.02, segs)
            if not A or not B: continue
            near = [(c[1] - c[0], c) for c, why in zip(pl["cuts"], pl.get("cut_why", [])) if why == "pause" and (abs(c[1] - A[0]) < 0.1 or abs(c[0] - B[0]) < 0.1)]
            if not near: continue
            c = min(near)[1]
            acts.append(("short %.1f" % A[0], "the %.1f s shot at %d:%04.1f: the pause cut beside it (take %.2f-%.2f) given back" % (e1 - e0, e0 // 60, e0 % 60, c[0], c[1]), "plan",
                         lambda st, t=(c[0] + c[1]) / 2: st.update(nopc=st["nopc"] + [t])))
    return acts


def clone(st): return json.loads(json.dumps(st), object_hook=lambda d: {(int(k) if k.lstrip("-").isdigit() else k): v for k, v in d.items()})


# ---- round 0
t_start = time.time()
if a.start:
    cur = os.path.abspath(a.start); say("round 0 is the existing edit %s" % cur)
else:
    cur = out + "_r0"; say("round 0: building %s" % cur); run_make(cur, state, [first])
q = check(cur)
say("first check: %d fault(s), %d warning(s)" % score(q)[:2])
tried, kept, dropped, n = set(state["done"]) | set(state["no"]), [], [], 0
pending = []                             # groups of fixes from a dropped round, to be tried again apart from each other
plan_sig = lambda pl_: json.dumps([pl_.get("cuts"), pl_["shots"]], sort_keys=True)
rev_left, rev_keys, yes_keys = [], set(), set()
apart, settled = [], []                  # findings the merge marked "disagree" (reviewers want different things) and "settled" (your house rules): listed, never acted on


def note_groups(fj_):
    for f_ in fj_:
        if f_.get("group") not in ("disagree", "settled"): continue
        try: line_ = "%d:%04.1f %s (%s)" % (float(f_.get("t0", 0)) // 60, float(f_.get("t0", 0)) % 60, str(f_.get("what", ""))[:200], "+".join(f_.get("by") or []) or "a reviewer")
        except (TypeError, ValueError): line_ = str(f_.get("what", ""))[:200]
        (apart if f_["group"] == "disagree" else settled).append(line_)
ai_done, waiting, limit, raised = 0, [], a.rounds, []
asked, answered = False, ""


def ask_experts(folder, only_gate):
    """review_run.py on the kept edit, in the next free round folder there. Returns that folder, or None if nothing came back."""
    k = 1
    while os.path.exists(os.path.join(folder, "review", "round_%d" % k)): k += 1
    rnd = os.path.join(folder, "review", "round_%d" % k)
    cmd = [sys.executable, os.path.join(HERE, "review_run.py"), folder, "--round", str(k), "--provider", a.ai, "--tier", a.ai_tier, "--yes", "--token-budget", str(a.token_budget), "--shape", first]
    if a.ai_model: cmd += ["--model", a.ai_model]
    if a.ai_url: cmd += ["--api-url", a.ai_url]
    if a.ai_command: cmd += ["--command", a.ai_command]
    if only_gate:
        os.makedirs(os.path.join(folder, "review"), exist_ok=True); sl = os.path.join(folder, "review", "second_look_%d.json" % k)
        around = []
        for w_ in kept:
            try: around.append(float(key_of.get(w_, "").split()[-1]))          # a fix's key ends in its take second, when it has one place
            except (ValueError, IndexError): pass
        json.dump({"changes": kept, "around_take": around, "already_raised": raised}, open(sl, "w", encoding="utf-8"), indent=1)
        cmd += ["--experts", "qa", "--second-look", sl]
    elif a.ai_experts: cmd += ["--experts", a.ai_experts]
    say("asking the experts (%s%s): %s" % (a.ai, ", the final checker only, looking again at what changed" if only_gate else "", rnd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for line in p.stdout:
        if line.startswith(("REVIEW", "PACKET all")): print("  " + line.rstrip()[:220], flush=True); LOG.append(time.strftime("%H:%M:%S ") + line.rstrip()[:220])
    if p.wait() != 0 or not os.path.exists(os.path.join(rnd, "findings.json")): say("the review did not finish: the edit stays as it is"); return None
    return rnd


while True:
    retry = pending.pop(0) if pending else None
    if retry:
        for x in retry: tried.discard(x[0])
    acts = retry or [x for x in propose(q, cur) if x[0] not in tried]
    if not acts and a.ai != "off" and not a.review and ai_done < int(a.ai_rounds) and (ai_done == 0 or kept):
        rnd_ = ask_experts(cur, ai_done > 0); ai_done += 1
        if rnd_:
            ra, rl_ = propose_review(rnd_, q, cur); rev_left += rl_
            rev_keys = {x[0] for x in ra}; acts = [x for x in ra if x[0] not in tried]
            fj = json.load(open(os.path.join(rnd_, "findings.json"), encoding="utf-8"))["findings"]
            note_groups(fj)
            w_ = ["%d:%04.1f %s: %s" % (f_["t0"] // 60, f_["t0"] % 60, f_["action"]["type"], f_["what"][:200]) for f_ in fj if f_.get("group") == "yes"]
            if w_: waiting, waiting_round, waiting_edit, waiting_q = w_, rnd_, cur, q        # a later look with none does not wipe the first one's
            status = {"auto": "the editor's to fix", "yes": "waiting for the owner's yes", "person": "left to the owner", "limit": "source limit"}
            raised += ["%d:%04.1f %s (%s)" % (f_["t0"] // 60, f_["t0"] % 60, f_["what"][:110], status.get(f_.get("group"), "known")) for f_ in fj]
            say("the review: %d fix(es) the editor can make, %d it cannot, %d wait for your yes" % (len(ra), len(rev_left), len(w_)))
            if acts: limit = max(limit, n + 1)
    if not acts and a.ask and waiting and not asked:      # what changes the words: the owner's yes or no, in a window
        asked = True; dp_ = os.path.join(waiting_round, "decisions.json")
        if not os.path.exists(dp_) and NO_DECIDE: say("%d thing(s) wait for your yes (the window was not opened: test run)" % len(waiting))
        elif not os.path.exists(dp_):
            say("%d thing(s) wait for your yes: a window is open for your answers" % len(waiting))
            subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "review_decide.ps1"), waiting_round])
        if os.path.exists(dp_):
            ans = [d_.get("answer") for d_ in json.load(open(dp_, encoding="utf-8-sig"))["decisions"]]
            answered = "%d yes, %d no" % (ans.count("yes"), len(ans) - ans.count("yes")); say("your answers: " + answered); waiting = []
            ra = [x for x in propose_review(waiting_round, waiting_q, waiting_edit)[0] if x[0].startswith("yes ")]
            rev_keys |= {x[0] for x in ra}; yes_keys |= {x[0] for x in ra if x[0].startswith("yes cut")}
            acts = [x for x in ra if x[0] not in tried]
            if acts: limit = max(limit, n + 1)
        else: say("the window was closed without answers: nothing that changes the words was done")
    if a.review and n == 0:                               # the experts' times are times in the edit they reviewed: round 0 only
        if not a.start or os.path.normcase(os.path.dirname(os.path.dirname(os.path.abspath(a.review)))) != os.path.normcase(cur):
            sys.exit("AGENT --review must be a round folder inside the edit given as --from")
        if not os.path.exists(os.path.join(a.review, "findings.json")):
            sys.exit("AGENT there are no review answers in %s yet. Run the review first (Review Edit.bat). Nothing was done." % a.review)
        ra, rev_left = propose_review(os.path.abspath(a.review), q, cur)
        rev_left += ["%s: already in this edit from the run that made it, so it was not applied a second time" % x[1] for x in ra if x[0] in state["done"]]
        rev_keys = {x[0] for x in ra}; acts = ra + [x for x in acts if x[0] not in rev_keys]
        yes_keys = {x[0] for x in ra if x[0].startswith('yes cut')}
        fj = json.load(open(os.path.join(a.review, "findings.json"), encoding="utf-8"))["findings"]
        w_ = ["%d:%04.1f %s: %s" % (f_["t0"] // 60, f_["t0"] % 60, f_["action"]["type"], f_["what"][:200]) for f_ in fj if f_.get("group") == "yes"]
        note_groups(fj)
        if w_ and not os.path.exists(os.path.join(a.review, "decisions.json")):          # not answered yet: they stay on the list (until Dec 7 they vanished here)
            waiting, waiting_round, waiting_edit, waiting_q = w_, os.path.abspath(a.review), cur, q
        say("the review: %d fix(es) the editor can make, %d it cannot%s" % (len(ra), len(rev_left), ", %d wait for your yes" % len(waiting) if waiting else ""))
    acts = [x for x in acts if x[0] not in tried]
    if not acts:
        say("nothing left that a computer can fix"); break
    if n >= limit:
        if a.ai != "off" and not ai_done and not a.review: say("the experts were not asked: the loop stopped at --rounds %d before the review" % a.rounds)
        say("stopped at %d round(s) (--rounds): %d fix(es) were not tried" % (limit, len(acts) + sum(len(g) for g in pending))); break
    n += 1
    nxt = out + "_r%d" % n
    if os.path.exists(nxt) or os.path.exists(nxt + "_dropped"): sys.exit("AGENT %s is already there. Give another name with --out. Nothing more was done." % nxt)
    try: carry(cur, nxt)
    except OSError as e_:
        set_aside(nxt); sys.exit("AGENT round %d could not be started: Windows would not copy a file (%s). If the name is very long, give a shorter place with --out." % (n, e_))
    pl0 = json.load(open(files(cur)["plan"], encoding="utf-8")); base_short = shorts(pl0); base_sig = plan_sig(pl0)
    trial, chosen, from_review, chosen_acts = clone(state), [], False, []
    for key, what, kind, fn in acts:
        tried.add(key); act0 = (key, what, kind, fn)
        if kind == "plan":                               # on paper first: the plan only
            t2 = clone(trial); fn(t2)
            if not run_make(nxt, t2, [first], plan_only=True, fatal=False):
                say("round %d, not done: %s (the plan could not be made with it: %s)" % (n, what, FAILED[0])); dropped.append(what + " (the plan could not be made with it)"); continue
            pl2 = json.load(open(files(nxt)["plan"], encoding="utf-8")); now_short = shorts(pl2)
            if plan_sig(pl2) == base_sig:
                say("round %d, not done: %s (it changes nothing in the edit)" % (n, what)); dropped.append(what + " (it changed nothing)"); continue
            ok = now_short < base_short if key.startswith("short") else now_short <= base_short
            if not ok and key.startswith("dead"):        # the trim makes a short shot: carry the shot through the cut instead of changing it there
                t3 = clone(trial); fn(t3); c0_, c1_ = [float(v) for v in t3["cut"][-1].split("-")]; t3["join"] = t3["join"] + [round((c0_ + c1_) / 2, 2)]
                if not run_make(nxt, t3, [first], plan_only=True, fatal=False): pl3 = {"shots": [], "cuts": []}; now_short = base_short + 1
                else: pl3 = json.load(open(files(nxt)["plan"], encoding="utf-8")); now_short = shorts(pl3)
                if any(s.get("join_refused") and abs(s["t0"] - c1_) < 0.05 for s in pl3["shots"]):
                    what += "; the shot could not be carried through the cut either, because you move during that pause"
                if now_short <= base_short:
                    ok = True; pl2 = pl3; what += ", the shot carried through the cut (a short dissolve, no change of size)"
                    fn = lambda st, f=fn, m=t3["join"][-1]: (f(st), st.update(join=st["join"] + [m]))
            if key.startswith("rv join") and not any(s.get("join") and abs(s["t0"] - float(key.split()[-1])) < 0.06 for s in json.load(open(files(nxt)["plan"], encoding="utf-8"))["shots"]):
                say("round %d, not done: %s (you move during that pause, so a dissolve would show)" % (n, what)); dropped.append(what + " (you move during that pause)"); continue
            if not ok and key not in yes_keys:
                say("round %d, not done: %s (it would leave %d shot(s) under 3 s)" % (n, what, now_short)); dropped.append(what + " (would make a shot under 3 s)"); continue
            base_short = now_short; base_sig = plan_sig(pl2)
        was_ = json.dumps(trial, sort_keys=True); fn(trial)
        if json.dumps(trial, sort_keys=True) == was_:        # the fix asks for what is already so: not a fix, and not reported as one
            say("round %d, not done: %s (it changes nothing: the edit already has it)" % (n, what)); dropped.append(what + " (it changed nothing)"); continue
        chosen.append(what); chosen_acts.append(act0); key_of[what] = key; say("round %d, trying: %s" % (n, what)); from_review = from_review or key in rev_keys
    if not chosen:
        os.rename(nxt, nxt + "_dropped"); say("round %d: none of the fixes would work" % n); continue
    before_ = stamp_of(cur)
    del REFUSED[:]; built = run_make(nxt, trial, [first], fatal=False)
    guard(before_, n)
    if not built:                                        # the build fell over with these fixes in it: the edit before stays, the fixes are tried apart
        say("round %d could not be built with these fixes: %s" % (n, FAILED[0]))
        try: os.rename(nxt, nxt + "_dropped")
        except OSError: set_aside(nxt)
        if len(chosen_acts) > 1:
            h_ = (len(chosen_acts) + 1) // 2; pending[:0] = [chosen_acts[:h_], chosen_acts[h_:]]; limit += 2
            say("round %d dropped. Its %d fixes will be tried again in two smaller groups" % (n, len(chosen_acts)))
        else: dropped += [c + " (the edit could not be built with it)" for c in chosen]; say("round %d dropped" % n)
        continue
    for r in REFUSED:                                    # asked for, but the build would not do it: say so, do not count it as fixed
        say("try %d: this fix could not be made: %s" % (n, r)); dropped.append("an expert's " + r)
    off = {r.split(" not applied")[0].split()[-1] for r in REFUSED if r.startswith("caption fix at ")}    # take seconds, as in the action's key
    chosen = [c for c in chosen if not (" cap" in key_of.get(c, "") and key_of[c].split()[-1] in off)]
    q2 = check(nxt)
    say("check after round %d: %d fault(s), %d warning(s) (before: %d and %d)" % (n, q2["fails"], q2["warns"], q["fails"], q["warns"]))
    if not chosen:                                       # the build turned every one of them down
        os.rename(nxt, nxt + "_dropped"); say("round %d dropped: none of its fixes could be made" % n); continue
    if score(q2) < score(q) or (from_review and score(q2) <= score(q)):      # experts' fixes are not ones the check can count: no worse is enough
        trial["done"] = sorted(set(trial["done"]) | {key_of[c] for c in chosen})
        state, cur, q = trial, nxt, q2; kept += chosen; say("round %d kept" % n)
        json.dump(state, open(os.path.join(cur, "agent_state.json"), "w", encoding="utf-8"))     # so a later run can start --from this round
    else:
        why_ = "worse" if from_review else "no better"
        os.rename(nxt, nxt + "_dropped")
        live = [x for x in chosen_acts if any(key_of.get(c) == x[0] for c in chosen)]
        if len(live) > 1:                                # one of them spoiled it: which one is not known, so they are tried apart (your yes answers too)
            h_ = (len(live) + 1) // 2; pending[:0] = [live[:h_], live[h_:]]; limit += 2
            say("round %d dropped: the check was %s. Its %d fixes will be tried again in two smaller groups, so one bad fix does not lose the others" % (n, why_, len(live)))
        else:
            dropped += [c + " (the check was %s)" % why_ for c in chosen]; state["no"] = sorted(set(state["no"]) | {x[0] for x in live}); say("round %d dropped: the check was %s" % (n, why_))

# ---- the kept round: every shape, then WATCH
final = cur
if not (a.start and cur == os.path.abspath(a.start)): json.dump(state, open(os.path.join(cur, "agent_state.json"), "w", encoding="utf-8"))
if a.start and cur == os.path.abspath(a.start): say("no round beat the edit it started from: %s stays the one to watch" % cur)
else:
    rest = [s for s in shapes if not os.path.exists(files(final, s)["mp4"])]
    if rest:
        say("building %s of the kept round" % ", ".join(rest)); run_make(final, state, rest)
left = [r for r in q["results"] if r[0] in ("FAIL", "WARN")]
watch = os.path.join(os.path.dirname(final), "WATCH"); os.makedirs(watch, exist_ok=True)
ver = os.path.basename(final); ver = ver[5:] if ver.startswith("edit_") else ver
for s in shapes:
    f = files(final, s)
    if not os.path.exists(f["mp4"]): continue
    kind = "TALL (phone)" if s == "9x16" else "WIDE (YouTube)"
    shutil.copy2(f["mp4"], os.path.join(watch, "%s %s - %s.mp4" % (ver, kind, base)))
    if os.path.exists(f["mp4"][:-4] + ".srt"): shutil.copy2(f["mp4"][:-4] + ".srt", os.path.join(watch, "%s %s - %s.srt" % (ver, kind, base)))
review = ["REVIEW of %s (%s)" % (base, ver), "", "The check now: %d fault(s), %d warning(s). %s" % (score(q)[:2] + ("No AI was used; everything here was measured on this PC." if (a.ai == "off" or not ai_done) and not a.review else
           "The check is measured on this PC; the reviewers' findings came from %s." % (a.ai if ai_done else "the review you ran"),)), "",
          "Fixed by the loop:"] + (["  " + k for k in kept] or ["  nothing"]) + (["", "Already in the edit this run started from: %d fix(es) from the run that made it (its own REVIEW lists them)." % len(done0)] if done0 else []) + ["", "Tried and dropped:"] + (["  " + d for d in dropped] or ["  nothing"]) + \
         (["", "From the experts, not done by the editor:"] + ["  " + r for r in rev_left] if rev_left else []) + \
         (["", "The reviewers did not agree on these, so nothing was done. You decide:"] + ["  " + r for r in apart] if apart else []) +          (["", "Raised by a reviewer but already settled by your house rules, so nothing was done:"] + ["  " + r for r in settled] if settled else []) +          (["", "Waiting for your yes (they change the words). " + ("To answer: pick Fix it on this PC in the Take Editor and press the button; a window lists them with tick boxes. " if os.environ.get("TAKEEDITOR_WINDOW") else "") + "By hand: review_decide.ps1 on " + waiting_round + ", then agent_edit.py with --from " + waiting_edit + " and --review that folder:"]
          + ["  " + w for w in waiting] if waiting else []) +          (["", "Your answers on what changes the words: " + answered] if answered else []) +          ["", "Left for a person (the check's own lines):"] + (["  %s  %s" % tuple(r) for r in left] or ["  nothing"]) + \
         ["", "To build this edit again by hand: make_edit.py \"%s\" %s" % (take, " ".join('"%s"' % v if " " in v else v for v in make_args(state, final))),
          "", "The check cannot hear or judge a performance. Watch it once."]
open(os.path.join(watch, "%s REVIEW - %s.txt" % (ver, base)), "w", encoding="utf-8").write("\n".join(review) + "\n")
json.dump({"take": take, "final": final, "state": state, "kept": kept, "dropped": dropped, "log": LOG, "seconds": round(time.time() - t_start)},
          open(os.path.join(final, "agent_log.json"), "w", encoding="utf-8"), indent=1)
say("done in %.0f min: %s (%d fault(s), %d warning(s)). Watch folder: %s" % ((time.time() - t_start) / 60, final, q["fails"], q["warns"], watch))
print("\n".join(review))
