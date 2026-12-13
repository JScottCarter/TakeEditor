"""Fit a starting style (cinematic, natural, dramatic, beauty, even) to one take and write it as a look file.

    <tts>\\.venv\\Scripts\\python.exe fit_look.py <take.mp4> --style dramatic --out <look.json> [--times 0.25,0.5,0.75]

A style is not a fixed set of sliders: the same numbers on another camera or in another room give another picture.
So, as the Teleprompter's Look window does with its Auto button:
  1. on the plain picture, take out a colour cast (Temperature, Tint) and mend a clearly dark or burnt picture;
  2. put the style's sliders on top;
  3. move Exposure until the middle of the face sits where that style wants it, and the forehead does not burn.
Everything is measured on stills that Blender renders with the real look (grade_take.py --serve), at a few moments of
the take, so the look file gives the same picture in the edit. Nothing leaves this PC and no AI is used.
make_edit.py runs this when the look is given as style:<name>.
"""
import argparse, json, os, re, subprocess, sys, tempfile
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
# The same recipes and face targets as the Teleprompter's Look window (Look.cs, StartLooks and FaceTarget). "Warm" moves
# the balanced temperature in mireds (+ = warmer); every other slider is set outright.
_base = {"Sharpening": 40, "Noise Reduction": 25}
STYLES = {
    "cinematic": dict(_base, **{"Warm": 11, "Contrast": 65, "Highlights": -30, "Shadows": -15, "Whites": 15, "Blacks": -45, "Clarity": 20, "Vibrance": 40,
                                "Shadow Hue": 205, "Shadow Saturation": 30, "Highlight Hue": 38, "Highlight Saturation": 25, "Balance": 10,
                                "Vignette": -55, "Vignette Feather": 55}),
    "natural": dict(_base, **{"Contrast": 15, "Highlights": -15, "Shadows": 10, "Blacks": -10, "Clarity": 8, "Vibrance": 15, "Vignette": -15}),
    "dramatic": dict(_base, **{"Warm": 7, "Contrast": 60, "Highlights": -30, "Shadows": -28, "Whites": 12, "Blacks": -32, "Clarity": 30, "Vibrance": 30,
                               "Shadow Hue": 210, "Shadow Saturation": 30, "Highlight Saturation": 25, "Vignette": -85, "Vignette Feather": 40}),
    "beauty": dict(_base, **{"Warm": 11, "Contrast": 8, "Highlights": -30, "Shadows": 35, "Whites": 15, "Clarity": -20, "Vibrance": 25,
                             "Highlight Hue": 35, "Highlight Saturation": 18, "Sharpening": 20, "Noise Reduction": 45, "Vignette": -15}),
    "even": dict(_base, **{"Contrast": 8, "Highlights": -10, "Shadows": 10, "Blacks": -5, "Clarity": 5, "Vibrance": 10}),
}
FACE_TARGET = {"cinematic": 0.42, "natural": 0.45, "dramatic": 0.38, "beauty": 0.50, "even": 0.45}
FACE_TOP = 0.85      # the brightest part of the face box; the check calls a face blown out past 0.92. (The Look window uses 0.68, but over all skin, not the box.)
KEEPS = ("Background Blur", "Focus Depth", "Focus Falloff")          # the blur is not part of a style

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("take"); ap.add_argument("--style", required=True, choices=sorted(STYLES)); ap.add_argument("--out", required=True)
    ap.add_argument("--times", default="0.25,0.5,0.75", help="where in the take to measure, as shares of its length")
    ap.add_argument("--blur-from", help="a look file whose background blur settings are kept (default: looks\\cinematic_D.json when it is there)")
    a = ap.parse_args()
    take = os.path.abspath(a.take)
    # the sliders and their defaults, read from grade_take.py so the two cannot drift apart
    src = open(os.path.join(HERE, "grade_take.py"), encoding="utf-8").read()
    CONTROLS = [(m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4)))
                for m in re.finditer(r'\("([A-Za-z ]+)", (-?[\d.]+), (-?[\d.]+), (-?[\d.]+)\)', src.split("CONTROLS = [", 1)[1].split("\n]", 1)[0])]
    look = {n: d for n, d, _, _ in CONTROLS}
    lim = {n: (lo, hi) for n, _, lo, hi in CONTROLS}
    bf = a.blur_from or os.path.join(HERE, "looks", "cinematic_D.json")
    try:
        old = json.load(open(bf, encoding="utf-8"))
        for k in KEEPS:
            if k in old: look[k] = float(old[k])
    except (OSError, ValueError): pass

    blender = next((c for c in (os.environ.get("TELEPROMPTER_BLENDER", ""), os.path.join(HERE, "..", "Blender", "blender-5.2.3", "blender.exe")) if c and os.path.exists(c)), None)
    if not blender: sys.exit("LOOK Blender was not found. It should be in the Blender folder beside the TakeEditor folder (or set TELEPROMPTER_BLENDER to blender.exe).")
    tmp = tempfile.mkdtemp(prefix="fit_look_")
    p = subprocess.Popen([blender, "-b", "--factory-startup", "-P", os.path.join(HERE, "grade_take.py"), "--", "--take", take, "--serve", "--out", tmp],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")

    def answer():
        for line in p.stdout:
            line = line.strip()
            if line.startswith(("READY", "OK ", "ERR ")): return line
        sys.exit("LOOK Blender stopped before it answered (the take could not be opened?)")
    ready = answer().split()
    frames, fps = int(ready[1]), float(ready[2])
    length = frames / fps
    times = [max(0.5, min(length - 0.5, float(v) * length)) for v in a.times.split(",")]
    n_out = [0]; full_w = [1920]

    def stills(lk, keep=None):
        """the take at each moment with these sliders on: float RGB arrays 0..255. keep: a folder the full-size stills stay in"""
        pics = []
        for i_, t in enumerate(times):
            n_out[0] += 1; out = os.path.join(keep, "%04d.jpg" % (i_ + 1)) if keep else os.path.join(tmp, "s%03d.jpg" % n_out[0])
            p.stdin.write(json.dumps({"look": lk, "t": round(t, 2), "before": False, "out": out}) + "\n"); p.stdin.flush()
            r = answer()
            if not r.startswith("OK"): sys.exit("LOOK a still could not be rendered: " + r)
            im = Image.open(out).convert("RGB"); full_w[0] = im.size[0]; im.thumbnail((640, 640)); pics.append(np.asarray(im, np.float64)); im.close()
            if not keep:
                try: os.remove(out)
                except OSError: pass
        return pics
    lin = lambda v: v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    lum = lambda px: px @ np.array([0.2126, 0.7152, 0.0722])

    # ---- 1. the plain picture: colour cast, and a clearly wrong exposure when no face is found
    # The face is found with Windows' face detector and measured in the middle of its box, exactly as the quality check
    # (qa_edit.py) measures it. Skin colour alone also took in the wood behind him: the fit said 0.34, the check 0.26.
    pd = os.path.join(tmp, "plain"); os.makedirs(pd, exist_ok=True)
    plain = stills(look, keep=pd)
    fj = os.path.join(tmp, "face.json")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "track_face.ps1"), pd, fj], capture_output=True, text=True)
    try: found = {int(f["f"]): f for f in json.load(open(fj, encoding="utf-8-sig"))}
    except (OSError, ValueError): found = {}
    skins = []
    for i_, px in enumerate(plain):
        f = found.get(i_ + 1); m = None
        if f:
            k = px.shape[1] / float(full_w[0]); m = np.zeros(px.shape[:2], bool)
            x0, y0 = int((f["x"] + f["w"] * 0.25) * k), int((f["y"] + f["h"] * 0.30) * k)
            m[y0:int(y0 + f["h"] * 0.45 * k) + 1, x0:int(x0 + f["w"] * 0.5 * k) + 1] = True
        skins.append(m)
    for f_ in os.listdir(pd):
        try: os.remove(os.path.join(pd, f_))
        except OSError: pass
    try: os.rmdir(pd); os.remove(fj)
    except OSError: pass
    have_face = any(s is not None for s in skins)
    log = ["face found in %d of %d stills" % (sum(s is not None for s in skins), len(skins))]
    fixE = fixT = fixG = None
    for rnd in range(1, 10):
        pics = plain if rnd == 1 else stills(look)
        L, mid_r, mid_g, mid_b, nm, n = [], 0.0, 0.0, 0.0, 0, 0
        for px in pics:
            h, w = px.shape[:2]; c = px[h // 8:h - h // 8, w // 5:w - w // 5].reshape(-1, 3); l = lum(c); L.append(l); n += len(l)
            ok = (l > 55) & (l < 215) & (c.max(axis=1) < 250)
            mid_r += c[ok, 0].sum(); mid_g += c[ok, 1].sum(); mid_b += c[ok, 2].sum(); nm += int(ok.sum())
        L = np.concatenate(L); p95, med = np.percentile(L, 95) / 255.0, np.percentile(L, 50) / 255.0; clip = float((L >= 250).mean())
        colour = nm > n / 50
        rb = np.log(mid_r / max(1.0, mid_b)) if colour else 0.3
        gm = np.log(mid_g / np.sqrt(max(1.0, mid_r * mid_b))) if colour else 0.0
        if rnd == 1:
            fixE = 0 if have_face else 1 if (p95 < 0.52 or med < 0.14) else -1 if clip > 0.03 else 0
            fixT = colour and (rb > 0.50 or rb < -0.05); fixG = colour and abs(gm) > 0.12
            if fixE == 0 and not fixT and not fixG: log.append("plain picture: no colour cast (red/blue %.2f, green %.2f)" % (rb, gm)); break
        dE = 0.0
        if fixE > 0:
            dE = np.log2(lin(0.66) / max(1e-4, lin(p95)))
            if dE > 0 and med > 0.38: dE = 0.0
        elif fixE < 0: dE = -0.3 if clip > 0.01 else 0.0
        dE = max(-1.0, min(1.0, dE)) * 0.8
        eT = rb - 0.28 if fixT else 0.0; eG = gm if fixG else 0.0
        if (abs(dE) < 0.1 and abs(eT) < 0.05 and abs(eG) < 0.03) or rnd > 8:
            log.append("balanced in %d round(s): Temperature %.0f, Tint %+.0f, Exposure %+.2f" % (rnd - 1, look["Temperature"], look["Tint"], look["Exposure"])); break
        # one mired moves the red-to-blue balance by about 0.0046, one point of Tint the green balance by about 0.002
        mired = 1e6 / look["Temperature"] + max(-60, min(60, eT * 150))
        if colour:
            look["Temperature"] = 1e6 / max(100, min(400, mired)); look["Tint"] = max(-60, min(60, look["Tint"] + max(-15, min(15, -eG * 350))))
        look["Exposure"] = max(-2, min(2, look["Exposure"] + dE))

    # ---- 2. the style on top of the balanced picture
    st = STYLES[a.style]
    for n_, d, lo, hi in CONTROLS:
        if n_ in ("Exposure", "Tint") or n_ in KEEPS: continue
        if n_ == "Temperature": look[n_] = 1e6 / max(100, 1e6 / look[n_] - st.get("Warm", 0))
        else: look[n_] = max(lo, min(hi, st.get(n_, d)))

    # ---- 3. Exposure for the face, measured with the style on
    if not have_face: log.append("no face found to measure, so Exposure was left at %+.2f" % look["Exposure"])
    else:
        for rnd in range(7):
            pics = stills(look)
            v = np.concatenate([lum(px)[s] for px, s in zip(pics, skins) if s is not None])
            med, top = np.percentile(v, 50) / 255.0, np.percentile(v, 98) / 255.0
            dE = min(np.log2(lin(FACE_TARGET[a.style]) / max(1e-4, lin(med))), np.log2(lin(FACE_TOP) / max(1e-4, lin(top))))      # the forehead must not burn
            if abs(dE) < 0.06 or rnd == 6:
                log.append("face %.2f (wanted %.2f), brightest part %.2f, Exposure %+.2f after %d round(s)" % (med, FACE_TARGET[a.style], top, look["Exposure"], rnd)); break
            look["Exposure"] = max(-2, min(2, look["Exposure"] + max(-1.0, min(1.0, dE)) * 0.85))
    try: p.stdin.write('{"quit": true}\n'); p.stdin.flush(); p.wait(timeout=20)
    except Exception: p.kill()
    for f in os.listdir(tmp):
        try: os.remove(os.path.join(tmp, f))
        except OSError: pass
    try: os.rmdir(tmp)
    except OSError: pass
    out = {n_: (round(look[n_]) if n_ != "Exposure" and n_ != "Sharpen Radius" else round(look[n_], 2)) for n_, _, _, _ in CONTROLS}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, "w", encoding="utf-8"), indent=1)
    print("LOOK the %s style fitted to %s: %s" % (a.style, os.path.basename(take), "; ".join(log)))
    print("LOOK wrote", a.out)
