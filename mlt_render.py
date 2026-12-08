r"""The edit as an MLT project: a file that melt renders with no window, and that Shotcut and Kdenlive can open.

    python mlt_render.py <edit folder> [--shape 16x9] [--take <name>] [--raw] [--out video.mp4] [--project-only] [--compare]

It reads what edit_take.py wrote down about a built edit (the same data ffmpeg_render.py and export_timeline.py use:
every piece's file, frames, enlargement and centre, the dissolves, the vignette, the finished voice) and writes
<edit>\<name>.mlt, then has melt render it to <name>_mlt.mp4.

  --project-only  write the .mlt file and stop (to open it in Shotcut or Kdenlive, or render it later)
  --raw           the camera files instead of the graded ones, and no vignette
  --compare       after rendering, measure this video against the Blender one beside it (needs ffmpeg)

In the project: one video track with every piece (cropped and enlarged as planned), a track under it that holds the
few frames a carried shot runs on through a cut (the piece above fades in over them), a vignette track, the voice,
the tall video's captions and the fade at the end. The look is not made here: it uses the graded files Blender made.
melt is found in TAKEEDITOR_MELT, in ..\TakeEditor_tools\kdenlive\*\bin, in a Kdenlive or Shotcut that is installed,
or on the path.
"""
import argparse, glob, os, shutil, subprocess, sys, time
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--shape", default="16x9"); ap.add_argument("--take"); ap.add_argument("--raw", action="store_true")
ap.add_argument("--out"); ap.add_argument("--compare", action="store_true"); ap.add_argument("--crf", type=int, default=18)
ap.add_argument("--project-only", action="store_true")
a = ap.parse_args()
edit = os.path.abspath(a.edit)
if not os.path.isdir(edit): sys.exit("MLT there is no folder %s. Give the edit folder (the one that holds the finished videos)." % edit)

from render_common import find_ffmpeg, pick_edit, tall_cues, no_captions_text, write_ass, compare


def find_melt():
    env = os.environ.get("TAKEEDITOR_MELT", "").strip().strip('"')
    if env and not os.path.isfile(env):
        sys.exit("MLT TAKEEDITOR_MELT is set to %s, and there is no such file. Correct it, or remove it." % env)
    c = [env] + glob.glob(os.path.join(HERE, "..", "TakeEditor_tools", "kdenlive", "*", "bin", "melt.exe"))
    for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
        if pf: c += [os.path.join(pf, "kdenlive", "bin", "melt.exe"), os.path.join(pf, "Shotcut", "melt.exe")]
    c.append(shutil.which("melt") or "")
    return next((os.path.abspath(p) for p in c if p and os.path.exists(p)), None)


name, S = pick_edit(edit, a.shape, a.take, "MLT")
fps = int(S["fps"]); OW, OH = S["frame"]; parts = S["parts"]; total = sum(p["n"] for p in parts)
softs = {s["rec"]: s for s in (S.get("soft") or [])}
work = os.path.join(edit, "_build", "mlt_" + name); os.makedirs(work, exist_ok=True)
proj = os.path.join(edit, name + ".mlt")
out = os.path.abspath(a.out or os.path.join(edit, name + "_mlt.mp4"))
X = []


def prop(k, v): return '<property name="%s">%s</property>' % (k, escape(str(v)))


def shown(p): return p["src"] if a.raw or not p.get("graded") or not os.path.exists(p["graded"]) else p["graded"]


def rect_of(p):
    """Where the whole source picture is put so that the piece's window fills the frame. With "distort" on, MLT
    stretches the source into exactly this rectangle, so it has the source's own shape at the piece's enlargement."""
    x, y = p["cx"] - OW / p["scale"] / 2, p["cy"] - OH / p["scale"] / 2          # the window's corner, source pixels
    return "%.3f %.3f %.3f %.3f 1" % (-x * p["scale"], -y * p["scale"], p["W"] * p["scale"], p["H"] * p["scale"])


