# roomscan: full project prompt

Paste everything below the line into a new Claude session to give it the
complete picture of this app. It is written to stand alone.

Last updated 2026-12-26 on branch `claude/bold-dirac-x84fso` of
`roadkiil/DD-GAME`, after the shared scan library (section 14) was added.

---

You are picking up **roomscan**, a room scanner built for Frank. Read this
whole brief before touching anything. Where it says something is unverified,
treat it as unknown, not as probably fine.

## 1. What it is and why it exists

Frank wants to turn real rooms, and eventually his whole house, into 3D
scans he can walk through on a phone and open in Blender. The phone is only
the camera. All processing runs on his PC.

roomscan is **Stage 0** of that: no phone app and no depth sensor, just an
ordinary walkthrough video. It exists to answer one question cheaply before
anything bigger is built: *can video alone, processed on a PC, give a room
scan accurate enough to trust, and how accurate is it?* The answer decides
whether a custom Android capture app is worth building.

The one promise the app makes: **error is reported, never hidden.** A check
that could not be made is listed as "not checked" with the reason. A scan
with unknown scale says so loudly. Every design decision below follows from
that.

## 2. Where it lives

- Repository `roadkiil/DD-GAME`, branch `claude/bold-dirac-x84fso`. The
  repository name does not fit; it was the only one available.
- The app is the Python package in `scanner/`.
- Design: `docs/superpowers/specs/2026-12-24-room-scanner-stage0-design.md`
- Build plan: `docs/superpowers/plans/2026-12-24-room-scanner-stage0.md`
- Scan library design: `docs/superpowers/specs/2026-12-26-scan-library-design.md`
- Scan library build plan: `docs/superpowers/plans/2026-12-26-scan-library.md`
- User guide: `scanner/README.md`

```
scanner/
  pyproject.toml         package "roomscan" 0.1.0, Python >= 3.10
  README.md
  src/roomscan/
    geometry.py          similarity fit (Umeyama), rotation to Z-up
    ply.py               write and read binary coloured PLY
    synth.py             synthetic room renderer (test tool only)
    frames.py            video -> sharp, well-spaced frames
    sfm.py               COLMAP camera solve, the Solve data class
    markers.py           find and locate printed markers; printable pages
    scale.py             tape distances -> scale and accuracy checks
    drift.py             open-versus-closed solve comparison
    coverage.py          not filmed versus filmed-but-few-points
    report.py            report.json and report.txt
    viewer.py            self-contained WebGL viewer page
    pipeline.py          runs the stages in order
    photos.py            a folder of photos as the source, instead of a video
    inbox.py             what is waiting in a library's inbox, and whether it is ready
    pack.py              pack.json, AI-BRIEFING.md and the thumbnail for a package
    index_page.py        the library page, built from the pack.json files
    library.py           one pass over the inbox; the watch loop
    cli.py               argument parsing and exit codes
  tests/                 224 tests (198 fast, 26 slow)
```

Dependencies: `numpy`, `opencv-python-headless >= 4.8`, `pycolmap >= 4.0`.
Test-only: `pytest`. Tested with pycolmap 4.2.1, OpenCV 5.1.0, numpy 2.5.5
on Python 3.13, Linux, 4 CPU cores. No GPU, no ffmpeg binary, and no network
at run time are needed.

## 3. How Frank uses it

