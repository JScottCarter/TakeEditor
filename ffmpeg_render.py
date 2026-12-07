"""The edit rendered by ffmpeg instead of Blender: the same pieces, framing, vignette, ending, captions and voice.

  python ffmpeg_render.py <edit folder> [--shape 16x9] [--cpu] [--raw] [--out <file.mp4>] [--compare]

It reads what the edit already decided (<edit>\\_build\\<name>_segs.json, written by edit_take.py: every piece of
picture with its file, frames, enlargement and centre; the finished voice) and only renders. Nothing is planned or
measured here, so the two engines cannot disagree about the cut.

  --raw      cut the camera files as recorded instead of the graded ones (no look; ffmpeg has no depth blur)
  --compare  after rendering, measure this video against the Blender one beside it (length, frames, picture
             likeness per frame) and say where they differ

Not done by this engine yet: the look itself (it uses the graded files Blender made, or none with --raw). An edit
built before Dec 8 does not say where its dissolves are (a shot carried through a cut): those are plain cuts here,
and the run says how many; build the edit again to get them.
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


def font_widths(path):
    """Letter widths of a TrueType font, as a share of its size: just enough of the file is read (the character map and
    the widths table) to break caption lines and size their box without another program."""
    import struct
    d = open(path, "rb").read()
    tabs = {d[12 + 16 * i:16 + 16 * i].decode("latin1"): struct.unpack(">II", d[20 + 16 * i:28 + 16 * i]) for i in range(struct.unpack(">H", d[4:6])[0])}
    upm = struct.unpack(">H", d[tabs["head"][0] + 18:tabs["head"][0] + 20])[0]
    nh = struct.unpack(">H", d[tabs["hhea"][0] + 34:tabs["hhea"][0] + 36])[0]
    hm = tabs["hmtx"][0]; aw = [struct.unpack(">H", d[hm + 4 * i:hm + 4 * i + 2])[0] for i in range(nh)]
    cm = tabs["cmap"][0]; gid = {}
    subs = [struct.unpack(">HHI", d[cm + 4 + 8 * i:cm + 12 + 8 * i]) for i in range(struct.unpack(">H", d[cm + 2:cm + 4])[0])]
    for want in (12, 4):
        for pl, en, off in subs:
            o = cm + off; fmt = struct.unpack(">H", d[o:o + 2])[0]
            if fmt != want or gid: continue
            if fmt == 12:
                for g in range(struct.unpack(">I", d[o + 12:o + 16])[0]):
                    c0, c1, g0 = struct.unpack(">III", d[o + 16 + 12 * g:o + 28 + 12 * g])
                    if c1 - c0 < 70000:
                        for c in range(c0, c1 + 1): gid[c] = g0 + c - c0
            else:
                n = struct.unpack(">H", d[o + 6:o + 8])[0] // 2
                ends = struct.unpack(">%dH" % n, d[o + 14:o + 14 + 2 * n]); st = o + 16 + 2 * n
                starts = struct.unpack(">%dH" % n, d[st:st + 2 * n]); deltas = struct.unpack(">%dh" % n, d[st + 2 * n:st + 4 * n])
                ro = st + 4 * n; ranges = struct.unpack(">%dH" % n, d[ro:ro + 2 * n])
                for i in range(n):
                    for c in range(starts[i], min(ends[i], 0xFFFE) + 1):
                        if ranges[i] == 0: g = (c + deltas[i]) & 0xFFFF
                        else:
                            q = ro + 2 * i + ranges[i] + 2 * (c - starts[i]); g = struct.unpack(">H", d[q:q + 2])[0]
                            g = (g + deltas[i]) & 0xFFFF if g else 0
                        gid[c] = g
    return lambda ch: aw[min(gid.get(ord(ch), 0), nh - 1)] / upm


def find(exe):
    env = os.environ.get("TAKEEDITOR_" + exe.upper(), "").strip().strip('"')
    if env and not os.path.isfile(env):     # a path somebody set and got wrong is said, not skipped for another ffmpeg
        sys.exit("FFMPEG TAKEEDITOR_%s is set to %s, and there is no such file. Correct it, or remove it to use the ffmpeg in ..\\TakeEditor_tools\\ffmpeg or on the path."
                 % (exe.upper(), env))
    c = [env] +glob.glob(os.path.join(HERE, "..", "TakeEditor_tools", "ffmpeg", "*", "bin", exe + ".exe")) + [shutil.which(exe) or ""]
    return next((os.path.abspath(p) for p in c if p and os.path.exists(p)), None)


FF, FP = find("ffmpeg"), find("ffprobe")
if not FF: sys.exit("FFMPEG ffmpeg was not found. It should be in the TakeEditor_tools\\ffmpeg folder beside the TakeEditor folder (%s).\n"
                    "FFMPEG Or set TAKEEDITOR_FFMPEG to the full path of ffmpeg.exe." % os.path.abspath(os.path.join(HERE, "..", "TakeEditor_tools", "ffmpeg")))
cands = glob.glob(os.path.join(edit, "_build", (a.take or "*") + "_" + a.shape + "_segs.json"))
if not cands: sys.exit("FFMPEG No %s edit found in this folder%s: %s\nFFMPEG Make the video first (Edit Take.bat), then run this on its edit folder."
                       % (a.shape, " for the take " + a.take if a.take else "", edit))
if len(cands) > 1: sys.exit("FFMPEG This folder holds the edits of %d takes. Say which one with --take <take name>:\n%s"
                            % (len(cands), "\n".join("FFMPEG   " + os.path.basename(c)[:-len("_" + a.shape + "_segs.json")] for c in sorted(cands))))
name = os.path.basename(cands[0])[:-len("_segs.json")]
S = json.load(open(cands[0], encoding="utf-8")); fps = S["fps"]; OW, OH = S["frame"]; parts = S["parts"]
total = sum(p["n"] for p in parts)
out = os.path.abspath(a.out or os.path.join(edit, name + "_ffmpeg.mp4"))
work = os.path.join(edit, "_build", "ffmpeg_" + name); os.makedirs(work, exist_ok=True)
t_start = time.time()
# The card is the default (Dec 6: about four times faster here, same picture). No NVIDIA card, or a driver that refuses: the processor.
a.gpu = not a.cpu and subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:r=30", "-frames:v", "3", "-c:v", "h264_nvenc", "-f", "null", "-"],
                                     capture_output=True).returncode == 0
print("FFMPEG Making the video on %s" % ("the graphics card" if a.gpu else "the processor" + (" (you asked for it with --cpu)" if a.cpu else " (slower): no NVIDIA graphics card answered")), flush=True)
ENC = {"mid": (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "constqp", "-qp", "12"], ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10"]),
       "out": (["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(a.crf + 6), "-b:v", "0"], ["-c:v", "libx264", "-preset", "medium", "-crf", str(a.crf)])}
NVENC = os.environ.get("TAKEEDITOR_TEST_NVENC", "h264_nvenc")       # tests only: a wrong name here makes the card "refuse" partway


def run(cmd, what, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if r.returncode: sys.exit("FFMPEG %s failed: %s" % (what, (r.stderr or "").strip()[-600:]))
    return r


def encode(head, which, tail, what, cwd=None):
    """One encode. On the card first; if the card refuses (driver, memory, too many sessions), this piece and
    everything after it is done on the processor instead of stopping the whole render."""
    if a.gpu:
        r = subprocess.run(head + [NVENC if x == "h264_nvenc" else x for x in ENC[which][0]] + tail, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
        if not r.returncode: return
        a.gpu = False
        print("FFMPEG the graphics card stopped encoding at %s (%s). Carrying on with the processor: slower, same picture."
              % (what, ((r.stderr or "").strip().splitlines() or ["no reason given"])[-1][:160]), flush=True)
    run(head + ENC[which][1] + tail, what, cwd)


# ---- each piece: its frames, its window of the source, at the output size
print("FFMPEG %d pieces, %d frames (%.1f s) at %d fps, %dx%d, %s" % (len(parts), total, total / fps, fps, OW, OH, "as recorded" if a.raw else "graded files"), flush=True)
lst = []
SOFTS, n_soft = S.get("soft") or [], 0
for k, p in enumerate(parts):
    src = p["src"] if a.raw or not p.get("graded") or not os.path.exists(p["graded"]) else p["graded"]
    cw, ch = OW / p["scale"], OH / p["scale"]
    x, y = p["cx"] - cw / 2, p["cy"] - ch / 2
    seg = os.path.join(work, "p%03d.mkv" % k); lst.append(seg)
    # A shot carried through a cut: the picture before runs on for a few frames underneath and this one fades in
    # over it (edit_take.py carry()). Same sums as Blender's: frame i of the dissolve shows i/n of the new picture.
    sf = next((s_ for s_ in SOFTS if s_["rec"] == p["rec"]), None) if k else None
    stamp = json.dumps([src, os.path.getmtime(src), p["in"], p["n"], p["scale"], p["cx"], p["cy"], OW, OH, fps, bool(a.gpu), sf])
    sp = seg + ".txt"
    if os.path.exists(seg) and os.path.exists(sp) and open(sp).read() == stamp: continue
    # -ss before -i: ffmpeg goes to the key frame before and decodes up to the exact frame, so the piece starts on its frame.
    # tpad: a recording can hold a frame fewer than its header says, so a piece that runs to its very end came out
    # one frame short (Dec 7). The last frame is held to fill the count, as Blender does; -frames:v cuts the rest.
    vf = "crop=%.3f:%.3f:%.3f:%.3f:exact=1,scale=%d:%d:flags=bicubic,fps=%d,tpad=stop_mode=clone:stop_duration=2" % (cw, ch, x, y, OW, OH, fps)
    if sf:
        q = parts[k - 1]
        qsrc = q["src"] if a.raw or not q.get("graded") or not os.path.exists(q["graded"]) else q["graded"]
        qw, qh = OW / q["scale"], OH / q["scale"]
        n = int(sf["n"])
        encode([FF, "-y", "-v", "error", "-ss", "%.6f" % (p["in"] / fps), "-i", src, "-ss", "%.6f" % (sf["in"] / fps), "-i", qsrc, "-an",
                "-filter_complex",
                "[0:v]%s,format=gbrp[new];[1:v]crop=%.3f:%.3f:%.3f:%.3f:exact=1,scale=%d:%d:flags=bicubic,fps=%d,tpad=stop_mode=clone:stop_duration=%d,format=gbrp[old];"
                "[old][new]blend=all_expr='A*(1-min(N/%d,1))+B*min(N/%d,1)':shortest=1,format=yuv420p[v]"
                % (vf, qw, qh, q["cx"] - qw / 2, q["cy"] - qh / 2, OW, OH, fps, int(p["n"] / fps) + 3, n, n),
                "-map", "[v]", "-frames:v", str(p["n"])],
               "mid", ["-g", str(fps), seg], "piece %d" % (k + 1))
        n_soft += 1
    else:
        encode([FF, "-y", "-v", "error", "-ss", "%.6f" % (p["in"] / fps), "-i", src, "-frames:v", str(p["n"]), "-an", "-vf", vf + ",format=yuv420p"],
               "mid", ["-g", str(fps), seg], "piece %d" % (k + 1))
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
if OH > OW:                       # the tall video carries its captions in the picture
    # The captions, already in the cut's own time. Blender burns them into the tall video and writes no file for
    # it, so they are read from the wide video's file of the same take (same cut, same times) when the tall one has none.
    base = name[:-len(a.shape) - 1]
    srt = next((f for f in [os.path.join(edit, name + ".srt")] + sorted(glob.glob(os.path.join(edit, base + "_*x*.srt"))) if os.path.exists(f)), None)
    cues = []
    drawn = os.path.join(edit, "_build", name + "_cues.json")      # the captions exactly as Blender drew them into this tall video
    if os.path.exists(drawn):
        cues = [(c[0], c[1], " ".join(x.strip() for x in c[2])) for c in json.load(open(drawn, encoding="utf-8"))]
        srt = drawn
    elif srt:
        secs = lambda v: sum(float(x) * m for x, m in zip(v.strip().replace(",", ".").split(":"), (3600, 60, 1)))
        for b in re.split(r"\n\s*\n", open(srt, encoding="utf-8-sig").read().strip()):
            ln = b.strip().splitlines()
            if len(ln) >= 3 and "-->" in ln[1]:
                t0, t1 = [secs(v) for v in ln[1].split("-->")]
                cues.append((t0, t1, " ".join(x.strip() for x in ln[2:])))      # one block, wrapped to the narrow frame
    if not cues:
        print("FFMPEG WARNING: this tall video has NO captions. Blender draws them into the tall picture; this engine needs the caption file\n"
              "FFMPEG   of the same take to do that (%s) and found %s. Build the wide shape too, then run this again."
              % (os.path.join(edit, base + "_16x9.srt"), "none" if not srt else "it empty"), flush=True)
    else:
        # The same look as edit_take.py's: Geist Bold at 4.5 percent of the width, wrapped at 92 percent of it, white
        # on one soft dark rounded box 1.2 percent of the width larger than the words, the box's bottom 16.2 percent
        # up the picture less that margin (below the chin, above the app's buttons). The lines are broken here, from
        # the font's own letter widths, so the box can be drawn to fit them. libass sizes a font by its full line
        # (Geist: 1.3 em, and it comes out 4 percent small), Blender by the em.
        fs = int(round(OW * 0.045)); pad = int(round(OW * 0.012)); step = fs * 1.3
        adv = font_widths(os.path.join(HERE, "fonts", "Geist-Bold.ttf"))
        width = lambda t: sum(adv(ch) for ch in t) * fs
        tc = lambda v: "%d:%02d:%05.2f" % (v // 3600, v % 3600 // 60, v % 60)
        mv = int(round(OH * 0.162)) - pad - int(round(fs * 0.295)) + int(round(fs * 0.6))
        ass = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: %d" % OW, "PlayResY: %d" % OH, "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
               "[V4+ Styles]",
               "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
               "Style: Cap,Geist,%.1f,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,0,1,2,0,0,%d,1" % (fs * 1.352, mv),
               "Style: Box,Geist,20,&H620D0A08,&H620D0A08,&H620D0A08,&H620D0A08,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
               "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
        most = 0
        for t0, t1, text in cues:
            f0 = int(round(t0 * fps)); f1 = max(f0 + 4, int(round(t1 * fps)))           # on the same frames as Blender's
            lines, cur = [], ""
            for wd in text.replace("{", "(").replace("}", ")").split():
                if cur and width(cur + " " + wd) > OW * 0.92: lines.append(cur); cur = wd
                else: cur = (cur + " " + wd).strip()
            if cur: lines.append(cur)
            most = max(most, len(lines))
            bw = max(width(l) for l in lines) + 2 * pad; bh = len(lines) * step + 2 * pad - 2
            x0, x1 = (OW - bw) / 2, (OW + bw) / 2; y1 = OH - (int(round(OH * 0.162)) - pad); y0 = y1 - bh
            r = min(fs * 0.58, bh / 2, bw / 2); k = r * 0.448                               # round corners, as Blender's box
            path = ("m %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f "
                    "l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f"
                    % (x0 + r, y0, x1 - r, y0, x1 - k, y0, x1, y0 + k, x1, y0 + r, x1, y1 - r, x1, y1 - k, x1 - k, y1, x1 - r, y1,
                       x0 + r, y1, x0 + k, y1, x0, y1 - k, x0, y1 - r, x0, y0 + r, x0, y0 + k, x0 + k, y0, x0 + r, y0))
            when = "%s,%s" % (tc((f0 - 0.5) / fps), tc((f1 - 0.5) / fps))      # ass times are hundredths: half a frame early lands on the frame
            ass.append("Dialogue: 0,%s,Box,,0,0,0,,{\\an7\\pos(0,0)\\p1}%s{\\p0}" % (when, path))
            ass.append("Dialogue: 1,%s,Cap,,0,0,0,,%s" % (when, "\\N".join(lines)))
        if most > 3: print("FFMPEG note: the longest caption is %d lines in the tall picture" % most, flush=True)
        open(os.path.join(work, "captions.ass"), "w", encoding="utf-8").write("\n".join(ass) + "\n")
        fonts = os.path.join(HERE, "fonts")
        esc = lambda p_: p_.replace("\\", "/").replace(":", "\\:")
        chain.append("[%s]format=yuv420p,subtitles=captions.ass:fontsdir='%s'[v2]" % (last, esc(fonts))); last = "v2"
        print("FFMPEG %d captions drawn into the picture (from %s)" % (len(cues), os.path.basename(srt)), flush=True)
if total > fps * 3:
    half = int(fps * 0.5)       # the last frame is black, as in Blender's (until Dec 7 the fade stopped one step short, at about 7%)
    chain.append("[%s]fade=t=out:start_frame=%d:nb_frames=%d[v3]" % (last, total - half - 1, half)); last = "v3"
chain.append("[%s]format=yuv420p[vo]" % last)
# The voice file can be a few hundredths of a second shorter than the picture. Stopping at the shorter one lost the
# last frame (Dec 7): the sound is filled out with silence and the picture's frame count decides the length.
chain.append("[1:a]apad[ao]")
encode(ins + ["-filter_complex", ";".join(chain), "-map", "[vo]", "-map", "[ao]", "-frames:v", str(total), "-r", str(fps), "-t", "%.6f" % (total / fps)], "out",
       ["-g", str(fps), "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000", "-movflags", "+faststart", out], "the final pass", cwd=work)
if FP:      # said, not assumed: the video holds every frame of the cut
    r_ = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", out], capture_output=True, text=True)
    got = int(r_.stdout.strip().split(",")[0]) if r_.stdout.strip().split(",")[0].isdigit() else total
    if got != total: print("FFMPEG WARNING: the video has %d frames, the cut has %d" % (got, total), flush=True)
soft = sum(1 for ln in open(os.path.join(edit, "_build", name[:-len(a.shape) - 1] + "_log.txt"), encoding="utf-8", errors="replace") if "EDIT soft cut" in ln) \
    if os.path.exists(os.path.join(edit, "_build", name[:-len(a.shape) - 1] + "_log.txt")) else 0
print("FFMPEG wrote %s (%d MB) in %.0f s%s" % (out, os.path.getsize(out) // 1048576, time.time() - t_start,
      ". Note: Blender dissolves where a shot is carried through a cut; this edit was built before the editor wrote down where, so those are plain cuts here (build it again to get them)"
      if soft and "soft" not in S else ""), flush=True)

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
        same = sum(1 for v in vals if v >= 35)
        print("COMPARE The two videos look the same in %d of %d frames; %d are close; %d are a different picture."
              % (same, len(vals), len(vals) - same - len(low), len(low)))
        print("COMPARE   (the measure: PSNR, middle %.1f dB, lowest %.1f; 35 or more is the same to the eye, under 26 is a different frame)" % (srt_[len(srt_) // 2], srt_[0]))
        runs, prev = [], None
        for i, v in low:
            if prev is not None and i - prev <= 2: runs[-1][1] = i
            else: runs.append([i, i])
            prev = i
        for r0, r1 in runs[:12]: print("COMPARE   differs at %.2f s for %d frame(s)" % (r0 / fps, r1 - r0 + 1))
