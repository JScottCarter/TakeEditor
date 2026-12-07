"""Send a review packet to the experts with the AI you already have, and merge what they say.

    python review_run.py <edit folder> [--round 1] [--provider manual|claude_code|anthropic_api|openai_api]
                         [--experts showrunner,copy-editor] [--tier text|pictures] [--model <name>] [--api-url <address>]
                         [--key-file <file>] [--token-budget 120000] [--yes] [--merge-only]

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

Then it merges: findings.json (every valid finding, sorted by time, duplicates joined, house-rule and source-limit
ones set aside) and REVIEW.md, in three lists: the editor can fix these itself, these need your yes (they change
words), these no software can fix.
"""
import argparse, base64, glob, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--round", type=int, default=1); ap.add_argument("--provider", default="manual", choices=["manual", "claude_code", "anthropic_api", "openai_api", "command"])
ap.add_argument("--command", help="for --provider command: a command line that reads the brief on its standard input and prints the reply. "
                "{prompt_file} is replaced by a file holding the same brief, {pictures} by the sheet pages (quoted, space between), {folder} by the round folder")
ap.add_argument("--experts"); ap.add_argument("--tier", default="text", choices=["text", "pictures"]); ap.add_argument("--model")
ap.add_argument("--api-url"); ap.add_argument("--key-file")
ap.add_argument("--token-budget", type=int, default=120000); ap.add_argument("--yes", action="store_true"); ap.add_argument("--merge-only", action="store_true")
ap.add_argument("--shape", default="16x9"); ap.add_argument("--take")
ap.add_argument("--no-full-frames", action="store_true", help="do not send a full-size frame when a picture expert says the small sheet is not enough (cannot_tell)")
ap.add_argument("--second-look", help="passed to review_packet.py: a second look that holds only what changed since the last review")
ap.add_argument("--from-settings", action="store_true", help="the .bat's way in: provider, model and the rest from editor_settings.json (Claude Code when it names none), "
                "a new round folder, and the yes/no window at the end when a fix would change the words")