1. `roomscan markers --out markers` writes three A4 pages
   (`marker_0.png` to `marker_2.png`, 300 dpi, each a 16 cm ArUco code from
   OpenCV's `DICT_4X4_50`, ids 0, 1, 2).
2. He prints them at 100%, measures one black edge with a ruler, tapes all
   three flat around the room, and tape-measures the three centre-to-centre
   distances.
3. He films a slow loop with the phone's main camera, ending on the view he
   started on.
4. He copies the video to the PC and runs:

```
roomscan scan VIDEO --out DIR --dist 0-1=CM --dist 0-2=CM --dist 1-2=CM --edge CM
```

| Option | Default | Meaning |
|---|---|---|
| `--dist A-B=CM` | none | Tape distance between marker centres. Repeatable. |
| `--edge CM` | none | Ruler-measured marker edge. |
| `--fps` | 3 | Frames taken per second of video. |
| `--max-frames` | 400 | Most frames to use. |
| `--max-side` | 1600 | Frames are shrunk to this long side. |
| `--focal-factor` | 0.8 | Lens guess: focal length divided by frame long side. |
| `--skip-drift` | off | Skip the second solve; drift is then not measured. |

Exit codes: `0` success (including scale unknown), `2` bad input or unusable
video, `3` could not reconstruct. Errors are one line starting `error:`.
All `--dist` values are checked before any slow work starts.

## 4. What it writes

| File | Contents |
|---|---|
| `room.ply` | Coloured point cloud, binary little-endian, float `x y z`, uchar `red green blue`. |
| `viewer.html` | One self-contained page: hand-written WebGL, no external scripts, data embedded as base64. Drag orbits, pinch or wheel zooms. Shows the camera path, the start, and labelled markers. Subsamples above 300,000 points and says so. |
| `report.txt` | The accuracy report in plain language. |
| `report.json` | The same numbers for programs. |
| `colmap/images/`, `colmap/sparse/0/` | The frames and the closed camera solve in COLMAP's own format, for a later splat trainer. |

**Output frame:** Z is up (from the average of how the cameras were held).
+X is the horizontal direction the first frame looks. The origin is the
middle of the camera path. Units are centimetres when scale is known,
otherwise arbitrary and labelled so.

A rerun into the same folder replaces these files and leaves anything else
there alone. On exit code 3 the folder holds only the two report files.

## 5. The pipeline, stage by stage

**1. Frames (`frames.py`).** The video is cut into windows of `1/fps`
seconds. The sharpest frame in each window is kept (variance of the
Laplacian). If that exceeds `max_frames`, neighbouring windows are merged.
Frames below 0.3 times the median sharpness are dropped and counted. Frames
are shrunk to `max_side` keeping aspect, saved as JPEG quality 95. Fewer
than 10 usable frames is an error.

**2. Closed solve (`sfm.py`).** COLMAP through pycolmap, CPU only. SIFT
features (2,000 per frame under 800 px long side, else 4,000). One shared
camera, model `SIMPLE_RADIAL`. Frames are matched to their next 8 neighbours
plus the frames 16 and 32 ahead, and every frame in the first 10 is matched
to every frame in the last 10 so a loop can close. Incremental mapping with
`ba_global_frames_ratio` and `ba_global_points_ratio` 1.4, local bundle
adjustment 15 iterations, global 20, at most 2 refinements. Random seed
fixed at 0. The largest model is used; no model, or fewer than 5 placed
frames, is a failure. The solve also counts **loop links**: 3D points
tracked in both the first and last 10 frames.

**3. Markers (`markers.py`).** Each placed frame is searched for the
markers. A marker id appearing twice in one frame is ignored for that
frame. Each marker needs at least 3 frames. Its position is found by
consensus: fit from two frames at a time (up to 300 pairs), count the frames
that agree within `max(3 px, 0.4% of the frame's long side)`, keep the best,
refit on the agreeing frames. Frames that disagree are ignored and counted.
The fit error in pixels is reported per marker.

**4. Scale (`scale.py`).** The longest tape distance whose two markers were
both located sets the scale. Every other usable tape distance is an
independent check: measured against computed, in cm and percent. Marker
edges are a secondary, noisy check. Status is `ok` (at least one independent
check), `no_independent_check` (exactly one usable distance), or `unknown`.
Scale is never guessed.

**5. Open solve and drift (`drift.py`).** The solve is run again with only
near-in-time matching, so the loop cannot close. The two solves are lined
up over the first third of the frames they share, using camera positions
and orientations. Drift is how far apart they put the last shared frame. It
is reported as "not measured", with the reason, when the open solve failed
or was skipped, when fewer than 9 frames are shared, or when the loop never
closed (fewer than 20 loop links). The **end-to-start offset** is reported
separately: it measures how closely Frank returned to his starting spot,
not the scan's accuracy.

**6. Coverage (`coverage.py`).** Directions from the middle of the camera
path are cut into 288 patches (24 around by 12 up, 15 degrees each). Each
patch gets an estimated surface point. A patch is **filmed** if that point
falls inside at least 3 frames or the patch already holds 5 points. Other
patches are **not filmed**. Filmed patches with under a tenth of the typical
point density are **filmed but few points**. The two lists are never merged:
one is fixed by filming, the other is not. Patches are described in plain
language ("behind the starting view, at eye level") and grouped.

**7. Outputs (`pipeline.py`, `report.py`, `viewer.py`).**

## 6. The report

Marks and thresholds, all labelled provisional and set for a visual tour:

| Check | Mark |
|---|---|
| Frames placed | at least 90% PASS, below WARN |
| Single model | one piece PASS, more WARN |
| Scale check per tape distance | within 1% PASS, within 3% MARGINAL, beyond WARN |
| Marker edges, drift, end-to-start offset, reprojection error | reported, no pass mark |

`report.txt` has a header, the overall mark count, a `SCALE UNKNOWN` line
when it applies, the checks, per-marker quality, the two coverage lists, and
a "Not checked" section. `report.json` carries `status`, `failure`, `units`,
`inputs`, `versions`, `frames`, `reprojection_error_px`, `models_found`,
`points`, `scale`, `drift`, `coverage`, `transform` (COLMAP frame to output
frame), `checks`, `thresholds_provisional` and `seconds`. Drift fields
ending `_cm` are null when scale is unknown.

## 7. How it is tested

`synth.py` renders a walkthrough of a fake room with known truth: a
400 x 300 x 250 cm box with textured walls, an 80 cm blank strip on one
wall, three 18 cm markers at known positions, and a camera walking an
ellipse at 150 cm height. A 360 degree sweep closes the loop exactly. A 250
degree sweep leaves an 82.3 cm gap and one wall never filmed.

Run from `scanner/`: `pytest -m "not slow"` (seconds) or `pytest` (about 5
minutes cold, 2 to 3 minutes with the cache in `.test-cache/`). Two tests open a
page in a real headless browser at phone size: the viewer and the library
page.

Measured on the synthetic room, 60 frames at 640x480, about 52 seconds:

- All 60 frames placed in one model, about 20,700 points.
- Tape-distance checks: +0.09% and -0.08%.
- Marker edges: within 1.1%.
- Drift 0.6 cm over a 4.3 m walk; end-to-start offset 0.0 cm.
- On the open sweep: offset 82.3 cm against a true 82.3 cm, drift correctly
  reported as not measured.

These are results for a clean, well-textured fake room. They are a ceiling,
not a forecast.

## 8. Things learned the hard way

- **COLMAP's default lens guess is wrong for phones.** At its default of 1.2
  the synthetic room failed or fragmented 3 runs out of 3. At 0.8 it solved
  cleanly 3 out of 3. The fake camera's true value is 0.73, so 0.8 is
  plausible for a phone main camera but tuned on one scene.
- **A frame filled by a bare wall breaks tracking.**
- **Marker edges are a poor scale reference**: 1 to 1.5% off, against 0.1%
  for the long tape distances.
- **A closed solve hides drift**, and comparing two solves is meaningless
  if the loop never closed. An independent review caught the app reporting
  "drift 0.0 cm" in that case; it now reports "not measured".
- **One false marker detection** moved a marker by over a metre before
  consensus fitting was added.

## 9. Not verified

- Real phone footage of any kind.
- Windows and macOS.
- Opening `room.ply` in Blender (needs import scale 0.01).
- Run time on a real two-minute video. One reviewer measurement at
  1600x1200: about 0.5 s per frame to extract features and 0.05 s per frame
  pair to match, before mapping.
- Touch handling in the viewer on a real phone.
- Rooms that are not roughly convex.
- The scan library on any real cloud drive, and opening its page from a
  drive's phone app or website.
- Scans of objects (see section 14).

## 10. Known small issues, deliberately left

- Dependencies have no upper version limit.
- `--max-frames` is not honoured when `--fps` exceeds the video's own frame
  rate; windowing assumes a constant frame rate.
- `--out` naming an existing file, and `--fps inf`, give a traceback.
- `report.txt` is written in the system's text encoding.
- The open solve repeats feature extraction and matching.
- No test would notice a flipped or mirrored scan (checked by hand once).
- `colmap/` holds distorted frames with a `SIMPLE_RADIAL` camera; some splat
  trainers need them undistorted to `PINHOLE` first.
- The marker PNGs carry no print-size tag.

## 11. What comes next

1. **First real room.** Frank scans one room and sends `report.txt`. This is
   the evidence Stage 0 was built to produce. No pass threshold is set in
   advance.
2. **Benchmark.** A commercial scanner app in the same space was expected
   on Google Play around 27 to 28 December 2026 (Frank's information, not
   checked). Scan the same room with the same markers and compare the same
   three distances by hand in Blender.
3. **Part B, splat training.** A `splat` command that trains a Gaussian
   splat from the `colmap/` folder for a photo-real walkthrough. Needs a
   GPU, so it runs on Frank's PC. Trainer: `gsplat` on an NVIDIA card,
   something that runs without CUDA otherwise.
4. **Later stages, only if the evidence supports them:** an Android app
   recording video with ARCore depth and pose and a live preview; extra
   lenses with learned depth; a USB live link into Frank's house tour.

5. **Object mode.** Frank wants to scan "anything", a car or a chair as well
   as a room. Today an object scan is only labelled. A real object mode needs
   its own coverage check (directions around the object, not out from the
   camera path) and probably background masking. This is the next job after
   the first real scans come through the library.
6. **The model-building step.** The library produces packages for an AI to
   build on. Nothing here does the building yet.

## 12. Open questions for Frank

- His PC's operating system and graphics card (decides Part B).
- Whether scans are for looking (a tour) or measuring (fitting furniture).
  That changes the thresholds only.
- What the "house tour shell" is and what file format it loads.
- What the next real thing to scan is: a room, a car, an object.
- Which cloud drive the shared folder will live in.
- What "filedex" is. Frank named it once as a place scans should go; it is
  not a tool this project can see.

## 13. Rules for changing this code

- Write a failing test first, watch it fail, then make it pass.
- Prove new behaviour on the synthetic room, where the truth is known.
- Never let a number into the report that could be wrong without the report
  saying so. When in doubt, report "not measured" with the reason.
- Never guess scale.
- Say plainly what was and was not verified.

## 14. The shared scan library

Frank's stated aim: he and a friend both scan, everything goes to one place,
and he can see there that a scan was received. The scan is then "a map for
an AI to further build upon".

**How it works.** A folder in any cloud drive, shared between the people
scanning and synced to the one PC that does the processing:

```
FOLDER/index.html           the page listing everything
FOLDER/inbox/               drop a video or a folder of photos here
FOLDER/library/<package>/   one folder per scan
FOLDER/library/.inbox-state.json   sizes and first-seen times, for the waiting rule
```

`roomscan library FOLDER` does one pass; `--watch` repeats it every 30
seconds (`--every`), until Ctrl-C. `--quiet-seconds` (default 60) is how
long footage must sit unchanged before it is scanned.

One pass (`library.run_pass`):

1. Creates `inbox/` and `library/`. Clears `*.partial` staging folders left
   by an interrupted pass, except a finished one still waiting for its final
   name. A staging folder that somehow holds footage is never deleted.
2. Lists the inbox (`inbox.list_items`), and lists it again before every
   item, so footage that arrives during a long scan reaches the page, and an
   item that changed while waiting its turn is not scanned. Names starting
   with `.`, and `desktop.ini` and `Thumbs.db`, are skipped. A video is
   `.mp4 .mov .m4v .avi .mkv .webm`; a folder is photos; a `.txt` with the
   same name is the item's notes.
3. A video is ready when it was last modified at least 60 seconds ago and
   its size has not changed since the previous look. A folder needs 5 times
   as long (300 seconds) and at least 10 JPEG or PNG photos. A timestamp in
   the future (a wrong clock) is ignored and the item is judged by size and
   first-seen time instead.
4. Held in the inbox, never filed, each shown on the page with its reason:
   a folder with fewer than 10 photos, a loose photo, a notes file with no
   footage, a part-downloaded file (`.tmp .part .crdownload .partial`), and
   anything that cannot be read.
5. Filing a ready item is done in recorded steps, so a step that fails is
   retried on the next pass without scanning again:
   a. the scan is built in `library/<name>.partial/` while the footage stays
      in the inbox; the page is rebuilt first and says "being scanned now";
   b. `pack.json`, the briefing and the thumbnail are written, and the state
      file records `filing: <name>` for the item;
   c. the folder is renamed to `<date first seen>_<who>_<what>` (lower case,
      `-2`, `-3` when taken), with 5 tries;
   d. the footage, then its notes, are moved into the package's `source/`
      by a plain rename, never a copy, never onto an existing file.
   If c or d fails (a file held open, as Windows sync tools do), the item
   stays in the inbox with the reason on the page.
6. Any failure still makes a package: an unusable video, a scan that could
   not reconstruct, a file that is not footage ("not a video or a folder of
   photos"), or an unexpected error ("unexpected error: Type: message").
   A failed item is never retried on its own. To retry, move the footage
   from `source/` back to the inbox.
7. The state file counts scans started per item. Footage that has been
   started twice without finishing (the program was killed mid-scan) is
   filed as failed on the next pass, so it cannot block the queue.

**Names and notes.** `Who - what.mp4` sets who and what; otherwise who is
"unknown". The notes file takes `who =`, `what =`, `kind = room|object`,
`dist A-B = CM` (repeatable) and `edge = CM`. Bad lines are skipped and
recorded in the package as problems.

**Photos** (`photos.py`): JPEG and PNG only, at least 10, all the same size
and orientation, taken in name order. Up to 80 photos every pair is matched;
above that, neighbours in name order. Drift is reported as "not measured:
photos have no walk to compare". HEIC is not read, and the failure says so.

**A package** adds to the scan's own outputs: `pack.json` (version 1: who,
what, kind, source, received, scanned, status, failure, units, marks,
frames placed and total, points, scale status, notes problems, file list),
`AI-BRIEFING.md` (trust, files, axes and units, checks, not filmed, filmed
but few points, not checked, notes problems), `thumb.jpg` (the middle frame,
320 px) and `source/`. The briefing copies every mark from the report and
never judges a scan itself. It says SCALE UNKNOWN in capitals when there is
no usable tape distance, and warns that the coverage lists assume a room
when the scan was sent as an object.

**The page** (`index_page.py`) is one self-contained HTML file with no
script and no outside resources, built only from the `pack.json` files and
the inbox listing. Waiting items first, then scans newest first. A package
whose `pack.json` is missing or broken is listed as UNREADABLE, not hidden.
Every name is escaped.

**Checked by running it:** the README's steps, followed as written with the
real watcher at default settings: a 30-second synthetic video with a notes
file became a package with 3 PASS and scale in centimetres; a 6-second clip
became a package with 2 WARN and scale unknown; a PDF became a FAILED
package; the inbox ended empty. That is one run on one synthetic room.

**From the independent review (2026-12-26).** Verdict "with fixes". Fixed:
a double failure while filing could delete the only copy of the footage; a
photo folder was scanned while still being filled; on Windows a locked file
would have been copied and rescanned every pass; a failed rename threw the
scan away; footage arriving mid-pass was missing from the page; non-Latin
file names failed on Windows text encoding; an unreadable item vanished
from the page; loose photos each became a failed package; a crashing item
blocked the queue; the briefing called a failed scale check "checked".
Not done: building scans outside the synced folder (see below).

**Limits to keep in mind.**

- Run on Linux only. The Windows behaviour was imitated in tests, not run.
- Scratch files are written inside the synced folder while a scan runs, so
  a sync tool may upload and then delete them. Building in a local folder
  and moving the finished package in would avoid that; not done.
- No lock: two copies running on one folder would both scan the same
  footage, and one would clear the other's staging folder.
- A phone upload that stalls for over 5 minutes splits a photo folder into
  two scans.
- A short video gives few frames: 3 are taken per second, so 6 seconds is
  18 frames. The README asks for at least 30 seconds.
- The page does not refresh itself.
- `kind = object` changes nothing in the scan.
- 60 seconds of quiet is a guess about how sync tools behave.
