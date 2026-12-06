"""Send a review packet to the experts with the AI you already have, and merge what they say.

    python review_run.py <edit folder> [--round 1] [--provider claude_code|manual] [--experts showrunner,copy-editor]
                         [--tier text|pictures] [--model sonnet] [--token-budget 120000] [--yes] [--merge-only]

The packet (review_packet.py make) is built first if it is not there. Then, per provider:
  manual       nothing is sent. It tells you which PASTE_<role>.md to paste into any chat app (Claude, ChatGPT,
               Copilot) and where to save each reply (findings_<role>.json). Run again with --merge-only after.
  claude_code  runs the Claude Code program ("claude") once per expert, each in its own fresh session, in the packet
               folder, allowed to read files and nothing else. It uses the login Claude Code already has: this
               editor never sees, asks for or stores a key.
--tier text (the default) runs only the experts that read text; --tier pictures adds the ones that look at frames.
Before anything is sent it prints the estimate and stops if it is over --token-budget (or asks, without --yes).
What was sent and what it cost is logged in <round>\\review_log.json.

Then it merges: findings.json (every valid finding, sorted by time, duplicates joined, house-rule and source-limit
ones set aside) and REVIEW.md, in three lists: the editor can fix these itself, these need your yes (they change
words), these no software can fix.
"""
import argparse, json, os, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--round", type=int, default=1); ap.add_argument("--provider", default="manual", choices=["manual", "claude_code"])
ap.add_argument("--experts"); ap.add_argument("--tier", default="text", choices=["text", "pictures"]); ap.add_argument("--model", default="sonnet")
ap.add_argument("--token-budget", type=int, default=120000); ap.add_argument("--yes", action="store_true"); ap.add_argument("--merge-only", action="store_true")
ap.add_argument("--shape", default="16x9"); ap.add_argument("--take")
a = ap.parse_args()
edit = os.path.abspath(a.edit); rnd = os.path.join(edit, "review", "round_%d" % a.round)
sys.path.insert(0, HERE)
TIERS = {"showrunner": "text", "copy-editor": "text", "sound-engineer": "text", "picture-editor": "pictures", "colorist": "pictures", "qa": "pictures"}
ORDER = list(TIERS)
mmss = lambda t: "%d:%04.1f" % (t // 60, t % 60)

if not os.path.exists(os.path.join(rnd, "facts.json")):
    cmd = [PY, os.path.join(HERE, "review_packet.py"), "make", edit, "--round", str(a.round), "--shape", a.shape] + (["--take", a.take] if a.take else [])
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
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else None


def run_claude(e):
    exe = shutil.which("claude")
    brief = open(os.path.join(rnd, "briefs", e + ".md"), encoding="utf-8").read()
    prompt = (brief + "\n\nThe files named above are in the current folder. Read them with the Read tool (facts.json first"
              + (", then every picture in evidence\\" if TIERS[e] == "pictures" and pages else "") + "). You cannot write files: "
              "your whole reply must be the JSON object and nothing else.")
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


if not a.merge_only:
    todo = [e for e in experts if not os.path.exists(os.path.join(rnd, "findings_%s.json" % e))]
    skip = [e for e in experts if e not in todo]
    if skip: print("REVIEW already answered, not sent again: " + ", ".join(skip))
    if a.provider == "manual":
        print("REVIEW manual: nothing is sent from here. For each expert, paste the file into a new chat and save the reply:")
        for e in todo:
            print("  %-15s paste %s%s\n  %-15s save the reply as %s" % (e, os.path.join(rnd, "PASTE_%s.md" % e),
                  " and attach the %d pictures in evidence\\" % len(pages) if TIERS[e] == "pictures" and pages else "", "", os.path.join(rnd, "findings_%s.json" % e)))
        print("REVIEW then: python review_run.py \"%s\" --round %d --merge-only" % (edit, a.round))
        if todo: sys.exit(0)
    elif todo:
        if not shutil.which("claude"): sys.exit("REVIEW the Claude Code program (\"claude\") is not installed or not on the path. Use --provider manual, or install Claude Code and sign in.")
        est = sum(estimate(e) for e in todo)
        print("REVIEW will send to Claude Code (model %s): %d expert(s), %s, about %d tokens of reading in all (each expert also carries Claude Code's own overhead)."
              % (a.model, len(todo), "%d pictures each for the picture experts" % len(pages) if any(TIERS[e] == "pictures" for e in todo) else "text only", est))
        print("REVIEW what leaves this PC: the captions, the measurements" + (", and small still frames of the video" if any(TIERS[e] == "pictures" for e in todo) else "") + ". No video or sound file.")
        if est > a.token_budget: sys.exit("REVIEW stopped: that is over the budget of %d tokens. Raise --token-budget, or name fewer --experts." % a.token_budget)
        if not a.yes and input("REVIEW send it? (y/n) ").strip().lower() != "y": sys.exit("REVIEW nothing sent")
        first = [e for e in todo if e != "qa"]                      # the gate reads the others' findings, so it goes last
        with ThreadPoolExecutor(max_workers=3) as ex: log = list(ex.map(run_claude, first))
        if "qa" in todo: log.append(run_claude("qa"))
        for r in log:
            print("REVIEW %-15s %s  %ss, %s tokens in, %s out%s" % (r["expert"], "ok" if r["ok"] else "FAILED: " + r.get("error", ""), r.get("seconds"),
                  r.get("tokens_in", "?"), r.get("tokens_out", "?"), ", $%.2f" % r["cost_usd"] if r.get("cost_usd") else ""))
        lp = os.path.join(rnd, "review_log.json"); old = json.load(open(lp)) if os.path.exists(lp) else []
        json.dump(old + [{"when": time.strftime("%Y-%m-%d %H:%M"), "provider": a.provider, "model": a.model, "sent": ["briefs", "facts.json", "transcript.txt", "house_rules.md"]
                          + (["evidence (%d pictures)" % len(pages)] if any(TIERS[e] == "pictures" for e in todo) else []), "runs": log}], open(lp, "w"), indent=1)

# ---- merge
ACTIONS = json.load(open(os.path.join(rnd, "findings_schema.json"), encoding="utf-8"))["actions"]
all_f, verdicts, invalid = [], {}, []
for e in ORDER:
    p = os.path.join(rnd, "findings_%s.json" % e)
    if not os.path.exists(p): continue
    try: d = parse(open(p, encoding="utf-8-sig").read())
    except ValueError: d = None
    if not d: invalid.append(e); continue
    verdicts[e] = d.get("verdict")
    for f in d.get("findings", []):
        act = f.get("action") or {"type": "none"}
        if not isinstance(f.get("t0"), (int, float)) or f.get("severity") not in ("fail", "warn", "note"): continue
        if act.get("type") not in ACTIONS or any(k not in act for k in ACTIONS[act["type"]] if k != "words"): act = {"type": "none", "was": act}
        all_f.append({"by": [e], "severity": f["severity"], "t0": float(f["t0"]), "t1": float(f.get("t1") or f["t0"]), "what": f.get("what", ""),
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
json.dump({"verdicts": verdicts, "findings": merged}, open(os.path.join(rnd, "findings.json"), "w", encoding="utf-8"), indent=1)
L = ["# Review, round %d" % a.round, "", "Verdicts: " + (", ".join("%s: %s" % kv for kv in verdicts.items()) or "none yet"), ""]
for g, title in (("auto", "The editor can fix these itself"), ("yes", "These need your yes (they change the words)"),
                 ("person", "For a person: no listed fix"), ("limit", "Source limits: camera, room or the read; software cannot fix them")):
    fs = [f for f in merged if f["group"] == g]
    L += ["## %s (%d)" % (title, len(fs))] + ["- %s %s [%s, %s%s] %s" % (mmss(f["t0"]), f["severity"].upper(), "+".join(f["by"]), f["action"]["type"],
          "".join(" %s=%s" % (k, str(v).replace("\n", "/")) for k, v in f["action"].items() if k not in ("type", "was")), f["what"]) for f in fs] + [""]
if invalid: L += ["Not readable as JSON, ignored: " + ", ".join(invalid), ""]
open(os.path.join(rnd, "REVIEW.md"), "w", encoding="utf-8").write("\n".join(L))
n = lambda g: sum(f["group"] == g for f in merged)
print("REVIEW %d finding(s) from %d expert(s): %d the editor can fix, %d need your yes, %d for a person, %d source limits" % (len(merged), len(verdicts), n("auto"), n("yes"), n("person"), n("limit")))
print("REVIEW wrote", os.path.join(rnd, "REVIEW.md"))
