"""Hand an edit to another video editor: the cut as a timeline that DaVinci Resolve, Premiere, Final Cut 7-style
importers, Kdenlive and others open, with every shot, cut and pickup in place.

    python export_timeline.py <edit folder> [--take <take name>] [--shape 16x9] [--raw]

Reads what edit_take.py wrote for the shape (<edit>\\_build\\<take>_<shape>_segs.json) and writes <edit>\\handoff\\:
  <take>_<shape>.xml    Final Cut Pro 7 XML: Resolve (File > Import > Timeline), Premiere (File > Import). Carries each
                        shot's punch-in (scale and position) as Basic Motion.
  <take>_<shape>.otio   OpenTimelineIO: Resolve 18 and later, Kdenlive (with its OTIO add-on). Cuts only.
  <take>_<shape>.edl    CMX 3600 edit decision list: every editor reads it. Cuts only, one video track.
  <take>_<shape>.srt    the captions, in the timeline's time
  <take>_voice_mastered.wav, <take>_voice_raw.wav   the sound: finished, and as recorded but cut to the edit
  READ ME.txt           what to do with them
The picture clips point at the graded files (the look applied) when they exist; --raw points at the camera files
instead, for grading in the other editor. Nothing is copied but the sound and the captions: keep the files where
they are. The sound is one finished track laid under the whole cut, so sync does not depend on the importer.
Pure Python, nothing to install.
"""
import argparse, glob, json, os, shutil, sys
from xml.sax.saxutils import escape

ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--take"); ap.add_argument("--shape", default="16x9")
ap.add_argument("--raw", action="store_true", help="point at the camera files, not the graded ones")
a = ap.parse_args()
edit = os.path.abspath(a.edit)
cands = glob.glob(os.path.join(edit, "_build", (a.take or "*") + "_" + a.shape + "_segs.json"))
if not os.path.isdir(edit): sys.exit("EXPORT there is no folder %s. Give the edit folder (the one that holds the finished videos)." % edit)
if not cands:
    sys.exit("EXPORT there is no finished %s edit in %s%s. Make the video first (Edit Take.bat, or make_edit.py <take>), then export."
             % (a.shape, edit, " for the take " + a.take if a.take else ""))
if len(cands) > 1:
    sys.exit("EXPORT this folder holds the edits of %d takes: %s. Say which one: add --take <take name>."
             % (len(cands), ", ".join(sorted(os.path.basename(c)[:-len("_" + a.shape + "_segs.json")] for c in cands))))
J = json.load(open(cands[0], encoding="utf-8"))
name = os.path.basename(cands[0])[:-len("_segs.json")]
if "parts" not in J: sys.exit("EXPORT this edit was built before the hand-off was added: build it again (make_edit.py), then export")
fps, (OW, OH), parts = int(J["fps"]), J["frame"], J["parts"]
total = sum(p["n"] for p in parts)
out = os.path.join(edit, "handoff"); os.makedirs(out, exist_ok=True)
src_of = lambda p: p["src"] if (a.raw or not p.get("graded")) else p["graded"]
url = lambda path: "file://localhost/" + escape(os.path.abspath(path).replace("\\", "/").replace(" ", "%20"))
label = lambda p: "%s %s" % ({"take": "main", "cam2": "camera 2", "pick": "pickup"}[p["kind"]], p["size"] or "")

# ---- sound and captions
voice = {}
for key, path in (("mastered", J.get("voice")), ("raw", J.get("voice_raw"))):
    if path and os.path.exists(path):
        voice[key] = os.path.join(out, "%s_voice_%s.wav" % (name, key)); shutil.copy2(path, voice[key])
srt = os.path.join(edit, name + ".srt")
if not os.path.exists(srt): srt = os.path.join(edit, name.replace("_9x16", "_16x9") + ".srt")
if os.path.exists(srt): shutil.copy2(srt, os.path.join(out, name + ".srt"))

# ---- Final Cut Pro 7 XML
def rate(): return "<rate><timebase>%d</timebase><ntsc>FALSE</ntsc></rate>" % fps


def param(pid, pname, body): return "<parameter><parameterid>%s</parameterid><name>%s</name>%s</parameter>" % (pid, pname, body)


seen, items = {}, []
for n, p in enumerate(parts):
    path = src_of(p); fid = seen.get(path)
    if fid is None:
        fid = seen[path] = "file-%d" % (len(seen) + 1)
        fdef = ('<file id="%s"><name>%s</name><pathurl>%s</pathurl>%s<duration>%d</duration><media><video><samplecharacteristics>'
                '<width>%d</width><height>%d</height></samplecharacteristics></video></media></file>') % (
                    fid, escape(os.path.basename(path)), url(path), rate(), p["frames"], p["W"], p["H"])
    else: fdef = '<file id="%s"/>' % fid
    # the punch-in: scale in percent of the source's own pixels, centre as a share of the frame from its middle (right and down positive)
    off_x, off_down = -(p["cx"] - p["W"] / 2.0) * p["scale"], (p["cy"] - p["H"] / 2.0) * p["scale"] * -1.0
    motion = ("<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype>"
              "<mediatype>video</mediatype>%s%s</effect></filter>") % (
                  param("scale", "Scale", "<value>%.2f</value>" % (p["scale"] * 100)),
                  param("center", "Center", "<value><horiz>%.5f</horiz><vert>%.5f</vert></value>" % (off_x / OW, off_down / OH)))
    items.append(('<clipitem id="clip-%d"><name>%s</name><duration>%d</duration>%s<start>%d</start><end>%d</end><in>%d</in><out>%d</out>%s%s</clipitem>') % (
        n + 1, escape("%03d %s" % (n + 1, label(p))), p["frames"], rate(), p["rec"], p["rec"] + p["n"], p["in"], p["in"] + p["n"], fdef, motion))
