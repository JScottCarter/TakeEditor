"""Music from start to finish, the way the Take Editor's "Add music" button runs it:
suggestions (music_find.py), then the list for you to approve (music_window.ps1), then, only for what you approved,
the new video (music_apply.py).

    python music_run.py <edit folder> --video <video name without .mp4> [--yes] [--again]

--yes     the captions and track names may go to the AI without asking here (the Take Editor has already asked)
--again   use the suggestions already in the folder: ask no AI, open the list
"""
import argparse, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("edit"); ap.add_argument("--video", required=True); ap.add_argument("--yes", action="store_true"); ap.add_argument("--again", action="store_true")
a = ap.parse_args()
edit = os.path.abspath(a.edit); bdir = os.path.join(edit, "music"); approved = os.path.join(bdir, "approved.json")
run = lambda cmd: subprocess.run(cmd).returncode
if not (a.again and os.path.exists(os.path.join(bdir, "music.json"))):
    if run([sys.executable, "-u", os.path.join(HERE, "music_find.py"), edit, "--video", a.video] + (["--yes"] if a.yes else [])): sys.exit(1)
if not os.path.exists(os.path.join(bdir, "music.json")): sys.exit(0)        # nothing was sent, or the reply is to be pasted
before = os.path.getmtime(approved) if os.path.exists(approved) else 0
print("MUSIC the list is open: tick the music you want, or close it to add none.", flush=True)
run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "music_window.ps1"), edit])
if not os.path.exists(approved) or os.path.getmtime(approved) <= before:
    print("MUSIC nothing was approved, so the video stays as it is.", flush=True); sys.exit(0)
sys.exit(run([sys.executable, "-u", os.path.join(HERE, "music_apply.py"), edit]))
