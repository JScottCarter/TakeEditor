"""The review packet: everything an independent reviewer needs to judge an edit, as plain files any AI (or person)
can read. Made on this PC from measurements; no AI is called here.

    python review_packet.py make  <edit folder> [--take <name>] [--shape 16x9] [--round 1] [--sheet-width 1100]
    python review_packet.py check <edit folder>\\review\\round_1          (are the findings files valid?)

make writes <edit>\\review\\round_N\\:
  facts.json        the check's results and numbers, every shot and cut in the video's own time, captions, where the
                    script and the speech differ, level and pause per caption, lip sync, the look's sliders
  transcript.txt    the captions with times, for reading
  house_rules.md    what the owner has already decided: reviewers must not raise these again
  evidence\\         pages of the check's sheet (every shot's middle frame, then every cut before | after), sized down
  briefs\\<role>.md  one per expert: who they are, what to read, what to send back
  PASTE_<role>.md   the same as one block to paste into any chat app (Claude, ChatGPT, Copilot), for the experts
                    that read text only; the picture experts also need the evidence pages attached
  findings_schema.json, and it expects findings_<role>.json back from each expert
It prints what a review would send (characters, pictures, a rough token count) before anything is sent anywhere.

The experts: showrunner, copy-editor, mastering-engineer (text only), picture-editor, colorist (text and the evidence pages),
qa (text, the pages, and the other experts' findings: the last word). Their briefs are the .md files in experts\\ (or
.claude\\agents\\); add or remove a file to change the panel.
"""
import argparse, glob, json, os, re, subprocess, sys, wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROLES = [("showrunner", "studio-producer", "text"), ("copy-editor", "copy-editor", "text"), ("mastering-engineer", "mastering-engineer", "text"),
         ("picture-editor", "picture-editor", "pictures"), ("colorist", "colorist", "pictures"), ("qa", "qa-reviewer", "pictures")]
ACTIONS = {   # the only things the editor can do with a finding; "words" marks the ones that need the owner's yes
    "none": {}, "trim_pause": {"t": "second in the video inside the silence"}, "uncut": {"t": "second in the video of the cut to give back"},
    "shot_size": {"t": "second inside the shot", "size": "wide|medium|close: the WHOLE shot takes this size, from its start to its end. It must differ from the size of "
                                                             "the shot before and the shot after on the same camera, or the cut between them becomes a jump cut"},
    "split_shot": {"t": "second where a NEW shot should start, inside a shot: a sentence end or a pause, at least 3 s from both ends of that shot",
                   "size": "wide|medium|close: the size from t to the end of that shot. The part before t keeps its size, so pick a different one. "
                           "This is the order for a shot that runs too long, and for a shot where he moves part way through (leans in): a wider size from there on"},
    "shot_camera": {"t": "second inside the shot", "camera": "1|2"},
    "move_shot_change": {"t": "second of the change now", "to": "second it should be at"},
    "caption_break": {"t": "second the caption shows", "text": "the whole new text of that ONE caption: exactly its own words, with \\n where the line should break (two lines at most). "
                              "You may leave off up to three of its first or last words: they move to the caption before or after. Anything else is refused"},
    "caption_time": {"t": "second the caption shows now", "t0": "new start", "t1": "new end"},
    "look_tweak": {"slider": "one of Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Clarity, Vibrance, Saturation, Temperature, Tint, Sharpening, Noise Reduction",
                   "value": "the slider's new value (see look_sliders for where it is now). Changes every camera. Only a small correction is allowed; a bigger one is cut down to the limit"},
    "cam2_tweak": {"slider": "the same names", "value": "the new value for the second camera only (second_camera.tweak holds the ones it already has, the rest are the look's)"},
    # the mastering engineer: small corrections to the finished voice, measured again after each
    "voice_tone": {"part": "one of boom (100-200 Hz), box (300-600 Hz), nasal (1 kHz), presence (2-4 kHz), s (5-8 kHz)", "db": "-4 to +4, added to what is already set. Cut before you lift"},
    "voice_low_cut": {"hz": "60 to 140: thumps on P and B, rumble"}, "voice_de_ess": {"db": "1 to 8: the most a sharp S is turned down"},
    "voice_gaps": {"db": "3 to 12: how much quieter the room between the words becomes (never silence)"},
    "voice_even": {"db": "1 to 4: loud words come down toward the quiet ones"},
    "gain_span": {"t0": "second", "t1": "second", "db": "decibels of voice level: sound only, never picture brightness"},
    "cut": {"t0": "second", "t1": "second", "words": True}, "caption_text": {"t": "second the caption shows", "text": "the corrected words", "words": True},
    "pickup_needed": {"t0": "second", "t1": "second", "words": True},
    # the showrunner only: it has read the specialists' findings and decides between them
    "keep_as_is": {"against": "the showrunner only. The reviewer whose order must NOT be carried out (colorist, picture-editor or copy-editor)", "order": "the type of that order, for example look_tweak",
                   "slider": "for a look_tweak or cam2_tweak: which slider (leave out for other orders)", "t": "for other orders: the second that order points at"}}
