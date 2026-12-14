"""The Blender half of the music tools.
    blender -b --factory-startup -P music_blender.py -- probe <job.json>     how long each track is -> job["out"]
    blender -b --factory-startup -P music_blender.py -- mix <job.json>       lays the approved music under the video
Blender reads mp3, wav, flac, ogg and m4a itself, so no other program is needed.
Channels: 1 the video, 2 its own sound (untouched), 3 and up the music.
"""
import bpy, json, math, os, sys, wave
import numpy as np

mode, jp = sys.argv[sys.argv.index("--") + 1:][:2]
job = json.load(open(jp, encoding="utf-8"))
sc = bpy.context.scene
sed = sc.sequence_editor_create()

if mode == "probe":
    sc.render.fps = 30; out = {}
    for i, p in enumerate(job["tracks"]):
        try:
            st = sed.strips.new_sound("t%d" % i, p, channel=1 + i % 30, frame_start=1)
            out[p] = round(st.frame_final_duration / 30.0, 1); sed.strips.remove(st)
        except Exception as e: out[p] = None
    json.dump(out, open(job["out"], "w", encoding="utf-8"), indent=1)
    sys.exit(0)

W, H = job["size"]; fps = job["fps"]; r = sc.render
r.resolution_x, r.resolution_y, r.resolution_percentage = W, H, 100
r.fps = int(round(fps)); r.fps_base = r.fps / fps
sc.view_settings.view_transform = "Standard"; r.use_sequencer, r.use_compositing = True, False
F = lambda t: 1 + int(round(t * fps))


def level_db(path, work):
    """how loud a track plays, as Blender plays it: the track alone is written out as sound and measured (the loud
    two thirds of its 0.4 s blocks, so a quiet intro does not pull the figure down)"""
    for s in list(sed.strips): sed.strips.remove(s)
    st = sed.strips.new_sound("probe", path, channel=1, frame_start=1)
    sc.frame_start, sc.frame_end = 1, min(st.frame_final_duration, int(90 * fps))
    wp = os.path.join(work, "_probe.wav")
    bpy.ops.sound.mixdown(filepath=wp, container="WAV", codec="PCM", format="S16")
    w = wave.open(wp); x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768.0
    x = x.reshape(-1, w.getnchannels()).mean(axis=1); fs = w.getframerate(); w.close(); os.remove(wp)
    n = int(0.4 * fs); b = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(axis=1) + 1e-12)
    b = np.sort(b)[len(b) // 3:]
    return 20 * math.log10(float(np.sqrt((b ** 2).mean())) + 1e-9)


levels = {p: level_db(p, job["work"]) for p in sorted(set(c["file"] for c in job["cues"]))}
VOICE = level_db(job["video"], job["work"])          # the video's own sound, measured the same way: "under the voice" is against this
print("MUSIC the voice plays at %.1f dB" % VOICE, flush=True)
for s in list(sed.strips): sed.strips.remove(s)
base = sed.strips.new_movie("video", job["video"], channel=1, frame_start=1)
total = base.frame_final_duration
sc.frame_start, sc.frame_end = 1, total
sed.strips.new_sound("sound", job["video"], channel=2, frame_start=1)
for i, c in enumerate(job["cues"]):
    f0, f1 = max(1, F(c["t0"])), min(total + 1, F(c["t1"]))
    st = sed.strips.new_sound("music_%02d" % (i + 1), c["file"], channel=3 + i % 20, frame_start=f0)
    if st.frame_final_end > f1: st.frame_final_end = f1
    f1 = st.frame_final_end                                           # a track shorter than its place simply ends
    vol = 10 ** ((VOICE - c["db_under_voice"] - levels[c["file"]]) / 20)
    fi, fo = max(1, int(c.get("fade_in", 1.0) * fps)), max(1, int(c.get("fade_out", 2.0) * fps))
    fi = min(fi, (f1 - f0) // 3 or 1); fo = min(fo, (f1 - f0) // 3 or 1)
    for fr, v in ((f0, 0.0), (f0 + fi, vol), (f1 - fo, vol), (f1, 0.0)):
        st.volume = v; st.keyframe_insert("volume", frame=fr)
    print("MUSIC %s  %.1f to %.1f s, %g dB under the voice (the track plays at %.1f dB, turned by %+.1f dB)" % (
        os.path.basename(c["file"]), c["t0"], (f1 - 1) / fps, c["db_under_voice"], levels[c["file"]], 20 * math.log10(vol + 1e-9)), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.splitext(job["out"])[0] + ".blend", relative_remap=False)
wp = os.path.join(job["work"], "mix_check.wav")                       # the finished sound, for a look at its level
bpy.ops.sound.mixdown(filepath=wp, container="WAV", codec="PCM", format="S16")
if job.get("render"):
    r.image_settings.media_type = "VIDEO"; r.image_settings.file_format = "FFMPEG"
    ff = r.ffmpeg
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.gopsize = "MPEG4", "H264", "HIGH", "GOOD", r.fps
    ff.audio_codec, ff.audio_bitrate, ff.audio_channels, ff.audio_mixrate = "AAC", 192, "STEREO", 48000
    r.filepath = job["out"]
    bpy.ops.render.render(animation=True)
    print("MUSIC rendered %s" % job["out"], flush=True)
