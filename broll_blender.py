"""The Blender half of broll_apply.py: lays the approved pictures over the finished video, speaker in a circle.
    blender -b --factory-startup -P broll_blender.py -- <job.json>
Channels: 1 the finished video, 2 the circle's mask (never shown), 3 the pictures, 5 the speaker again, cut to the
circle, 6 the ring, 8 the sound.
"""
import bpy, json, os, subprocess, sys

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
W, H = job["size"]; fps = job["fps"]; work = job["work"]
sc = bpy.context.scene
r = sc.render
r.resolution_x, r.resolution_y, r.resolution_percentage = W, H, 100
r.fps = int(round(fps)); r.fps_base = r.fps / fps
sc.view_settings.view_transform = "Standard"
r.use_sequencer, r.use_compositing = True, False
sed = sc.sequence_editor_create()
base = sed.strips.new_movie("video", job["video"], channel=1, frame_start=1)
el = base.elements[0]
if (el.orig_width, el.orig_height) != (W, H):
    print("BROLL the video is %dx%d, not the %dx%d its name says: no b-roll was laid in" % (el.orig_width, el.orig_height, W, H)); sys.exit(1)
total = base.frame_final_duration
sc.frame_start, sc.frame_end = 1, total
snd = sed.strips.new_sound("sound", job["video"], channel=8, frame_start=1)
F = lambda t: max(1, min(total, 1 + int(round(t * fps))))

# ---- where his face is during each moment: stills of the video alone, then Windows' face finder (as the check uses)
faces = {}
def find(frames_):
    todo = [f for f in frames_ if f not in faces]
    if not todo: return
    r.image_settings.media_type = "IMAGE"; r.image_settings.file_format = "JPEG"
    d = os.path.join(work, "find_%04d" % len(os.listdir(work))); os.makedirs(d)
    for f in todo:
        sc.frame_set(f); r.filepath = os.path.join(d, "%06d.jpg" % f); bpy.ops.render.render(write_still=True)
    fj = os.path.join(d, "faces.json")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", job["track_face"], d, fj], capture_output=True)
    try: got = {int(e["f"]): e for e in json.load(open(fj, encoding="utf-8-sig"))}
    except (OSError, ValueError): got = {}
    for f in todo: faces[f] = got.get(f)

def same(a, b):          # the same shot: the face is about the same size in about the same place
    if not a or not b: return True
    return 0.88 < a["h"] / b["h"] < 1.14 and abs((a["x"] + a["w"] / 2) - (b["x"] + b["w"] / 2)) < 0.06 * W and abs(a["y"] - b["y"]) < 0.08 * H

step = max(1, int(round(fps * 0.5)))
segs = []                # (first frame, end frame, face box) for every stretch of one shot inside a moment
for m in job["moments"]:
    f0, f1 = F(m["t0"]), F(m["t1"])
    pts = sorted(set(list(range(f0, f1, step)) + [f1 - 1]))
    find(pts)
    cuts = []
    for a_, b_ in zip(pts, pts[1:]):
        if same(faces[a_], faces[b_]): continue
        lo, hi = a_, b_                       # a change of shot between two looks: halve the gap until it is found to the frame
        while hi - lo > 1:
            mid = (lo + hi) // 2; find([mid])
            if same(faces[lo], faces[mid]): lo = mid
            else: hi = mid
        cuts.append(hi)
    edges = [f0] + cuts + [f1]
    for a_, b_ in zip(edges, edges[1:]):
        boxes = [faces[f] for f in sorted(faces) if a_ <= f < b_ and faces[f]]
        box = sorted(boxes, key=lambda e: e["h"])[len(boxes) // 2] if boxes else None
        segs.append((a_, b_, box))
    m["f"] = (f0, f1)

# ---- the strips
mask = sed.strips.new_image("circle_mask", job["mask"], channel=2, frame_start=1); mask.frame_final_duration = total; mask.mute = True
cx, cy, D = job["circle"]
for i, m in enumerate(job["moments"]):
    f0, f1 = m["f"]
    pic = sed.strips.new_image("pic_%02d" % (i + 1), m["png"], channel=3, frame_start=f0); pic.frame_final_duration = f1 - f0
    pic.transform.scale_x = pic.transform.scale_y = 1.0
    pic.transform.keyframe_insert("scale_x", frame=f0); pic.transform.keyframe_insert("scale_y", frame=f0)
    pic.transform.scale_x = pic.transform.scale_y = 1.0 + min(0.07, 0.009 * (f1 - f0) / fps)       # a slow push in, under 1% a second
    pic.transform.keyframe_insert("scale_x", frame=f1); pic.transform.keyframe_insert("scale_y", frame=f1)
    ring = sed.strips.new_image("ring_%02d" % (i + 1), job["ring"], channel=6, frame_start=f0); ring.frame_final_duration = f1 - f0
    ring.blend_type = "ALPHA_OVER"
for a in sc.animation_data.action.fcurves if sc.animation_data and sc.animation_data.action and hasattr(sc.animation_data.action, "fcurves") else []:
    for k in a.keyframe_points: k.interpolation = "LINEAR"
for n, (a_, b_, box) in enumerate(segs):
    me = sed.strips.new_movie("speaker_%02d" % n, job["video"], channel=5, frame_start=1)
    me.frame_final_start = a_; me.frame_final_end = b_
    if box: fh, fx, fy = box["h"], box["x"] + box["w"] / 2, box["y"] + box["h"] * 0.42
    else: fh, fx, fy = 0.30 * H, W / 2, 0.42 * H                    # no face found there: the middle of the picture
    s = max(0.30, min(1.6, 0.56 * D / fh))                          # his face fills a little over half the circle
    me.transform.scale_x = me.transform.scale_y = s
    me.transform.offset_x = (cx - W / 2) - (fx - W / 2) * s
    me.transform.offset_y = -((cy - H / 2) - (fy - H / 2) * s)      # Blender's y points up
    me.blend_type = "ALPHA_OVER"
    md = me.modifiers.new("circle", "MASK"); md.input_mask_type = "STRIP"; md.input_mask_strip = mask
print("BROLL %d picture(s), the speaker's circle in %d stretch(es)" % (len(job["moments"]), len(segs)), flush=True)

r.image_settings.media_type = "IMAGE"; r.image_settings.file_format = "JPEG"
for i, m in enumerate(job["moments"]):
    sc.frame_set((m["f"][0] + m["f"][1]) // 2); r.filepath = os.path.join(work, "check_%02d.jpg" % (i + 1)); bpy.ops.render.render(write_still=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.splitext(job["out"])[0] + ".blend", relative_remap=False)
if job.get("render"):
    r.image_settings.media_type = "VIDEO"; r.image_settings.file_format = "FFMPEG"
    ff = r.ffmpeg
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.gopsize = "MPEG4", "H264", "HIGH", "GOOD", r.fps
    ff.audio_codec, ff.audio_bitrate, ff.audio_channels, ff.audio_mixrate = "AAC", 192, "STEREO", 48000
    r.filepath = job["out"]
    bpy.ops.render.render(animation=True)
    print("BROLL rendered %s" % job["out"], flush=True)