SCHEMA = {"verdict": "ship | first_pass | no", "summary": "two sentences at most",
          "findings": [{"severity": "fail | warn | note", "t0": 127.4, "t1": 130.4, "times": "REMOVE THIS LINE. Every time, here and in an action, is a bare number of seconds in the video (127.4), not text and not 2:07; t1 equals t0 for a single moment",
                        "what": "what is wrong, in one or two plain sentences", "evidence": "the fact or page you saw it in",
                        "cannot_tell": "picture experts only, and only when true: the small sheet is not enough to judge this and the full-size frame at t0 would settle it. The editor then sends that frame and asks you once more",
                        "source_limit": "true when no software fix exists (camera, room, performance)",
                        "house_rule": "leave this out. Only if you still must mention something the house rules already settle: true, and it is set aside, not acted on",
                        "action": {"type": "one of: " + ", ".join(ACTIONS), "...": "that action's fields"}}]}
mmss = lambda t: "%d:%04.1f" % (t // 60, t % 60)


def check(folder):
    bad = 0
    for role, _, _ in ROLES:
        p = os.path.join(folder, "findings_%s.json" % role)
        if not os.path.exists(p): print("CHECK %-15s no answer from this reviewer in this folder yet (run the review first: Review Edit.bat)" % role); continue
        try:
            raw = open(p, encoding="utf-8-sig").read()
            dec, i, d = json.JSONDecoder(), raw.find("{"), None    # a chat app may wrap the JSON in words or a code fence
            while i >= 0 and d is None:
                try: d = dec.raw_decode(raw, i)[0]; d = d if isinstance(d, dict) else None
                except ValueError: pass
                i = raw.find("{", i + 1)
            if d is None: raise ValueError("no JSON object in the file")
            errs = []
            if d.get("verdict") not in ("ship", "first_pass", "no"): errs.append("verdict must be ship, first_pass or no")
            for n, f in enumerate(d.get("findings", [])):
                if f.get("severity") not in ("fail", "warn", "note"): errs.append("finding %d: severity" % (n + 1))
                if not isinstance(f.get("t0"), (int, float)): errs.append("finding %d: t0 must be a number of seconds" % (n + 1))
                act = f.get("action") or {"type": "none"}
                if act.get("type") not in ACTIONS: errs.append("finding %d: action type \"%s\" is not one the editor can do" % (n + 1, act.get("type")))
                else:
                    miss = [k for k in ACTIONS[act["type"]] if k != "words" and k not in act]
                    if miss: errs.append("finding %d: action %s is missing %s" % (n + 1, act["type"], ", ".join(miss)))
        except (ValueError, AttributeError) as e: errs = ["not JSON: %s" % e]; d = {}
        bad += bool(errs)
        print("CHECK %-15s %s" % (role, "; ".join(errs) if errs else "ok: %s, %d finding(s)" % (d.get("verdict"), len(d.get("findings", [])))))
    return bad


if len(sys.argv) > 2 and sys.argv[1] == "check": sys.exit(2 if check(os.path.abspath(sys.argv[2])) else 0)
ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["make"]); ap.add_argument("edit"); ap.add_argument("--take"); ap.add_argument("--shape", default="16x9")
ap.add_argument("--round", type=int, default=1); ap.add_argument("--sheet-width", type=int, default=1100)
ap.add_argument("--second-look", help="a JSON file {changes: [text], around_take: [take seconds], already_raised: [text]}: the packet then holds only "
                "the stretches around those changes, no pictures, and tells the reviewer what was changed and what is already settled")
