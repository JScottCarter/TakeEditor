"""Send a review packet to the experts with the AI you already have, and merge what they say.

    python review_run.py <edit folder> [--round 1] [--provider manual|claude_code|anthropic_api|openai_api]
                         [--experts showrunner,copy-editor] [--tier text|pictures] [--model <name>] [--api-url <address>]
                         [--key-file <file>] [--token-budget 200000] [--yes] [--merge-only]

The packet (review_packet.py make) is built first if it is not there. Then, per provider:
  manual       nothing is sent. It tells you which PASTE_<role>.md to paste into any chat app (Claude, ChatGPT,
               Copilot) and where to save each reply (findings_<role>.json). Run again with --merge-only after.
  claude_code  runs the Claude Code program ("claude") once per expert, each in its own fresh session, in the packet
               folder, allowed to read files and nothing else. It uses the login Claude Code already has: this
               editor never sees, asks for or stores a key.
  anthropic_api  sends each expert's PASTE file (and, for picture experts, the sheet pictures) straight to Anthropic's
               Messages API. Model: opus (the default), sonnet, haiku, or a full model name.
  openai_api   the same over the "chat completions" form that OpenAI, Ollama and LM Studio all speak. --model is
               required. For a model on this PC: --api-url http://localhost:11434/v1 (Ollama) and no key at all.
  The two API providers read the key from the environment (ANTHROPIC_API_KEY / OPENAI_API_KEY) or from a one-line
  text file you make yourself: --key-file, or <your user folder>\\.takeeditor\\anthropic_key.txt / openai_key.txt.
  The key is never asked for, printed, logged or copied anywhere.
--tier text (the default) runs only the experts that read text; --tier pictures adds the ones that look at frames.
Before anything is sent it prints the estimate and stops if it is over --token-budget (or asks, without --yes).
What was sent and what it cost is logged in <round>\\review_log.json.

Then it merges: findings.json (every valid finding, sorted by time, duplicates joined) and REVIEW.md, in lists: the
editor can fix these itself, these need your yes (they change words), the reviewers disagree (two different fixes
for the same place: neither is applied, you pick), for a person, the recording itself (no software can fix them),
and set aside (the reviewer marked it as settled by the house rules, or it names the quoted words of a rule: never
acted on, still listed so you can see it).
"""
import argparse, base64, glob, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--round", type=int, default=1); ap.add_argument("--provider", default="manual", choices=["manual", "claude_code", "anthropic_api", "openai_api", "command"])
ap.add_argument("--command", help="for --provider command: a command line that reads the brief on its standard input and prints the reply. "
                "{prompt_file} is replaced by a file holding the same brief, {pictures} by the sheet pages (quoted, space between), {folder} by the round folder")
ap.add_argument("--experts"); ap.add_argument("--tier", default="pictures", choices=["text", "pictures"]); ap.add_argument("--model")
ap.add_argument("--api-url"); ap.add_argument("--key-file")
ap.add_argument("--token-budget", type=int, default=200000); ap.add_argument("--yes", action="store_true"); ap.add_argument("--merge-only", action="store_true")
ap.add_argument("--shape", help="16x9 or 9x16; left out, the wide video when the edit has one, else the tall one"); ap.add_argument("--take")
ap.add_argument("--no-full-frames", action="store_true", help="do not send a full-size frame when a picture expert says the small sheet is not enough (cannot_tell)")
ap.add_argument("--second-look", help="passed to review_packet.py: a second look that holds only what changed since the last review")
ap.add_argument("--from-settings", action="store_true", help="the .bat's way in: provider, model and the rest from editor_settings.json (Claude Code when it names none), "
                "a new round folder, and the yes/no window at the end when a fix would change the words")
ap.add_argument("--decide", action="store_true", help="after the merge, open the tick-box window when a fix would change the words (Review Edit.bat)")
ap.add_argument("--gui", action="store_true", help="review_window.ps1's way in: as --from-settings, but the window does the explaining, the asking and the opening of the notes")
a = ap.parse_args()
edit = os.path.abspath(a.edit)
if not a.shape:      # an upright recording has a tall video only (make_edit.py makes no wide one from it)
    import glob as _glob
    _pre = os.path.join(_glob.escape(edit), (_glob.escape(a.take) if a.take else "*"))
    a.shape = "9x16" if not _glob.glob(_pre + "_16x9.mp4") and _glob.glob(_pre + "_9x16.mp4") else "16x9"
if a.gui: a.from_settings = True
if a.from_settings:
    SET = {}
    for sp_ in (os.path.join(HERE, "editor_settings.json"), os.path.join(os.path.dirname(edit), "editor_settings.json")):
        if not os.path.exists(sp_): continue
        try: SET.update(json.load(open(sp_, encoding="utf-8-sig")))
        except (ValueError, TypeError) as e_: sys.exit("REVIEW the settings file %s cannot be read (%s). Fix it or move it away. Nothing was sent." % (sp_, e_))
    AIS_ = ["claude_code", "anthropic_api", "openai_api", "command", "manual"]
    # A wrong or switched-off "ai" never falls back to a service (until Dec 7 a typo here went to Claude Code).
    if SET.get("ai") == "off":
        sys.exit("REVIEW the AI is switched off in editor_settings.json (\"ai\": \"off\"), so nothing is sent and there is no review. "
                 "To use one, set \"ai\" to one of: %s. To paste it into a chat yourself, use Review Edit.bat." % ", ".join(AIS_[:4]))
    if SET.get("ai") is not None and SET["ai"] not in AIS_:
        sys.exit("REVIEW \"ai\" in editor_settings.json is \"%s\", which is not one of: %s. Nothing was sent." % (SET["ai"], ", ".join(AIS_[:4])))
    a.provider = SET.get("ai") or "claude_code"                     # no setting at all: Claude Code, as the .bat and the READ ME say
    a.model, a.api_url, a.command, a.experts = SET.get("ai_model"), SET.get("ai_url"), SET.get("ai_command"), SET.get("ai_experts")
    if isinstance(a.experts, list): a.experts = ",".join(str(e_) for e_ in a.experts)
    if not str(SET.get("token_budget", 200000)).isdigit(): sys.exit("REVIEW \"token_budget\" in editor_settings.json must be a whole number. Nothing was sent.")
    a.tier, a.token_budget = SET.get("ai_tier", "pictures"), int(SET.get("token_budget", 200000))
    if a.tier not in ("text", "pictures"): sys.exit("REVIEW \"ai_tier\" in editor_settings.json is \"%s\"; it must be \"text\" or \"pictures\". Nothing was sent." % a.tier)


