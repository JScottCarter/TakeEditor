# Take Editor

Turns a talking-head recording into a finished video on your own PC: cut, framed, graded, mastered and captioned,
then checked. An optional AI review reads the result like a team of editors and the editor carries out their notes.

Windows 10 and 11. Free for your own use (see [License](#license)).

## What it does

Give it one recording of someone talking to a camera. It:

1. **Evaluates the recording first.** Face brightness, colour, sharpness, lip sync, sound level and room noise are
   measured before anything is changed, so the edit is judged against what it was given.
2. **Cuts it.** Trims the start and end, removes restarts where a line was begun again, and tightens long pauses to
   natural lengths. A cut never lands inside a word.
3. **Frames it.** Follows the face and changes between wide, medium and close shots at sentence ends, so cuts are
   hidden by a change of framing. A second camera is synced and used when there is one.
4. **Grades it.** Applies a look (Lightroom-style sliders) or one of five styles fitted to the take: the colour is
   balanced and the exposure set from the face. Optional background blur from a depth map.
5. **Masters the sound.** Level to -14 LUFS, a limiter, optional noise clean-up.
6. **Captions it.** Word-timed captions from your script or from speech recognition, burned in for the tall video
   and written as an `.srt` beside the wide one.
7. **Checks it.** A report of passes, warnings and faults (framing, brightness, lip sync, dead air, caption timing,
   loudness) and a contact sheet with every shot and every cut.

Output: a wide 16:9 video, a tall 9:16 video, captions, the report, and an editable Blender project. The cut can
also be exported as a timeline for Resolve, Premiere, Final Cut, Kdenlive or Shotcut.

## The review loop

The check measures. It cannot judge. For that the editor can ask an AI you already use:

- **Reviewers decide, the PC obeys.** Six reviewers (copy editor, mastering engineer, picture editor, colorist, showrunner, quality gate) each get
  the measurements, the captions and small still frames, in separate sessions. Each returns findings with an order
  from a fixed list: trim this pause, make this shot closer, move this cut, break this caption here.
- **The editor carries the orders out** and rebuilds into a new folder. A round is kept only if the check is
  strictly better afterwards.
- **Your words are yours.** Anything that would cut or change spoken words waits for your yes.
- **Nothing is sent without a yes.** A box shows what would be sent before any review. Captions, measurements and
  small stills go; no video or sound file does.
- **No key is handled.** The review runs through the Claude Code program you are signed in to. The editor never
  asks for, stores or prints an API key. A paste-it-yourself route works with any other AI.

- **The showrunner settles it.** Where two reviewers order different things for one place, the showrunner's order
  is the one carried out, and it can stop another reviewer's order. The quality gate then checks everything, last
  and on its own; it does not give the deciding order.

A review of a two-minute video has cost about 30 cents. With the review off, the editor uses no AI at all:
everything in "What it does" runs locally.

## Install

You need Python 3.11 to 3.13, Blender 5.2 LTS and about 8 GB of disk. An NVIDIA card is recommended.

```powershell
git clone https://github.com/JScottCarter/TakeEditor.git
cd TakeEditor
powershell -ExecutionPolicy Bypass -File setup.ps1 -Blender "C:\Path\To\blender.exe"
```

Then double-click **Take Editor.bat**. Full steps, what the setup script changes, and troubleshooting are in
[INSTALL.md](INSTALL.md).

## Pictures over the talk (b-roll)

**Add pictures (b-roll)** reads the captions, has the AI name the moments where a picture would tell more than a
face, and searches Wikimedia Commons, the Library of Congress and NASA for public-domain pictures. You get a list
of images to choose from. Nothing is downloaded or added until you approve; then the picture fills the frame and
you carry on in a circle in the corner, in a new video beside the original, with a credits file.

## Music under the talk

**Add music** has the AI, as a re-recording mixer, suggest where music would help, choosing only from your own
music folder. Every track there needs a small note with its source and licence; a track without one is refused.
You play and tick what you want, and the music is laid under your voice in a new video, with a credits file.
The editor downloads no music.

## Use

1. Double-click **Take Editor.bat**.
2. Pick a take, or **Choose a file...** for any video.
3. Choose what to do:
   - **Make the video**
   - **Review the video (AI) for issues**
   - **Fix it on this PC with the AI's suggestions**
   - **Make it, fix it, then review it**
4. Tick Wide, Tall or both, pick a look, and press the button.

Allow about three minutes for each minute of recording. When it finishes the window offers Watch, Open its folder,
What the check found, and What the review found.

Everything the window does can also be run from the command line. The full manual, with every option, is
[READ ME.txt](READ%20ME.txt).

## How it is built

| Part | Written in | Why |
|---|---|---|
| The window | C#, compiled in memory at start | a Windows window with no .exe to install or sign |
| Planning, checking, review | Python | speech, depth and audio libraries live there |
| Rendering and grading | Blender, driven by Python | the look, the depth blur and the final encode |

The edit is data: one `<take>_edit.json` holds the shots, cuts, captions and gains, and each step only reads it. Speech
recognition (Whisper), the word-for-word second hearing (wav2vec2) and depth (Depth Anything V2) run on your PC.

## Limits

- **Windows only.** It uses Windows' face detector and compiler.
- **English only**, for now. Both speech models are English models.
- **One person, talking to the camera.** It is not a general video editor.
- **It cannot hear.** The check measures level and timing. Listen once before you publish.
- **It cannot fix the recording.** A head cut off by the camera, or a dark room, is reported as a fact about the
  recording, not repaired.

## Works with the Teleprompter

The editor began as part of the [Teleprompter](https://github.com/JScottCarter/Teleprompter), which records the
takes, checks the cameras and sound before you start, and opens this editor on the take you just made. Each works
without the other.

## License

[Commons Clause + MIT](LICENSE). You may use, change and share it freely. You may not sell it, or sell a product or
service whose value comes mainly from it. The videos you make with it are yours.

The bundled Geist font is under the SIL Open Font License ([fonts/Geist-OFL-LICENSE.txt](fonts/Geist-OFL-LICENSE.txt)).