a = ap.parse_args()
if a.second_look and not os.path.exists(a.second_look): sys.exit("PACKET the --second-look file is not there: %s" % a.second_look)
try: SL = json.load(open(a.second_look, encoding="utf-8-sig")) if a.second_look else None
except (OSError, ValueError) as e_: sys.exit("PACKET the --second-look file cannot be read as JSON (%s): %s" % (str(e_)[:80], a.second_look))
if SL is not None and not isinstance(SL, dict): sys.exit("PACKET the --second-look file must hold one JSON object {changes, around_take, already_raised}: %s" % a.second_look)
edit = os.path.abspath(a.edit)
# The packet is about ONE finished video. It is found by the video itself (not by a check file, which can be old or
# another take's), and the check is run again whenever it is missing or older than the video (Dec 7).
kind_ = "wide" if a.shape == "16x9" else "tall" if a.shape == "9x16" else a.shape
if not os.path.isdir(edit): sys.exit("PACKET there is no such folder: %s. Give the edit folder, the one that holds the finished video." % edit)
vids = sorted(v for v in glob.glob(os.path.join(edit, (a.take or "*") + "_" + a.shape + ".mp4")) if os.path.exists(v[:-len(a.shape) - 5] + "_edit.json"))
if not vids:
    sys.exit("PACKET there is no finished %s video%s in %s. Make the video first, then review its edit folder."
             % (kind_, " of the take " + a.take if a.take else "", edit))
if len(vids) > 1:
    sys.exit("PACKET this folder holds the videos of %d takes (%s). It needs to know which one. In the Teleprompter: pick the take, then press Review this edit. With a .bat file or the command line: add the take's name (--take <name>)."
             % (len(vids), ", ".join(os.path.basename(v)[:-len(a.shape) - 5] for v in vids)))
qj_ = vids[0][:-4] + "_QA.json"
_oldq = os.path.exists(qj_) and os.path.getmtime(qj_) < os.path.getmtime(os.path.join(HERE, "qa_edit.py"))     # the check itself has learned something since
if not os.path.exists(qj_) or os.path.getmtime(qj_) < os.path.getmtime(vids[0]) - 2 or _oldq:
    print("PACKET %s: checking the video first (a few minutes)..." % ("this edit has no check yet" if not os.path.exists(qj_) else "the check has been improved since this video was checked" if _oldq else "the check is older than the video"), flush=True)
    subprocess.call([sys.executable, os.path.join(HERE, "qa_edit.py"), vids[0], "--plan", vids[0][:-len(a.shape) - 5] + "_edit.json"])
if not os.path.exists(qj_) or os.path.getmtime(qj_) < os.path.getmtime(vids[0]) - 2:
    sys.exit("PACKET the check of %s did not finish, so there is nothing to review yet. See the lines above." % os.path.basename(vids[0]))
cands = [qj_]
name = os.path.basename(cands[0])[:-len("_QA.json")]; base = name[:-len(a.shape) - 1]
Q = json.load(open(cands[0], encoding="utf-8"))
pl = json.load(open(os.path.join(edit, base + "_edit.json"), encoding="utf-8"))
sj = os.path.join(edit, "_build", name + "_segs.json")
S = json.load(open(sj)) if os.path.exists(sj) else None
segs = S["segs"] if S else None
PKS = pl.get("pickups", [])


def et(t):
    """take second -> second in the video"""
    if not segs: return t - pl["start"] - sum(min(c1, t) - c0 for c0, c1 in pl.get("cuts", []) if c0 < t)
    for kind, s0, s1, i_, gap, e0 in segs:
        if kind == "take":
            if t < s0: return e0
            if t <= s1: return e0 + t - s0
        elif gap[0] < t < gap[1]: return e0 + (t - gap[0]) / max(1e-6, gap[1] - gap[0]) * (s1 - s0)
    return segs[-1][5] + segs[-1][2] - segs[-1][1]


out = os.path.join(edit, "review", "round_%d" % a.round)
for d in ("evidence", "briefs"): os.makedirs(os.path.join(out, d), exist_ok=True)

# ---- facts
shots = []
for n, s in enumerate(pl["shots"]):
    if "pick" in s:
        g = next((g for g in (segs or []) if g[0] == "pick" and g[3] == s["pick"]), None)
        e0, e1 = (g[5], g[5] + g[2] - g[1]) if g else (et(s["t0"]), et(s["t0"]))
    else: e0, e1 = et(s["t0"]), et(s["t1"])
    shots.append({"n": n + 1, "t0": round(e0, 2), "t1": round(e1, 2), "seconds": round(e1 - e0, 1), "size": s["size"],
                  "source": "pickup" if "pick" in s else "camera %d" % s.get("cam", 1), "starts_because": s.get("why", "")})