def stale(folder):
    """True when a round's packet no longer describes the edit: another take, or the video, its check or its plan changed after the packet was made."""
    fp_ = os.path.join(folder, "facts.json")
    try: vid_ = json.load(open(fp_, encoding="utf-8"))["video"]
    except (OSError, ValueError, KeyError): return True
    if a.take and vid_ != a.take + "_" + a.shape + ".mp4": return True
    v_ = os.path.join(edit, vid_)
    if not os.path.exists(v_): return True
    # the check file is left out: the packet writes it itself, and a fresh check of the same video changes nothing in it
    return any(os.path.exists(p_) and os.path.getmtime(p_) > os.path.getmtime(fp_) + 2 for p_ in (v_, v_[:-len(a.shape) - 5] + "_edit.json"))


# Which round. Named with --round: that one. Otherwise the newest; a new one when the newest is finished, or was made
# for an earlier version of the edit (until Dec 7 an old packet could be sent after a rebuild).
ROUND_NAMED = any(x == "--round" or x.startswith("--round=") for x in sys.argv)
have_ = sorted(int(d_[6:]) for d_ in (os.listdir(os.path.join(edit, "review")) if os.path.isdir(os.path.join(edit, "review")) else []) if d_.startswith("round_") and d_[6:].isdigit())
if not ROUND_NAMED:
    a.round = have_[-1] if have_ else 1
    last_ = os.path.join(edit, "review", "round_%d" % a.round)
    if have_ and not a.merge_only and (os.path.exists(os.path.join(last_, "findings.json")) or stale(last_)): a.round += 1
rnd = os.path.join(edit, "review", "round_%d" % a.round)
if ROUND_NAMED and not a.merge_only and os.path.exists(os.path.join(rnd, "facts.json")) and not os.path.exists(os.path.join(rnd, "findings.json")) and stale(rnd):
    sys.exit("REVIEW round %d was made for an earlier version of this edit (or another take). Give a new --round, or leave --round out." % a.round)
if a.merge_only and not glob.glob(os.path.join(rnd, "findings_*.json")):
    sys.exit("REVIEW there are no saved replies in %s yet, so there is nothing to merge." % rnd)
if a.from_settings and not a.gui:                                   # the window a button or a .bat opens: say what it is before anything runs
    who = {"claude_code": "Claude Code (your own sign-in)", "anthropic_api": "the Claude API", "openai_api": a.api_url or "the OpenAI API", "command": "the program named in editor_settings.json", "manual": "nobody (you paste it yourself)"}.get(a.provider, a.provider)
    bar = "=" * 78
    for ln in (bar, " REVIEW THIS EDIT", " Edit folder: " + edit, "",
               " What this window does, in order:",
               "  1. This PC checks the finished video, if it has not been checked yet (a few minutes).",
               "     Nothing leaves the PC in this step.",
               "  2. It lists what would be sent to your AI: " + who + ".",
               "     Then it asks y or n. NOTHING IS SENT UNLESS YOU TYPE y.",
               "  3. The AI's notes are saved as REVIEW.md in this edit's review folder and opened for you.",
               "", " The video and the edit are not changed. Close this window at any time to stop.", bar, ""): print(ln, flush=True)
