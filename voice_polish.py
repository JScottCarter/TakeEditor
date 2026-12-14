"""The mastering engineer's orders, carried out on the finished voice. numpy + scipy (the tts venv).

    python voice_polish.py in.wav out.wav --orders "tone_boom=-2,de_ess=3,gaps=6"

The orders (review loop: agent_edit.py keeps them, edit_take.py passes them here after its own clean-up):
  tone_boom / tone_box / tone_nasal / tone_presence / tone_s = dB     a bell at 150 / 430 / 1000 / 2800 / 6300 Hz, at most 4 dB either way
  low_cut = Hz        60 to 140: P and B thumps, rumble
  de_ess = dB         0 to 8: how far a sharp S is turned down at the most
  gaps = dB           0 to 12: how much quieter the room between the words becomes (never silence)
  even = dB           0 to 4: loud words come down toward the quiet ones by about this much
The loudness that came in is the loudness that goes out (BS.1770), under the same -1.5 dB ceiling.
Small corrections only: every value is cut down to its limit, and an order this file does not know is refused.
"""
import argparse, math, os, sys
import numpy as np
from scipy.signal import lfilter, butter, sosfiltfilt
from scipy.ndimage import uniform_filter1d
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_chain as vc

BELL = {"tone_boom": (150, 0.9), "tone_box": (430, 1.0), "tone_nasal": (1000, 1.1), "tone_presence": (2800, 0.9), "tone_s": (6300, 1.2)}
LIMITS = dict({k: (-4.0, 4.0) for k in BELL}, low_cut=(60.0, 140.0), de_ess=(0.0, 8.0), gaps=(0.0, 12.0), even=(0.0, 4.0))


def bell(x, sr, f0, q, gdb):
    """RBJ peaking filter"""
    if abs(gdb) < 0.05 or f0 >= sr * 0.45: return x
    A = 10 ** (gdb / 40); w0 = 2 * math.pi * f0 / sr; al = math.sin(w0) / (2 * q); c = math.cos(w0)
    b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A]
    return lfilter(np.array(b) / a[0], np.array(a) / a[0], x)


def polish(x, sr, o):
    y = np.asarray(x, np.float64).copy()
    if o.get("low_cut"): y = sosfiltfilt(butter(2, o["low_cut"], "highpass", fs=sr, output="sos"), y)
    for k, (f0, q) in BELL.items():
        if o.get(k): y = bell(y, sr, f0, q, o[k])
    hop = int(sr * 0.005); on, _ = vc.speech_mask(y, sr)
    ref = float(vc.db(np.mean(vc.pick(y, sr, on) ** 2)))
    lev = lambda v: vc.db(uniform_filter1d((v[:len(v) // hop * hop].reshape(-1, hop) ** 2).mean(axis=1), 3))
    if o.get("de_ess", 0) > 0.5:                        # as voice_chain.process: only the S band, only when it stands out
        s = sosfiltfilt(butter(2, [4800, min(10500, sr / 2 * 0.9)], "bandpass", fs=sr, output="sos"), y)
        gs = vc.smooth_gain(-np.clip((lev(s) - (ref - 9)) * 0.7, 0, o["de_ess"]), 0.10, 0.6)
        y = y - s + vc.apply_gain(s, gs, hop)
    if o.get("even", 0) > 0.2:                          # a gentle compressor: at most "even" dB off the loudest words
        over = lev(y) - (ref - 3); knee = 6.0; ratio = 1.0 + 0.5 * o["even"]
        red = np.where(over < -knee / 2, 0, np.where(over > knee / 2, over, (over + knee / 2) ** 2 / (2 * knee))) * (1 - 1 / ratio)
        y = vc.apply_gain(y, vc.smooth_gain(-np.minimum(red, o["even"]), 0.035, 0.4), hop)
    if o.get("gaps", 0) > 0.5:                          # between the words the level drops, eased both ways; words are untouched
        l = lev(y); quiet = l < (ref - 24)
        quiet = uniform_filter1d(quiet.astype(float), 21) > 0.95          # 100 ms of quiet on both sides before it counts
        y = vc.apply_gain(y, vc.smooth_gain(np.where(quiet, -o["gaps"], 0.0), 0.02, 0.12), hop)
    return y


def parse(text):
    o = {}
    for kv in [p for p in text.split(",") if p.strip()]:
        k, _, v = kv.partition("="); k = k.strip()
        if k not in LIMITS: sys.exit("POLISH \"%s\" is not an order this step knows (it knows: %s)" % (k, ", ".join(LIMITS)))
        lo, hi = LIMITS[k]; o[k] = max(lo, min(hi, float(v)))
    return o


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--orders", required=True)
    a = ap.parse_args()
    o = parse(a.orders)
    x, sr = vc.read_wav(a.inp)
    y = polish(x, sr, o)
    y = vc.master(y, sr, vc.loudness(x, sr))            # the same loudness as it came in with
    if len(y) != len(x): y = np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]
    vc.write_wav(a.out, y, sr)
    import sound_facts as sf
    b, c = sf.facts(x, sr), sf.facts(y, sr)
    print("POLISH %s" % ", ".join("%s %g" % kv for kv in o.items()))
    print("POLISH tone before %s" % b["tone_db_against_a_spoken_voice"]); print("POLISH tone after  %s" % c["tone_db_against_a_spoken_voice"])
    print("POLISH S sounds %.1f -> %.1f dB, gaps %.0f -> %.0f dB under the voice, word spread %.1f -> %.1f dB, loudness %.1f -> %.1f LUFS" % (
        b["sibilance_db"], c["sibilance_db"], b["gaps_db_below_voice"], c["gaps_db_below_voice"], b["word_to_word_spread_db"], c["word_to_word_spread_db"], b["lufs"], c["lufs"]))
