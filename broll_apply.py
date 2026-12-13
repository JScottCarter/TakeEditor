"""B-roll, the last step: put the pictures you approved into the video.

    python broll_apply.py <edit folder> [--corner right|left] [--no-render]

Reads <edit>\\broll\\approved.json (written by the list window, broll_window.ps1). Downloads only those pictures,
then makes <video>_broll.mp4 beside the finished video: for each approved moment the picture fills the frame, with a
slow push in, and the speaker carries on in a circle in the corner. The sound and the captions are untouched.
The finished video itself is never changed. Also written:
  <video>_broll.srt          the same captions, for the new file
  BROLL_CREDITS.txt          every picture used: where it is from, its licence, its page. Paste it in the description.
  <video>_broll_check.jpg    one frame from the middle of every b-roll moment, to look at before publishing

Pictures only for now: a film from a library is not laid in yet.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, urllib.parse
from broll_find import get, UA

HERE = os.path.dirname(os.path.abspath(__file__))


def blender_exe():
    b = os.environ.get("TELEPROMPTER_BLENDER")
    if b and os.path.exists(b): return b
    for p in glob.glob(os.path.join(os.path.dirname(HERE), "Blender", "blender-*", "blender.exe")) + [shutil.which("blender") or ""]:
        if p and os.path.exists(p): return p
    sys.exit("BROLL Blender was not found. Set TELEPROMPTER_BLENDER to blender.exe (see INSTALL.md).")


def fetch(c, dest):
    """the approved picture itself, into dest (no extension yet). Returns the path, or None"""
    url = c.get("file")
    if not url and c.get("source") == "nasa":           # NASA lists a picture's files in a second answer: the large one, else the original
        d = get(c["asset"]) or {}
        hrefs = [i.get("href", "") for i in ((d.get("collection") or {}).get("items") or [])]
        url = next((h for k in ("~large.jpg", "~orig.jpg", "~medium.jpg") for h in hrefs if h.endswith(k)), None)
    if not url or not url.lower().startswith("https://"): return None
    b = get(urllib.parse.quote(url, safe=":/%?&=~,()'!*@"), raw=True)
    if not b or len(b) < 2000 or len(b) > 60e6: return None
    open(dest, "wb").write(b)
    return dest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("edit"); ap.add_argument("--corner", choices=["right", "left"], default="right")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    edit = os.path.abspath(a.edit); bdir = os.path.join(edit, "broll")
    try: ap_ = json.load(open(os.path.join(bdir, "approved.json"), encoding="utf-8-sig"))
    except (OSError, ValueError): sys.exit("BROLL nothing has been approved in %s yet. Open the b-roll list and choose pictures first." % edit)
    picks = [p for p in ap_.get("approved") or [] if p.get("candidate")]
    if not picks: sys.exit("BROLL no picture is approved, so the video stays as it is.")
    name = ap_["video"]; mp4 = os.path.join(edit, name + ".mp4")
    if not os.path.exists(mp4): sys.exit("BROLL the finished video %s is not there." % mp4)
    from PIL import Image, ImageDraw, ImageFilter
    Image.MAX_IMAGE_PIXELS = 300e6
    W, H = (1080, 1920) if name.endswith("_9x16") else (1920, 1080)
    fps = 30.0
    for ej in glob.glob(os.path.join(edit, "*_edit.json")):
        try: fps = float(json.load(open(ej, encoding="utf-8-sig")).get("fps") or 30.0)
        except (OSError, ValueError): pass
    media, frames = os.path.join(bdir, "media"), os.path.join(bdir, "frames")
    os.makedirs(media, exist_ok=True); os.makedirs(frames, exist_ok=True)

    moments, credits = [], []
    for p in picks:
        c = p["candidate"]; cid = re.sub(r"[^A-Za-z0-9_]", "", str(c.get("id", "")))
        if c.get("video"): print("BROLL %s is a film: films are not laid in yet, so it is left out." % c.get("title")); continue
        src = os.path.join(media, cid + ".bin")
        if not os.path.exists(src):
            print("BROLL downloading \"%s\" from %s" % (c.get("title", "")[:70], c.get("source")), flush=True)
            if not fetch(c, src): print("BROLL could not download it, so that moment keeps your face."); continue
        try: im = Image.open(src); im.load(); im = im.convert("RGB")
        except Exception as e: print("BROLL \"%s\" is not a picture this PC can open (%s): left out." % (c.get("title", "")[:60], str(e)[:80])); continue
        # the whole picture, never cropped: it sits on a blurred, darkened copy of itself that fills the frame
        cover = max(W / im.width, H / im.height); fit = min(W / im.width, H / im.height)
        bg = im.resize((max(W, round(im.width * cover)), max(H, round(im.height * cover))), Image.LANCZOS)
        bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H)).filter(ImageFilter.GaussianBlur(40)).point(lambda v: int(v * 0.45))
        if cover / fit > 1.12:
            fg = im.resize((round(im.width * fit), round(im.height * fit)), Image.LANCZOS); bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
        else:                                               # nearly the frame's shape already: fill the frame, lose a sliver
            fg = im.resize((max(W, round(im.width * cover)), max(H, round(im.height * cover))), Image.LANCZOS)
            bg = fg.crop(((fg.width - W) // 2, (fg.height - H) // 2, (fg.width - W) // 2 + W, (fg.height - H) // 2 + H))
        fp = os.path.join(frames, cid + ".png"); bg.save(fp)
        moments.append({"t0": float(p["t0"]), "t1": float(p["t1"]), "png": fp, "id": cid})
        credits.append((p, c))
    if not moments: sys.exit("BROLL none of the approved pictures could be used, so no video was made.")

    # the circle: where the speaker shows, and the ring drawn round it
    D = round(0.30 * min(W, H)); mg = round(0.045 * min(W, H)); cy = H - mg - D // 2 - (round(0.10 * H) if H > W else 0)
    cx = (W - mg - D // 2) if a.corner == "right" else (mg + D // 2)
    SS = 4                                                  # drawn large and brought down, so the edge is smooth
    def disc(fill, bg_, mode, ring=0):
        big = Image.new(mode, (W * SS, H * SS), bg_); dr = ImageDraw.Draw(big)
        box = [(cx - D / 2) * SS, (cy - D / 2) * SS, (cx + D / 2) * SS, (cy + D / 2) * SS]
        if ring: dr.ellipse(box, outline=fill, width=ring * SS)
        else: dr.ellipse(box, fill=fill)
        return big.resize((W, H), Image.LANCZOS)
    maskp, ringp = os.path.join(frames, "_circle_mask.png"), os.path.join(frames, "_circle_ring.png")
    disc((255, 255, 255), (0, 0, 0), "RGB").save(maskp)
    disc((255, 255, 255, 235), (0, 0, 0, 0), "RGBA", ring=max(3, D // 60)).save(ringp)

    out = os.path.join(edit, name + "_broll.mp4")
    job = {"video": mp4, "out": out, "fps": fps, "size": [W, H], "moments": moments, "mask": maskp, "ring": ringp, "circle": [cx, cy, D],
           "work": os.path.join(bdir, "work"), "track_face": os.path.join(HERE, "track_face.ps1"), "render": not a.no_render}
    os.makedirs(job["work"], exist_ok=True)
    jp = os.path.join(bdir, "job.json"); json.dump(job, open(jp, "w", encoding="utf-8"), indent=1)
    print("BROLL laying %d picture(s) into the video (the whole video is written again: a few minutes)..." % len(moments), flush=True)
    r = subprocess.run([blender_exe(), "-b", "--factory-startup", "-P", os.path.join(HERE, "broll_blender.py"), "--", jp], capture_output=True, text=True, encoding="utf-8", errors="replace")
    open(os.path.join(bdir, "blender_log.txt"), "w", encoding="utf-8").write(r.stdout + "\n" + r.stderr)
    for ln in r.stdout.splitlines():
        if ln.startswith("BROLL"): print(ln, flush=True)
    if r.returncode or (not a.no_render and not os.path.exists(out)):
        sys.exit("BROLL the video was not made. The reason is in %s" % os.path.join(bdir, "blender_log.txt"))

    srt = os.path.join(edit, name + ".srt")
    if os.path.exists(srt): shutil.copyfile(srt, os.path.join(edit, name + "_broll.srt"))
    lic = {"pd": "Public domain", "cc0": "CC0", "by": "CC BY", "by-sa": "CC BY-SA"}
    with open(os.path.join(edit, "BROLL_CREDITS.txt"), "w", encoding="utf-8") as f:
        f.write("Pictures in %s_broll.mp4\n\n" % name)
        for p, c in credits:
            f.write("%d:%02d  %s\n       %s%s. %s.\n       %s\n\n" % (p["t0"] // 60, p["t0"] % 60, c.get("title", ""), (c["by"] + ", ") if c.get("by") else "",
                    {"commons": "via Wikimedia Commons", "loc": "Library of Congress", "nasa": "NASA", "archive": "Internet Archive"}.get(c.get("source"), c.get("source")),
                    c.get("licence_text") or lic.get(c.get("licence"), c.get("licence")), c.get("page", "")))
        if any(c.get("credit_needed") for _, c in credits): f.write("The CC BY and CC BY-SA pictures above MUST be credited where you publish: paste their lines into the description.\n")
        f.write("The licence of each picture is what its library states. Open the page and look before you publish.\n")
    # one frame from the middle of each moment, side by side, to look at
    tiles = [Image.open(q).convert("RGB") for q in sorted(glob.glob(os.path.join(job["work"], "check_*.jpg")))]
    if tiles:
        tw = 640; th = round(tw * H / W); cols = min(3, len(tiles)); rows = -(-len(tiles) // cols)
        sheet = Image.new("RGB", (cols * tw, rows * th), (20, 20, 20))
        for i, t in enumerate(tiles): sheet.paste(t.resize((tw, th), Image.LANCZOS), ((i % cols) * tw, (i // cols) * th))
        sheet.save(os.path.join(edit, name + "_broll_check.jpg"), quality=88)
    print("BROLL wrote %s" % out if not a.no_render else "BROLL check frames only (no video was asked for): %s" % os.path.join(edit, name + "_broll_check.jpg"))
    print("BROLL credits: %s" % os.path.join(edit, "BROLL_CREDITS.txt"))
