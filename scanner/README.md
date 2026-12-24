# roomscan

Film a room with your phone, copy the video to your PC, and run one command.
You get a coloured 3D point cloud in real centimetres, a viewer page that
opens on your phone, and a report that says how accurate the scan is.

This is Stage 0 of the room scanner: no phone app, no depth sensor, just
video. Its job is to find out how good a video-only scan can be.

## What has and has not been verified

- **Verified:** the whole pipeline on a synthetic room of known size, in a
  Linux build environment on CPU. There the scan placed every frame, the
  tape-distance checks came out within 0.1% of truth, and drift was 0.6 cm
  over a 4.3 m walk. Those are numbers for a clean, well-textured fake room.
- **Not yet verified:** real phone footage, Windows or macOS, and opening
  `room.ply` in Blender. The first real room you scan is the real test, and
  the report is built to tell you how it went.

## Install

You need Python 3.10 or newer. From this `scanner` folder:

Windows (PowerShell):

```
py -m venv .venv
.venv\Scripts\activate
pip install .
```

macOS or Linux:

```
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

Check it worked: `roomscan --version`

No graphics card is needed. Nothing is uploaded; everything runs on your PC.

On Windows, keep the video and the output folder in a path made of plain
English letters and digits (for example `C:\scans\living-room`). Roomscan's
own file handling copes with other characters, but the camera-solving library
it relies on has not been tested with them.

Tested with pycolmap 4.2.1, OpenCV 5.1.0 and numpy 2.5.5 on Python 3.13.
Other versions may work; these are the ones the tests ran on.

## 1. Print and place the markers

```
roomscan markers --out markers
```

This writes three pages, `marker_0.png` to `marker_2.png`.

1. Print each at 100% size. Turn off "fit to page".
2. Measure the black edge of one printed marker with a ruler, in
   centimetres. It should be close to 16. Write the number down.
3. Tape the three markers flat on walls or furniture, as far apart as the
   room allows, at roughly chest height. Keep them flat: a curled page
   measures wrong.
4. Tape-measure the three distances between marker centres: 0 to 1, 0 to 2,
   and 1 to 2. Write them down in centimetres.

The longest distance sets the scan's scale. The other two are used to check
it, which is where the accuracy figure comes from.

## 2. Film the room

- Use the main (1x) camera, held landscape. Not the ultra-wide.
- Turn the lights on. Lock exposure and focus if your phone lets you.
- Move slowly and keep walking: step sideways as you turn. Spinning on the
  spot gives the scan nothing to measure depth from.
- Keep textured things in view: furniture, shelves, pictures, doorways. A
  frame filled by a bare wall is where scans break.
- Let each marker stay in view for a few seconds while you keep moving.
- Tilt up and down on a second pass if you want the floor and ceiling.
- End standing where you started, looking the same way, and hold that view
  for a second or two. If the end does not show the same view as the start,
  the scan still works but drift cannot be measured, and the report says so.
- One to two minutes for a room is plenty.

## 3. Run the scan

Copy the video to your PC, then:

```
roomscan scan living-room.mp4 --out living-room --dist 0-1=312.5 --dist 0-2=401.0 --dist 1-2=255.5 --edge 16.0
```

Use your own numbers. `--dist A-B=CM` is the tape distance between markers
A and B. `--edge` is the ruler measurement from step 1.

How long it takes on real footage has not been measured yet. The synthetic
test (60 small frames) takes about a minute on four CPU cores. A real
two-minute video uses far more and larger frames, so expect it to take a
good deal longer. `--skip-drift` roughly halves the time, at the cost of not
measuring drift.

Other options: `--fps` (frames taken per second of video, default 3),
`--max-frames` (default 400), `--max-side` (default 1600 pixels),
`--focal-factor` (lens guess, default 0.8, which suits a phone's main camera;
try 0.5 for an ultra-wide).

## 4. What you get

In the output folder:

| File | What it is |
|---|---|
| `viewer.html` | Open it in any browser, or send it to your phone. Drag to orbit, pinch to zoom. |
| `report.txt` | The accuracy report in plain language. Read this first. |
| `report.json` | The same numbers for programs. |
| `room.ply` | The point cloud, in centimetres, Z up. |
| `colmap/` | The frames and camera positions, ready for a splat trainer later. |

## Reading the report

- **frames placed:** how many frames the solver could position. Below 90% is
  a warning. Lost frames usually mean blur or bare walls.
- **single model:** a warning here means the solver lost track partway and
  split the footage. Only the largest piece is in the scan.
- **scale check A-B:** your tape distance against what the scan says. This
  is the headline accuracy number. Within 1% passes, within 3% is marginal.
  These thresholds are provisional and suit a visual tour. Measuring for
  furniture would need tighter ones.
- **marker edge:** a secondary check. A marker is small, so this number is
  noisy and has no pass mark.
- **drift:** the scan is solved a second time with the loop not allowed to
  close. Drift is how far the end of that path lands from where the normal
  solve puts it. A normal solve hides this by snapping the loop shut. If
  your walk did not end on the starting view there is no loop, and drift is
  listed under "Not checked" instead of being given a number.
- **marker N: located from K frames, fit error X px:** how well each marker
  was pinned down. Frames that disagreed with the rest are ignored and
  counted. A fit error of a pixel or two is fine.
- **end-to-start offset:** how closely you returned the phone to its
  starting spot. This is about your walk, not the scan's accuracy.
- **Not filmed:** directions the camera never pointed. Film them to fix it.
  Floor and ceiling show up here unless you tilted the phone.
- **Filmed but few points:** the camera looked, but the surface was too plain
  or shiny to track. Filming it again will not help.
- **Not checked:** anything the report could not measure, and why.

If it says `SCALE UNKNOWN`, no usable tape distance was found, and no length
in the scan is real. The scan still works as a shape.

## Opening the scan in Blender

File, Import, Stanford PLY. The file is in centimetres and Blender works in
metres, so set the import scale to 0.01, or scale the object by 0.01 after
importing. The point colours are stored as vertex colours.

## Known limits

- The point cloud is sparse: tens of thousands of points, only where the
  solver could track texture. It is a measured skeleton of the room, not a
  photo-real model. The splat step (not built yet) is what makes it look real.
- Plain walls, mirrors, glass and screens produce few or wrong points.
- There is no live preview. You find out what you missed after the scan.
- One room per scan. Rooms are not stitched together.
- Scale depends on your markers and your tape measure. A marker that was
  not flat, or a distance measured to the wrong point, shows up as a failed
  scale check.

## Running the tests

```
pip install -e ".[dev]"
pytest -m "not slow"     # a few seconds
pytest                   # everything; the first run renders and solves two synthetic rooms
```

The synthetic rooms are cached in `.test-cache/`. Delete that folder to
force a clean run.
