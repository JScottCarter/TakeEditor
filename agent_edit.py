"""The fix loop: build an edit, read the quality check, apply the fixes a computer can make, build again.

    <tts>\\.venv\\Scripts\\python.exe agent_edit.py <take.mp4> [--out <folder base>] [--from <an existing edit folder>]
        [--rounds 3] [--shapes 16x9,9x16] [-- <anything make_edit.py takes: --look, --cut, --pickup, --cam2-lift ...>]

No AI is used here: everything is measured on this PC (qa_edit.py's numbers, <video>_QA.json).
Each round is its own folder, <base>_r0, <base>_r1, ...: an earlier round is never changed. A round is kept only if the
check is strictly better than the round before (fewer FAIL, then fewer WARN); otherwise it is renamed ..._dropped
and its fixes are not tried again. The kept round gets every shape and is copied to <project>\\WATCH with a REVIEW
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
import argparse, json, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
extra = argv[argv.index("--") + 1:] if "--" in argv else []
argv = argv[:argv.index("--")] if "--" in argv else argv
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
for k_, d_ in (("ai", "off"), ("ai_model", None), ("ai_url", None), ("ai_command", None), ("ai_tier", "text"), ("ai_experts", None), ("ai_rounds", 1), ("token_budget", 120000)):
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
    try: ans_ = input("AGENT send it when the time comes? Type y and Enter for yes, or n and Enter to go on with no AI: ").strip().lower()
    except EOFError: ans_ = ""
    if ans_ != "y":
        a.ai = "off"; print("AGENT no AI will be used in this run: nothing leaves this PC.", flush=True)
take = os.path.abspath(a.take)
base = os.path.splitext(os.path.basename(take))[0]
project = os.path.dirname(os.path.dirname(take))
out = os.path.abspath(a.out or os.path.join(project, "edit_auto"))
shapes = a.shapes.split(",")
first = shapes[0]


def pull(args, name, default=None):
    """take --name value (or --name=value) out of the make_edit arguments"""
    for i, v in enumerate(args):
        if v == name and i + 1 < len(args):
            val = args[i + 1]; del args[i:i + 2]; return val
        if v.startswith(name + "="):
            del args[i]; return v.split("=", 1)[1]
    return default


state = {"cut": [c for c in (pull(extra, "--cut") or "").split(",") if c.strip()],
         "lift": float(pull(extra, "--cam2-lift", "1.0")), "nopc": [], "late": {}, "pick": {}, "shot": [], "gain": [], "caps": [], "join": [], "ltweak": {}, "c2tweak": {}}
for n_ in ("--out", "--shapes", "--no-watch", "--plan-only"):
    if n_ in extra: sys.exit("AGENT %s is set by the loop itself; leave it out" % n_)
if a.start and os.path.exists(os.path.join(a.start, "agent_state.json")):          # a round this loop kept: carry on from what it had decided
    state = json.load(open(os.path.join(a.start, "agent_state.json"), encoding="utf-8"), object_hook=lambda d: {(int(k) if k.lstrip("-").isdigit() else k): v for k, v in d.items()})
LOG = []                                 # everything decided, in order


def say(text):
    print("AGENT " + text, flush=True); LOG.append(time.strftime("%H:%M:%S ") + text)


def make_args(st, folder=None):
    args = list(extra)
    if st["shot"]: args += ["--shot-fix=" + ",".join(st["shot"])]
    if st.get("join"): args += ["--join=" + ",".join("%.2f" % t for t in st["join"])]
    if (st["gain"] or st["caps"]) and folder:
        fx = os.path.join(folder, "review_fixes.json"); os.makedirs(folder, exist_ok=True)
        json.dump({"gain": st["gain"], "captions": st["caps"]}, open(fx, "w", encoding="utf-8"), indent=1); args += ["--fixes", fx]
    if st["cut"]: args += ["--cut", ",".join(st["cut"])]
    if abs(st["lift"] - 1.0) > 1e-6: args += ["--cam2-lift", "%.3f" % st["lift"]]
    if st.get("ltweak"): args += ["--look-tweak=" + ",".join("%s=%g" % kv for kv in sorted(st["ltweak"].items()))]
    if st.get("c2tweak"): args += ["--cam2-tweak-add=" + ",".join("%s=%g" % kv for kv in sorted(st["c2tweak"].items()))]
    if st["nopc"]: args += ["--no-pause-cut=" + ",".join("%.2f" % t for t in st["nopc"])]
    if st["late"]: args += ["--late-add=" + ",".join("%d=%.3f" % kv for kv in sorted(st["late"].items()))]
    if st["pick"]: args += ["--pick-gain=" + ",".join("%d=%+.1f" % kv for kv in sorted(st["pick"].items()))]
    return args


key_of = {}
# How far the colorist may move a slider from where the look has it, without asking. The look is the owner's: these are
# corrections, not a new look. Sliders not listed (blur, focus, tint colours, vignette) are the owner's alone.
TWEAK = {"Exposure": 0.3, "Contrast": 15, "Highlights": 20, "Shadows": 20, "Whites": 15, "Blacks": 15, "Clarity": 10, "Vibrance": 15,
         "Saturation": 10, "Temperature": 400, "Tint": 8, "Sharpening": 15, "Noise Reduction": 10}
REFUSED = []                                           # fixes the build itself turned down, as it printed them


def run_make(folder, st, shape_list, plan_only=False):
    cmd = [sys.executable, os.path.join(HERE, "make_edit.py"), take, "--out", folder, "--shapes", ",".join(shape_list), "--no-watch"] + make_args(st, folder)
    if plan_only: cmd += ["--plan-only"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    tail = []
    for line in p.stdout:
        tail = (tail + [line.rstrip()])[-30:]
        if not plan_only and line.startswith("EDIT") and "not applied" in line: REFUSED.append(line.rstrip()[5:])
        if not plan_only and line.startswith(("GRADE", "EDIT wrote", "QA ", "STEP")) and not line.startswith("QA   "): print("  " + line.rstrip()[:200], flush=True)
    if p.wait() != 0: sys.exit("AGENT the build failed:\n" + "\n".join(tail))


MEDIA = (".mp4", ".jpg", ".png", ".wav")


def carry(src, dst):
    """the working files of one round into the next: big media as hard links (no copy, and a link that is written
    again becomes a new file, so the old round is safe), small files copied. Finished videos and checks stay behind."""
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        dirs[:] = [d for d in dirs if not d.startswith("qa_")]
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in files:
            if rel == "." and "_graded_" not in f: continue                       # finished videos, plans, notes, checks
            if "_voice" in f or f.endswith(("_log.txt", "_segs.json")) or f.startswith("vignette_"): continue
            s_, d_ = os.path.join(root, f), os.path.join(dst, rel, f)
            if os.path.exists(d_): continue
            if f.lower().endswith(MEDIA):
                try: os.link(s_, d_); continue
                except OSError: pass
            shutil.copy2(s_, d_)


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
                if v == "cam1": note = "not done: on a camera 2 line the speaker is turned to that camera, and the main camera then shows a turned face (tried Dec 6: the check failed). A person decides"
                elif not T or v not in ("wide", "medium", "close"): note = "not a shot the editor can change that way"
                else: acts.append(("rv shot %.1f %s" % (T[0], v), "%s: the shot at %s -> %s" % (who, mm(float(ac["t"])), "main camera" if v == "cam1" else v), "render",
                                   lambda st, e="%.2f=%s" % (T[0], v): st.update(shot=st["shot"] + [e])))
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
                    want = float(ac["value"]); v = max(now[name] - TWEAK[name], min(now[name] + TWEAK[name], want))
                    if abs(v - now[name]) < 1e-6: note = "that is the value it has"
                    else: acts.append(("rv %s %s" % ("cam2look" if c2 else "look", name), "%s: %s %s %g -> %g%s%s" % (who, "second camera," if c2 else "the look, every camera,", name, now[name], v,
                                        " (asked for %g: over the limit of %g either way)" % (want, TWEAK[name]) if abs(v - want) > 1e-6 else "", "" if c2 else "; the whole take is graded again"), "render",
                                       lambda st, k_=name, v_=v, key_="c2tweak" if c2 else "ltweak": st[key_].update({k_: v_})))
            elif ty == "gain_span":
                A, B = to_take(float(ac["t0"]), segs), to_take(float(ac["t1"]), segs); db = max(-6.0, min(6.0, float(ac["db"])))
                if not (A and B) or A[1] != B[1]: note = "the span crosses a cut"
                else: acts.append(("rv gain %.1f" % A[0], "%s: %+.1f dB on %s to %s" % (who, db, mm(float(ac["t0"])), mm(float(ac["t1"]))), "render",
                                   lambda st, e=[round(A[0], 2), round(B[0], 2), db]: st.update(gain=st["gain"] + [e])))
            elif ty == "trim_pause":
                t = float(ac["t"]); d = next(((e0, e1) for e0, e1 in q.get("dead", []) if e0 - 1.5 <= t <= e1 + 1.5), None)
                c = dead_fix(d[0], d[1], segs) if d else None
                if not c: note = "the check did not measure a silence over 1.8 s there, so nothing was cut"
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
                if not c or not i: note = "that change of shot is not on a cut, and only a change on a cut can be taken away so far"
                elif pl["shots"][i].get("cam", 1) != pl["shots"][i - 1].get("cam", 1): note = "that change is a turn to the other camera: it stays"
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
    return acts, left


def propose(q, folder):
    """the fixes this check asks for: [(key, what it is in plain words, kind, function that changes a state)]"""
    f = files(folder); pl = json.load(open(f["plan"], encoding="utf-8"))
    segs = json.load(open(f["segs"]))["segs"] if os.path.exists(f["segs"]) else None
    acts = []
    c = q.get("cams")
    if c and c["off"] and c["b2"] > 0.05:
        new = round(min(1.4, max(0.8, state["lift"] * c["b1"] / c["b2"])), 3)
        if abs(new - state["lift"]) > 0.02:
            acts.append(("lift %.2f" % new, "second camera's brightness x%.2f (faces %.2f and %.2f)" % (new, c["b1"], c["b2"]), "render",
                         lambda st, new=new: st.update(lift=new)))
    for cam, late, n, depth in q.get("sync", []):
        if late is not None and abs(late) > 0.07:
            def fn(st, cam=cam, late=late): st["late"] = dict(st["late"], **{cam: round(st["late"].get(cam, 0.0) + late, 3)})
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
say("round 0 check: %d fail, %d warn" % score(q)[:2])
tried, kept, dropped, n = set(), [], [], 0
rev_left, rev_keys, yes_keys = [], set(), set()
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
    say("asking the experts (%s%s): %s" % (a.ai, ", the gate only, on what changed" if only_gate else "", rnd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for line in p.stdout:
        if line.startswith(("REVIEW", "PACKET all")): print("  " + line.rstrip()[:220], flush=True); LOG.append(time.strftime("%H:%M:%S ") + line.rstrip()[:220])
    if p.wait() != 0 or not os.path.exists(os.path.join(rnd, "findings.json")): say("the review did not finish: the edit stays as it is"); return None
    return rnd


while True:
    acts = propose(q, cur)
    acts = [x for x in acts if x[0] not in tried]
    if not acts and a.ai != "off" and not a.review and ai_done < int(a.ai_rounds) and (ai_done == 0 or kept):
        rnd_ = ask_experts(cur, ai_done > 0); ai_done += 1
        if rnd_:
            ra, rl_ = propose_review(rnd_, q, cur); rev_left += rl_
            rev_keys = {x[0] for x in ra}; acts = [x for x in ra if x[0] not in tried]
            fj = json.load(open(os.path.join(rnd_, "findings.json"), encoding="utf-8"))["findings"]
            w_ = ["%d:%04.1f %s: %s" % (f_["t0"] // 60, f_["t0"] % 60, f_["action"]["type"], f_["what"][:200]) for f_ in fj if f_.get("group") == "yes"]
            if w_: waiting, waiting_round, waiting_edit, waiting_q = w_, rnd_, cur, q        # a later look with none does not wipe the first one's
            status = {"auto": "the editor's to fix", "yes": "waiting for the owner's yes", "person": "left to the owner", "limit": "source limit"}
            raised += ["%d:%04.1f %s (%s)" % (f_["t0"] // 60, f_["t0"] % 60, f_["what"][:110], status.get(f_.get("group"), "known")) for f_ in fj]
            say("the review: %d fix(es) the editor can make, %d it cannot, %d wait for your yes" % (len(ra), len(rev_left), len(w_)))
            if acts: limit = max(limit, n + 1)
    if not acts and a.ask and waiting and not asked:      # what changes the words: the owner's yes or no, in a window
        asked = True; dp_ = os.path.join(waiting_round, "decisions.json")
        if not os.path.exists(dp_):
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
        ra, rev_left = propose_review(os.path.abspath(a.review), q, cur)
        rev_keys = {x[0] for x in ra}; acts = ra + [x for x in acts if x[0] not in rev_keys]
        yes_keys = {x[0] for x in ra if x[0].startswith('yes cut')}
        say("the review: %d fix(es) the editor can make, %d it cannot" % (len(ra), len(rev_left)))
    acts = [x for x in acts if x[0] not in tried]
    if not acts:
        say("nothing left that a computer can fix"); break
    if n >= limit: break
    n += 1
    nxt = out + "_r%d" % n
    if os.path.exists(nxt): sys.exit("AGENT %s is already there: give another --out" % nxt)
    carry(cur, nxt)
    base_short = shorts(json.load(open(files(cur)["plan"], encoding="utf-8")))
    trial, chosen, from_review = clone(state), [], False
    for key, what, kind, fn in acts:
        tried.add(key)
        if kind == "plan":                               # on paper first: the plan only
            t2 = clone(trial); fn(t2); run_make(nxt, t2, [first], plan_only=True)
            now_short = shorts(json.load(open(files(nxt)["plan"], encoding="utf-8")))
            ok = now_short < base_short if key.startswith("short") else now_short <= base_short
            if not ok and key.startswith("dead"):        # the trim makes a short shot: carry the shot through the cut instead of changing it there
                t3 = clone(trial); fn(t3); c0_, c1_ = [float(v) for v in t3["cut"][-1].split("-")]; t3["join"] = t3["join"] + [round((c0_ + c1_) / 2, 2)]
                run_make(nxt, t3, [first], plan_only=True)
                pl3 = json.load(open(files(nxt)["plan"], encoding="utf-8")); now_short = shorts(pl3)
                if any(s.get("join_refused") and abs(s["t0"] - c1_) < 0.05 for s in pl3["shots"]):
                    what += "; the shot could not be carried through the cut either, because he moves during that pause"
                if now_short <= base_short:
                    ok = True; what += ", the shot carried through the cut (a short dissolve, no change of size)"
                    fn = lambda st, f=fn, m=t3["join"][-1]: (f(st), st.update(join=st["join"] + [m]))
            if key.startswith("rv join") and not any(s.get("join") and abs(s["t0"] - float(key.split()[-1])) < 0.06 for s in json.load(open(files(nxt)["plan"], encoding="utf-8"))["shots"]):
                say("round %d, not done: %s (he moves during that pause, so a dissolve would show)" % (n, what)); dropped.append(what + " (he moves during that pause)"); continue
            if not ok and key not in yes_keys:
                say("round %d, not done: %s (it would leave %d shot(s) under 3 s)" % (n, what, now_short)); dropped.append(what + " (would make a shot under 3 s)"); continue
            base_short = now_short
        fn(trial); chosen.append(what); key_of[what] = key; say("round %d, trying: %s" % (n, what)); from_review = from_review or key in rev_keys
    if not chosen:
        os.rename(nxt, nxt + "_dropped"); say("round %d: no fix survived the plan check" % n); continue
    del REFUSED[:]; run_make(nxt, trial, [first])
    for r in REFUSED:                                    # asked for, but the build would not do it: say so, do not count it as fixed
        say("round %d, the build turned down: %s" % (n, r)); dropped.append("an expert's " + r)
    off = {r.split(" not applied")[0].split()[-1] for r in REFUSED if r.startswith("caption fix at ")}    # take seconds, as in the action's key
    chosen = [c for c in chosen if not (" cap" in key_of.get(c, "") and key_of[c].split()[-1] in off)]
    q2 = check(nxt)
    say("round %d check: %d fail, %d warn (before: %d fail, %d warn)" % (n, q2["fails"], q2["warns"], q["fails"], q["warns"]))
    if score(q2) < score(q) or (from_review and score(q2) <= score(q)):      # experts' fixes are not ones the check can count: no worse is enough
        state, cur, q = trial, nxt, q2; kept += chosen; say("round %d kept" % n)
        json.dump(state, open(os.path.join(cur, "agent_state.json"), "w", encoding="utf-8"))     # so a later run can start --from this round
    else:
        os.rename(nxt, nxt + "_dropped"); dropped += [c + " (the check was %s)" % ("worse" if from_review else "no better") for c in chosen]; say("round %d dropped: the check was %s" % (n, "worse" if from_review else "no better"))

# ---- the kept round: every shape, then WATCH
final = cur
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
review = ["REVIEW of %s (%s)" % (base, ver), "", "The check now: %d fail, %d warn. %s" % (score(q)[:2] + ("No AI was used; everything here was measured on this PC." if (a.ai == "off" or not ai_done) and not a.review else
           "The check is measured on this PC; the reviewers' findings came from %s." % (a.ai if ai_done else "the review you ran"),)), "",
          "Fixed by the loop:"] + (["  " + k for k in kept] or ["  nothing"]) + ["", "Tried and dropped:"] + (["  " + d for d in dropped] or ["  nothing"]) + \
         (["", "From the experts, not done by the editor:"] + ["  " + r for r in rev_left] if rev_left else []) + \
         (["", "Waiting for your yes (they change the words). To answer: run review_decide.ps1 on " + waiting_round + ", then agent_edit.py with --from " + waiting_edit + " and --review that folder:"]
          + ["  " + w for w in waiting] if waiting else []) +          (["", "Your answers on what changes the words: " + answered] if answered else []) +          ["", "Left for a person (the check's own lines):"] + (["  %s  %s" % tuple(r) for r in left] or ["  nothing"]) + \
         ["", "To build this edit again by hand: make_edit.py \"%s\" %s" % (take, " ".join('"%s"' % v if " " in v else v for v in make_args(state, final))),
          "", "The check cannot hear or judge a performance. Watch it once."]
open(os.path.join(watch, "%s REVIEW - %s.txt" % (ver, base)), "w", encoding="utf-8").write("\n".join(review) + "\n")
json.dump({"take": take, "final": final, "state": state, "kept": kept, "dropped": dropped, "log": LOG, "seconds": round(time.time() - t_start)},
          open(os.path.join(final, "agent_log.json"), "w", encoding="utf-8"), indent=1)
say("done in %.0f min: %s (%d fail, %d warn). Watch folder: %s" % ((time.time() - t_start) / 60, final, q["fails"], q["warns"], watch))
print("\n".join(review))