cuts = [{"t": round(et(c[0]), 2), "removed_seconds": round(c[1] - c[0], 2), "why": w} for c, w in zip(pl.get("cuts", []), pl.get("cut_why", []))]
secs = lambda t: (lambda h, m_, s: int(h) * 3600 + int(m_) * 60 + float(s))(*t.strip().replace(",", ".").split(":"))
caps = []
srt = os.path.join(edit, name + ".srt")
_drawn = os.path.join(edit, "_build", name + "_cues.json")      # captions burned into the picture: kept as Blender drew them
if not os.path.exists(srt) and os.path.exists(_drawn):
    # until Dec 8 a tall-only video went to the reviewers with no captions and an empty transcript
    caps = [{"t0": round(c_[0], 2), "t1": round(c_[1], 2), "lines": list(c_[2])} for c_ in json.load(open(_drawn, encoding="utf-8"))]
elif not os.path.exists(srt): srt = os.path.join(edit, base + "_16x9.srt")
if os.path.exists(srt) and not caps:
    for b in re.split(r"\n\s*\n", open(srt, encoding="utf-8").read().strip()):
        ls = b.strip().splitlines()
        if len(ls) >= 3 and "-->" in ls[1]:
            t0, t1 = [secs(v) for v in ls[1].split("-->")]; caps.append({"t0": round(t0, 2), "t1": round(t1, 2), "lines": ls[2:]})
# the voice under each caption: how loud, and the silence before it
voice = S.get("voice") if S else None
if voice and os.path.exists(voice) and caps:
    import numpy as np
    w = wave.open(voice); x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768; fs = w.getframerate(); ch = w.getnchannels(); w.close()
    if ch > 1: x = x.reshape(-1, ch).mean(axis=1)
    n10 = fs // 100; db = 20 * np.log10(np.sqrt((x[:len(x) // n10 * n10].reshape(-1, n10) ** 2).mean(axis=1)) + 1e-7)
    floor, top = np.percentile(db, 5), np.percentile(db, 95); on = db > floor + 0.35 * (top - floor)
    for c in caps:
        v = db[int(c["t0"] * 100):int(c["t1"] * 100)]; v = v[on[int(c["t0"] * 100):int(c["t1"] * 100)]]   # speech only: a pause inside a caption read as a soft line (Dec 6)
        if len(v) >= 30: c["level_db"] = round(float(np.percentile(v, 85) - top), 1)       # against the video's own loud speech: 0 is normal, -6 is a soft line
        k = int(c["t0"] * 100); j = k
        while j > 0 and not on[min(j, len(on) - 1)]: j -= 1
        if (k - j) >= 80: c["silence_before"] = round((k - j) / 100.0, 2)
diffs = []
notes = os.path.join(edit, base + "_notes.txt")
if os.path.exists(notes):
    for ln in open(notes, encoding="utf-8"):
        m = re.match(r'\s+([\d.]+)\s+script "(.*)"\s+->\s+heard "(.*)"', ln)
        if m: diffs.append({"t": round(et(float(m.group(1))), 2), "script": m.group(2), "heard_by_whisper": m.group(3)})
