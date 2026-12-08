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


from render_common import find_ffmpeg, pick_edit, tall_cues, no_captions_text, write_ass, compare

FF, FP = find_ffmpeg("ffmpeg"), find_ffmpeg("ffprobe")
if not FF: sys.exit("FFMPEG ffmpeg was not found. It should be in the TakeEditor_tools\\ffmpeg folder beside the TakeEditor folder (%s).\n"
                    "FFMPEG Or set TAKEEDITOR_FFMPEG to the full path of ffmpeg.exe." % os.path.abspath(os.path.join(HERE, "..", "TakeEditor_tools", "ffmpeg")))
name, S = pick_edit(edit, a.shape, a.take, "FFMPEG"); fps = S["fps"]; OW, OH = S["frame"]; parts = S["parts"]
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
    cues, srt = tall_cues(edit, name, a.shape)
    if not cues: print(no_captions_text("FFMPEG", edit, name, a.shape, srt), flush=True)
    else:
        most = write_ass(cues, OW, OH, fps, os.path.join(work, "captions.ass"))        # the same look as edit_take.py's
        if most > 3: print("FFMPEG note: the longest caption is %d lines in the tall picture" % most, flush=True)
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
    compare(FF, FP, ref, out, work, fps, "ffmpeg")