def clip(pid, p, f0, n, fade_in=0):
    """one stretch of a source file as its own producer, enlarged and placed so the piece's window fills the frame
    (the frames it runs are named where it is put on its track)"""
    X.append(' <producer id="%s">' % pid)
    X.append("  " + prop("resource", shown(p)) + prop("mlt_service", "avformat") + prop("audio_index", -1) + prop("seekable", 1))
    X.append('  <filter>' + prop("mlt_service", "affine") + prop("transition.rect", rect_of(p)) + prop("transition.distort", 1) + prop("transition.fill", 1)
             + prop("background", "color:#000000") + '</filter>')
    if fade_in:        # a carried shot: this piece comes in over the old picture under it, frame i showing i/n of it
        X.append('  <filter in="%d" out="%d">' % (f0, f0 + n - 1) + prop("mlt_service", "brightness") + prop("level", 1)
                 + prop("alpha", "0=0;%d=1" % fade_in) + '</filter>')
    X.append(' </producer>')


X.append('<?xml version="1.0" encoding="utf-8"?>')
X.append('<mlt LC_NUMERIC="C" version="7.0.0" title=%s producer="main">' % quoteattr(name))
X.append(' <profile description=%s width="%d" height="%d" progressive="1" sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="%d" '
         'display_aspect_den="%d" frame_rate_num="%d" frame_rate_den="1" colorspace="709"/>' % (quoteattr("%dx%d %d fps" % (OW, OH, fps)), OW, OH, OW, OH, fps))
main, under, n_soft = [], [], 0
cursor = 0
for k, p in enumerate(parts):
    sf = softs.get(p["rec"]) if k else None
    clip("piece%03d" % k, p, p["in"], p["n"], fade_in=int(sf["n"]) if sf else 0)
    main.append('  <entry producer="piece%03d" in="%d" out="%d"/>' % (k, p["in"], p["in"] + p["n"] - 1))
    if sf:
        q = parts[k - 1]; n = min(int(sf["n"]), p["n"])
        clip("tail%03d" % k, q, int(sf["in"]), n)
        gap = p["rec"] - cursor
        if gap > 0: under.append('  <blank length="%d"/>' % gap)
        under.append('  <entry producer="tail%03d" in="%d" out="%d"/>' % (k, int(sf["in"]), int(sf["in"]) + n - 1))
        cursor = p["rec"] + n; n_soft += 1
if total - cursor > 0: under.append('  <blank length="%d"/>' % (total - cursor))
X.append(' <producer id="black" in="0" out="%d">' % (total - 1) + prop("resource", "black") + prop("mlt_service", "color") + prop("length", total) + '</producer>')
X.append(' <playlist id="background"><entry producer="black" in="0" out="%d"/></playlist>' % (total - 1))
X.append(' <playlist id="carried">'); X += under; X.append(' </playlist>')
X.append(' <playlist id="video">'); X += main; X.append(' </playlist>')
vig = os.path.join(edit, "_build", "vignette_%dx%d.png" % (OW, OH))
has_vig = os.path.exists(vig) and not a.raw
if has_vig:
    X.append(' <producer id="vignette" in="0" out="%d">' % (total - 1) + prop("resource", vig) + prop("mlt_service", "qimage") + prop("length", total) + prop("ttl", 1) + '</producer>')
    X.append(' <playlist id="vignette_track"><entry producer="vignette" in="0" out="%d"/></playlist>' % (total - 1))
voice = S["voice"]
X.append(' <producer id="voice">' + prop("resource", voice) + prop("mlt_service", "avformat") + prop("video_index", -1) + '</producer>')
X.append(' <playlist id="sound"><entry producer="voice"/></playlist>')
X.append(' <tractor id="main" in="0" out="%d">' % (total - 1))
tracks = ["background", "carried", "video"] + (["vignette_track"] if has_vig else [])
for t in tracks: X.append('  <track producer="%s"/>' % t)
X.append('  <track producer="sound" hide="video"/>')
X.append('  <transition in="0" out="%d">' % (total - 1) + prop("mlt_service", "mix") + prop("a_track", 0) + prop("b_track", len(tracks)) + prop("sum", 1) + prop("always_active", 1) + '</transition>')
for b in (1, 2):
    X.append('  <transition in="0" out="%d">' % (total - 1) + prop("mlt_service", "frei0r.cairoblend") + prop("a_track", 0) + prop("b_track", b)
             + prop("1", "normal") + prop("always_active", 1) + '</transition>')
if has_vig:
    X.append('  <transition in="0" out="%d">' % (total - 1) + prop("mlt_service", "frei0r.cairoblend") + prop("a_track", 0) + prop("b_track", 3)
             + prop("1", "multiply") + prop("always_active", 1) + '</transition>')