# A second, literal hearing (wav2vec2: the sounds as made, no tidying) where Whisper and the script differ. Whisper drops
# or loops whole phrases; most of those places were said as written, and without this the experts ask a person to
# listen to every one (Dec 6). Runs on this PC, kept beside the edit, costs no tokens.
lit_note = "no literal check was made"
if diffs and voice and os.path.exists(voice):
    lj = os.path.join(edit, "_build", name + "_literal.json"); lw = None
    if os.path.exists(lj) and os.path.getmtime(lj) >= os.path.getmtime(voice): lw = json.load(open(lj))
    else:
        try:
            sys.path.insert(0, HERE if "HERE" in globals() else os.path.dirname(os.path.abspath(__file__)))
            from literal_words import literal_words
            print("PACKET listening for the literal words (once per edit)...", flush=True)
            lw = [[round(float(t0), 2), round(float(t1), 2), str(w_)] for t0, t1, w_ in literal_words(x, fs)]
            json.dump(lw, open(lj, "w"))
        except Exception as e_: lit_note = "the literal check could not run (%s)" % str(e_).splitlines()[0][:100]
    if lw is not None:
        import difflib
        nrm = lambda t: re.sub(r"[^a-z']", "", t.lower())
        for d in diffs:
            want = [nrm(w_) for w_ in d["script"].split() if nrm(w_)]
            got = [w_ for t0, t1, w_ in lw if d["t"] - 1.0 <= t0 <= d["t"] + max(4.0, 0.6 * len(want)) + 1.0]
            d["heard_by_literal_model"] = " ".join(got)
            gn = [nrm(w_) for w_ in got]; k = 0; hit = 0
            for w_ in want:                               # the script's words, in order, each close to a literal word (its spelling is rough)
                j = next((j for j in range(k, len(gn)) if difflib.SequenceMatcher(None, w_, gn[j]).ratio() >= 0.72), None)
                if j is not None: hit += 1; k = j + 1
            d["said_as_scripted"] = (hit >= len(want) - (1 if len(want) >= 5 else 0)) if want and "(nothing)" not in d["script"] else None
        lit_note = ("heard_by_literal_model is a second model that writes the sounds as made, roughly spelled. said_as_scripted true means it heard the "
                    "script's words in order there: treat that place as fine and do not raise it. false means both models doubt it: that is worth a finding. null means Whisper heard extra words the script does not have: read the literal words to see whether something was said twice. "
                    "The literal model spells roughly, so a slip inside one word (a wrong ending) can still read true")
c2tw = {}
for g in glob.glob(os.path.join(edit, base + "_cam2_graded_*.mp4.json")):
    try: c2tw = {kv.split("=")[0].strip(): float(kv.split("=")[1]) for kv in (json.load(open(g, encoding="utf-8")).get("tweak") or "").split(",") if "=" in kv}
    except ValueError: pass
look = {}
for g in glob.glob(os.path.join(edit, base + "_graded_*.mp4.json")):
    try:
        _st = json.load(open(g, encoding="utf-8")); look = dict(_st.get("look", {}))
        # The values this video was really graded with: the look file's, with the fix loop's corrections on top. Until
        # Dec 13 only the file's were given, so a colorist asking for "a little more" ordered LESS than was already on
        # (Exposure 0.95 against 0.96 in use, shown as 0.81).
        for kv in (_st.get("tweak") or "").split(","):
            if "=" in kv: look[kv.split("=")[0].strip()] = float(kv.split("=")[1])
    except ValueError: pass
if SL:                                           # a second look: only what changed is sent (Dec 6)
    near = [et(t) for t in SL.get("around_take", [])]
    by = lambda t0, t1=None: any(t0 - 20 <= n_ <= (t0 if t1 is None else t1) + 20 for n_ in near)
    shots = [s for s in shots if by(s["t0"], s["t1"])]; cuts = [c for c in cuts if by(c["t"])]
    caps = [c for c in caps if by(c["t0"], c["t1"])]; diffs = [d for d in diffs if by(d["t"])]
try: POLISH_ = json.load(open(os.path.join(a.edit if os.path.isdir(a.edit) else os.path.dirname(a.edit), "review_fixes.json"), encoding="utf-8")).get("polish") or {}
except (OSError, ValueError, AttributeError): POLISH_ = {}
facts = {"video": name + ".mp4", "length_seconds": round(Q.get("length", 0), 1), "frame": S["frame"] if S else None,
         "times": "every time here is seconds from the start of the finished video",
         "check": {"fails": Q["fails"], "warns": Q["warns"], "lines": Q["results"]},
         "lip_sync": pl.get("sync", []), "shots": shots, "cuts": cuts,
         "pickups": [{"t0": s["t0"], "t1": s["t1"]} for s in shots if s["source"] == "pickup"],
         "captions": caps, "script_vs_speech": diffs,
         "sound": dict(Q.get("sound") or {}, note="measured on the finished sound, after the editor's clean-up and loudness. No reviewer can hear: these numbers stand in for ears",
                       polish_already_set=POLISH_) if Q.get("sound") else None,
         "script_vs_speech_note": "Whisper's hearing is imperfect: a difference is a place to doubt, not a proven mistake. " + lit_note,
         "look_sliders": look, "second_camera": dict({k: pl["cam2"][k] for k in ("gain", "sat", "spans_from") if k in pl.get("cam2", {})}, tweak=c2tw) if pl.get("cam2") else None}