sys.path.insert(0, HERE)
TIERS = {"showrunner": "text", "copy-editor": "text", "mastering-engineer": "text", "picture-editor": "pictures", "colorist": "pictures", "qa": "pictures"}
ORDER = list(TIERS)
mmss = lambda t: "%d:%04.1f" % (t // 60, t % 60)

if not os.path.exists(os.path.join(rnd, "facts.json")):
    cmd = [PY, os.path.join(HERE, "review_packet.py"), "make", edit, "--round", str(a.round), "--shape", a.shape] + (["--take", a.take] if a.take else []) + (["--second-look", a.second_look] if a.second_look else [])
    if subprocess.call(cmd): sys.exit("REVIEW the measurements for the reviewers could not be put together: the line above says why. Nothing was sent.")
# The sound engineer cannot hear: it could only hand the check's sound lines back (Dec 7: "use a better microphone" on a studio video).
# It runs only when named (--experts, or "ai_experts" in the settings).
experts = [e.strip() for e in a.experts.split(",")] if a.experts else [e for e in ORDER if (a.tier == "pictures" or TIERS[e] == "text")]
bad = [e for e in experts if e not in TIERS]
if bad: sys.exit("REVIEW no such expert: %s (there are: %s)" % (", ".join(bad), ", ".join(ORDER)))
pages = sorted(os.listdir(os.path.join(rnd, "evidence"))) if os.path.isdir(os.path.join(rnd, "evidence")) else []
facts_n = os.path.getsize(os.path.join(rnd, "facts.json"))


def estimate(e):
    n = os.path.getsize(os.path.join(rnd, "briefs", e + ".md")) + facts_n + os.path.getsize(os.path.join(rnd, "transcript.txt"))
    return n // 4 + (len(pages) * 1300 if TIERS[e] == "pictures" else 0)


def parse(text):
    """the first whole JSON object in a reply (a code fence before it or a closing remark after it do not matter)"""
    dec, i = json.JSONDecoder(), text.find("{")
    while i >= 0:
        try:
            d_ = dec.raw_decode(text, i)[0]
            if isinstance(d_, dict): return d_
        except ValueError: pass
        i = text.find("{", i + 1)
    return None


def ask_(prompt):
    try: return input(prompt)
    except EOFError: return ""                                       # nobody there to answer: that is a no


def num(v):
    """A time as experts write it: 127.4, "127.4" or "2:07.4"."""
    if isinstance(v, bool): return None
    if isinstance(v, (int, float)): return float(v)
    m = re.fullmatch(r"\s*(?:(\d+):)?(-?\d+(?:\.\d+)?)\s*s?\s*", v) if isinstance(v, str) else None
    return (int(m.group(1) or 0) * 60 + float(m.group(2))) if m else None


FOLLOW = {}                                                         # expert -> (text, [full-size frames]): the second question, when it could not tell
TAIL = "\n\nYour whole reply must be the JSON object and nothing else."


def full_frames(e, ct):
    """the finished video's own frame at each finding's second, full size, through Blender (no other program is needed)"""
    blender = next((c for c in (os.environ.get("TELEPROMPTER_BLENDER", ""), os.path.join(HERE, "..", "Blender", "blender-5.2.3", "blender.exe")) if c and os.path.exists(c)), None)
    video = os.path.join(edit, json.load(open(os.path.join(rnd, "facts.json"), encoding="utf-8"))["video"])
    if not blender or not os.path.exists(video): return []
    out = os.path.join(rnd, "evidence_full"); os.makedirs(out, exist_ok=True)
    names = ["%s_%07.2f.jpg" % (e, num(f["t0"])) for f in ct]
    grab = os.path.join(out, "_grab.py")
    open(grab, "w", encoding="utf-8").write("""import bpy, sys, json, os
a = sys.argv[sys.argv.index("--") + 1:]; video, out = a[0], a[1]; jobs = json.loads(a[2])
sc = bpy.context.scene; sed = sc.sequence_editor_create()
st = sed.strips.new_movie("v", video, channel=1, frame_start=1)
el = st.elements[0]; w, h = el.orig_width, el.orig_height
fps = getattr(st, "fps", 0) or 30.0
sc.render.fps, sc.render.fps_base = int(round(fps)), 1
k = min(1.0, 1568.0 / max(w, h))
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = int(w * k) // 2 * 2, int(h * k) // 2 * 2, 100
st.transform.scale_x = st.transform.scale_y = k
n = st.frame_final_duration
sc.view_settings.view_transform = "Standard"
sc.render.image_settings.media_type = "IMAGE"; sc.render.image_settings.file_format = "JPEG"; sc.render.image_settings.quality = 90
for t, name in jobs:
    sc.frame_set(max(1, min(n, int(round(t * fps)) + 1))); sc.render.filepath = os.path.join(out, name); bpy.ops.render.render(write_still=True)
""")
    subprocess.run([blender, "-b", "--factory-startup", "-P", grab, "--", video, out, json.dumps([[num(f["t0"]), n_] for f, n_ in zip(ct, names)])],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [os.path.join(out, n_) for n_ in names if os.path.exists(os.path.join(out, n_))]


def run_claude(e):
    exe = shutil.which("claude")
    brief = open(os.path.join(rnd, "briefs", e + ".md"), encoding="utf-8").read()
    prompt = (brief + "\n\nThe files named above are in the current folder. Read them with the Read tool (facts.json first"
              + (", then every picture in evidence\\" if TIERS[e] == "pictures" and pages else "") + "). You cannot write files: "
              "your whole reply must be the JSON object and nothing else.")
    if e in FOLLOW: prompt = FOLLOW[e][0] + "\n\nThe frames are in this folder; read each with the Read tool first: " + ", ".join(os.path.relpath(p_, rnd) for p_ in FOLLOW[e][1]) + "." + TAIL
    cmd = [exe, "-p", "--output-format", "json", "--model", a.model, "--tools", "Read,Glob", "--allowedTools", "Read,Glob",
           "--permission-prompts", "none", "--strict-mcp-config", "--setting-sources", "user", "--no-session-persistence"]
    out = {"expert": e, "ok": False}
    for attempt in (1, 2):                                          # a reply that is not valid JSON gets one more try
        t = time.time()
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=rnd)
        out["seconds"] = round(time.time() - t)
        try: R = json.loads(p.stdout)
        except ValueError: out["error"] = (p.stderr or p.stdout or "no reply")[-400:]; continue
        u = R.get("usage") or {}
        out["tokens_in"] = out.get("tokens_in", 0) + sum(u.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        out["tokens_out"] = out.get("tokens_out", 0) + u.get("output_tokens", 0)
        out["cost_usd"] = round(out.get("cost_usd", 0) + (R.get("total_cost_usd") or 0), 4)
        if R.get("is_error"): out["error"] = str(R.get("result"))[:400]; break
        try: d = parse(R.get("result") or "")
        except ValueError: d = None
        if d and "findings" in d:
            json.dump(d, open(os.path.join(rnd, "findings_%s.json" % e), "w", encoding="utf-8"), indent=1); out["ok"] = True; out.pop("error", None); break
        out["error"] = "the reply was not the JSON asked for"; prompt += "\n\nYour last reply was not a JSON object. Reply with the JSON object only."
    return out


def run_cmd(e):
    """Any program that takes a prompt and prints an answer (another AI's command-line tool, a local model): one run per expert."""
    text = open(os.path.join(rnd, "PASTE_%s.md" % e), encoding="utf-8").read()
    if e in ("qa", "showrunner"):                                   # these two read what the others found (the gate also reads the showrunner)
        for o in ORDER:
            if o == e or o == "qa": continue
            fp = os.path.join(rnd, "findings_%s.json" % o)
            if os.path.exists(fp): text += "\n\n## findings_%s.json\n" % o + open(fp, encoding="utf-8-sig").read()
    text += "\n\nYour whole reply must be the JSON object and nothing else."
    pf =os.path.join(rnd, "prompt_%s.txt" % e); out = {"expert": e, "ok": False}
    pics = " ".join('"%s"' % os.path.join(rnd, "evidence", f) for f in pages) if TIERS[e] == "pictures" else ""
    if e in FOLLOW: text = FOLLOW[e][0] + TAIL; pics = " ".join('"%s"' % p_ for p_ in FOLLOW[e][1])
    for attempt in (1, 2):
        open(pf, "w", encoding="utf-8").write(text)
        line = a.command.replace("{prompt_file}", '"%s"' % pf).replace("{pictures}", pics).replace("{folder}", '"%s"' % rnd)
        t = time.time()
        try: p = subprocess.run(line, shell=True, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=rnd, timeout=1800)
        except subprocess.TimeoutExpired: out["error"] = "no answer in 30 minutes"; break
        out["seconds"] = round(time.time() - t)
        try: d = parse(p.stdout or "")
        except ValueError: d = None
        if d and "findings" in d:
            json.dump(d, open(os.path.join(rnd, "findings_%s.json" % e), "w", encoding="utf-8"), indent=1); out["ok"] = True; out.pop("error", None); break
        out["error"] = "the reply was not the JSON asked for" if (p.stdout or "").strip() else "the command printed nothing (%s)" % ((p.stderr or "exit %d" % p.returncode).strip()[-200:])
        text += "\n\nYour last reply was not a JSON object. Reply with the JSON object only."
    return out


CLAUDE = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
FALLBACK = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")   # models that take "fallbacks"
API = a.provider.endswith("_api")
if a.provider == "claude_code": a.model = a.model or "sonnet"
if a.provider == "anthropic_api": a.model = CLAUDE.get(a.model or "opus", a.model)
BASE = (a.api_url or os.environ.get("ANTHROPIC_BASE_URL" if a.provider == "anthropic_api" else "OPENAI_BASE_URL")
        or ("https://api.anthropic.com" if a.provider == "anthropic_api" else "https://api.openai.com/v1")).rstrip("/")


def api_key():
    """From the environment or a file the user made. Never printed, logged or written anywhere."""
    name = "ANTHROPIC_API_KEY" if a.provider == "anthropic_api" else "OPENAI_API_KEY"
    if os.environ.get(name): return os.environ[name].strip()
    f = a.key_file or os.path.join(os.path.expanduser("~"), ".takeeditor", name.split("_")[0].lower() + "_key.txt")
    return open(f, encoding="utf-8-sig").read().strip() if os.path.exists(f) else ""


def post(url, headers, body):
    req = urllib.request.Request(url, json.dumps(body).encode("utf-8"), dict(headers, **{"Content-Type": "application/json"}))
    try:
        with urllib.request.urlopen(req, timeout=900) as r: return json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as x:
        try: msg = json.loads(x.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
        except Exception: msg = ""
        return None, "the service answered %d%s" % (x.code, ": " + msg[:300] if msg else "")
    except (urllib.error.URLError, OSError, ValueError) as x: return None, "could not reach %s (%s)" % (url, str(getattr(x, "reason", x))[:200])


def run_api(e):
    """One request per expert, nothing shared between them: the PASTE file is the whole brief with the facts in it."""
    text = open(os.path.join(rnd, "PASTE_%s.md" % e), encoding="utf-8").read()
    if e in ("qa", "showrunner"):                                   # these two read what the others found (the gate also reads the showrunner)
        for o in ORDER:
            if o == e or o == "qa": continue
            fp = os.path.join(rnd, "findings_%s.json" % o)
            if os.path.exists(fp): text += "\n\n## findings_%s.json\n" % o + open(fp, encoding="utf-8-sig").read()
    text += "\n\nYour whole reply must be the JSON object and nothing else."
    pics = [base64.standard_b64encode(open(os.path.join(rnd, "evidence", f), "rb").read()).decode("ascii") for f in pages] if TIERS[e] == "pictures" else []
    if e in FOLLOW: text = FOLLOW[e][0] + TAIL; pics = [base64.standard_b64encode(open(p_, "rb").read()).decode("ascii") for p_ in FOLLOW[e][1]]
    key = api_key(); out = {"expert": e, "ok": False}
    for attempt in (1, 2):                                          # a reply that is not valid JSON gets one more try
        t = time.time()
        if a.provider == "anthropic_api":
            body = {"model": a.model, "max_tokens": 16000, "messages": [{"role": "user", "content":
                    [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in pics] + [{"type": "text", "text": text}]}]}
            head = {"x-api-key": key, "anthropic-version": "2026-10-21"}
            if a.model in FALLBACK: body["fallbacks"] = "default"; head["anthropic-beta"] = "server-side-fallback-2026-07-01"
            R, err = post(BASE + "/v1/messages", head, body)
        else:
            body = {"model": a.model, "messages": [{"role": "user", "content": [{"type": "text", "text": text}]
                    + [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in pics]}]}
            R, err = post(BASE + "/chat/completions", {"Authorization": "Bearer " + key} if key else {}, body)
        out["seconds"] = round(time.time() - t)
        if err: out["error"] = err; break
        u = R.get("usage") or {}
        if a.provider == "anthropic_api":
            reply = "".join(b.get("text", "") for b in R.get("content", []) if b.get("type") == "text"); stop = R.get("stop_reason")
            tin = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")); tout = u.get("output_tokens") or 0
            out["model"] = R.get("model", a.model)                  # another model's name here means the first one declined and a fallback answered
        else:
            ch = (R.get("choices") or [{}])[0]; reply = (ch.get("message") or {}).get("content") or ""; stop = ch.get("finish_reason")
            if isinstance(reply, list): reply = "".join(b.get("text", "") for b in reply if isinstance(b, dict))
            tin = u.get("prompt_tokens") or 0; tout = u.get("completion_tokens") or 0
        out["tokens_in"] = out.get("tokens_in", 0) + tin; out["tokens_out"] = out.get("tokens_out", 0) + tout
        if stop == "refusal": out["error"] = "the model declined to answer"; break
        if stop in ("max_tokens", "length"): out["error"] = "the reply was cut off at the length limit"; break
        try: d = parse(reply)
        except ValueError: d = None
        if d and "findings" in d:
            json.dump(d, open(os.path.join(rnd, "findings_%s.json" % e), "w", encoding="utf-8"), indent=1); out["ok"] = True; out.pop("error", None); break
        out["error"] = "the reply was not the JSON asked for"; text += "\n\nYour last reply was not a JSON object. Reply with the JSON object only."
    return out


# A review of a video made before the editor last changed reports faults the editor may already mend (Dec 11: two paid
# reviews of a video built before a fix, both listing the fault the fix removes).
if not a.merge_only:
    try:
        _v = max(glob.glob(os.path.join(edit, "*_16x9.mp4")) + glob.glob(os.path.join(edit, "*_9x16.mp4")), key=os.path.getmtime)
        _c = max(os.path.getmtime(os.path.join(HERE, f_)) for f_ in ("take_srt.py", "plan_edit.py", "edit_take.py", "grade_take.py", "make_edit.py", "pause_trim.py"))
        if os.path.getmtime(_v) < _c:
            print("REVIEW NOTE: this video was made %s, before the editor was last changed (%s). The review may list faults the editor now fixes by itself. "
                  "To review the editor's current work, make the video again first, then review that one."
                  % (time.strftime("%b %d %H:%M", time.localtime(os.path.getmtime(_v))), time.strftime("%b %d %H:%M", time.localtime(_c))), flush=True)
    except (ValueError, OSError): pass

if not a.merge_only:
    todo = [e for e in experts if not os.path.exists(os.path.join(rnd, "findings_%s.json" % e))]
    skip = [e for e in experts if e not in todo]
    if skip: print("REVIEW already answered, not sent again: " + ", ".join(skip))
    if a.provider == "manual":
        print("REVIEW manual: nothing is sent from here. For each expert, paste the file into a new chat and save the reply:")
        for e in todo:
            print("  %-15s paste %s%s\n  %-15s save the reply as %s" % (e, os.path.join(rnd, "PASTE_%s.md" % e),
                  " and attach the %d pictures in evidence\\" % len(pages) if TIERS[e] == "pictures" and pages else "", "", os.path.join(rnd, "findings_%s.json" % e)))
        print("REVIEW then: drag the edit folder onto Review Edit.bat again (or: python review_run.py \"%s\" --round %d --merge-only)" % (edit, a.round))
        if todo: sys.exit(0)
    elif todo:
        if a.provider == "openai_api" and not a.model: sys.exit("REVIEW --provider openai_api needs --model <the model's name at that service>.")
        if a.provider == "anthropic_api" and not api_key(): sys.exit("REVIEW no key found. Set ANTHROPIC_API_KEY, or put the key in a one-line text file and name it with --key-file. Nothing was sent.")
        if a.provider == "openai_api" and not api_key() and "api.openai.com" in BASE: sys.exit("REVIEW no key found. Set OPENAI_API_KEY, or put the key in a one-line text file and name it with --key-file. Nothing was sent.")
        if a.provider == "claude_code" and not shutil.which("claude"): sys.exit("REVIEW the Claude Code program (\"claude\") is not installed or not on the path. Use --provider manual, or install Claude Code and sign in.")
        if a.provider == "command" and not a.command: sys.exit("REVIEW --provider command needs --command \"<a command line that reads the brief and prints the reply>\".")
        est = sum(estimate(e) for e in todo)
        # Full-size frames (when a picture reviewer cannot tell from the small sheet) are part of what the one yes
        # covers, so they are counted and said here, at the most they can be (until Dec 7 they went out unannounced).
        pic_ = [e for e in todo if TIERS[e] == "pictures"] if pages and not a.no_full_frames else []
        FULL_MAX, FULL_TOK = 6, 2100                                 # frames per reviewer; one frame up to 1568 px wide
        extra = len(pic_) * (FULL_MAX * FULL_TOK + 2500)
        est_low, est = est, est + extra
        print("REVIEW will send to %s%s: %d reviewer(s), %s, about %d words of reading in all (your AI plan or bill counts that as about %d tokens)%s."
              % ("the command you named" if a.provider == "command" else "Claude Code" if not API else BASE, " (model %s)" % a.model if a.model else "", len(todo), "%d pictures each for the picture reviewers" % len(pages) if (pages and any(TIERS[e] == "pictures" for e in todo)) else "text only", est * 3 // 4 // 100 * 100, est,
                 "" if API or a.provider == "command" else "; each reviewer also carries Claude Code's own overhead"))
        if pic_: print("REVIEW also: where a picture reviewer cannot tell from the small pictures, the full-size frame of that moment is sent to it too, "
                       "at most %d frames for each of the %d picture reviewer(s). That is counted in the figure above (up to %d of the tokens)." % (FULL_MAX, len(pic_), extra))
        if a.provider == "command": print("REVIEW where it goes after that is up to that program: a local model keeps it on this PC, a service's tool sends it to that service.")
        print("REVIEW what leaves this PC: the captions, the measurements" + (", and small still frames of the video" if (pages and any(TIERS[e] == "pictures" for e in todo)) else "")
              + (" (and the few full-size frames above)" if pic_ else "") + ". No video or sound file.")
        if est > a.token_budget:
            txt_ = [e for e in todo if TIERS[e] == "text"]; fit_ = sum(estimate(e) for e in txt_)
            how_ = ("In editor_settings.json, raise \"token_budget\" to %d or more" % (est // 1000 * 1000 + 1000)) if a.from_settings else ("Raise --token-budget to %d or more" % (est // 1000 * 1000 + 1000))
            if txt_ and len(txt_) < len(todo) and fit_ <= a.token_budget:
                how_ += (", or set \"ai_tier\" to \"text\"" if a.from_settings else ", or use --tier text") + ": the %d reviewer(s) that read text only come to about %d" % (len(txt_), fit_)
            elif len(todo) > 1: how_ += ", or name fewer reviewers (\"ai_experts\")" if a.from_settings else ", or name fewer with --experts"
            sys.exit("REVIEW stopped, nothing was sent: this review would be about %d tokens of reading, which is over the limit you set for one review (%d). %s." % (est, a.token_budget, how_))
        if a.gui: print("REVIEW ASK", flush=True)                    # the window shows its Send and Cancel buttons on this line
        if a.gui and not a.yes:
            if sys.stdin.readline().strip().lower() != "y": sys.exit("REVIEW nothing sent")
        elif not a.yes and ask_("REVIEW send it? Type y and press Enter to send, or n and Enter to stop without sending anything: ").strip().lower() != "y": sys.exit("REVIEW nothing sent")
        # Three steps (Dec 13, the owner's decision): the specialists, each alone; then the showrunner, who reads them and
        # rules where two of them ordered different things; then the gate, the final independent check, which rules nothing.
        first = [e for e in todo if e not in ("qa", "showrunner")]
        FULL_SENT = []
        run = run_api if API else run_cmd if a.provider == "command" else run_claude
        with ThreadPoolExecutor(max_workers=3) as ex: log = list(ex.map(run, first))
        if "showrunner" in todo: log.append(run("showrunner"))
        if "qa" in todo: log.append(run("qa"))
        for e in ([] if a.no_full_frames or not pages else [x for x in todo if TIERS[x] == "pictures"]):   # tier 3: a full-size frame, only where asked for
            fp = os.path.join(rnd, "findings_%s.json" % e)
            try: d0 = parse(open(fp, encoding="utf-8-sig").read())
            except (OSError, ValueError): continue
            ct = [f for f in (d0 or {}).get("findings", []) if isinstance(f, dict) and f.get("cannot_tell") is True and num(f.get("t0")) is not None][:FULL_MAX]
            if not ct: continue
            shots_ = full_frames(e, ct)
            if not shots_: print("REVIEW %-15s asked for %d full-size frame(s); they could not be made" % (e, len(ct))); continue
            FOLLOW[e] = ("You reviewed this video as the %s and marked the findings below cannot_tell: the small sheet was not enough. Here is the full-size frame of the finished "
                         "video at each one's t0 (the file name ends in that second). Look at each, then reply in the same JSON shape with ONLY these findings, revised: leave out one the "
                         "frame shows is fine, keep or sharpen one that is real. Do not set cannot_tell again.\n\n## Your findings\n%s\n\n## The shape and the editor's actions\n%s"
                         % (e, json.dumps(ct, indent=1), open(os.path.join(rnd, "findings_schema.json"), encoding="utf-8").read()), shots_)
            keep = [f for f in d0["findings"] if f not in ct]
            r = run(e); r["expert"] = e + " (full frames)"; log.append(r)
            d1 = None
            if r["ok"]:
                try: d1 = parse(open(fp, encoding="utf-8-sig").read())
                except ValueError: pass
            for f in (d1 or {}).get("findings", []): f.pop("cannot_tell", None)
            json.dump(dict(d0, findings=keep + (d1["findings"] if d1 else ct)), open(fp, "w", encoding="utf-8"), indent=1)   # no answer: the doubts stay as they were
            print("REVIEW %-15s %d full-size frame(s) sent for what it could not tell from the sheet" % (e, len(shots_)))
            FULL_SENT.append("%s: %d full-size frame(s)" % (e, len(shots_)))
        for r in log:
            print("REVIEW %-15s %s  %ss, %s tokens in, %s out%s" % (r["expert"], "ok" if r["ok"] else "FAILED: " + r.get("error", ""), r.get("seconds"),
                  r.get("tokens_in", "?"), r.get("tokens_out", "?"), ", $%.2f" % r["cost_usd"] if r.get("cost_usd") else ""))
        lp = os.path.join(rnd, "review_log.json")
        try: old = json.load(open(lp)) if os.path.exists(lp) else []
        except (OSError, ValueError): old = []                       # an unreadable log does not lose a review that was paid for
        if not isinstance(old, list): old = []
        json.dump(old + [{"when": time.strftime("%Y-%m-%d %H:%M"), "provider": a.provider, "model": a.model, "to": BASE if API else (a.command.split() or ["command"])[0] if a.provider == "command" else "claude", "sent": ["briefs", "facts.json", "transcript.txt", "house_rules.md"]
                          + (["evidence (%d pictures)" % len(pages)] if (pages and any(TIERS[e] == "pictures" for e in todo)) else []) + FULL_SENT, "announced_tokens": est, "runs": log}], open(lp, "w"), indent=1)

# ---- merge
try: ACTIONS = json.load(open(os.path.join(rnd, "findings_schema.json"), encoding="utf-8"))["actions"]
except (OSError, ValueError, KeyError): sys.exit("REVIEW %s has no readable findings_schema.json, so it is not a review folder this can merge. Run the review again without --merge-only." % rnd)
all_f, verdicts, invalid, dropped, outside = [], {}, [], [], []
try: FACTS_ = json.load(open(os.path.join(rnd, "facts.json"), encoding="utf-8"))
except (OSError, ValueError): FACTS_ = {}
try: LENGTH = float(FACTS_.get("length_seconds") or 0)
except (TypeError, ValueError): LENGTH = 0
SHOTS_ = [s_ for s_ in FACTS_.get("shots") or [] if isinstance(s_, dict) and "t0" in s_ and "t1" in s_]
# House rules that name words in quotes ('says "him" ... hears "them"'): a finding that names the same words is that
# rule's subject. Rules without quoted words cannot be matched by a program; those rest on the reviewer's own mark.
try: RULE_WORDS = [w_ for w_ in (set(x_.lower() for x_ in re.findall(r'"([^"]{1,40})"', ln_)) for ln_ in open(os.path.join(rnd, "house_rules.md"), encoding="utf-8")) if len(w_) >= 2]
except OSError: RULE_WORDS = []


def settled(f):
    if str(f.get("house_rule", "")).strip().lower() not in ("", "false", "no", "0", "none", "null"): return True
    what = str(f.get("what", "")).lower()
    if re.search(r"\bhouse[ _-]?rules?\b", what): return True
    return any(all(re.search(r"\b%s\b" % re.escape(w_), what) for w_ in ws) for ws in RULE_WORDS)


def place(f):
    """where a fix lands: the shot for a shot fix (two reviewers may point at different seconds of one shot), else the second"""
    t_ = f["action"].get("t", f["t0"]) if isinstance(f["action"].get("t", f["t0"]), (int, float)) else f["t0"]
    if f["action"]["type"] in ("shot_size", "shot_camera", "split_shot"):
        return next((("shot", s_.get("n")) for s_ in SHOTS_ if s_["t0"] <= t_ < s_["t1"]), ("t", t_))
    return ("t", f["t0"])


def near(f, g):
    pf, pg = place(f), place(g)
    return pf == pg if "shot" in (pf[0], pg[0]) else abs(pf[1] - pg[1]) < 1.5


def same_fix(x, y):
    """True: the two actions ask for the same thing. False: for different things at the same place. None: not about the same thing at all."""
    t = x["type"]
    if t in ("look_tweak", "cam2_tweak"):
        if str(x.get("slider")).lower() != str(y.get("slider")).lower(): return None
        try: return abs(float(x.get("value")) - float(y.get("value"))) <= 5
        except (TypeError, ValueError): return str(x.get("value")) == str(y.get("value"))
    if t == "shot_size": return str(x.get("size")).lower() == str(y.get("size")).lower()
    if t == "split_shot":
        try: return abs(float(x.get("t")) - float(y.get("t"))) < 1.5 and str(x.get("size")).lower() == str(y.get("size")).lower()
        except (TypeError, ValueError): return False
    if t == "shot_camera": return str(x.get("camera")) == str(y.get("camera"))
    if t in ("caption_break", "caption_text"): return " ".join(str(x.get("text")).split()) == " ".join(str(y.get("text")).split()) if t == "caption_text" else str(x.get("text")).strip() == str(y.get("text")).strip()
    if t == "move_shot_change": return abs((x.get("to") or 0) - (y.get("to") or 0)) < 0.5
    if t == "gain_span": return ((x.get("db") or 0) > 0) == ((y.get("db") or 0) > 0)
    if t == "voice_tone":
        if str(x.get("part")).lower() != str(y.get("part")).lower(): return None
        return ((x.get("db") or 0) > 0) == ((y.get("db") or 0) > 0)
    return True
for e in ORDER:
    p = os.path.join(rnd, "findings_%s.json" % e)
    if not os.path.exists(p): continue
    try: d = parse(open(p, encoding="utf-8-sig").read())
    except ValueError: d = None
    if not isinstance(d, dict) or not isinstance(d.get("findings"), list): invalid.append(e); continue
    verdicts[e] = d.get("verdict") if isinstance(d.get("verdict"), str) else None
    for f in d["findings"]:
        if not isinstance(f, dict): dropped.append(e); continue
        act = dict(f["action"]) if isinstance(f.get("action"), dict) else {"type": "none", "was": f.get("action")} if f.get("action") else {"type": "none"}
        if not isinstance(act.get("type"), str): act = {"type": "none", "was": act}
        t0 = num(f.get("t0")); t1 = num(f.get("t1"))
        if t0 is None or f.get("severity") not in ("fail", "warn", "note"): dropped.append(e); continue
        if t0 < 0 or (LENGTH and t0 > LENGTH + 1): outside.append(e); continue          # a time that is not in this video
        for k in ("t", "t0", "t1", "to", "db"):
            if k in act: act[k] = num(act[k]) if num(act[k]) is not None else act.pop(k) and None
        act = {k: v for k, v in act.items() if v is not None}
        if act.get("type") == "gain_span" and e in ("colorist", "picture-editor"): act = {"type": "none", "was": act}   # gain is sound, not picture
        if act.get("type") not in ACTIONS or any(k not in act for k in ACTIONS[act["type"]] if k != "words"): act = {"type": "none", "was": act}
        yes_ = lambda v: bool(v) and str(v).strip().lower() not in ("false", "no", "0", "none", "null")
        all_f.append({"by": [e], "severity": f["severity"], "t0": t0, "t1": t1 if t1 is not None else t0, "what": str(f.get("what", "")),
                      "evidence": f.get("evidence", ""), "source_limit": yes_(f.get("source_limit")),
                      "house_rule": settled(f), "action": act})
all_f.sort(key=lambda f: f["t0"])
try: FACTS_ = json.load(open(os.path.join(rnd, "facts.json"), encoding="utf-8"))
except (OSError, ValueError): FACTS_ = {}
_fig = lambda s_: set(re.sub(r"\s+", "", m_).lstrip("+").lower() for m_ in re.findall(r"[+-]?\d+(?:\.\d+)?\s*(?:ms|dB|kHz|LUFS)\b|\b0\.\d\d\b", s_))
CHECK_FIGS_ = [_fig(str(l_[1])) for l_ in (FACTS_.get("check") or {}).get("lines", []) if isinstance(l_, (list, tuple)) and len(l_) > 1 and l_[0] in ("WARN", "FAIL", "INFO")]
NO_LOOK_ = not (((FACTS_.get("source") or {}).get("what_the_editor_did") or {}).get("look_applied", True))
# Each reviewer keeps to its own job. On Dec 8 the colorist asked for a pickup and the picture editor rewrote a caption:
# copies of the copy editor's finding with a slightly different fix, which then counted as a disagreement.
LANES_ = {"mastering-engineer": ("voice_tone", "voice_low_cut", "voice_de_ess", "voice_gaps", "voice_even", "gain_span"), "colorist": ("look_tweak", "cam2_tweak"), "picture-editor": ("shot_size", "split_shot", "shot_camera", "move_shot_change"),
          "copy-editor": ("cut", "uncut", "caption_text", "caption_break", "caption_time", "trim_pause", "pickup_needed")}
for f in all_f:
    ty_ = f["action"]["type"]
    if ty_ != "none" and f["by"][0] in LANES_ and ty_ not in LANES_[f["by"][0]]: f["lane"] = True
    if ty_ == "keep_as_is" and f["by"][0] != "showrunner": f["action"] = {"type": "none", "was": f["action"]}      # only the showrunner decides between reviewers
    if ty_ == "shot_size":          # the size the shot already has is no change (seen Dec 8: "medium" asked for a medium shot, counted as a disagreement)
        now_ = next((s_.get("size") for s_ in FACTS_.get("shots", []) if s_.get("t0", 0) - 0.05 <= f["action"].get("t", -1) < s_.get("t1", 0)), None)
        if now_ and now_ == f["action"].get("size"): f["action"] = {"type": "none", "was": f["action"]}
    if ty_ in ("look_tweak", "cam2_tweak") and NO_LOOK_:
        f["action"] = {"type": "none", "was": f["action"]}; f["no_look"] = True
    if f["action"]["type"] == "none" and not f.get("no_look"):
        mine_ = _fig(f["what"])
        # one unit figure (160 ms, 3.9 dB) or two bare ones (0.36 and 0.42) from the same check line: the check said it first
        if any(len([x for x in mine_ & c_ if not x.startswith("0.") or x[-1].isalpha()]) >= 1 or len(mine_ & c_) >= 2 for c_ in CHECK_FIGS_): f["repeat"] = True
# The check measured that a camera's own picture cuts the head off. Every reviewer then reports it for every shot
# (Dec 11: eight lines for one fact about the recording). Those are the recording, and they are one finding.
_hc = next((str(l_[1]) for l_ in (FACTS_.get("check") or {}).get("lines", []) if isinstance(l_, (list, tuple)) and len(l_) > 1 and "the recording itself cuts the head off" in str(l_[1])), "")
HEADCAMS_ = set(re.findall(r"\d", _hc.split("on camera", 1)[1].split("the recording", 1)[0])) if _hc else set()
def _head_cut(f):
    if not HEADCAMS_ or f["action"]["type"] != "none": return False
    w_ = f["what"].lower()
    if not (re.search(r"\b(head|hair)\b", w_) and re.search(r"clip|cut off|cuts off|cropped|touch|headroom|frame edge|top of the frame|at the top", w_)): return False
    if re.search(r"\b(cut|jump|glitch)\b.*\b(wide to|no visible reason)", w_): return False
    sh_ = next((s_ for s_ in FACTS_.get("shots", []) if s_.get("t0", 0) - 0.3 <= f["t0"] < s_.get("t1", 0)), None)
    return bool(sh_) and any(("camera %s" % c_) in str(sh_.get("source", "")) for c_ in HEADCAMS_)
_first = None
for f in list(all_f):
    if not _head_cut(f): continue
    if _first is None:
        _first = f; f["source_limit"] = True; f["severity"] = "fail"; f["_at"] = [f["t0"]]
        f["what"] = "The top of his head is cut off in the second camera's shots. The camera's own picture cuts it off (it pointed too low), so no edit can put it back. Tilt that camera up before the next take."
    else:
        _first["by"] += [b_ for b_ in f["by"] if b_ not in _first["by"]]; _first["_at"].append(f["t0"]); all_f.remove(f)
if _first: _first["what"] += " Shots at " + ", ".join(mmss(t_) for t_ in sorted(set(round(t_, 1) for t_ in _first.pop("_at")))) + "."
rank = {"fail": 0, "warn": 1, "note": 2}
merged, said_twice = [], 0
for f in all_f:
    # The same fix at the same place from two reviewers is one finding. Two DIFFERENT fixes at the same place are a
    # disagreement: both stay, marked, and neither is applied (until Dec 7 the first one won and the other vanished).
    if any(g["by"] == f["by"] and g["action"] == f["action"] and g["t0"] == f["t0"] and g["what"] == f["what"] for g in merged): said_twice += 1; continue
    ty = f["action"]["type"]
    peers = [g for g in merged if ty != "none" and not f.get("lane") and not g.get("lane") and g["action"]["type"] == ty and not g["house_rule"] and not f["house_rule"] and near(f, g) and same_fix(g["action"], f["action"]) is not None]
    m = next((g for g in peers if same_fix(g["action"], f["action"]) and f["by"][0] not in g["by"]), None)
    if m:
        m["by"] += f["by"]; m["what"] += "  |  " + f["by"][0] + ": " + f["what"]
        if rank[f["severity"]] < rank[m["severity"]]: m["severity"] = f["severity"]
        continue
    for g in peers:
        if not same_fix(g["action"], f["action"]):
            # Two different orders for one place. The showrunner has read the specialists and its order is the one carried
            # out (Dec 13: medium against wide for a head cut off at 0:37; neither was applied and the fault shipped).
            # The gate does not decide: it checks, so its order against another's is a disagreement like any other.
            if "showrunner" in f["by"] and "showrunner" not in g["by"]: g["overruled"] = "the showrunner ordered something else here"
            elif "showrunner" in g["by"] and "showrunner" not in f["by"]: f["overruled"] = "the showrunner ordered something else here"
            else: g["disagree"] = f["disagree"] = True
    merged.append(f)
for f in merged:                                # the showrunner said: do not carry that order out
    k = f["action"]
    if k["type"] != "keep_as_is": continue
    f["overruled"] = "the showrunner's ruling"
    for g in merged:
        ga = g["action"]
        if g is f or ga["type"] not in str(k.get("order")).split() or str(k.get("against")) not in g["by"] or "showrunner" in g["by"]: continue
        if ga["type"] in ("look_tweak", "cam2_tweak"): hit = not k.get("slider") or str(k.get("slider")).lower() == str(ga.get("slider")).lower()
        else:
            try: hit = abs(float(k.get("t")) - float(ga.get("t", g["t0"]))) < 3.0 or near(dict(f, action=dict(ga, t=float(k.get("t")))), g)
            except (TypeError, ValueError): hit = False
        if hit: g["overruled"] = "the showrunner said to leave this as it is"; g.pop("disagree", None)
for f in merged:
    t = f["action"]["type"]
    f["group"] = ("overruled" if f.get("overruled") else "settled" if f["house_rule"] else "lane" if f.get("lane") else "repeat" if f.get("repeat") else "nolook" if f.get("no_look") else "limit" if f["source_limit"] else "person" if t == "none" else "disagree" if f.get("disagree")
                  else "yes" if ACTIONS[t].get("words") else "auto")
FAILED = sorted(set(invalid) | set(r_["expert"].split(" ")[0] for r_ in globals().get("log", []) if not r_.get("ok")))
L = ["# Review, round %d" % a.round, "", "Verdicts: " + (", ".join("%s: %s" % kv for kv in verdicts.items()) or "none"), ""]
if FAILED: L += ["**No usable answer from: %s.** Their part of the review is missing. Run the review again to ask them once more." % ", ".join(FAILED), ""]
if not verdicts:
    # Nobody answered: this is a failed review, not a clean one. No findings.json, so the next run asks again in this round.
    open(os.path.join(rnd, "REVIEW.md"), "w", encoding="utf-8").write(chr(10).join(L))
    sys.exit("REVIEW no reviewer gave a usable answer (%s), so there is no review. Nothing in the edit was changed. Details: %s"
             % (", ".join(FAILED) or "none was asked", os.path.join(rnd, "review_log.json")))
json.dump({"verdicts": verdicts, "findings": merged, "no_answer": FAILED}, open(os.path.join(rnd, "findings.json"), "w", encoding="utf-8"), indent=1)
for g, title in (("auto", "The editor will try these (one it has no safe way to make, or that makes the check worse, is reported and not kept)"), ("yes", "These need your yes (they change the words)"),
                 ("disagree", "The reviewers disagree: different fixes for the same place. Neither is applied; pick one"),
                 ("overruled", "Decided by the showrunner: these orders are not carried out (the showrunner's own order, where it gave one, is in the first list)"),
                 ("person", "For a person: no listed fix"), ("limit", "The recording itself (camera, room or the read): software cannot fix these"),
                 ("nolook", "Asked for a change to the look, but this video has no look: the picture is as it was recorded. Pick a look in the Take Editor if you want it changed"),
                 ("settled", "Set aside, not acted on: the house rules already settle these"),
                 ("repeat", "Set aside: a reviewer only repeated a line of the check (read the check for these)"),
                 ("lane", "Set aside: outside that reviewer's job (the reviewer whose job it is was asked too)")):
    fs = [f for f in merged if f["group"] == g]
    if g in ("disagree", "overruled", "settled", "nolook", "repeat", "lane") and not fs: continue
    L += ["## %s (%d)" % (title, len(fs))] + ["- %s %s [%s, %s%s] %s" % (mmss(f["t0"]), f["severity"].upper(), "+".join(f["by"]), f["action"]["type"],
          "".join(" %s=%s" % (k, str(v).replace("\n", "/")) for k, v in f["action"].items() if k not in ("type", "was")), f["what"]) for f in fs] + [""]
if invalid: L += ["Not readable as JSON, ignored: " + ", ".join(invalid), ""]
if outside: L += ["Findings left out because their time is not inside this video: %d (from %s)" % (len(outside), ", ".join(sorted(set(outside)))), ""]; print("REVIEW left out %d finding(s) whose time is not inside the video" % len(outside))
if said_twice: L += ["Left out because the same reviewer said the same thing twice: %d" % said_twice, ""]
if dropped: L += ["Findings left out because they had no usable time or severity: %d (from %s)" % (len(dropped), ", ".join(sorted(set(dropped)))), ""]; print("REVIEW left out %d finding(s) with no usable time or severity" % len(dropped))
open(os.path.join(rnd, "REVIEW.md"), "w", encoding="utf-8").write("\n".join(L))
n = lambda g: sum(f["group"] == g for f in merged)
if (a.from_settings or a.decide) and n("yes"):
    subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "review_decide.ps1"), rnd])
print("REVIEW %d finding(s) from %d reviewer(s): %d the editor can fix, %d need your yes, %d for a person to look at, %d that software cannot fix%s%s%s"
      % (len(merged), len(verdicts), n("auto"), n("yes"), n("person"), n("limit"), ", %d where the reviewers disagree" % n("disagree") if n("disagree") else "",
         ", %d set aside (house rules)" % n("settled") if n("settled") else "", ". NO ANSWER from: " + ", ".join(FAILED) if FAILED else ""))
print("REVIEW wrote", os.path.join(rnd, "REVIEW.md"))
if a.from_settings and not a.gui:
    try: subprocess.Popen(["notepad.exe", os.path.join(rnd, "REVIEW.md")])     # Notepad: many PCs have no program set for .md files
    except OSError: pass