n_caps, cap_src = 0, None
if OH > OW:                       # the tall video carries its captions in the picture
    cues, cap_src = tall_cues(edit, name, a.shape)
    if not cues: print(no_captions_text("MLT", edit, name, a.shape, cap_src), flush=True)
    else:
        assf = os.path.join(work, "captions.ass")
        most = write_ass(cues, OW, OH, fps, assf)
        if most > 3: print("MLT note: the longest caption is %d lines in the tall picture" % most, flush=True)
        esc = lambda p_: p_.replace("\\", "/")      # MLT hands the name to the filter as it is: an escaped colon is taken for a relative path
        X.append('  <filter in="0" out="%d">' % (total - 1) + prop("mlt_service", "avfilter.subtitles") + prop("av.filename", esc(assf))
                 + prop("av.fontsdir", esc(os.path.join(HERE, "fonts"))) + '</filter>')
        n_caps = len(cues)
if total > fps * 3:
    half = int(fps * 0.5)       # the last frame is black, as in Blender's
    X.append('  <filter in="0" out="%d">' % (total - 1) + prop("mlt_service", "brightness") + prop("level", "%d=1;%d=0" % (total - half - 1, total - 1)) + '</filter>')
X.append(' </tractor>')
X.append('</mlt>')
open(proj, "w", encoding="utf-8").write("\n".join(X) + "\n")
print("MLT %d pieces, %d frames (%.1f s) at %d fps, %dx%d, %s%s%s" % (len(parts), total, total / fps, fps, OW, OH, "as recorded" if a.raw else "graded files",
      ", %d dissolve(s)" % n_soft if n_soft else "", ", %d captions (from %s)" % (n_caps, os.path.basename(cap_src)) if n_caps else ""), flush=True)
print("MLT wrote the project %s" % proj, flush=True)
if a.project_only:
    print("MLT Open it in Shotcut (File > Open MLT XML as clip, or drag it in) or Kdenlive (Project > Add clip). It points at the files where they are now: do not move them.")
    sys.exit(0)

MELT = find_melt()
if not MELT: sys.exit("MLT melt was not found, so the project was written but not rendered. melt comes with Kdenlive and Shotcut (both free).\n"
                      "MLT Put Kdenlive's standalone folder in TakeEditor_tools\\kdenlive beside the TakeEditor folder, or set TAKEEDITOR_MELT to the full path of melt.exe.")
t0 = time.time()
cmd = [MELT, proj, "-progress2", "-consumer", "avformat:" + out, "vcodec=libx264", "preset=medium", "crf=%d" % a.crf, "pix_fmt=yuv420p", "g=%d" % fps, "bf=2",
       "acodec=aac", "ab=192k", "ar=48000", "channels=2", "movflags=+faststart", "real_time=-%d" % max(1, min(8, (os.cpu_count() or 4) // 2))]
# No width, height or frame rate on the consumer: the project's profile says them, and naming a size here makes melt
# render at a "preview scale" that moves every enlarged piece (found Dec 8: head smaller, a black bar at the left).
log = open(os.path.join(work, "melt_log.txt"), "w", encoding="utf-8", errors="replace")
r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=work)
log.close()
if r.returncode or not os.path.exists(out) or os.path.getsize(out) < 10000:
    tail = [l.strip() for l in open(log.name, encoding="utf-8", errors="replace").read().replace("\r", "\n").splitlines() if l.strip() and "percentage" not in l][-6:]
    sys.exit("MLT melt could not render the project. What it said last:\n" + "\n".join("MLT   " + l[:200] for l in tail) + "\nMLT The full text is in " + log.name)
FF, FP = find_ffmpeg("ffmpeg", "MLT"), find_ffmpeg("ffprobe", "MLT")
if FP:      # said, not assumed: the video holds every frame of the cut
    r_ = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", out], capture_output=True, text=True)
    got = r_.stdout.strip().split(",")[0]
    if got.isdigit() and int(got) != total: print("MLT WARNING: the video has %s frames, the cut has %d" % (got, total), flush=True)
print("MLT wrote %s (%d MB) in %.0f s" % (out, os.path.getsize(out) // 1048576, time.time() - t0), flush=True)
if a.compare:
    ref = os.path.join(edit, name + ".mp4")
    if not os.path.exists(ref) or not FF or not FP: sys.exit("MLT nothing to compare with (%s, or ffmpeg, is missing)" % ref)
    compare(FF, FP, ref, out, work, fps, "melt")