# What is known about the source, and what the editor did to it: a reviewer must not guess at the room or the gear, and
# must be able to tell a fault the edit caused from one that was in the recording.
_here = bool(re.search(r"_take_\d+", base))
facts["source"] = {
    "recorded_with_the_teleprompter_on_the_owners_pc": _here,
    "about": ("Recorded on the owner's PC with its camera and microphone." if _here else
              "A finished recording from somewhere else (for example a studio, a phone or another program). Nothing is known about its room, camera, "
              "microphone or lighting, and it may already have been graded and mastered."),
    "picture_size": pl.get("size"), "finished_frame": S["frame"] if S else None,
    "what_the_editor_did": {
        "look_applied": bool(look) or bool(glob.glob(os.path.join(edit, base + "_graded*.mp4"))),
        "sound_settings_for_the_owners_microphone_applied": os.path.exists(os.path.join(edit, "_build", name + "_voice_clean.wav")),
        "picture_moved_against_the_sound_seconds": pl.get("picture_late", 0.0),
        "pieces_cut_out": len(pl.get("cuts", [])), "shots": len(pl.get("shots", []))}}
if SL:
    facts["second_look"] = {"note": "This is a second look after fixes. shots, cuts, captions and script_vs_speech hold only the 20 seconds each side of a change; "
                                    "the check lines cover the whole video. Times in already_raised are from the cut before the fixes and may have moved a second or two.",
                            "changed_at": [round(n_, 1) for n_ in near], "changes": SL.get("changes", []), "already_raised": SL.get("already_raised", [])}
json.dump(facts, open(os.path.join(out, "facts.json"), "w", encoding="utf-8"), indent=1)
open(os.path.join(out, "transcript.txt"), "w", encoding="utf-8").write(
    "\n".join("[%s] %s" % (mmss(c["t0"]), " / ".join(c["lines"])) for c in caps) + "\n")
json.dump({"reply_with_exactly_this_shape": SCHEMA, "actions": ACTIONS}, open(os.path.join(out, "findings_schema.json"), "w", encoding="utf-8"), indent=1)

# ---- house rules: the editor's own, then the project's (beside the takes folder), then this edit's
rules = []
for p in (os.path.join(HERE, "house_rules.md"), os.path.join(os.path.dirname(edit), "house_rules.md"), os.path.join(edit, "house_rules.md")):
    if os.path.exists(p): rules.append(open(p, encoding="utf-8").read().strip())
rules_text = "\n\n".join(rules) or "No house rules were given."
open(os.path.join(out, "house_rules.md"), "w", encoding="utf-8").write(rules_text + "\n")

# ---- evidence: the check's sheet in pages a model can read
pages = []; SOURCE_PAGE = 0
sheet = os.path.join(edit, name + "_QA.jpg")
if os.path.exists(sheet) and not SL:
    from PIL import Image
    im = Image.open(sheet).convert("RGB"); k = a.sheet_width / im.size[0]
    im = im.resize((a.sheet_width, int(im.size[1] * k)), Image.LANCZOS)
    page_h = int(a.sheet_width * 0.9)
    for n, y in enumerate(range(0, im.size[1], page_h)):
        p = os.path.join(out, "evidence", "sheet_page_%02d.jpg" % (n + 1)); im.crop((0, y, im.size[0], min(im.size[1], y + page_h))).save(p, quality=80); pages.append(p)
    # the recording as it came, so a reviewer can see what the edit did to it (same kind of sheet, a frame every 10 s)
    src_sheets = glob.glob(os.path.join(edit, "_build", base, "source", "*_QA.jpg"))
    if src_sheets:
        im = Image.open(src_sheets[0]).convert("RGB"); k = a.sheet_width / im.size[0]
        im = im.resize((a.sheet_width, int(im.size[1] * k)), Image.LANCZOS)
        p = os.path.join(out, "evidence", "sheet_page_%02d.jpg" % (len(pages) + 1)); im.crop((0, 0, im.size[0], min(im.size[1], page_h))).save(p, quality=80); pages.append(p)
        SOURCE_PAGE = len(pages)

