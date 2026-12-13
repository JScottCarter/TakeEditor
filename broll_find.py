"""B-roll research: pictures and film from free libraries to lay over the video, chosen from what is said.

    python broll_find.py <edit folder> [--ai claude_code|manual] [--model sonnet] [--per 6] [--with-credit] [--yes]

Three steps, each its own program. Nothing is put in the video until you approve it.
  1. broll_find.py (this)  An expert (your AI, text only) reads the captions and names the moments where a picture
                           would tell more than the face, what to show there, and the words to search with. This PC
                           then searches free libraries with exactly those words and keeps what the licence allows.
                           Writes <edit>\\broll\\broll.json and small preview pictures in <edit>\\broll\\thumbs.
  2. broll_window.ps1      The list: every moment with its candidate pictures. You tick what you want. Writes approved.json.
  3. broll_apply.py        Downloads only what you ticked and makes <video>_broll.mp4: the picture fills the frame for
                           that moment and the speaker carries on in a circle in the corner. Writes BROLL_CREDITS.txt.

The expert decides, the PC obeys: the PC does not judge which picture fits, it runs the expert's searches and applies
the licence rule. The person approves.

Libraries (no account, no key):
  commons   Wikimedia Commons (pictures and video; each file carries its licence)
  loc       Library of Congress prints and photographs (kept only when the item says "No known restrictions")
  nasa      NASA's image and video library (US government work; NASA asks that its name not be used to endorse)
  archive   Internet Archive films marked public domain or CC0
Licence rule: public domain and CC0 only. --with-credit also keeps CC BY and CC BY-SA, which must be credited (the
credit line is written for you) and, for BY-SA, shared alike.
"Free" here is what the library says about the file. It is a library's statement, not legal advice: a public-domain
photo can still show a trademark or a living person. Look before you publish.

What leaves this PC: the caption text goes to your AI (it asks first, unless --yes). The search words go to the
libraries. Nothing else.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "TakeEditor-broll/0.1 (desktop video editing tool)"}
LIBS = ("commons", "loc", "nasa", "archive")

BRIEF = """You are an archive producer on a talking-head video. Your job: decide where a picture or a piece of film should
cover the speaker (b-roll), what it should show, and the words a picture library would file it under.
A program will run your searches exactly as you write them in free libraries, and the owner will then pick from what
they return. The program does not think: a vague search returns junk. You are the expert.

## The video
Length: %(length).1f s. The captions, with the second each one is on screen:

%(captions)s

## Rules
- B-roll is for moments where a picture tells the viewer something the face cannot: a place, a person, an object, an
  event, a time. Not for abstract lines. When in doubt, leave the face: it is his video.
- Never in the first 5 seconds or the last 5 seconds. He opens and closes on his face.
- Each moment starts and ends where a caption starts or ends. 3 to 8 seconds long. At least 6 seconds of face between two moments.
- In all, no more than about a third of the video.
- "show": one sentence, what the viewer should see.
- "queries": 2 to 4 searches, the most exact first, then broader. Write them as a library catalogue would title the
  item: proper names, places, years, objects ("Gettysburg battlefield 1863", "Abraham Lincoln portrait"). 2 to 5
  words each. No abstract words (freedom, sacrifice), no adjectives, no "photo of".
- "libraries": which to search, best first: commons (general: photographs, paintings, maps of anything), loc (US
  history, prints and photographs before about 1930), nasa (space, Earth, science).
- Still pictures only: photographs, paintings, engravings, maps. No film.
- Only public-domain and CC0 material can be used, so prefer subjects that are old, or made by a government, or
  nature and places. A living celebrity, a film still, a brand or a recent news photo will find nothing usable.

## Reply
Reply with this JSON object and nothing else:
{"moments": [{"t0": 12.3, "t1": 17.0, "line": "the words spoken there", "show": "...", "queries": ["...", "..."],
              "libraries": ["commons", "loc"]}],
 "note": "one or two sentences to the owner: what you chose and what you left alone, or why there is none"}