audio = ""
if "mastered" in voice:
    audio = ('<audio><track><clipitem id="voice"><name>voice (mastered)</name><duration>%d</duration>%s<start>0</start><end>%d</end><in>0</in><out>%d</out>'
             '<file id="file-voice"><name>%s</name><pathurl>%s</pathurl>%s<duration>%d</duration><media><audio><samplecharacteristics><samplerate>48000</samplerate>'
             '<depth>16</depth></samplecharacteristics><channelcount>1</channelcount></audio></media></file><sourcetrack><mediatype>audio</mediatype>'
             '<trackindex>1</trackindex></sourcetrack></clipitem></track></audio>') % (
                 total, rate(), total, total, escape(os.path.basename(voice["mastered"])), url(voice["mastered"]), rate(), total)
xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5"><sequence id="seq-1"><name>%s</name><duration>%d</duration>%s'
       '<media><video><format><samplecharacteristics>%s<width>%d</width><height>%d</height><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>'
       '<track>%s</track></video>%s</media></sequence></xmeml>\n') % (escape(name), total, rate(), rate(), OW, OH, "".join(items), audio)
open(os.path.join(out, name + ".xml"), "w", encoding="utf-8").write(xml)

# ---- OpenTimelineIO (its JSON written directly)
rt = lambda v: {"OTIO_SCHEMA": "RationalTime.1", "rate": float(fps), "value": float(v)}
tr = lambda s, d: {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(s), "duration": rt(d)}
clip = lambda nm, path, s, d, avail: {"OTIO_SCHEMA": "Clip.1", "name": nm, "source_range": tr(s, d), "effects": [], "markers": [], "metadata": {},
                                      "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "target_url": url(path), "available_range": tr(0, avail), "metadata": {}}}
track = lambda nm, kind, children: {"OTIO_SCHEMA": "Track.1", "name": nm, "kind": kind, "children": children, "effects": [], "markers": [], "metadata": {}, "source_range": None}
tracks = [track("V1", "Video", [clip("%03d %s" % (n + 1, label(p)), src_of(p), p["in"], p["n"], p["frames"]) for n, p in enumerate(parts)])]
if "mastered" in voice: tracks.append(track("A1", "Audio", [clip("voice (mastered)", voice["mastered"], 0, total, total)]))
otio = {"OTIO_SCHEMA": "Timeline.1", "name": name, "global_start_time": rt(0), "metadata": {},
        "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "children": tracks, "effects": [], "markers": [], "metadata": {}, "source_range": None}}
json.dump(otio, open(os.path.join(out, name + ".otio"), "w", encoding="utf-8"), indent=1)

# ---- CMX 3600 EDL
tc = lambda f: "%02d:%02d:%02d:%02d" % (f // (fps * 3600), f // (fps * 60) % 60, f // fps % 60, f % fps)
lines = ["TITLE: " + name, "FCM: NON-DROP FRAME", ""]
for n, p in enumerate(parts):
    lines += ["%03d  AX       V     C        %s %s %s %s" % (n + 1, tc(p["in"]), tc(p["in"] + p["n"]), tc(p["rec"]), tc(p["rec"] + p["n"])),
              "* FROM CLIP NAME: " + os.path.basename(src_of(p)), "* SHOT: " + label(p), ""]
open(os.path.join(out, name + ".edl"), "w", encoding="utf-8").write("\n".join(lines))

open(os.path.join(out, "READ ME.txt"), "w", encoding="utf-8").write("""HAND-OFF of %s (%d shots, %d:%04.1f, %d frames a second, %dx%d)

DaVinci Resolve (free or Studio): File > Import > Timeline > pick the .xml (keeps each shot's punch-in) or the .otio.
  In Project Settings > Image Scaling set "Mismatched resolution files" to "Center crop with no resizing", or the
  punch-ins and the second camera come in at the wrong size.
Premiere Pro: File > Import > the .xml.
Kdenlive: File > OpenTimelineIO Import > the .otio (needs Kdenlive's OTIO add-on). Shotcut: the .edl has the cuts.
Anything else: the .edl is the plainest form, cuts only.

Picture clips point at %s. They are not copied: leave them where they are.
Sound: %s_voice_mastered.wav is the finished voice (cut, cleaned, -14 LUFS), already under the whole timeline.
  %s_voice_raw.wav is the same cut before any processing, if you would rather treat the sound yourself.
  To bring a sound file you fixed elsewhere back into this editor: make_edit.py <take> --voice <your.wav>
  (same length as the mastered one).
Captions: the .srt is in the timeline's time; import it as subtitles.

The scale and position of each shot were written the way Premiere and Resolve read them; check the first few shots
after importing, since importers differ.
""" % (name, len(parts), total / fps // 60, total / fps % 60, fps, OW, OH, "the camera files as recorded" if a.raw else "the graded files (the look already applied)", name, name))
print("EXPORT %d shots, %.1f s -> %s" % (len(parts), total / float(fps), out))
