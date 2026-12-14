"""Cut a teleprompter take into a finished talking-head video in Blender's video editor.

blender.exe -b --factory-startup -P edit_take.py -- --take <take.mp4> --start 3.5 --end 80.4
    [--out <folder>] [--name <base>] [--lufs -14] [--gamma 1.15] [--crop x,y,w] [--srt <file.srt>] [--still 40] [--no-render]
--crop keeps a 16:9 window of the take (x, y, width in take pixels) and enlarges it to full frame. Talking head:
  find the face box (recorder.ps1 "face <jpg>"), top a little above the hair, bottom just below the shoulders.

--plan <take>_edit.json (plan_edit.py): punch-in cuts. Each shot gets its own framing from its face box, sized for
  --shape 16x9 (1920x1080) or 9x16 (1080x1920); start, end, cuts and subtitles come from the plan.
  --picture <take>_graded.mp4 uses the graded picture (grade_take.py) with the take's own sound.

- Trims the take to [start, end] (seconds in the take).
- Audio: decoded, short fades at the cuts, loudness to --lufs (BS.1770) and a -1.5 dB
  peak limiter, so it matches the series' videos.
- Picture: --gamma brightens the mid-tones (the face) without blowing out the lamp; 1.0 = untouched.
- Writes <name>.mp4 (1080p H.264 + AAC), <name>.blend (editable), and copies --srt next to it as <name>.srt
  so players pick the subtitles up automatically. --still N writes a frame at N seconds (edit time) for checking.
"""
import bpy, os, sys, shutil, wave, argparse

import math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def find_tts():
    """The Whisper/scipy Python environment: TELEPROMPTER_TTS, or a "tts" folder here, beside this folder,
    or in the Blender project beside it."""
    for c in (os.environ.get("TELEPROMPTER_TTS", ""), os.path.join(HERE, "tts"), os.path.join(HERE, "..", "tts"),
              os.path.join(HERE, "..", "Blender", "tts")):
        if c and os.path.exists(os.path.join(c, ".venv", "Scripts", "python.exe")):
            return os.path.abspath(c)
    return None


# ---- audio helpers (BS.1770 loudness and a look-ahead limiter, numpy only; Blender ships no scipy)
def mixdown(path, out_wav, rate, mono):
    """Decode any audio Blender can read into a PCM WAV."""
    sc = bpy.data.scenes.new("_mixdown")
    sc.render.fps, sc.render.fps_base = 100, 1
    st = sc.sequence_editor_create().strips.new_sound("a", path, channel=1, frame_start=1)
    sc.frame_start, sc.frame_end = 1, st.frame_final_end
    # A stereo file mixed down to MONO is the SUM of left and right in Blender: +6 dB, and a voice over half scale is cut off flat (found Dec 7).
    # Half volume makes it the average, which is what a mono mix means.
    if mono and st.sound.channels != "MONO": st.volume = 0.5
    with bpy.context.temp_override(scene=sc):
        bpy.ops.sound.mixdown(filepath=out_wav, container="WAV", codec="PCM", format="S16",
                              mixrate=rate, channels="MONO" if mono else "STEREO")
    bpy.data.scenes.remove(sc)
    w = wave.open(out_wav)
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768.0
    ch = w.getnchannels()
    w.close()
    return x.reshape(-1, ch) if ch > 1 else x


def lfilter(b, a, x):
    b0, b1, b2 = b; a1, a2 = a[1], a[2]
    x1 = x2 = y1 = y2 = 0.0
    out = [0.0] * len(x)
    for n, xn in enumerate(x.tolist()):
        yn = b0 * xn + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2 = x1; x1 = xn; y2 = y1; y1 = yn
        out[n] = yn
    return np.asarray(out)