An empty list is a good answer for a video that is all argument and no pictures.
"""


def get(url, raw=False, tries=2):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                b = r.read()
                return b if raw else json.loads(b.decode("utf-8", "replace"))
        except (urllib.error.URLError, ValueError, OSError) as e:
            err = e
            time.sleep(1.5)
    return None


CACHE = None                      # <edit>\\broll\\cache: answers already had, so a second search asks the libraries nothing twice
LOC = {"last": 0.0, "off": False}


def get_loc(url):
    """The Library of Congress allows only a slow trickle of requests and locks out a caller that goes faster (seen
    Dec 13: refused after two quick runs). So: one request every 3 s, every answer kept, and at the first refusal the
    library is left alone for the rest of this run."""
    import hashlib
    cp = os.path.join(CACHE, "loc_" + hashlib.sha1(url.encode()).hexdigest()[:16] + ".json") if CACHE else None
    if cp and os.path.exists(cp):
        try: return json.load(open(cp, encoding="utf-8"))
        except ValueError: pass
    if LOC["off"]: return None
    time.sleep(max(0.0, 3.0 - (time.time() - LOC["last"])))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r: d = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            LOC["off"] = True; print("BROLL the Library of Congress is refusing requests for now (it limits how often it can be asked). It is left out of this search; the other libraries are still searched.", flush=True)
        return None
    except (urllib.error.URLError, ValueError, OSError): return None
    finally: LOC["last"] = time.time()
    if cp: json.dump(d, open(cp, "w", encoding="utf-8"))
    return d


def strip_tags(s): return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def licence_ok(code, short, with_credit):
    """(kind, needs credit) or None. kind: pd, cc0, by, by-sa"""
    c, s = (code or "").lower(), (short or "").lower()
    if c in ("pd", "cc0") or c.startswith("pd-") or "public domain" in s or s in ("cc0", "pdm", "no restrictions"): return ("cc0" if "cc0" in c + s else "pd", False)
    if with_credit and re.fullmatch(r"cc-by(-sa)?-[\d.]+(-[a-z]+)?", c): return ("by-sa" if "-sa" in c else "by", True)
    return None


def search_commons(q, kind, n, with_credit):
    out = []
    for ft in (["bitmap"] if kind == "image" else ["video"] if kind == "video" else ["bitmap", "video"]):
        d = get("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "generator": "search", "gsrsearch": "%s filetype:%s" % (q, ft), "gsrnamespace": 6, "gsrlimit": n * 3,
            "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1920}))
        pages = sorted(((d or {}).get("query", {}).get("pages", {}) or {}).values(), key=lambda p: p.get("index", 99))
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]; m = ii.get("extmetadata") or {}
            lic = licence_ok((m.get("License") or {}).get("value"), (m.get("LicenseShortName") or {}).get("value"), with_credit)
            mime = ii.get("mime", "")
            if not lic or not (mime.startswith("video/") or mime in ("image/jpeg", "image/png", "image/tiff")): continue
            if (ii.get("width") or 0) < 800: continue
            vid = mime.startswith("video/")
            if vid and not 2 <= (ii.get("duration") or 0) <= 1800: continue
            big = ii.get("thumburl") or ii.get("url")
            out.append({"source": "commons", "title": p["title"].replace("File:", "").rsplit(".", 1)[0], "page": ii.get("descriptionurl"),
                        "thumb": re.sub(r"/\d+px-", "/330px-", big) if "px-" in (big or "") else big, "file": ii.get("url") if vid else big,
                        "video": vid, "w": ii.get("width"), "h": ii.get("height"), "seconds": ii.get("duration"), "licence": lic[0],
                        "licence_text": (m.get("LicenseShortName") or {}).get("value"), "licence_url": (m.get("LicenseUrl") or {}).get("value"),
                        "by": strip_tags((m.get("Artist") or {}).get("value"))[:120], "credit_needed": lic[1]})
            if len(out) >= n: break
    return out[:n]


def search_loc(q, kind, n, with_credit):
    if kind == "video": return []
    d = get_loc("https://www.loc.gov/pictures/search/?" + urllib.parse.urlencode({"q": q, "fo": "json", "c": n * 2}))
    out = []
    for it in ((d or {}).get("results") or []):
        link = (it.get("links") or {}).get("item"); img = it.get("image") or {}
        if not link or not img.get("thumb") or "notdigitized" in (img.get("thumb") or "") or "grouprecord" in (img.get("thumb") or ""): continue
        item = get_loc(link.rstrip("/") + "/?fo=json")
        rights = ((item or {}).get("item") or {}).get("rights_information") or ""
        if "no known restrictions" not in rights.lower(): continue
        res = ((item or {}).get("resources") or [{}])[0]
        big = res.get("larger") or res.get("large") or img.get("full")
        if not big: continue
        th = img.get("thumb"); big, th = [("https:" + u) if u.startswith("//") else u for u in (big, th)]
        out.append({"source": "loc", "title": (it.get("title") or "")[:140], "page": link, "thumb": th, "file": big, "video": False,
                    "licence": "pd", "licence_text": "No known restrictions on publication (Library of Congress)", "licence_url": link,
                    "by": (it.get("creator") or "")[:120], "credit_needed": False})
        if len(out) >= n: break
    return out


def search_nasa(q, kind, n, with_credit):
    mt = "image" if kind == "image" else "video" if kind == "video" else "image,video"
    d = get("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": q, "media_type": mt}))
    out = []
    for it in (((d or {}).get("collection") or {}).get("items") or []):
        dd = (it.get("data") or [{}])[0]; th = next((l.get("href") for l in it.get("links") or [] if l.get("render") == "image" or str(l.get("href", "")).endswith(".jpg")), None)
        if not th or not dd.get("nasa_id"): continue
        out.append({"source": "nasa", "title": (dd.get("title") or "")[:140], "page": "https://images.nasa.gov/details/" + urllib.parse.quote(dd["nasa_id"]),
                    "thumb": th, "file": None, "asset": "https://images-api.nasa.gov/asset/" + urllib.parse.quote(dd["nasa_id"]), "video": dd.get("media_type") == "video",
                    "licence": "pd", "licence_text": "NASA media (not copyrighted; do not imply NASA's endorsement)", "licence_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/",
                    "by": ("NASA/" + dd["center"]) if dd.get("center") else "NASA", "credit_needed": False})
        if len(out) >= n: break
    return out


def search_archive(q, kind, n, with_credit):
    if kind == "image": return []
    d = get("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode({
        "q": "(%s) AND mediatype:(movies) AND licenseurl:(*publicdomain*)" % q, "fl[]": ["identifier", "title", "licenseurl", "year", "creator"], "rows": n, "output": "json"}, doseq=True))
    out = []
    for it in (((d or {}).get("response") or {}).get("docs") or []):
        i_ = it.get("identifier")
        if not i_: continue
        cr = it.get("creator"); cr = ", ".join(cr) if isinstance(cr, list) else (cr or "")
        out.append({"source": "archive", "title": ("%s (%s)" % (it.get("title"), it["year"]) if it.get("year") else str(it.get("title")))[:140], "page": "https://archive.org/details/" + i_,
                    "thumb": "https://archive.org/services/img/" + i_, "file": None, "asset": "https://archive.org/metadata/" + i_, "video": True,
                    "licence": "cc0" if "zero" in it.get("licenseurl", "") else "pd", "licence_text": "Public domain (as marked on the Internet Archive)", "licence_url": it.get("licenseurl"),
                    "by": cr[:120], "credit_needed": False})
    return out


SEARCH = {"commons": search_commons, "loc": search_loc, "nasa": search_nasa, "archive": search_archive}


def parse(text):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m: text = m.group(1)
    a_, b_ = text.find("{"), text.rfind("}")
    return json.loads(text[a_:b_ + 1])


def srt_cues(path):
    cues = []
    for blk in re.split(r"\r?\n\r?\n", open(path, encoding="utf-8-sig").read().strip()):
        ls = blk.strip().splitlines()
        m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", ls[1] if len(ls) > 1 else "")
        if not m: continue
        g = [int(x) for x in m.groups()]
        cues.append((g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0, g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0, " ".join(l.strip() for l in ls[2:])))
    return cues


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("edit"); ap.add_argument("--ai", choices=["claude_code", "manual"]); ap.add_argument("--model")
    ap.add_argument("--per", type=int, default=6, help="pictures to offer for each moment")
    ap.add_argument("--with-credit", action="store_true", help="also keep CC BY and CC BY-SA (must be credited)")
    ap.add_argument("--yes", action="store_true", help="do not ask before the captions are sent to the AI")
    ap.add_argument("--search-only", action="store_true", help="the moments are already in broll\\moments.json (a pasted reply, or a second search): search again, ask no AI")
    ap.add_argument("--video", help="the video's name without .mp4, for a folder that holds more than one")
    a = ap.parse_args()
    edit = os.path.abspath(a.edit)
    srts = [os.path.join(edit, a.video + ".srt")] if a.video and os.path.exists(os.path.join(edit, a.video + ".srt")) else sorted(glob.glob(os.path.join(edit, "*_16x9.srt")) + glob.glob(os.path.join(edit, "*_9x16.srt")))
    if not srts: sys.exit("BROLL there is no finished video with captions in %s. Make the video first." % edit)
    cues = srt_cues(srts[0]); name = os.path.basename(srts[0])[:-4]
    if not cues: sys.exit("BROLL the captions file %s is empty." % srts[0])
    length = cues[-1][1]
    out = os.path.join(edit, "broll"); os.makedirs(out, exist_ok=True)
    SET = {}
    for sp_ in (os.path.join(HERE, "editor_settings.json"), os.path.join(os.path.dirname(edit), "editor_settings.json")):
        try: SET.update(json.load(open(sp_, encoding="utf-8-sig")))
        except (OSError, ValueError): pass
    ai = a.ai or (SET.get("ai") if SET.get("ai") in ("claude_code", "manual") else None) or ("claude_code" if shutil.which("claude") else "manual")
    model = a.model or SET.get("ai_model") or "sonnet"
    with_credit = a.with_credit or bool(SET.get("broll_with_credit"))
    prompt = BRIEF % {"length": length, "captions": "\n".join("%6.1f - %6.1f  %s" % c for c in cues)}
    mj = os.path.join(out, "moments.json")

    # ---- 1. the expert names the moments
    if not a.search_only:
        open(os.path.join(out, "PASTE_broll.md"), "w", encoding="utf-8").write(prompt)
        if ai == "manual":
            print("BROLL nothing was sent. Paste %s into any AI chat, save its reply as %s, then run this again with --search-only." % (os.path.join(out, "PASTE_broll.md"), mj)); sys.exit(0)
        if not shutil.which("claude"): sys.exit("BROLL the Claude Code program (\"claude\") is not installed or not on the path. Use --ai manual to paste the question into any AI yourself.")
        print("BROLL will send to Claude Code (model %s): the captions of this video, about %d words. No picture, video or sound." % (model, len(prompt.split())), flush=True)
        if not a.yes:
            try: ok = input("BROLL send it? (y/n) ").strip().lower().startswith("y")
            except EOFError: ok = False
            if not ok: print("BROLL nothing was sent."); sys.exit(0)
        cmd = ["claude", "-p", "--output-format", "json", "--model", model, "--tools", "Read", "--allowedTools", "Read", "--permission-prompts", "none",
               "--strict-mcp-config", "--setting-sources", "user", "--no-session-persistence"]
        d = None
        for attempt in (1, 2):
            t = time.time()
            p = subprocess.run([shutil.which("claude")] + cmd[1:], input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=out)
            try: R = json.loads(p.stdout); d = parse(R.get("result") or "")
            except ValueError: d = None; prompt += "\n\nYour last reply was not the JSON object. Reply with the JSON object only."; continue
            print("BROLL the expert answered in %d s (%s tokens out, $%.2f)" % (time.time() - t, (R.get("usage") or {}).get("output_tokens", "?"), R.get("total_cost_usd") or 0), flush=True)
            if isinstance(d, dict) and "moments" in d: break
            d = None
        if d is None: sys.exit("BROLL the expert gave no usable answer, so there is no b-roll list. Nothing was changed.")
        json.dump(d, open(mj, "w", encoding="utf-8"), indent=1)
    try: d = json.load(open(mj, encoding="utf-8-sig"))
    except (OSError, ValueError) as e: sys.exit("BROLL %s cannot be read (%s)." % (mj, e))

    # ---- 2. the PC keeps what the rules allow, as told (times on caption edges, not at the two ends, no overlaps)
    edges = sorted(set([c[0] for c in cues] + [c[1] for c in cues]))
    snap = lambda t: min(edges, key=lambda e: abs(e - t))
    moments, last = [], -99.0
    for m in sorted((m for m in d.get("moments") or [] if isinstance(m, dict)), key=lambda m: float(m.get("t0", 0))):
        try: t0, t1 = snap(float(m["t0"])), snap(float(m["t1"]))
        except (KeyError, TypeError, ValueError): continue
        qs = [str(q).strip() for q in (m.get("queries") or []) if str(q).strip()][:4]
        why = ("it has no search words" if not qs else "it is under 2 s" if t1 - t0 < 2.0 else "it is in the first 5 s" if t0 < 5.0 else
               "it is in the last 5 s" if t1 > length - 5.0 else "it starts under 4 s after the one before" if t0 - last < 4.0 else None)
        if why: print("BROLL left out the moment at %.1f s: %s" % (t0, why)); continue
        t1 = min(t1, t0 + 10.0)
        libs = [l for l in (m.get("libraries") or []) if l in LIBS] or ["commons"]
        moments.append({"t0": round(t0, 2), "t1": round(t1, 2), "line": str(m.get("line", ""))[:300], "show": str(m.get("show", ""))[:300],
                        "queries": qs, "libraries": libs, "kind": "image"})      # pictures only for now: broll_apply does not lay films in yet
        last = t1

    # ---- 3. the searches, exactly as written
    th_dir = os.path.join(out, "thumbs"); os.makedirs(th_dir, exist_ok=True)
    CACHE = os.path.join(out, "cache"); os.makedirs(CACHE, exist_ok=True)
    n_found = 0
    for i, m in enumerate(moments):
        # Every search gets its turn: the best of each, then the second best of each, so one broad search in one library
        # cannot fill the whole list (the first try: six pictures from "American Civil War photograph", one of them Lindbergh).
        lists, seen, cands = [], set(), []
        for q in m["queries"]:
            for lib in m["libraries"]:
                try: got = SEARCH[lib](q, m["kind"], max(2, a.per // 2), with_credit)
                except Exception as e: print("BROLL the search of %s for \"%s\" failed (%s)" % (lib, q, str(e)[:120])); got = []
                for c in got: c["query"] = q
                if got: lists.append(got)
        for rank in range(a.per):
            for got in lists:
                if rank < len(got) and got[rank]["page"] not in seen and len(cands) < a.per:
                    seen.add(got[rank]["page"]); cands.append(got[rank])
        for k, c in enumerate(cands):                       # the small preview, so the list can show it
            c["id"] = "m%02d_%d" % (i + 1, k + 1)
            b = get(c["thumb"], raw=True) if c.get("thumb") else None
            if b and len(b) > 500:
                tp = os.path.join(th_dir, c["id"] + ".jpg"); open(tp, "wb").write(b); c["thumb_file"] = os.path.relpath(tp, out)
        m["candidates"] = [c for c in cands if c.get("thumb_file")]
        n_found += len(m["candidates"])
        print("BROLL %s to %s  \"%s\": %d picture(s)%s" % ("%d:%04.1f" % (m["t0"] // 60, m["t0"] % 60), "%d:%04.1f" % (m["t1"] // 60, m["t1"] % 60),
                                                         m["show"][:70], len(m["candidates"]), "" if m["candidates"] else "  (searched: " + "; ".join(m["queries"]) + ")"), flush=True)
    json.dump({"video": name, "length": round(length, 2), "note": str(d.get("note", ""))[:600], "with_credit": with_credit, "moments": moments},
              open(os.path.join(out, "broll.json"), "w", encoding="utf-8"), indent=1)
    print("BROLL %d moment(s), %d picture(s) to choose from. Nothing is in the video yet: open the list to approve (broll_window.ps1)." % (len(moments), n_found))
    print("BROLL wrote", os.path.join(out, "broll.json"))
