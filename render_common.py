"""What the other render engines share (ffmpeg_render.py, mlt_render.py): finding the edit, the tall video's captions
drawn to match Blender's, and the measuring of a render against Blender's. Not run on its own."""
import glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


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


def video_size(path):
    """(width, height) as shown (a phone's rotation counted), or None when ffprobe is not here or cannot read it"""
    import subprocess
    try:
        fp = find_ffmpeg("ffprobe")
        if not fp: return None
        r = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation", "-of", "json", path],
                           capture_output=True, text=True, timeout=60)
        st = json.loads(r.stdout)["streams"][0]; w, h = int(st["width"]), int(st["height"])
        rot = next((abs(int(float(d["rotation"]))) for d in st.get("side_data_list", []) if "rotation" in d), 0)
        return (h, w) if rot in (90, 270) else (w, h)
    except Exception: return None


def find_ffmpeg(exe, tag="FFMPEG"):
    env = os.environ.get("TAKEEDITOR_" + exe.upper(), "").strip().strip('"')
    if env and not os.path.isfile(env):     # a path somebody set and got wrong is said, not skipped for another ffmpeg
        sys.exit("%s TAKEEDITOR_%s is set to %s, and there is no such file. Correct it, or remove it to use the ffmpeg in ..\\TakeEditor_tools\\ffmpeg or on the path."
                 % (tag, exe.upper(), env))
    import shutil
    c = [env] + glob.glob(os.path.join(HERE, "..", "TakeEditor_tools", "ffmpeg", "*", "bin", exe + ".exe")) + [shutil.which(exe) or ""]
    return next((os.path.abspath(p) for p in c if p and os.path.exists(p)), None)


def pick_edit(edit, shape, take, tag):
    """the one built edit of that shape in the folder: its name and what edit_take.py wrote down about it"""
    cands = glob.glob(os.path.join(edit, "_build", (take or "*") + "_" + shape + "_segs.json"))
    if not cands: sys.exit("%s No %s edit found in this folder%s: %s\n%s Make the video first (Edit Take.bat), then run this on its edit folder."
                           % (tag, shape, " for the take " + take if take else "", edit, tag))
    if len(cands) > 1: sys.exit("%s This folder holds the edits of %d takes. Say which one with --take <take name>:\n%s"
                                % (tag, len(cands), "\n".join(tag + "   " + os.path.basename(c)[:-len("_" + shape + "_segs.json")] for c in sorted(cands))))
    S = json.load(open(cands[0], encoding="utf-8"))
    if "parts" not in S: sys.exit("%s This edit was built before the editor wrote down its pieces. Make the video again, then run this." % tag)
    return os.path.basename(cands[0])[:-len("_segs.json")], S


def tall_cues(edit, name, shape):
    """The tall video's captions, already in the cut's own time: (cues, the file they came from or None). First the
    captions exactly as Blender drew them (kept in _build), else the take's caption file (the wide video's: same cut)."""
    base = name[:-len(shape) - 1]
    drawn = os.path.join(edit, "_build", name + "_cues.json")
    if os.path.exists(drawn):
        return [(c[0], c[1], " ".join(x.strip() for x in c[2])) for c in json.load(open(drawn, encoding="utf-8"))], drawn
    srt = next((f for f in [os.path.join(edit, name + ".srt")] + sorted(glob.glob(os.path.join(edit, base + "_*x*.srt"))) if os.path.exists(f)), None)
    cues = []
    if srt:
        secs = lambda v: sum(float(x) * m for x, m in zip(v.strip().replace(",", ".").split(":"), (3600, 60, 1)))
        for b in re.split(r"\n\s*\n", open(srt, encoding="utf-8-sig").read().strip()):
            ln = b.strip().splitlines()
            if len(ln) >= 3 and "-->" in ln[1]:
                t0, t1 = [secs(v) for v in ln[1].split("-->")]
                cues.append((t0, t1, " ".join(x.strip() for x in ln[2:])))      # one block, wrapped to the narrow frame
    return cues, srt


def no_captions_text(tag, edit, name, shape, srt):
    return ("%s WARNING: this tall video has NO captions. Blender draws them into the tall picture; this engine needs the caption file\n"
            "%s   of the same take to do that (%s) and found %s. Build the wide shape too, then run this again."
            % (tag, tag, os.path.join(edit, name[:-len(shape) - 1] + "_16x9.srt"), "none" if not srt else "it empty"))


def write_ass(cues, OW, OH, fps, path):
    """The captions as an .ass file that libass draws the way edit_take.py draws them in Blender: Geist Bold at 4.5
    percent of the width, wrapped at 92 percent of it, white on one soft dark rounded box 1.2 percent of the width
    larger than the words, the box's bottom 16.2 percent up the picture less that margin (below the chin, above the
    app's buttons). The lines are broken here, from the font's own letter widths, so the box can be drawn to fit
    them. libass sizes a font by its full line (Geist: 1.3 em, and it comes out 4 percent small), Blender by the em.
    Returns the most lines any caption has."""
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
        shape_ = ("m %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f "
                  "l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f l %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f"
                  % (x0 + r, y0, x1 - r, y0, x1 - k, y0, x1, y0 + k, x1, y0 + r, x1, y1 - r, x1, y1 - k, x1 - k, y1, x1 - r, y1,
                     x0 + r, y1, x0 + k, y1, x0, y1 - k, x0, y1 - r, x0, y0 + r, x0, y0 + k, x0 + k, y0, x0 + r, y0))
        when = "%s,%s" % (tc((f0 - 0.5) / fps), tc((f1 - 0.5) / fps))      # ass times are hundredths: half a frame early lands on the frame
        ass.append("Dialogue: 0,%s,Box,,0,0,0,,{\\an7\\pos(0,0)\\p1}%s{\\p0}" % (when, shape_))
        ass.append("Dialogue: 1,%s,Cap,,0,0,0,,%s" % (when, "\\N".join(lines)))
    open(path, "w", encoding="utf-8").write("\n".join(ass) + "\n")
    return most


def compare(FF, FP, ref, out, work, fps, engine):
    """this engine's video against Blender's render of the same edit: frames, length, loudness, picture per frame"""
    def probe(f):
        r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets,r_frame_rate:format=duration", "-of", "json", f],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode: sys.exit("COMPARE could not read %s: %s" % (f, (r.stderr or "").strip()[-300:]))
        d = json.loads(r.stdout); return int(d["streams"][0]["nb_read_packets"]), float(d["format"]["duration"])

    def loud(f):
        r = subprocess.run([FF, "-hide_banner", "-nostats", "-i", f, "-vn", "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr); return float(m[-1]) if m else None

    (n1, d1), (n2, d2) = probe(ref), probe(out)
    print("COMPARE frames: Blender %d, %s %d. Length: %.3f s, %.3f s" % (n1, engine, n2, d1, d2))
    print("COMPARE loudness: Blender %s LUFS, %s %s LUFS" % (loud(ref), engine, loud(out)))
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
    return vals