def k_weight(x, fs):
    f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    K = math.tan(math.pi * f0 / fs); Vh = 10 ** (G / 20); Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    b = [(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0]
    a = [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0]
    y = lfilter(b, a, x)
    f0, Q = 38.13547087602444, 0.5003270373238773
    K = math.tan(math.pi * f0 / fs)
    a = [1, 2 * (K * K - 1) / (1 + K / Q + K * K), (1 - K / Q + K * K) / (1 + K / Q + K * K)]
    return lfilter([1, -2, 1], a, y)


def loudness(x, fs):
    """Integrated loudness (BS.1770 gating), measured at 16 kHz for speed."""
    if fs == 48000:
        n = len(x) // 3 * 3
        x, fs = x[:n].reshape(-1, 3).mean(axis=1), 16000
    y = k_weight(x, fs)
    blk, hop = int(0.4 * fs), int(0.1 * fs)
    if len(y) < blk:
        return -70.0
    p2 = np.concatenate([[0.0], np.cumsum(y * y)])
    starts = np.arange(0, len(y) - blk + 1, hop)
    z = (p2[starts + blk] - p2[starts]) / blk
    l = -0.691 + 10 * np.log10(z + 1e-12)
    z = z[l > -70]
    if not len(z):
        return -70.0
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    l = -0.691 + 10 * np.log10(z + 1e-12)
    return float(-0.691 + 10 * np.log10(z[l > rel].mean()))


def limit(x, fs, ceiling_db=-1.5, attack_ms=5, release_ms=120):
    """Look-ahead peak limiter on a 1 ms grid: no sample ends up above the ceiling."""
    from numpy.lib.stride_tricks import sliding_window_view
    c = 10 ** (ceiling_db / 20)
    hop = max(1, fs // 1000)
    nb = -(-len(x) // hop)
    need = np.ones(nb * hop)
    need[: len(x)] = np.minimum(1.0, c / np.maximum(np.abs(x), 1e-9))
    gb = need.reshape(nb, hop).min(axis=1)
    g = sliding_window_view(np.concatenate([gb, np.ones(attack_ms)]), attack_ms + 1).min(axis=1)[:nb]
    r = 1 - math.exp(-1.0 / release_ms)
    env = [0.0] * nb; cur = 1.0
    for i, v in enumerate(g.tolist()):
        cur = v if v < cur else min(v, cur + (1 - cur) * r)
        env[i] = cur
    return x * np.repeat(np.asarray(env), hop)[: len(x)]

def declip(x):
    """Repair flat-topped peaks (the recording hit full scale): each run of clipped samples is redrawn as the curve
    through the samples either side of it. Returns (sound with 3 dB of room for the rebuilt peaks, runs repaired)."""
    peak = float(np.abs(x).max())
    if peak < 0.985:
        return x, 0
    hot = np.abs(x) >= peak * 0.985
    edges = np.flatnonzero(np.diff(np.concatenate([[0], hot.astype(np.int8), [0]])))
    y = x * 0.7
    n = 0
    for i, j in zip(edges[::2], edges[1::2]):
        if j - i < 2 or j - i > 96 or i < 4 or j + 4 > len(x): continue        # one sample is a peak, not a clip
        tk = np.r_[i - 4:i, j:j + 4]
        c = np.polyfit(tk - i, y[tk], 3)
        fit = np.polyval(c, np.arange(j - i))
        sign = 1.0 if x[i] > 0 else -1.0
        y[i:j] = sign * np.clip(np.maximum(np.abs(fit), np.abs(y[i:j])), 0, 1.0)
        n += 1
    return y, n


argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--take", required=True)
ap.add_argument("--start", type=float, help="seconds into the take; default: --lead before your first word")
ap.add_argument("--end", type=float, help="seconds into the take; default: --hold after your last word")
ap.add_argument("--lead", type=float, default=1.0, help="quiet second before the first word (Bluetooth headphones need ~0.5 s to wake)")
ap.add_argument("--hold", type=float, default=1.0, help="still second after the last word, audio fades out over it")
ap.add_argument("--out")
ap.add_argument("--name")
ap.add_argument("--lufs", type=float, default=-14.0)
ap.add_argument("--max-squash", type=float, default=None, help="dB: raise the level only as far as the limiter then has to pull the loudest moments down by this much (a finished recording from somewhere else: 3)")
ap.add_argument("--gamma", type=float, help="mid-tone lift; default 1.15, or 1.0 with --picture (already graded)")
ap.add_argument("--plan", help="<take>_edit.json from plan_edit.py: shots, trim, cuts, subtitles")
ap.add_argument("--shape", default="16x9", choices=["16x9", "9x16"])
ap.add_argument("--vignette", help="amount,feather like the Look sliders (-50,50): darkens the corners of the final frame")
ap.add_argument("--picture", help="the picture to cut (e.g. the graded take); the sound still comes from --take")
ap.add_argument("--picture2", help="the second camera's picture (e.g. graded); default: the plan's cam2 file as recorded")
ap.add_argument("--pick-picture", action="append", default=[], help="the plan's pickups' pictures, in order (e.g. graded); default: each pickup's file as recorded")
ap.add_argument("--voice", help="a finished voice track to use instead of the one made here (fixed in another program from "
                "handoff\\<name>_voice_raw.wav or _mastered.wav): same length as the edit, used as it is")
ap.add_argument("--fixes", help="a JSON file from the review loop, all in take seconds: {\"gain\": [[t0, t1, dB]], \"captions\": [{\"t\": .., \"lines\": [..]} or {\"t\": .., \"t0\": .., \"t1\": ..}]}")
ap.add_argument("--pick-gain", default="", help="1=+1.5,2=-2: dB added to a pickup's matched level (the fix loop: the level step the check measured)")
ap.add_argument("--fade", type=float, default=0.08, help="audio fade at each cut, seconds")
ap.add_argument("--cut", help="stretches to remove, in take seconds: 45.6-51.1[,70.2-71.0] (jump cuts, short audio fades)")
ap.add_argument("--crop", help="x,y,w in take pixels: the 16:9 window to keep (height = w*9/16), enlarged to full frame")
ap.add_argument("--clean", action="store_true", help="run voice_clean.py on the voice (EQ, air, room tone) before mixing")
ap.add_argument("--deep-clean", action="store_true", help="as --clean, with the room noise taken out by DeepFilterNet first (a noisy room)")
ap.add_argument("--srt")
ap.add_argument("--burn", action="store_true", help="also draw the --srt captions into the picture (like Clipchamp's captions)")
ap.add_argument("--still", type=float, action="append", default=[])
ap.add_argument("--no-render", action="store_true")
a = ap.parse_args(argv)
if a.deep_clean: a.clean = True

import json
plan = json.load(open(a.plan, encoding="utf-8")) if a.plan else None
if plan:
    if a.start is None: a.start = plan["start"]
    if a.end is None: a.end = plan["end"]
    if a.cut is None and plan.get("cuts"): a.cut = ",".join("%.3f-%.3f" % tuple(c) for c in plan["cuts"])
    if a.srt is None and plan.get("srt") and os.path.exists(plan["srt"]): a.srt = plan["srt"]
if a.gamma is None: a.gamma = 1.0 if a.picture else 1.15

take = os.path.abspath(a.take)
name = a.name or os.path.splitext(os.path.basename(take))[0] + ("_" + a.shape if plan else "_edit")
out_dir = os.path.abspath(a.out or os.path.join(os.path.dirname(os.path.dirname(take)), "edit"))
build = os.path.join(out_dir, "_build")
os.makedirs(build, exist_ok=True)

# ------------------------------------------------------------------ audio
FS = 48000
x = mixdown(take, os.path.join(build, "_take_audio.wav"), FS, mono=True)
clipped_peak = float(np.abs(x).max())
x, n_declip = declip(x)
if n_declip:
    print("EDIT sound: the recording clipped in %d places (it hit full scale); the peaks were rebuilt. Record a little quieter." % n_declip)
# find the first and last word: 20 ms loudness 25 dB above the take's noise floor (clicks and breaths are shorter)
win = FS // 50
lev = 20 * np.log10(np.sqrt(np.array([np.mean(x[i:i + win] ** 2) for i in range(0, len(x) - win, win)])) + 1e-9)
floor = np.percentile(lev, 10)
loud = lev > floor + 25
runs, i = [], 0
while i < len(loud):
    if loud[i]:
        j = i
        while j < len(loud) and loud[j]: j += 1
        if j - i >= 6: runs.append((i, j))          # at least 120 ms: a word, not a click
        i = j
    else:
        i += 1
first_word = runs[0][0] * 0.02 if runs else 0.0
last_word = runs[-1][1] * 0.02 if runs else len(x) / FS
if a.start is None: a.start = max(0.0, first_word - a.lead)
if a.end is None: a.end = min(len(x) / FS, last_word + a.hold)
print("EDIT first word %.2f s, last word %.2f s -> cut %.2f to %.2f s" % (first_word, last_word, a.start, a.end))
# the pieces to keep, snapped to video frames so picture and sound stay in step
_clip = bpy.data.movieclips.load(os.path.abspath(a.take)); FPS = _clip.fps or 30.0; bpy.data.movieclips.remove(_clip)
snap = lambda t: round(t * FPS) / FPS
a.start, a.end = snap(a.start), snap(a.end)
keep, t = [], a.start
for part in (a.cut.split(",") if a.cut else []):
    c0, c1 = sorted(snap(float(v)) for v in part.strip().split("-"))
    if c1 <= t or c0 >= a.end: continue
    if c0 > t: keep.append((t, c0))
    t = max(t, c1)
if t < a.end: keep.append((t, a.end))
if len(keep) > 1: print("EDIT keeping " + ", ".join("%.2f-%.2f" % k for k in keep))
# Pickups: a stretch of another recording in the place of a stretch cut from the take (plan "pickups").
# segs is the video in order: ("take", k0, k1, None, None) pieces and ("pick", p0, p1, index, (gap start, gap end)).
PK = plan.get("pickups", []) if plan else []
segs, placed = [], set()
for n_, (k0, k1) in enumerate(keep):
    segs.append(("take", k0, k1, None, None))
    for i_, pk in enumerate(PK):
        if i_ not in placed and n_ + 1 < len(keep) and k1 <= snap(pk["t0"]) + 1e-3 and keep[n_ + 1][0] >= snap(pk["t1"]) - 1e-3:
            segs.append(("pick", snap(pk["p0"]), snap(pk["p1"]), i_, (k1, keep[n_ + 1][0]))); placed.add(i_)
for i_ in range(len(PK)):
    if i_ not in placed: print("EDIT warning: pickup %d (take %.2f-%.2f) has no cut to sit in and was left out" % (i_ + 1, PK[i_]["t0"], PK[i_]["t1"]))


def speech_db(v):
    """how loud the speech in a stretch is: the level its louder 50 ms blocks reach"""
    n = FS // 20
    if len(v) < 4 * n: return None
    return float(np.percentile(20 * np.log10(np.sqrt((v[:len(v) // n * n].reshape(-1, n) ** 2).mean(axis=1)) + 1e-7), 80))


pieces, PICK_NOTE = [], []
for kind, s0, s1, i_, gap in segs:
    if kind == "take":
        pieces.append(x[int(round(s0 * FS)):int(round(s1 * FS))].copy()); continue
    xp = mixdown(PK[i_]["file"], os.path.join(build, "_pick_audio.wav"), FS, mono=True)
    os.remove(os.path.join(build, "_pick_audio.wav"))
    xp, _ = declip(xp)
    pc = xp[int(round(s0 * FS)):int(round(s1 * FS))].copy()
    want = int(round((s1 - s0) * FS))
    if len(pc) < want: pc = np.concatenate([pc, np.zeros(want - len(pc))])
    # the pickup as loud as the take's speech either side of it (another day, another distance from the mic)
    near = np.concatenate([x[max(0, int((gap[0] - 8) * FS)):int(gap[0] * FS)], x[int(gap[1] * FS):int((gap[1] + 8) * FS)]])
    la, lb = speech_db(near), speech_db(pc)
    g = min(12.0, max(-12.0, la - lb)) if la is not None and lb is not None else 0.0
    g += {int(p.split("=")[0]) - 1: float(p.split("=")[1]) for p in a.pick_gain.split(",") if "=" in p}.get(i_, 0.0)
    pieces.append(pc * 10 ** (g / 20))
    PICK_NOTE.append("pickup %d: %.2f s from %s, level %+.1f dB to match the take" % (i_ + 1, s1 - s0, os.path.basename(PK[i_]["file"]), g))
    print("EDIT sound " + PICK_NOTE[-1])
jf = int(0.012 * FS)                                  # 12 ms fade either side of each jump cut: no click
for i in range(len(pieces)):
    if i > 0: pieces[i][:jf] *= np.linspace(0, 1, jf)
    if i < len(pieces) - 1: pieces[i][-jf:] *= np.linspace(1, 0, jf)
x = np.concatenate(pieces)
nf = int(a.fade * FS)
ramp = np.linspace(0, 1, nf)
x[:nf] *= ramp
tail = max(nf, int(min(a.hold, 0.6) * FS)) if a.end >= last_word else nf      # gentle fade over the closing hold
tail = min(tail, len(x))
x[-tail:] *= np.linspace(1, 0, tail) ** 2
FIX = json.load(open(a.fixes, encoding="utf-8")) if a.fixes else {}
GAINS = []
for g0, g1, gdb in FIX.get("gain", []):                        # a soft or loud line a reviewer measured: that span only, eased in and out
    _e, span = 0.0, None
    for kind, s0, s1, i_, gap in segs:
        if kind == "take" and s0 <= g0 < s1: span = (_e + g0 - s0, _e + min(g1, s1) - s0)
        _e += s1 - s0
    if not span or span[1] - span[0] < 0.2: print("EDIT gain %.2f-%.2f not applied: not inside one kept piece" % (g0, g1)); continue
    gdb = max(-6.0, min(6.0, float(gdb))); i0, i1 = max(0, int(span[0] * FS)), min(len(x), int(span[1] * FS)); r_ = min(int(0.08 * FS), (i1 - i0) // 2)
    env = np.ones(i1 - i0, np.float32); env[:r_] = np.linspace(0, 1, r_); env[-r_:] = np.linspace(1, 0, r_)
    GAINS.append((i0, i1, 10 ** (gdb * env / 20))); print("EDIT gain %+.1f dB on %.2f-%.2f (asked by the review)" % (gdb, span[0], span[1]))


def lift(v):
    """the review's level fixes, on the FINISHED voice: put on before the mastering, the leveller took them back out (Dec 6)"""
    for i0, i1, g in GAINS: v[i0:i1] = v[i0:i1] * g[:max(0, min(i1, len(v)) - i0)]
    return limit(v, FS) if GAINS else v



voice_raw = os.path.join(build, name + "_voice_raw.wav")       # the cut as recorded, before any processing (the hand-off)
w = wave.open(voice_raw, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()); w.close()
before = loudness(x, FS)
# Raising a quiet recording all the way pulls its loud moments down by whatever they overshoot, which flattens the
# voice and makes the S sounds stand out (Dec 8: a studio video at -26.9 LUFS gained 3.9 dB at 4 to 8 kHz on the way to
# -14). With --max-squash the level stops where that pulling-down reaches the given dB.
gain_db = a.lufs - before
over_db = 20 * math.log10(float(np.abs(x).max()) + 1e-9) + gain_db + 1.5
capped = a.max_squash is not None and over_db > a.max_squash
if capped:
    # the loudest level, up to the one asked for, at which no band of the voice moves more than 1.5 dB against the
    # recording (the same six bands qa_edit.py compares). Starts from "the limiter pulls down --max-squash dB".
    def _bands(v):
        v = v[:FS * 300]; sp = np.abs(np.fft.rfft(v * np.hanning(len(v)))) ** 2; fq = np.fft.rfftfreq(len(v), 1.0 / FS)
        tot = sp[(fq >= 100) & (fq < 8000)].sum() + 1e-20
        return np.array([10 * np.log10(sp[(fq >= lo) & (fq < hi)].sum() / tot + 1e-12) for lo, hi in ((100, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 8000))])
    _b0 = _bands(x); lo_g, hi_g = gain_db - (over_db - a.max_squash), gain_db
    for _ in range(6):
        mid_g = (lo_g + hi_g) / 2
        if np.abs(_bands(limit(x * 10 ** (mid_g / 20), FS)) - _b0).max() <= 1.5: lo_g = mid_g
        else: hi_g = mid_g
    gain_db = lo_g
y = limit(x * 10 ** (gain_db / 20), FS)
for _ in range(0 if capped else 2):
    now = loudness(y, FS)
    if abs(now - a.lufs) < 0.3:
        break
    y = limit(y * 10 ** ((a.lufs - now) / 20), FS)
if capped:
    print("LEVEL raised %.1f dB to %.1f LUFS, not to %.0f: going further would press the loud moments down and change the tone of the voice by more than 1.5 dB"
          % (gain_db, loudness(y, FS), a.lufs), flush=True)
    json.dump({"lufs": loudness(y, FS), "asked": a.lufs, "max_squash": a.max_squash}, open(os.path.join(build, name + "_level.json"), "w"))
y_plain = y; y = lift(y.copy())
after = loudness(y, FS)
voice = os.path.join(build, name + "_voice.wav")
w = wave.open(voice, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
# When the clean-up runs next, it gets the voice WITHOUT the review's level fixes: they go on after it, once.
# (Until Dec 7 they were on both before and after: -6 dB asked gave -9.9.)
w.writeframes((np.clip(y_plain if (a.clean and GAINS) else y, -1, 1) * 32767).astype("<i2").tobytes()); w.close()
os.remove(os.path.join(build, "_take_audio.wav"))
if a.clean:
    # voice_clean.py needs scipy, which lives in the tts venv, not in Blender's Python
    import subprocess
    tts = find_tts()
    py = os.path.join(tts, ".venv", "Scripts", "python.exe") if tts else "python"
    cleaned = os.path.join(build, name + "_voice_clean.wav")
    prof = os.path.join(os.path.dirname(take), "voice_profile.json")      # the Sound check's settings for the mic of these takes
    r = subprocess.run([py, os.path.join(HERE, "voice_clean.py"), voice, cleaned, "--lufs", str(a.lufs)] + (["--profile", prof] if os.path.exists(prof) else []) + (["--deep"] if a.deep_clean else []),
                       capture_output=True, text=True)
    for ln_ in (r.stdout.strip() or r.stderr.strip()[-300:]).splitlines(): print("EDIT " + ln_)
    if r.returncode == 0:
        voice = cleaned
        if GAINS:
            w = wave.open(cleaned); nch_, fs_ = w.getnchannels(), w.getframerate(); c_ = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768; w.close()
            if nch_ == 1 and fs_ == FS:
                c_ = lift(c_.copy()); w = wave.open(cleaned, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
                w.writeframes((np.clip(c_, -1, 1) * 32767).astype("<i2").tobytes()); w.close()
            else: print("EDIT gain not applied: the cleaned voice is not in the form expected")
    elif GAINS:                                                # no clean-up after all: the voice with the fixes on it
        w = wave.open(voice, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()); w.close()
if a.voice:
    given = mixdown(os.path.abspath(a.voice), os.path.join(build, "_given_voice.wav"), FS, mono=True)
    os.remove(os.path.join(build, "_given_voice.wav"))
    if abs(len(given) - len(y)) > 0.15 * FS:
        sys.exit("EDIT --voice is %.2f s long, the edit is %.2f s: it must be the same cut (start from handoff\\%s_voice_raw.wav)" % (len(given) / FS, len(y) / FS, name))
    voice = os.path.abspath(a.voice)
    print("EDIT sound: using the voice track given (%s), as it is" % os.path.basename(voice))
    if GAINS:                                                  # the review's level fixes apply to a given voice too (found Dec 13: they were skipped)
        voice = os.path.join(build, name + "_voice_given_fixed.wav"); g_ = lift(np.asarray(given, np.float32).copy())
        w = wave.open(voice, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
        w.writeframes((np.clip(g_, -1, 1) * 32767).astype("<i2").tobytes()); w.close()
        print("EDIT sound: the review's %d level fix(es) are on a copy of it; the file given is unchanged" % len(GAINS))
print("EDIT audio %.1f s, loudness %.1f -> %.1f LUFS, peak %.1f dBFS" % (len(y) / FS, before, after, 20 * np.log10(np.abs(y).max())))

# ------------------------------------------------------------------ picture
sc = bpy.context.scene
clip = bpy.data.movieclips.load(take)
fps = int(round(clip.fps))
sc.render.fps, sc.render.fps_base = fps, 1
TW, TH = clip.size
if plan:
    OW, OH = (1920, 1080) if a.shape == "16x9" else (1080, 1920)
else:
    OW, OH = TW, TH
sc.render.resolution_x, sc.render.resolution_y = OW, OH
sc.render.resolution_percentage = 100
bpy.data.movieclips.remove(clip)
src = os.path.abspath(a.picture) if a.picture else take


# Framing for punch-in cuts. The face box is the whole head (Windows' detector: hair to chin).
#   wide:   the head at this share of the frame height, or the whole picture if he already fills more than that
#   medium, close: this much tighter than wide (a change under about 20% reads as a glitch, not a choice)
#   max:    the most the source is ever enlarged. A webcam is soft: every enlargement shows.
#   eye:    where the middle of the head sits, as a share of the frame height from the top
#   head:   the space kept above the top of the head, as a share of the frame height
SIZES = {"16x9": {"wide": 0.30, "medium": 1.38, "close": 1.50, "max": 1.75, "eye": 0.40, "head": 0.17, "floor": 1.0},
         "9x16": {"wide": 0.20, "medium": 1.12, "close": 1.40, "max": 2.50, "eye": 0.36, "head": 0.10, "floor": 1.06}}


def framing(face, size, pic=None):
    """(scale, centre x, centre y in take pixels) for a shot: sized from wide, the head a little above the middle
    with room over the hair, the window kept inside the real picture (no black bars)"""
    S = SIZES[a.shape]; px0, py0, px1, py1 = pic or plan.get("picture", [0, 0, TW, TH])
    fx, fy, fh = face
    s_min = max(OW / (px1 - px0), OH / (py1 - py0))
    top = max(S["max"], s_min)
    # vertical: a window as tall as the whole picture cannot be moved, and his eyes sit where the camera put them
    # (half way down, the caption on his chin). A little tighter than the minimum leaves room to lift him.
    s_w = min(top, max(s_min * S["floor"], OH * S["wide"] / fh))
    s = min(top, s_w * {"wide": 1.0, "medium": S["medium"], "close": S["close"]}[size])
    s = min(s, max(s_min, OH * 0.62 / fh))              # the head never taller than 62% of the frame
    cw, ch = OW / s, OH / s
    cx = min(max(fx, px0 + cw / 2), px1 - cw / 2)
    cy = fy - S["eye"] * ch + ch / 2
    cy = min(cy, fy - fh / 2 - S["head"] * ch + ch / 2)     # room above the hair, even when he sits tall or leans in
    cy = min(max(cy, py0 + ch / 2), py1 - ch / 2)
    return s, cx, cy


# the pieces of picture: each kept piece, split again wherever a shot changes
parts = []
for kind, k0, k1, i_, gap in segs:
    if kind == "pick":
        sh = next((s_ for s_ in plan["shots"] if s_.get("pick") == i_), None) or {"face": PK[i_]["face"], "size": "wide"}
        parts.append((k0, k1, sh, i_)); continue
    if not plan:
        parts.append((k0, k1, None, None)); continue
    n0 = len(parts)
    for sh in plan["shots"]:
        if "pick" in sh: continue
        p0, p1 = max(k0, snap(sh["t0"])), min(k1, snap(sh["t1"]))
        if p1 - p0 > 0.5 / fps: parts.append((p0, p1, sh, None))
    if sum(p1 - p0 for p0, p1, sh, _ in parts[n0:]) < (k1 - k0) - 1.5 / fps:
        print("EDIT warning: shots do not cover %.2f-%.2f (check the plan)" % (k0, k1))
sed = sc.sequence_editor_create()
strips, cursor = [], 1
C2 = plan.get("cam2") if plan else None
src2 = (os.path.abspath(a.picture2) if a.picture2 else C2["file"]) if C2 else None
if C2 and int(round(C2["fps"])) != fps:
    print("EDIT warning: the second camera recorded %g frames a second, the main one %d: its shots may drift" % (C2["fps"], fps))
PARTS = []                                             # every piece of picture as placed, for export_timeline.py
def note_part(kind, st_, raw_file, shown, in_f, n_f, sh_, s_=1.0, cx=None, cy=None, W_=None, H_=None):
    W_, H_ = W_ or TW, H_ or TH
    PARTS.append({"kind": kind, "src": os.path.abspath(raw_file), "graded": os.path.abspath(shown) if os.path.abspath(shown) != os.path.abspath(raw_file) else None,
                  "in": int(in_f), "n": int(n_f), "rec": int(cursor - 1), "frames": int(st_.frame_duration), "size": sh_["size"] if sh_ else "",
                  "scale": float(s_), "cx": float(W_ / 2 if cx is None else cx), "cy": float(H_ / 2 if cy is None else cy), "W": int(W_), "H": int(H_)})


SOFT = 5                                               # frames of dissolve where a shot is carried through a cut
SOFTS = []                                             # each one as placed, for ffmpeg_render.py: the frame it starts on and where the old picture goes on from
last = None                                            # the strip before: (strip, its file, the source frame after its last one, the shot)
def carry(st, sh_):
    """This piece carries on the shot before through a cut (plan "join"): the old picture runs a few frames into the
    pause that was cut, underneath, and the new one fades in over it. Same framing, so it reads as one shot."""
    if not (sh_ and sh_.get("join") and last and last[3] is not sh_ and abs(snap(sh_["t0"]) - k0) < 1.0 / fps): return
    pst, pfile, pend, _ = last
    tail = sed.strips.new_movie(("cam2tail_%02d" if pst.name.startswith("cam2") else "tail_%02d") % len(strips), pfile, channel=1, frame_start=cursor - pend)
    tail.frame_offset_start = pend; tail.frame_offset_end = max(0, tail.frame_duration - (pend + SOFT))
    tail.transform.scale_x = tail.transform.scale_y = pst.transform.scale_x
    tail.transform.offset_x, tail.transform.offset_y = pst.transform.offset_x, pst.transform.offset_y
    if pst in raw2: raw2.append(tail)
    if pst in all2: all2.append(tail)
    strips.append(tail)
    st.blend_type = "ALPHA_OVER"
    st.blend_alpha = 0.0; st.keyframe_insert("blend_alpha", frame=cursor)
    st.blend_alpha = 1.0; st.keyframe_insert("blend_alpha", frame=cursor + SOFT)
    SOFTS.append({"rec": int(cursor - 1), "in": int(pend), "n": SOFT})
    print("EDIT soft cut at %.2f: the shot carries through (%d frame dissolve)" % (k0, SOFT))


raw2, all2 = [], []                                    # second-camera strips: cut as recorded (no look applied), and all of them
for k0, k1, sh, pi in parts:                           # one strip per piece, butted together (jump cuts, punch-ins)
    f0, f1 = int(round(k0 * fps)), int(round(k1 * fps))
    if pi is not None:
        # a pickup: the same moment of its own file, its picture as late against its sound as the plan measured
        pk = PK[pi]
        srcp = os.path.abspath(a.pick_picture[pi]) if pi < len(a.pick_picture) and os.path.exists(a.pick_picture[pi]) else pk["file"]
        g0 = max(0, int(round((k0 + pk.get("picture_late", 0.0)) * fps))); g1 = g0 + (f1 - f0)
        st = sed.strips.new_movie("pick_%02d" % len(strips), srcp, channel=2, frame_start=cursor - g0)
        st.frame_offset_start = g0
        st.frame_offset_end = max(0, st.frame_duration - g1)
        Wp, Hp = pk["size"]
        s_, cx, cy = framing(sh["face"], sh["size"], pk["picture"])
        st.transform.scale_x = st.transform.scale_y = s_
        st.transform.offset_x = -(cx - Wp / 2) * s_
        st.transform.offset_y = (cy - Hp / 2) * s_
        if srcp == pk["file"]: raw2.append(st)             # as recorded beside a graded take: the plain lift, like an ungraded second camera
        print("EDIT shot %6.2f-%6.2f %-6s x%.2f  pickup %d" % (k0, k1, sh["size"], s_, pi + 1))
        note_part("pick", st, pk["file"], srcp, g0, f1 - f0, sh, s_, cx, cy, Wp, Hp)
        strips.append(st); cursor += f1 - f0; last = None
        continue
    two = bool(sh and sh.get("cam") == 2 and C2 and os.path.exists(src2))
    if two:
        # the same moment in the second file: it started C2["lag"] seconds after the main one
        g0 = max(0, int(round((k0 - C2["lag"] + C2.get("picture_late", 0.0)) * fps))); g1 = g0 + (f1 - f0)   # a late picture: show later frames
        st = sed.strips.new_movie("cam2_%02d" % len(strips), src2, channel=2, frame_start=cursor - g0)
        st.frame_offset_start = g0
        st.frame_offset_end = max(0, st.frame_duration - g1)
        W2, H2 = C2["size"]
        s_, cx, cy = framing(sh["face"], sh["size"], C2["picture"])
        st.transform.scale_x = st.transform.scale_y = s_
        st.transform.offset_x = -(cx - W2 / 2) * s_
        st.transform.offset_y = (cy - H2 / 2) * s_
        if not a.picture2: raw2.append(st)
        all2.append(st)
        carry(st, sh); last = (st, src2, g1, sh)
        print("EDIT shot %6.2f-%6.2f %-6s x%.2f  camera 2" % (k0, k1, sh["size"], s_))
        note_part("cam2", st, C2["file"], src2, g0, f1 - f0, sh, s_, cx, cy, W2, H2)
        strips.append(st); cursor += f1 - f0
        continue
    # the picture may sit behind the sound in the recording (plan "picture_late", from the lips): show later frames
    late_f = int(round((plan.get("picture_late", 0.0) if plan else 0.0) * fps)); p0, p1 = f0 + late_f, f1 + late_f
    st = sed.strips.new_movie("take%02d" % len(strips), src, channel=2, frame_start=cursor - p0)
    st.frame_offset_start = max(0, p0)
    st.frame_offset_end = max(0, st.frame_duration - p1)
    if sh:
        s_, cx, cy = framing(sh["face"], sh["size"])
        st.transform.scale_x = st.transform.scale_y = s_
        st.transform.offset_x = -(cx - TW / 2) * s_
        st.transform.offset_y = (cy - TH / 2) * s_                 # Blender's y points up
        carry(st, sh)
        print("EDIT shot %6.2f-%6.2f %-6s x%.2f" % (k0, k1, sh["size"], s_))
        note_part("take", st, take, src, max(0, p0), f1 - f0, sh, s_, cx, cy)
    else: note_part("take", st, take, src, max(0, p0), f1 - f0, None)
    last = (st, src, p1, sh)
    strips.append(st); cursor += f1 - f0
total_frames = cursor - 1
if a.vignette:
    # the look's vignette on the framed picture (the graded take has none: its corners are not the shot's corners).
    # Same shape as grade_take's: an ellipse touching the frame's edges, softened by the feather, multiplied in.
    amt, feather = [float(v) for v in a.vignette.split(",")]
    yy, xx = np.mgrid[0:OH, 0:OW]
    r = np.sqrt(((xx + 0.5) / OW - 0.5) ** 2 + ((yy + 0.5) / OH - 0.5) ** 2) / (0.5 * 1.1)
    f = (feather * 4 + 20) / 960.0
    e = np.clip((r - (1 - f)) / (2 * f), 0, 1); e = e * e * (3 - 2 * e)
    gain = np.clip(1 + e * amt * 0.006, 0, 2).astype(np.float32)
    img = bpy.data.images.new("vignette", OW, OH, alpha=False)
    px = np.ones((OH, OW, 4), np.float32); px[..., 0] = px[..., 1] = px[..., 2] = gain[::-1]
    img.pixels.foreach_set(px.ravel())
    vpath = os.path.join(build, "vignette_%dx%d.png" % (OW, OH))
    img.filepath_raw = vpath; img.file_format = "PNG"; img.save()
    vs = sed.strips.new_image("vignette", vpath, channel=3, frame_start=1)
    vs.frame_final_duration = total_frames
    vs.blend_type = "MULTIPLY"
    print("EDIT vignette %g, feather %g" % (amt, feather))
if total_frames > fps * 3:
    # the ending: the picture fades to black over the last half second, with the sound
    fo = sed.strips.new_effect("fade_out", "COLOR", channel=6, frame_start=total_frames - int(fps * 0.5) + 1, length=int(fps * 0.5))
    fo.color = (0, 0, 0); fo.blend_type = "ALPHA_OVER"
    fo.blend_alpha = 0.0; fo.keyframe_insert("blend_alpha", frame=fo.frame_final_start)
    fo.blend_alpha = 1.0; fo.keyframe_insert("blend_alpha", frame=total_frames)
for mv in strips:
  gm = 1.15 if (mv in raw2 and a.picture) else a.gamma     # an ungraded second camera beside a graded main one: the plain lift
  # the second camera's colour brought to the main one's: here only when it is cut as recorded (a graded one was matched before its look)
  gain = tuple(C2.get("match", [1, 1, 1])) if (mv in raw2 and C2 and mv.name.startswith("cam2")) else (1, 1, 1)
  if abs(gm - 1.0) > 1e-3 or max(abs(v - 1) for v in gain) > 1e-3:
    mod = mv.modifiers.new("brighten", "COLOR_BALANCE")
    cb = mod.color_balance
    cb.correction_method = "LIFT_GAMMA_GAIN"
    cb.gamma = (gm, gm, gm)
    cb.gain = gain
  if a.crop and not plan:
    # keep a 16:9 window of the take and enlarge it to the full frame (talking-head framing)
    cx0, cy0, cw = [float(v) for v in a.crop.split(",")]
    W, H = sc.render.resolution_x, sc.render.resolution_y
    ch = cw * H / W
    s = W / cw
    mv.transform.scale_x = mv.transform.scale_y = s
    mv.transform.offset_x = -((cx0 + cw / 2) - W / 2) * s
    mv.transform.offset_y = ((cy0 + ch / 2) - H / 2) * s          # Blender's y points up
if a.crop and not plan: print("EDIT crop %d,%d %dx%d -> x%.2f" % (cx0, cy0, cw, ch, s))
import re


SRT_START = plan.get("srt_start", a.start) if plan else a.start     # the take time the subtitle file counts from


SEG_E, _e = [], 0.0                                   # each piece with the edit time it starts at
for kind, s0, s1, i_, gap in segs:
    SEG_E.append((kind, s0, s1, i_, gap, _e)); _e += s1 - s0
TOTAL = _e
json.dump({"fps": fps, "frame": [OW, OH], "parts": PARTS, "voice": voice, "voice_raw": voice_raw, "start": a.start, "total": TOTAL, "soft": SOFTS, "segs": [[k_, s0, s1, i_, list(g_) if g_ else None, e0] for k_, s0, s1, i_, g_, e0 in SEG_E], "notes": PICK_NOTE},
          open(os.path.join(build, name + "_segs.json"), "w"))


def edit_time(t):
    """SRT time -> time in the cut, None inside a removed stretch. Words inside a replaced stretch land on the same
    words in the pickup (the plan's map: take second -> pickup second, word by word)."""
    tt = t + SRT_START
    if tt < SEG_E[0][1]: return tt - SEG_E[0][1]
    for kind, s0, s1, i_, gap, e0 in SEG_E:
        if kind == "take":
            # a hair of tolerance: "the second this piece starts, minus the captions' start, plus it again" can come out
            # a rounding error below the start. Then the caption that ran into the cut got no end time and was shown for
            # 1 s (Dec 13: 16 words in a second, and 5 s of speech bare after it).
            if s0 - 1e-6 <= tt <= s1 + 1e-6: return e0 + min(max(tt, s0), s1) - s0
        elif gap[0] < tt < gap[1]:
            m = PK[i_].get("map") or []
            xs = [gap[0]] + [q[0] for q in m] + [gap[1]]; ys = [s0] + [q[1] for q in m] + [s1]
            return e0 + min(max(float(np.interp(tt, xs, ys)) - s0, 0.0), s1 - s0)
    if tt > SEG_E[-1][2]: return TOTAL + tt - SEG_E[-1][2]
    return None


def srt_cues(path):
    """the subtitles moved through the jump cuts: [(t0, t1, [lines])] in edit seconds"""
    def secs(t):
        h, m, s_ = t.replace(",", ".").split(":"); return int(h) * 3600 + int(m) * 60 + float(s_)
    cues = []
    blocks_ = [b.strip().splitlines() for b in re.split(r"\n\s*\n", open(path, encoding="utf-8").read().strip())]
    blocks_ = [[secs(v.strip()) for v in l[1].split("-->")] + [[x.strip() for x in l[2:]]] for l in blocks_ if len(l) >= 3]
    # Words inside a stretch that was cut on request are gone from the sound, so they go from the captions too.
    # (Until Dec 7 they stayed on screen: the caption showed a sentence nobody says.) Only cuts that were asked for:
    # a trimmed pause holds no word, and a word's end time often runs on into the pause after it.
    asked = [c for c, w in zip(plan.get("cuts", []), plan.get("cut_why", [])) if w == "asked"] if plan else []
    wfile = plan.get("words") if plan else None
    if asked and wfile and os.path.exists(wfile):
        ws = json.load(open(wfile, encoding="utf-8"))["words"]

        def gone(w):
            v0, v1 = w["t0"], max(min(w["t1"], w["t0"] + 0.7), w["t0"] + 0.05)        # the voiced part of the word
            return any(min(v1, c1) - max(v0, c0) > 0.5 * (v1 - v0) for c0, c1 in asked)
        n_gone, kept_blocks = 0, []
        for i, (s0, s1, lines) in enumerate(blocks_):
            lo = s0 + SRT_START - 0.03; hi = blocks_[i + 1][0] + SRT_START - 0.03 if i + 1 < len(blocks_) else 1e9
            mine = [w for w in ws if lo <= w["t0"] < hi]
            if not any(gone(w) for w in mine): kept_blocks.append([s0, s1, lines]); continue
            if sum(len(l.split()) for l in lines) != len(mine):
                print("EDIT warning: the caption at take %.1f s runs into a cut and its words could not be matched: check that caption" % (s0 + SRT_START), flush=True)
                kept_blocks.append([s0, s1, lines]); continue
            k, new, stay = 0, [], [w for w in mine if not gone(w)]
            for l in lines:
                toks = l.split(); left = [t_ for j, t_ in enumerate(toks) if not gone(mine[k + j])]; k += len(toks)
                if left: new.append(" ".join(left))
            n_gone += len(mine) - len(stay)
            if not stay: continue                                   # every word of this caption was cut
            if gone(mine[0]): s0 = stay[0]["t0"] - SRT_START           # it now starts on its first word that is left
            if gone(mine[-1]): s1 = max(s0 + 0.3, min(s1, stay[-1]["t1"] - SRT_START))
            kept_blocks.append([s0, s1, new])
        blocks_ = kept_blocks
        if n_gone: print("EDIT %d cut word(s) taken out of the captions" % n_gone, flush=True)
    for s0, s1, lines_ in blocks_:
        lines = ["", ""] + lines_
        t0 = edit_time(s0)
        if t0 is None:                  # the cue starts inside a removed pause: it starts where the cut resumes
            t0 = next((edit_time(n0 - SRT_START) for (p0, p1), (n0, n1) in zip(keep, keep[1:]) if p1 < s0 + SRT_START <= n0), None)
        if t0 is None or t0 < -0.5: continue
        t0 = max(0.0, t0)
        # the cue's words run on after a jump cut (only silence was cut): its end goes through the cut with them.
        # Ending it at the cut flashed 11 words for a second and left the next 4 s of speech bare (review, Dec 5).
        t1 = edit_time(s1)
        if t1 is None:
            t1 = next((edit_time(n0 - SRT_START) for (p0, p1), (n0, n1) in zip(keep, keep[1:]) if p1 < s1 + SRT_START <= n0), None)
        if t1 is None: t1 = t0 + 1.0
        cues.append([t0, t1, [l.strip() for l in lines[2:]], s0 + SRT_START])
    wl = lambda ls: " ".join(ls).split()
    for fx in FIX.get("captions", []):          # the review loop: the same words broken or timed better, never other words
        before = [i for i, c in enumerate(cues) if c[3] <= fx["t"] + 0.25]
        if not before: continue
        i = before[-1]; c = cues[i]
        if "lines" in fx:
            have, want = wl(c[2]), wl(fx["lines"])
            n = len(have) - len(want)
            if want == have or fx.get("words"): c[2] = list(fx["lines"])      # "words": the owner said yes to other words
            elif 0 < n <= 3 and want == have[n:] and i > 0:                  # its first words belong to the caption before
                cues[i - 1][2][-1] += " " + " ".join(have[:n]); c[2] = list(fx["lines"])
            elif 0 < n <= 3 and want == have[:-n] and i + 1 < len(cues):     # its last words belong to the caption after
                cues[i + 1][2][0] = " ".join(have[-n:]) + " " + cues[i + 1][2][0]; c[2] = list(fx["lines"])
            # The other way round (real review, Dec 9: "which" stranded at the end of one caption, wanted at the start of
            # the next): the fix has up to three words more, and they are the neighbour's last or first words. They move over.
            elif -3 <= n < 0 and i > 0 and want[-n:] == have and wl(cues[i - 1][2])[n:] == want[:-n] and len(wl(cues[i - 1][2])) > -n:
                left_ = -n; pl_ = cues[i - 1][2]
                while left_ and pl_:
                    w_ = pl_[-1].split(); k_ = min(left_, len(w_)); pl_[-1] = " ".join(w_[:-k_]); left_ -= k_
                    if not pl_[-1]: pl_.pop()
                c[2] = list(fx["lines"])
            elif -3 <= n < 0 and i + 1 < len(cues) and want[:len(have)] == have and wl(cues[i + 1][2])[:-n] == want[len(have):] and len(wl(cues[i + 1][2])) > -n:
                left_ = -n; nl_ = cues[i + 1][2]
                while left_ and nl_:
                    w_ = nl_[0].split(); k_ = min(left_, len(w_)); nl_[0] = " ".join(w_[k_:]); left_ -= k_
                    if not nl_[0]: nl_.pop(0)
                c[2] = list(fx["lines"])
            # A short caption that only finishes the sentence (up to five words) is taken into this one: one caption, shown
            # until the short one would have ended (real review, Dec 9: "being honest with him." alone on the screen).
            elif -5 <= n < 0 and i + 1 < len(cues) and want[:len(have)] == have and wl(cues[i + 1][2]) == want[len(have):]:
                c[2] = list(fx["lines"]); c[1] = cues[i + 1][1]; del cues[i + 1]
            else: print("EDIT caption fix at %.1f not applied: it would change the words" % fx["t"], flush=True)
        if "t0" in fx and "t1" in fx:
            e0, e1 = edit_time(fx["t0"] - SRT_START), edit_time(fx["t1"] - SRT_START)
            lo = cues[i - 1][0] + 0.5 if i > 0 else 0.0
            if e0 is not None and e1 is not None and e1 - e0 >= 0.6 and e0 >= lo: c[0], c[1] = e0, e1
            else: print("EDIT caption fix at %.1f not applied: %s" % (fx["t"], "that time is inside a cut" if e0 is None or e1 is None else
                        "it would be on screen under 0.6 s" if e1 - e0 < 0.6 else "it would start on top of the caption before"), flush=True)
    cues = [c[:3] for c in cues]
    total = TOTAL
    cues = [c for c in cues if c[0] < total - 0.3]
    for i, c in enumerate(cues):        # each cue on screen long enough to read, never over the next one or past the end
        nxt = cues[i + 1][0] - 0.02 if i + 1 < len(cues) else total
        c[1] = min(max(c[1], c[0] + 0.8), max(nxt, c[0] + 0.2), total)
    return [tuple(c) for c in cues]


if a.burn and a.srt:
    # captions drawn into the picture: white text on a soft dark box, bottom centre, one SRT cue at a time
    fpath = os.path.join(HERE, "fonts", "Geist-Bold.ttf")
    capfont = bpy.data.fonts.load(fpath, check_existing=True) if os.path.exists(fpath) else None
    if capfont: capfont.pack()
    blocks = srt_cues(a.srt)
    H, W = sc.render.resolution_y, sc.render.resolution_x
    if H > W:
        # The tall frame holds about 40 letters a line, fewer than the caption file's 42. Until Dec 8 the lines were joined
        # and Blender wrapped them wherever they ran out ("...of it you have been / giving"), so the picture did not show
        # the breaks the caption file, the check and the reviewers saw. Now the lines are broken here, at phrase ends.
        _weak = {"a", "an", "the", "our", "my", "his", "her", "their", "to", "of", "in", "on", "with", "and", "or", "but", "that", "he", "she", "we", "i",
                 "was", "is", "for", "at", "by", "from", "if", "when", "so", "you", "they", "this", "your", "next", "not", "as", "than", "into", "because",
                 "have", "has", "had", "will", "can", "been", "are", "were"}
        def _tall(lines, maxc=40):
            if all(len(l_) <= maxc for l_ in lines): return list(lines)
            ws = " ".join(lines).split(); n = len(ws); L = sum(len(w_) for w_ in ws) + n - 1
            want = max(2, -(-L // maxc)); best = None
            import itertools
            for brk in itertools.combinations(range(1, n), min(want, n) - 1):
                parts = [" ".join(ws[i_:j_]) for i_, j_ in zip((0,) + brk, brk + (n,))]
                sc_ = (max(len(p_) for p_ in parts) - min(len(p_) for p_ in parts)) + sum(40 * max(0, len(p_) - maxc) for p_ in parts) \
                    + sum(14 for p_ in parts[:-1] if p_.split()[-1].strip(",.;:").lower() in _weak) - sum(12 for p_ in parts[:-1] if p_.endswith((",", ".", ";", ":")))
                if best is None or sc_ < best[0]: best = (sc_, parts)
            return best[1] if best else list(lines)
        blocks = [(t0, t1, _tall(lines)) for t0, t1, lines in blocks]
    # the captions as drawn, for ffmpeg_render.py: a tall-only build has no caption file of its own to read them from
    json.dump([[t0, t1, list(lines)] for t0, t1, lines in blocks], open(os.path.join(build, name + "_cues.json"), "w", encoding="utf-8"))
    H, W = sc.render.resolution_y, sc.render.resolution_x
    vertical = H > W
    for k, (t0, t1, lines) in enumerate(blocks):
        f0, f1 = 1 + int(round(t0 * fps)), 1 + int(round(t1 * fps))
        c = sed.strips.new_effect("cap%03d" % k, "TEXT", channel=4, frame_start=f0, length=max(4, f1 - f0))
        c.text = "\n".join(lines)
        if capfont: c.font = capfont
        c.font_size = int(round(W * 0.045 if vertical else H * 0.044)); c.color = (1, 1, 1, 1)
        c.use_box, c.box_color, c.box_margin = True, (0.03, 0.04, 0.05, 0.62), 0.012
        if hasattr(c, "box_roundness"): c.box_roundness = 0.5
        c.use_shadow, c.shadow_color, c.shadow_blur, c.shadow_offset = True, (0, 0, 0, 0.5), 0.5, 0.01
        c.wrap_width = 0.97 if vertical else 0.9      # vertical: the lines are already broken to fit; this only catches a very wide word
        c.location = (0.5, 0.162 if vertical else 0.07)            # vertical: below the chin, above the app's buttons
        c.anchor_x, c.anchor_y = "CENTER", "BOTTOM"; c.alignment_x = "CENTER"
    print("EDIT burned in %d caption cues" % len(blocks))
if FIX.get("polish"):
    # the mastering engineer's orders, on the finished voice (voice_polish.py needs scipy: the tts venv, as voice_clean.py)
    import subprocess
    tts_ = find_tts(); py_ = os.path.join(tts_, ".venv", "Scripts", "python.exe") if tts_ else "python"
    pol_ = os.path.join(build, name + "_voice_polished.wav")
    r_ = subprocess.run([py_, os.path.join(HERE, "voice_polish.py"), voice, pol_, "--orders", ",".join("%s=%g" % kv for kv in sorted(FIX["polish"].items()))], capture_output=True, text=True)
    for ln_ in (r_.stdout.strip() or r_.stderr.strip()[-300:]).splitlines(): print("EDIT " + ln_)
    if r_.returncode == 0 and os.path.exists(pol_): voice = pol_
    else: print("EDIT the mastering orders were NOT put on the voice")
snd = sed.strips.new_sound("voice", voice, channel=7, frame_start=1)
sc.frame_start, sc.frame_end = 1, total_frames
print("EDIT frames %d (%.2f s) at %d fps, %d piece(s)" % (sc.frame_end, sc.frame_end / fps, fps, len(strips)))

for ws in bpy.data.workspaces:
    if hasattr(ws, "sequencer_scene"):
        ws.sequencer_scene = sc
r = sc.render
r.image_settings.media_type = "VIDEO"
r.image_settings.file_format = "FFMPEG"
ff = r.ffmpeg
ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.gopsize = "MPEG4", "H264", "HIGH", "GOOD", fps
ff.audio_codec, ff.audio_bitrate, ff.audio_channels, ff.audio_mixrate = "AAC", 192, "STEREO", 48000
sc.view_settings.view_transform = "Standard"
r.use_sequencer, r.use_compositing = True, False
mp4 = os.path.join(out_dir, name + ".mp4")
r.filepath = mp4

blend = os.path.join(out_dir, name + ".blend")
bpy.ops.wm.save_as_mainfile(filepath=blend, relative_remap=False)

for t in a.still:
    sc.frame_set(1 + int(round(t * fps)))
    r.image_settings.media_type = "IMAGE"
    r.image_settings.file_format = "JPEG"
    r.filepath = os.path.join(build, name + "_still_%05.1f.jpg" % t)
    bpy.ops.render.render(write_still=True)
r.image_settings.media_type = "VIDEO"
r.image_settings.file_format = "FFMPEG"
ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.gopsize = "MPEG4", "H264", "HIGH", "GOOD", fps
ff.audio_codec, ff.audio_bitrate, ff.audio_channels, ff.audio_mixrate = "AAC", 192, "STEREO", 48000
r.filepath = mp4

if a.srt and not a.burn:          # burned-in captions: no sidecar .srt, or players show them twice
    def ts(v):
        v = max(0.0, v); return "%02d:%02d:%06.3f" % (v // 3600, v % 3600 // 60, v % 60)
    with open(os.path.join(out_dir, name + ".srt"), "w", encoding="utf-8") as f:
        for n, (t0, t1, lines) in enumerate(srt_cues(a.srt)):
            f.write("%d\n%s --> %s\n%s\n\n" % (n + 1, ts(t0).replace(".", ","), ts(t1).replace(".", ","), "\n".join(lines)))
if not a.no_render:
    bpy.ops.render.render(animation=True)
    print("EDIT wrote", mp4, "%.0f MB" % (os.path.getsize(mp4) / 1e6))
print("EDIT blend", blend)
