"""The edit rendered by ffmpeg instead of Blender: the same pieces, framing, vignette, ending, captions and voice.

  python ffmpeg_render.py <edit folder> [--shape 16x9] [--cpu] [--raw] [--out <file.mp4>] [--compare]

It reads what the edit already decided (<edit>\\_build\\<name>_segs.json, written by edit_take.py: every piece of
picture with its file, frames, enlargement and centre; the finished voice) and only renders. Nothing is planned or
measured here, so the two engines cannot disagree about the cut.

  --raw      cut the camera files as recorded instead of the graded ones (no look; ffmpeg has no depth blur)
  --compare  after rendering, measure this video against the Blender one beside it (length, frames, picture
             likeness per frame) and say where they differ

Not done by this engine yet: the 5 frame dissolve where a shot is carried through a cut (it is a plain cut here,
and the run says how many), and the look itself (it uses the graded files Blender made, or none with --raw).
ffmpeg is found in TAKEEDITOR_FFMPEG, in ..\\TakeEditor_tools\\ffmpeg\\*\\bin, or on the path.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--shape", default="16x9"); ap.add_argument("--take"); ap.add_argument("--raw", action="store_true")
ap.add_argument("--out"); ap.add_argument("--compare", action="store_true"); ap.add_argument("--crf", type=int, default=18)
ap.add_argument("--gpu", action="store_true", help="(the default now) encode on an NVIDIA card (NVENC) when there is one")
ap.add_argument("--cpu", action="store_true", help="encode on the processor (libx264) even when an NVIDIA card is there")
a = ap.parse_args()
edit = os.path.abspath(a.edit)


def find(exe):
    c = [os.environ.get("TAKEEDITOR_" + exe.upper(), "")] + glob.glob(os.path.join(HERE, "..", "TakeEditor_tools", "ffmpeg", "*", "bin", exe + ".exe")) + [shutil.which(exe) or ""]
    return next((os.path.abspath(p) for p in c if p and os.path.exists(p)), None)


FF, FP = find("ffmpeg"), find("ffprobe")
if not FF: sys.exit("FFMPEG ffmpeg was not found (set TAKEEDITOR_FFMPEG to ffmpeg.exe, or put a build in ..\\TakeEditor_tools\\ffmpeg)")
cands = glob.glob(os.path.join(edit, "_build", (a.take or "*") + "_" + a.shape + "_segs.json"))
if len(cands) != 1: sys.exit("FFMPEG wanted one %s edit in %s, found %d (build it with make_edit.py first, or give --take)" % (a.shape, edit, len(cands)))
name = os.path.basename(cands[0])[:-len("_segs.json")]
S = json.load(open(cands[0], encoding="utf-8")); fps = S["fps"]; OW, OH = S["frame"]; parts = S["parts"]
total = sum(p["n"] for p in parts)
out = os.path.abspath(a.out or os.path.join(edit, name + "_ffmpeg.mp4"))
work = os.path.join(edit, "_build", "ffmpeg_" + name); os.makedirs(work, exist_ok=True)
t_start = time.time()
# The card is the default (Dec 6: about four times faster here, same picture). No NVIDIA card, or a driver that refuses: the processor.
a.gpu = not a.cpu and subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:r=30", "-frames:v", "3", "-c:v", "h264_nvenc", "-f", "null", "-"],
                                     capture_output=True).returncode == 0
print("FFMPEG encoding on %s" % ("the graphics card (NVENC)" if a.gpu else "the processor (libx264)" + ("" if a.cpu else ": no NVIDIA encoder answered")), flush=True)
ENC_MID = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "constqp", "-qp", "12"] if a.gpu else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10"]
ENC_OUT = ["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(a.crf + 6), "-b:v", "0"] if a.gpu else ["-c:v", "libx264", "-preset", "medium", "-crf", str(a.crf)]


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode: sys.exit("FFMPEG %s failed: %s" % (what, (r.stderr or "").strip()[-600:]))
    return r


# ---- each piece: its frames, its window of the source, at the output size
print("FFMPEG %d pieces, %d frames (%.1f s) at %d fps, %dx%d, %s" % (len(parts), total, total / fps, fps, OW, OH, "as recorded" if a.raw else "graded files"), flush=True)
lst = []
for k, p in enumerate(parts):
    src = p["src"] if a.raw or not p.get("graded") or not os.path.exists(p["graded"]) else p["graded"]
    cw, ch = OW / p["scale"], OH / p["scale"]
    x, y = p["cx"] - cw / 2, p["cy"] - ch / 2
    seg = os.path.join(work, "p%03d.mkv" % k); lst.append(seg)
    stamp = json.dumps([src, os.path.getmtime(src), p["in"], p["n"], p["scale"], p["cx"], p["cy"], OW, OH, fps, bool(a.gpu)])
    sp = seg + ".txt"
    if os.path.exists(seg) and os.path.exists(sp) and open(sp).read() == stamp: continue
    # -ss before -i: ffmpeg goes to the key frame before and decodes up to the exact frame, so the piece starts on its frame
    run([FF, "-y", "-v", "error", "-ss", "%.6f" % (p["in"] / fps), "-i", src, "-frames:v", str(p["n"]), "-an",
         "-vf", "crop=%.3f:%.3f:%.3f:%.3f:exact=1,scale=%d:%d:flags=bicubic,fps=%d,format=yuv420p" % (cw, ch, x, y, OW, OH, fps)] + ENC_MID + ["-g", str(fps), seg], "piece %d" % (k + 1))
    open(sp, "w").write(stamp)
    if (k + 1) % 10 == 0: print("FFMPEG   %d of %d pieces" % (k + 1, len(parts)), flush=True)
listfile = os.path.join(work, "list.txt")
open(listfile, "w", encoding="utf-8").write("".join("file '%s'\n" % s.replace("\\", "/").replace("'", "'\\''") for s in lst))

# ---- one pass over the joined pieces: vignette, captions on the tall picture, the ending, the voice
vig = os.path.join(edit, "_build", "vignette_%dx%d.png" % (OW, OH))
voice = S["voice"]
ins = [FF, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listfile, "-i", voice]
chain, last = [], "0:v"
if os.path.exists(vig) and not a.raw:
    ins += ["-loop", "1", "-framerate", str(fps), "-i", vig]
    chain.append("[0:v]format=gbrp[v0];[2:v]format=gbrp[vg];[v0][vg]blend=all_mode=multiply:shortest=1[v1]"); last = "v1"
srt = os.path.join(edit, name + ".srt")
if OH > OW and os.path.exists(srt):                       # the tall video carries its captions in the picture
    fonts = os.path.join(HERE, "fonts")
    esc = lambda p_: p_.replace("\\", "/").replace(":", "\\:")
    style = "FontName=Geist,Bold=1,FontSize=%d,PrimaryColour=&H00FFFFFF,BackColour=&H60000000,BorderStyle=4,Outline=0,Shadow=0,Alignment=2,MarginV=%d,MarginL=40,MarginR=40" % (15, 46)
    chain.append("[%s]subtitles='%s':fontsdir='%s':force_style='%s'[v2]" % (last, esc(srt), esc(fonts), style)); last = "v2"
if total > fps * 3:
    half = int(fps * 0.5)
    chain.append("[%s]fade=t=out:start_frame=%d:nb_frames=%d[v3]" % (last, total - half, half)); last = "v3"
chain.append("[%s]format=yuv420p[vo]" % last)
run(ins + ["-filter_complex", ";".join(chain), "-map", "[vo]", "-map", "1:a", "-frames:v", str(total), "-r", str(fps)] + ENC_OUT + ["-g", str(fps), "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
           "-movflags", "+faststart", "-shortest", out], "the final pass")
soft = sum(1 for ln in open(os.path.join(edit, "_build", name[:-len(a.shape) - 1] + "_log.txt"), encoding="utf-8", errors="replace") if "EDIT soft cut" in ln) \
    if os.path.exists(os.path.join(edit, "_build", name[:-len(a.shape) - 1] + "_log.txt")) else 0
print("FFMPEG wrote %s (%d MB) in %.0f s%s" % (out, os.path.getsize(out) // 1048576, time.time() - t_start,
      ". Note: Blender dissolves where a shot is carried through a cut; here those are plain cuts" if soft else ""), flush=True)

# ---- against Blender's render of the same edit
if a.compare:
    ref = os.path.join(edit, name + ".mp4")
    if not os.path.exists(ref) or not FP: sys.exit("FFMPEG nothing to compare with (%s, or ffprobe, is missing)" % ref)

    def probe(f):
        r = run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets,r_frame_rate:format=duration", "-of", "json", f], "ffprobe")
        d = json.loads(r.stdout); return int(d["streams"][0]["nb_read_packets"]), float(d["format"]["duration"])

    def loud(f):
        r = subprocess.run([FF, "-hide_banner", "-nostats", "-i", f, "-vn", "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr); return float(m[-1]) if m else None

    (n1, d1), (n2, d2) = probe(ref), probe(out)
    print("COMPARE frames: Blender %d, ffmpeg %d. Length: %.3f s, %.3f s" % (n1, n2, d1, d2))
    l1, l2 = loud(ref), loud(out)
    print("COMPARE loudness: Blender %s LUFS, ffmpeg %s LUFS" % (l1, l2))
    stats = os.path.join(work, "psnr.txt")
    subprocess.run([FF, "-y", "-v", "error", "-i", out, "-i", ref, "-lavfi", "[0:v][1:v]psnr=stats_file='%s'" % stats.replace("\\", "/").replace(":", "\\:"), "-f", "null", "-"],
                   capture_output=True, text=True)
    vals = [float(m.group(1)) if m.group(1) != "inf" else 99.0 for m in (re.search(r"psnr_avg:(\S+)", ln) for ln in open(stats)) if m]
    if vals:
        srt_ = sorted(vals); low = [(i, v) for i, v in enumerate(vals) if v < 26]
        print("COMPARE picture likeness (PSNR, dB; over 35 is the same picture to the eye, under 26 is a different frame): middle %.1f, lowest %.1f, %d of %d frames under 26"
              % (srt_[len(srt_) // 2], srt_[0], len(low), len(vals)))
        runs, prev = [], None
        for i, v in low:
            if prev is not None and i - prev <= 2: runs[-1][1] = i
            else: runs.append([i, i])
            prev = i
        for r0, r1 in runs[:12]: print("COMPARE   differs at %.2f s for %d frame(s)" % (r0 / fps, r1 - r0 + 1))
