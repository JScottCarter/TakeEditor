"""What a mastering engineer would hear, as numbers: no reviewer can hear, so the PC measures the finished sound.

    python sound_facts.py <video.wav or voice.wav> [--srt captions.srt]      prints the facts as JSON

facts(x, sr, cues) is used by qa_edit.py (the check's sound lines) and through it by the review packet.
Everything is measured on the sound as the viewer gets it, after the editor's own clean-up and loudness.

tone        each part of the voice against a close, warm spoken voice (voice_chain.TARGET), in dB. + is too much.
            boom 100-200 Hz, box 300-600 Hz, nasal 800-1250 Hz, presence 2-4 kHz, s 5-8 kHz. Only up to where the
            microphone reaches: above that there is nothing to judge, and nothing an equaliser can bring back.
sibilance   the sharpest S sounds against the level of the voice (dB). Normal is -8 or lower; above -4 is harsh.
plosives    the P and B thumps: moments where the lowest band jumps far above the voice's own bass.
sentences   the loudness of each caption's stretch; how far the quietest and loudest sit from the middle one.
gaps        the room between the words, against the voice (dB below it).
phone       what a phone speaker (nothing under 300 Hz) keeps of the voice's level.
"""
import json, os, sys
import numpy as np
from scipy.signal import butter, sosfilt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_chain as vc

PARTS = {"boom": (100, 200), "box": (315, 630), "nasal": (800, 1250), "presence": (2000, 4000), "s": (5000, 8000)}
# where each part starts to be heard as a fault (dB over or under the spoken-voice target)
LIMIT = {"boom": 4.0, "box": 4.0, "nasal": 4.5, "presence": 5.0, "s": 5.0}
SIB_HARSH, SENT_SPREAD, GAP_NOISY, PHONE_LOSS = -4.0, 3.0, 30.0, 5.0


def facts(x, sr, cues=None):
    x = np.asarray(x, np.float64)
    m = vc.measure(x, sr)
    rel = np.array(m["band"]); dev = rel - vc.TARGET
    dev = dev - np.median(dev[(vc.BANDS >= 250) & (vc.BANDS <= 2500)])     # against the voice's own middle, not its level
    tone = {}
    for k, (lo, hi) in PARTS.items():
        sel = (vc.BANDS >= lo) & (vc.BANDS <= hi)
        tone[k] = None if lo >= m["reach"] else round(float(dev[sel & (vc.BANDS <= m["reach"])].mean()), 1)
    # plosives: 20 ms frames of the band under 110 Hz, against that band's own level while he speaks
    lo = sosfilt(butter(4, 110, "lowpass", fs=sr, output="sos"), x)
    fl, fa = vc.frames_db(lo, sr), vc.frames_db(x, sr)
    on, _ = vc.speech_mask(x, sr); k = min(len(on), len(fl), len(fa)); on = on[:k]
    base = float(np.median(fl[:k][on])) if on.any() else -80.0
    hit = np.where((fl[:k] > base + 16) & (fl[:k] > fa[:k] - 3) & (fa[:k] > -45))[0]     # the thump is most of the sound at that moment
    pl = []
    for i in hit:
        t = round(i * 0.02, 2)
        if not pl or t - pl[-1] > 0.25: pl.append(t)
    # sentences
    sent = []
    for t0, t1, text in (cues or []):
        seg = x[int(t0 * sr):int(t1 * sr)]
        if len(seg) >= int(1.0 * sr):
            l = vc.loudness(seg, sr)
            if np.isfinite(l) and l > -50: sent.append({"t0": round(t0, 2), "t1": round(t1, 2), "lufs": round(float(l), 1), "text": text[:60]})
    out = {"lufs": round(float(vc.loudness(x, sr)), 1), "peak_db": round(m["peak_db"], 1), "mic_reaches_hz": int(m["reach"]),
           "tone_db_against_a_spoken_voice": tone, "sibilance_db": round(m["sib"], 1), "plosives_at": pl[:40],
           "gaps_db_below_voice": round(m["snr"], 1), "gaps_are_digital_silence": bool(m["silent_pauses"]), "hum_db": round(m["hum"], 1),
           "word_to_word_spread_db": round(m["spread"], 1)}
    if len(sent) >= 3:
        med = float(np.median([s["lufs"] for s in sent]))
        for s in sent: s["against_the_middle_db"] = round(s["lufs"] - med, 1)
        out["sentences_middle_lufs"] = round(med, 1)
        out["sentences_off_by_over_%g_db" % SENT_SPREAD] = [s for s in sent if abs(s["against_the_middle_db"]) > SENT_SPREAD]
        out["sentences_spread_db"] = round(max(s["lufs"] for s in sent) - min(s["lufs"] for s in sent), 1)
    ph = sosfilt(butter(2, [300, min(6000, sr * 0.45)], "bandpass", fs=sr, output="sos"), x)
    out["phone_speaker_loses_db"] = round(float(vc.loudness(x, sr) - vc.loudness(ph, sr)), 1)
    return out


def faults(f):
    """the facts that are over a limit, as the check's own lines: (key, sentence). The order a reviewer may give is in the brief."""
    bad = []
    names = {"boom": "boomy (too much at 100-200 Hz)", "box": "boxy (too much at 300-600 Hz)", "nasal": "nasal (too much around 1 kHz)",
             "presence": "hard (too much at 2-4 kHz)", "s": "sharp at the top (too much at 5-8 kHz)"}
    thin = {"boom": "thin (little at 100-200 Hz)", "presence": "dull (little at 2-4 kHz, where words are understood)"}
    for k, v in f["tone_db_against_a_spoken_voice"].items():
        if v is None: continue
        if v > LIMIT[k]: bad.append(("tone_" + k, "the voice is %s: %+.1f dB against a spoken-voice target" % (names[k], v)))
        elif v < -LIMIT[k] - 1 and k in thin: bad.append(("tone_" + k, "the voice is %s: %+.1f dB against a spoken-voice target" % (thin[k], v)))
    if f["sibilance_db"] > SIB_HARSH: bad.append(("sibilance", "the S sounds are harsh: %.1f dB against the voice (normal is -8 or lower)" % f["sibilance_db"]))
    off = f.get("sentences_off_by_over_%g_db" % SENT_SPREAD) or []
    if off: bad.append(("sentences", "uneven from sentence to sentence: %s" % "; ".join("%d:%04.1f is %+.1f dB" % (s["t0"] // 60, s["t0"] % 60, s["against_the_middle_db"]) for s in off[:6])))
    if len(f["plosives_at"]) >= 3: bad.append(("plosives", "%d thumps on P and B sounds (first at %s s)" % (len(f["plosives_at"]), ", ".join("%.1f" % t for t in f["plosives_at"][:5]))))
    if f["gaps_db_below_voice"] < GAP_NOISY and not f["gaps_are_digital_silence"]: bad.append(("gaps", "the room is heard between the words: only %.0f dB under the voice" % f["gaps_db_below_voice"]))
    if f["phone_speaker_loses_db"] > PHONE_LOSS: bad.append(("phone", "on a phone speaker the voice loses %.1f dB: much of its level is bass a phone cannot play" % f["phone_speaker_loses_db"]))
    return bad


if __name__ == "__main__":
    x, sr = vc.read_wav(sys.argv[1]); cues = None
    if "--srt" in sys.argv:
        from broll_find import srt_cues
        cues = srt_cues(sys.argv[sys.argv.index("--srt") + 1])
    f = facts(x, sr, cues); f["over_a_limit"] = [s for _, s in faults(f)]
    print(json.dumps(f, indent=1))