# ---- briefs
def role_text(fname):
    for d in (os.path.join(HERE, "experts"), os.path.join(HERE, ".claude", "agents")):
        p = os.path.join(d, fname + ".md")
        if os.path.exists(p): return re.sub(r"^---.*?---\s*", "", open(p, encoding="utf-8").read(), flags=re.S).strip()
    return "You review this video as the %s." % fname


total_chars, total_imgs = 0, 0
facts_text = json.dumps(facts, separators=(",", ":"))
for role, fname, tier in ROLES:
    has = ["facts.json (the measurements; trust them over your impression)", "transcript.txt", "house_rules.md (settled: do not raise these)"]
    if tier == "pictures" and pages: has.append("evidence\\sheet_page_NN.jpg (%d pages: every shot's middle frame with its numbers, then every cut as before | after%s)" % (
        len(pages), "; page %02d is THE SOURCE as it came, before any editing: compare the edit with it" % SOURCE_PAGE if SOURCE_PAGE else ""))
    if role == "showrunner": has.append("findings_copy-editor.json, findings_mastering-engineer.json, findings_picture-editor.json and findings_colorist.json, when they are there: what the specialists ordered. "
                                        "You rule between them. To stop an order of theirs, your finding's action must be keep_as_is naming that reviewer and that order. "
                                        "With action none their order is still carried out")
    if role == "qa": has.append("findings_<role>.json from the other experts, the showrunner's among them, when they are there: you are the last, independent check. "
                                "Confirm or add, and give the final verdict")
    body = ("%s\n\n## This review\nYou are one of several independent reviewers. You did not make this video. Judge the work, never the speaker's performance "
            "unless a line is unusable.\nYou cannot play the video or hear it: you have measurements%s. Say so when a judgement would need eyes or ears on the real thing.\n\n"
            "You have:\n%s%s\n\n## House rules\n%s\n\n## What to send back\nOnly a JSON object, nothing before or after it, in this shape:\n%s\n\n"
            "Rules for it:\n- Times are seconds in the finished video.\n- One finding per fault. No praise. Nothing the house rules settle.\n"
            "- action.type must be one of the editor's actions, with its fields:\n%s\n- Use \"none\" when no listed action fixes it, and say what would in \"what\".\n"
            "- Mark source_limit true when the recording itself is the cause and software cannot fix it.\n"
            "- You know nothing about where or how this was recorded (the room, the camera, the microphone, the lights) beyond what facts.json says under source. "
            "Do not guess at equipment or surroundings, and give no advice about them.\n"
            "- facts.json holds the check's own lines (PASS, WARN, FAIL). The owner has read them. Do not hand one back as a finding: raise it only when you add "
            "what to do about it in this edit.\n"
            "- Ask of every fault: did the edit cause it, or was it in the recording? facts.json under source says what the editor did to the picture and the sound, "
            "and the check's lines that start 'against the source' compare the two.\n"
            "- If you have no pictures you cannot judge the picture, and you can never judge how it sounds: do not write findings about either from the numbers alone.\n"
            "- A finding the house rules settle is set aside and wastes the owner's time: leave it out.\n"
            "- Save your reply as findings_%s.json in this folder.\n") % (
                role_text(fname), " and still frames" if tier == "pictures" and pages else " only", "\n".join("- " + h for h in has),
                "" if not SL else "\n\n## This is a second look\nThe video was reviewed once and the editor then made the fixes listed in facts.json under second_look.changes. "
                "Raise only: a fix that did not work, a fix that made something worse, or a new fault a fix caused. Everything in second_look.already_raised is known "
                "and is fixed, waiting for the owner, or left to the owner: do not raise it again. No findings is a good answer.", rules_text,
                json.dumps(SCHEMA, indent=1), "\n".join("  - %s: %s%s" % (k, ", ".join(x for x in v if x != "words") or "no fields", "  (needs the owner's yes)" if v.get("words") else "") for k, v in ACTIONS.items()), role)
    if not facts["source"]["what_the_editor_did"]["look_applied"]:
        body = body.replace("- If you have no pictures you cannot judge", "- No look was put on this video: the picture is the recording's own, kept on purpose. "
                            "Brightness and colour ranges in your brief are for the owner's own camera and do not apply here; the source page is the only reference. "
                            "Do not propose look_tweak or cam2_tweak, and do not call the face dark, bright or off-colour unless the edit differs from the source.\n"
                            "- If you have no pictures you cannot judge", 1)
    lane_ = {"colorist": "the look only (look_tweak, cam2_tweak). Words, captions, pauses and cuts are other reviewers' jobs: leave them out",
             "picture-editor": "framing and shot changes only (shot_size, split_shot, shot_camera, move_shot_change). Words, captions, pauses and colour are other reviewers' jobs: leave them out",
             "showrunner": "the whole video as the viewer meets it (the opening, the pace, the ending), and the last word between the specialists. You have their findings: "
                           "where two of them order different things for the same place, give the order you choose yourself, as an action (yours is the one carried out). "
                           "Where an order of theirs would hurt the video, stop it with keep_as_is: writing 'I overrule' in a finding with no order changes nothing. "
                           "You have no pictures: rule on a framing or colour order from the measurements and the specialists' own reasons, and where those do not settle it, say so and leave both for the owner. "
                           "Do not repeat a specialist's finding you agree with: it is carried out without you",
             "qa": "the gate: the final, independent check. You have every other reviewer's findings, the showrunner's rulings among them. You do not decide between reviewers and you cannot "
                   "stop an order (keep_as_is is not yours). Report what all of them missed, with the fix as an action where the list has one. "
                   "Where you think a ruling of the showrunner is wrong, say so in a finding with action none: the owner reads it",
             "mastering-engineer": "the sound of the finished voice only (voice_tone, voice_low_cut, voice_de_ess, voice_gaps, voice_even, gain_span), from facts.json \"sound\". "
                                   "Words, captions, pauses, cuts and the picture are other reviewers' jobs: leave them out. Where every number is inside its limit, return no findings",
             "copy-editor": "the words and the captions only. Framing and colour are other reviewers' jobs: leave them out"}.get(role)
    if lane_: body = body.replace("- If you have no pictures you cannot judge", "- Your job here is " + lane_ + ".\n- If you have no pictures you cannot judge", 1)
    body = body.replace("- If you have no pictures you cannot judge", "- You give orders and the editor carries them out exactly as given; it does not think. If you can name the fix "
                        "and it is in the list of actions, give it as the action: a finding that describes a fix in words but has action none changes nothing. "
                        "Before you give an order, picture the video after it: an order that leaves two shots of the same size on either side of a cut, or a shot under 3 s, makes a new fault.\n"
                        "- If you have no pictures you cannot judge", 1)
    body = body.replace("- If you have no pictures you cannot judge", "- The words are the owner's script, read as he meant to. Never propose cutting or rewording a complete, "
                        "cleanly spoken sentence because of what it says or how it sells: a cut is for a stumble, a restart, a repeat, an unspoken line or dead air.\n"
                        "- A caption line may run to 46 characters when that keeps a sentence in one caption: do not raise a line of 46 or fewer for its length.\n"
                        "- If you have no pictures you cannot judge", 1)
    if kind_ == "tall": body = body.replace("- If you have no pictures you cannot judge", "- This is the tall video: its captions are drawn on the picture, up to 40 characters a line and up to three lines. Three lines is not a fault.\n- If you have no pictures you cannot judge", 1)
    body = body.replace("- If you have no pictures you cannot judge", "- A shot_size action must name a size different from the one the shot has now (facts.json, shots).\n"
                        "- If you have no pictures you cannot judge", 1)
    open(os.path.join(out, "briefs", role + ".md"), "w", encoding="utf-8").write(body)
    paste = body + "\n\n## facts.json\n" + facts_text + "\n"
    open(os.path.join(out, "PASTE_%s.md" % role), "w", encoding="utf-8").write(paste)
    n_img = len(pages) if tier == "pictures" else 0
    total_chars += len(paste); total_imgs += n_img
    print("PACKET for the %s: about %d pages of text%s  (%d characters, about %d tokens)" % (role, max(1, round(len(paste) / 3000.0)), " and %d pictures" % n_img if n_img else "", len(paste), len(paste) // 4 + n_img * int(a.sheet_width * a.sheet_width * 0.9 / 750)))
print("PACKET all six reviewers together: about %d tokens of reading. The three that read text only: about %d." % (
    total_chars // 4 + total_imgs * int(a.sheet_width * a.sheet_width * 0.9 / 750), sum(len(open(os.path.join(out, "PASTE_%s.md" % r), encoding="utf-8").read()) for r, _, t in ROLES if t == "text") // 4))
print("PACKET wrote", out)
