"""Runs one of the editor's programs with the files that were dragged onto a .bat, whatever is in their names.

    python drop_args.py <program.py> [its fixed options ...]

Why: Windows hands a dragged path to the .bat without quotes when it has no space in it. A path with an & in it
(Tom&Jerry\\takes\\take_01.mp4) is then cut at the & before the .bat ever sees it, and the edit went to the wrong
place (found Dec 7). The .bat cannot mend that from %*, but the whole command line as Windows wrote it is still in
%CMDCMDLINE%. The .bat puts that in TE_DROP and this reads the dragged paths out of it: everything after the .bat's
own name, quoted pieces kept whole, unquoted pieces split at spaces only.
"""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) < 2: sys.exit("drop_args.py is run by the .bat files, not by hand.")
line = os.environ.get("TE_DROP", "")
bat = os.environ.get("TE_BAT", "")
i = line.lower().find(bat.lower() + '"') if bat else -1
if i < 0: sys.exit("I could not read what was dragged onto this file. Drag the take onto it again.")
rest = line[i + len(bat) + 1:].strip()
if rest.endswith('"') and rest.count('"') % 2 == 1: rest = rest[:-1]        # the quote that closes cmd /c "..."
args = [p.strip('"') for p in re.findall(r'"[^"]*"|[^\s"]+', rest)]
if not args: sys.exit("Nothing was dragged onto this file.")
sys.exit(subprocess.call([sys.executable, os.path.join(HERE, sys.argv[1])] + sys.argv[2:] + args))