ap.add_argument("--decide", action="store_true", help="after the merge, open the tick-box window when a fix would change the words (Review Edit.bat)")
ap.add_argument("--gui", action="store_true", help="review_window.ps1's way in: as --from-settings, but the window does the explaining, the asking and the opening of the notes")
a = ap.parse_args()
edit = os.path.abspath(a.edit)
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
    if not str(SET.get("token_budget", 120000)).isdigit(): sys.exit("REVIEW \"token_budget\" in editor_settings.json must be a whole number. Nothing was sent.")
    a.tier, a.token_budget = SET.get("ai_tier", "text"), int(SET.get("token_budget", 120000))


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
TIERS = {"showrunner": "text", "copy-editor": "text", "sound-engineer": "text", "picture-editor": "pictures", "colorist": "pictures", "qa": "pictures"}
ORDER = list(TIERS)
mmss = lambda t: "%d:%04.1f" % (t // 60, t % 60)

if not os.path.exists(os.path.join(rnd, "facts.json")):
    cmd = [PY, os.path.join(HERE, "review_packet.py"), "make", edit, "--round", str(a.round), "--shape", a.shape] + (["--take", a.take] if a.take else []) + (["--second-look", a.second_look] if a.second_look else [])
    if subprocess.call(cmd): sys.exit("REVIEW could not make the packet")
experts = [e.strip() for e in a.experts.split(",")] if a.experts else [e for e in ORDER if a.tier == "pictures" or TIERS[e] == "text"]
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
    if e == "qa":
        for o in ORDER[:-1]:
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
    if e == "qa":                                                   # the gate also reads what the others found
        for o in ORDER[:-1]:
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
        print("REVIEW will send to %s (model %s): %d expert(s), %s, about %d tokens of reading in all%s."
              % ("the command you named" if a.provider == "command" else "Claude Code" if not API else BASE, a.model or "its own", len(todo), "%d pictures each for the picture experts" % len(pages) if (pages and any(TIERS[e] == "pictures" for e in todo)) else "text only", est,
                 "" if API or a.provider == "command" else " (each expert also carries Claude Code's own overhead)"))
        if a.provider == "command": print("REVIEW where it goes after that is up to that program: a local model keeps it on this PC, a service's tool sends it to that service.")
        print("REVIEW what leaves this PC: the captions, the measurements" + (", and small still frames of the video" if (pages and any(TIERS[e] == "pictures" for e in todo)) else "") + ". No video or sound file.")
        if est > a.token_budget: sys.exit("REVIEW stopped: that is over the budget of %d tokens. Raise --token-budget, or name fewer --experts." % a.token_budget)
        if a.gui: print("REVIEW ASK", flush=True)                    # the window shows its Send and Cancel buttons on this line
        if a.gui and not a.yes:
            if sys.stdin.readline().strip().lower() != "y": sys.exit("REVIEW nothing sent")
        elif not a.yes and ask_("REVIEW send it? Type y and press Enter to send, or n and Enter to stop without sending anything: ").strip().lower() != "y": sys.exit("REVIEW nothing sent")
        first = [e for e in todo if e != "qa"]                      # the gate reads the others' findings, so it goes last
        run = run_api if API else run_cmd if a.provider == "command" else run_claude
        with ThreadPoolExecutor(max_workers=3) as ex: log = list(ex.map(run, first))
        if "qa" in todo: log.append(run("qa"))
        for e in ([] if a.no_full_frames or not pages else [x for x in todo if TIERS[x] == "pictures"]):   # tier 3: a full-size frame, only where asked for
            fp = os.path.join(rnd, "findings_%s.json" % e)
            try: d0 = parse(open(fp, encoding="utf-8-sig").read())
            except (OSError, ValueError): continue
            ct = [f for f in (d0 or {}).get("findings", []) if f.get("cannot_tell") is True and num(f.get("t0")) is not None][:6]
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
        for r in log:
            print("REVIEW %-15s %s  %ss, %s tokens in, %s out%s" % (r["expert"], "ok" if r["ok"] else "FAILED: " + r.get("error", ""), r.get("seconds"),
                  r.get("tokens_in", "?"), r.get("tokens_out", "?"), ", $%.2f" % r["cost_usd"] if r.get("cost_usd") else ""))
        lp = os.path.join(rnd, "review_log.json"); old = json.load(open(lp)) if os.path.exists(lp) else []
        json.dump(old + [{"when": time.strftime("%Y-%m-%d %H:%M"), "provider": a.provider, "model": a.model, "to": BASE if API else a.command.split()[0] if a.provider == "command" else "claude", "sent": ["briefs", "facts.json", "transcript.txt", "house_rules.md"]
                          + (["evidence (%d pictures)" % len(pages)] if (pages and any(TIERS[e] == "pictures" for e in todo)) else []), "runs": log}], open(lp, "w"), indent=1)

# ---- merge
ACTIONS = json.load(open(os.path.join(rnd, "findings_schema.json"), encoding="utf-8"))["actions"]
all_f, verdicts, invalid, dropped, outside = [], {}, [], [], []
try: LENGTH = float(json.load(open(os.path.join(rnd, "facts.json"), encoding="utf-8")).get("length_seconds") or 0)
except (OSError, ValueError): LENGTH = 0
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
        all_f.append({"by": [e], "severity": f["severity"], "t0": t0, "t1": t1 if t1 is not None else t0, "what": str(f.get("what", "")),
                      "evidence": f.get("evidence", ""), "source_limit": bool(f.get("source_limit")) and str(f.get("source_limit")).lower() != "false", "action": act})
all_f.sort(key=lambda f: f["t0"])
rank = {"fail": 0, "warn": 1, "note": 2}
merged = []
for f in all_f:                                  # two experts on the same moment asking for the same kind of thing are one finding
    m = next((g for g in merged if g["action"]["type"] == f["action"]["type"] and f["action"]["type"] != "none" and abs(g["t0"] - f["t0"]) < 1.5 and g["by"] != f["by"]), None)
    if m:
        m["by"] += f["by"]; m["what"] += "  |  " + f["by"][0] + ": " + f["what"]
        if rank[f["severity"]] < rank[m["severity"]]: m["severity"] = f["severity"]
    else: merged.append(f)
for f in merged:
    t = f["action"]["type"]
    f["group"] = "limit" if f["source_limit"] else "person" if t == "none" else "yes" if ACTIONS[t].get("words") else "auto"
FAILED = sorted(set(invalid) | set(r_["expert"].split(" ")[0] for r_ in globals().get("log", []) if not r_.get("ok")))
L = ["# Review, round %d" % a.round, "", "Verdicts: " + (", ".join("%s: %s" % kv for kv in verdicts.items()) or "none"), ""]
if FAILED: L += ["**No usable answer from: %s.** Their part of the review is missing. Run the review again to ask them once more." % ", ".join(FAILED), ""]
if not verdicts:
    # Nobody answered: this is a failed review, not a clean one. No findings.json, so the next run asks again in this round.
    open(os.path.join(rnd, "REVIEW.md"), "w", encoding="utf-8").write(chr(10).join(L))
    sys.exit("REVIEW no reviewer gave a usable answer (%s), so there is no review. Nothing in the edit was changed. Details: %s"
             % (", ".join(FAILED) or "none was asked", os.path.join(rnd, "review_log.json")))
json.dump({"verdicts": verdicts, "findings": merged, "no_answer": FAILED}, open(os.path.join(rnd, "findings.json"), "w", encoding="utf-8"), indent=1)
for g, title in (("auto", "The editor can fix these itself"), ("yes", "These need your yes (they change the words)"),
                 ("person", "For a person: no listed fix"), ("limit", "Source limits: camera, room or the read; software cannot fix them")):
    fs = [f for f in merged if f["group"] == g]
    L += ["## %s (%d)" % (title, len(fs))] + ["- %s %s [%s, %s%s] %s" % (mmss(f["t0"]), f["severity"].upper(), "+".join(f["by"]), f["action"]["type"],
          "".join(" %s=%s" % (k, str(v).replace("\n", "/")) for k, v in f["action"].items() if k not in ("type", "was")), f["what"]) for f in fs] + [""]
if invalid: L += ["Not readable as JSON, ignored: " + ", ".join(invalid), ""]
if outside: L += ["Findings left out because their time is not inside this video: %d (from %s)" % (len(outside), ", ".join(sorted(set(outside)))), ""]; print("REVIEW left out %d finding(s) whose time is not inside the video" % len(outside))
if dropped: L += ["Findings left out because they had no usable time or severity: %d (from %s)" % (len(dropped), ", ".join(sorted(set(dropped)))), ""]; print("REVIEW left out %d finding(s) with no usable time or severity" % len(dropped))
open(os.path.join(rnd, "REVIEW.md"), "w", encoding="utf-8").write("\n".join(L))
n = lambda g: sum(f["group"] == g for f in merged)
if (a.from_settings or a.decide) and n("yes"):
    subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "review_decide.ps1"), rnd])
print("REVIEW %d finding(s) from %d reviewer(s): %d the editor can fix, %d need your yes, %d for a person to look at, %d that software cannot fix%s"
      % (len(merged), len(verdicts), n("auto"), n("yes"), n("person"), n("limit"), ". NO ANSWER from: " + ", ".join(FAILED) if FAILED else ""))
print("REVIEW wrote", os.path.join(rnd, "REVIEW.md"))
if a.from_settings and not a.gui:
    try: subprocess.Popen(["notepad.exe", os.path.join(rnd, "REVIEW.md")])     # Notepad: many PCs have no program set for .md files
    except OSError: pass
