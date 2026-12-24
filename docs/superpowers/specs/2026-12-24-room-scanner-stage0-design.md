# Room scanner, Stage 0: phone video in, measured 3D room out

Date: 2026-12-24
Status: draft, awaiting Frank's approval

## Intent and why

Frank wants to turn a real room (eventually his whole house) into a 3D scan
he can walk through on a phone and open in Blender. A phone is only the
camera. All processing runs on his PC.

Stage 0 exists to answer one question cheaply, before any app is written:
**can a plain walkthrough video, processed on the PC, produce a room scan
that is accurate enough to trust, and how accurate is it?**

The answer decides whether the later stages (a custom Android capture app
with live depth) are worth building, or whether video plus a PC is enough.
A commercial scanner app in the same space launches around 27 to 28
December 2026. Stage 0's report is also the yardstick for comparing against
it.

This section is Claude's reading of Frank's messages. He has not corrected
it, and has not yet said what the "house tour shell" is or where it lives.

## Goals

1. One command on the PC turns a walkthrough video into a folder holding a
   coloured point cloud (`room.ply`), a viewer page, and an accuracy report.
2. The scan is in real units (centimetres), not arbitrary units.
3. The report states measured error. It never hides or smooths a problem.
4. `room.ply` opens in Blender with no add-on.
5. The output folder holds everything a Gaussian splat trainer needs, so
   the photo-real walkthrough (Part B) can be added without re-scanning.
6. The pipeline is proven on a synthetic room with known true dimensions
   before it is run on real footage.

## Non-goals (for Stage 0)

- No phone app. The phone's stock camera app records the video.
- No live preview or point counter during capture.
- No ARCore, depth sensors, or multi-camera capture.
- No USB link between phone and PC. The video is copied over by hand.
- No connection to the house tour shell yet. Stage 0 stops at files on disk.
- No dense depth-fused point cloud (Depth Anything). See Approaches.
- No whole-house scan. One room at a time.

## Anti-goals

- A scan that looks good but has unreported scale or drift error.
- A pipeline that needs manual steps in a 3D tool before it produces output.
- A report whose numbers were never checked against a known truth.

## Constraints

- **Capture device:** any phone that records video. The model does not
  matter for Stage 0.
- **Processing machine:** Frank's PC. Its operating system and graphics
  card are not yet known. Steps that need a GPU are kept separate from
  steps that do not.
- **Build environment:** a cloud container with 4 CPU cores, 15 GB RAM, no
  GPU, no camera, and restricted network. ffmpeg is installed. `pycolmap`,
  `opencv-python-headless`, `gsplat` and `torch` are installable from PyPI.
  `huggingface.co` is blocked, so model weights cannot be downloaded there.
- **Scale:** a video has no real-world scale. Something of known size must
  be in the scene.

## Approaches considered

All three share the same first half: frames, camera poses, scale, report.
They differ in how the dense, good-looking result is made.

1. **Poses, then Gaussian splat (chosen).** Trains a splat from the posed
   frames. Gives the photo-real walkthrough that a house tour needs. Needs
   a GPU on the PC. The splat file needs a Blender add-on to view, so the
   plain point cloud remains the Blender deliverable.
2. **Poses, then depth-fused point cloud.** Runs a learned depth model on
   each frame and fuses the results into a dense coloured point cloud.
   Opens in Blender directly and is closest to what the commercial app
   exports. Looks sparser than a splat. The model weights cannot be
   fetched in the build environment, so it could not be tested before
   handover. Deferred, not rejected: add it if the sparse cloud is too thin
   for Blender work.
3. **Off-the-shelf app, no code.** Fastest way to see the house in 3D.
   Produces no accuracy report and teaches the least. Still worth doing
   once as a benchmark when the commercial app launches.

Frank asked for the best course of action with phone capture and PC
processing and left the choice to Claude. Claude picked approach 1, built
in two parts so the first part does not depend on the PC's graphics card.

## The design

### What Frank does

1. Prints three square markers, one per page, and measures one printed
   marker's edge with a ruler (printers rescale).
2. Tapes the three markers flat in the room, spread as far apart as the
   room allows, and tape-measures the three centre-to-centre distances.
3. Films a slow loop of the room with the phone, ending where he started.
4. Copies the video to the PC and runs one command, passing the video, the
   three tape distances, and the marker edge length.
5. Opens the viewer page and reads the report.

### Part A: scan and report (no GPU needed)

One command, `scan`, runs these steps in order and writes one output folder.

1. **Frames.** Extract frames from the video at a rate that gives heavy
   overlap. Drop blurry frames. Record how many were kept and dropped.
2. **Poses.** COLMAP (via `pycolmap`) estimates the camera position for
   each frame and a sparse coloured point cloud. Frames it cannot place are
   counted, not silently discarded.
3. **Scale.** Detect the three printed markers in the frames. Triangulate
   their corners using the camera poses. The longest of the three tape
   distances sets the scale, because a long baseline is far less sensitive
   to millimetre errors than a marker edge. Everything is converted to
   centimetres.
4. **Checks.** Compute, and write to the report:
   - share of frames placed by COLMAP
   - mean reprojection error
   - drift in cm: the scan is solved a second time with the start and end
     of the video forbidden from matching each other, and the end position
     of that open solve is compared with the normal solve. This is the
     honest drift number. A normal solve hides drift by snapping the loop
     shut.
   - end-to-start offset in cm from the normal solve, labelled as what it
     is: how closely Frank returned the phone to its starting spot
   - scale check: the two tape distances not used for scale, computed
     versus measured, as cm and percent. This is the headline accuracy
     number.
   - marker edge lengths, computed versus measured, labelled as a noisy
     secondary check
   - coverage, as two separate lists: areas the camera never looked at
     (not filmed), and areas it looked at but that produced few points
     (usually a plain painted wall). These are different problems with
     different fixes and are not merged.
5. **Outputs.**
   - `room.ply`: coloured point cloud in centimetres, standard PLY that
     Blender imports directly
   - `report.json`: every number above, plus the inputs and tool versions
   - `report.txt`: the same in plain language, with a pass or warn mark
     against each check
   - `viewer.html`: a single self-contained page that shows the point
     cloud and camera path, with orbit and zoom, usable on a phone
   - `colmap/`: the posed-camera data, kept for Part B

If fewer than two markers are found, the scan still completes in arbitrary
units and the report says plainly that scale is unknown. With exactly two,
scale is set and the report says there is no independent scale check. It
does not guess.

`report.txt` marks each check pass or warn against provisional thresholds
suited to a visual tour: scale check within 1% passes and above 3% warns,
90% of frames placed passes. The thresholds are printed beside the marks
and labelled provisional. Measuring for furniture would need tighter ones.

**Install.** Frank installs Python, then follows a short README: create an
environment, `pip install` the package, run the command. No packaged
installer in Stage 0.

### Part B: splat training (GPU, on Frank's PC) — follow-on, not built yet

A second command, `splat`, will take a Part A output folder and train a
Gaussian splat, writing `room_splat.ply` and a viewer page for it.

Part B is not built in Stage 0 and is not part of Stage 0's acceptance. It
is planned once Frank's PC is known, because the trainer depends on it:

- NVIDIA graphics card: `gsplat`.
- Anything else: a trainer that runs without NVIDIA's CUDA, chosen then.

Splat trainers need a GPU, so Part B cannot be run in the build
environment at all. Its first run will be on Frank's PC.

### How it is proven before real footage

A test tool renders a synthetic room: a box of known dimensions with
textured walls, two markers of known size at known positions, and a camera
that travels a closed loop. The render is saved as a video and fed through
`scan` like any other.

Because the true room size, marker positions and camera path are known, the
automated tests assert that:

- reconstructed marker distance matches the true distance within a stated
  tolerance
- reported return-to-start offset is near zero for a closed loop, and
  near the true gap when the loop is deliberately left open
- a wall deliberately left out of the camera's view is listed as not
  filmed
- a wall given a blank texture is listed as filmed but with few points,
  and is not listed as not filmed
- the open-solve drift number is reported separately from the end-to-start
  offset
- with markers removed, the report says scale is unknown
- `room.ply` parses as valid PLY with position and colour

### Acceptance for Stage 0

- All synthetic-room tests pass in the build environment.
- Frank runs `scan` on one real room on his PC and gets all five outputs.
- The real-room scale check and return-to-start offset are reported. No
  pass threshold is set for the real room in advance: the point of Stage 0
  is to learn what these numbers are.
- `room.ply` from the real room opens in Blender.

## Calls Claude made (Frank has not confirmed these)

- Python for the whole pipeline, since every tool involved has Python
  bindings and it runs on Windows, macOS and Linux.
- Printed markers for scale, instead of clicking two points in a viewer.
  Automatic, more accurate, and testable in the synthetic room. Costs one
  printed page.
- Three markers and three tape distances: the longest sets scale, the
  other two are the independent accuracy check.
- Drift is measured by a second, open solve. This roughly doubles solve
  time and is worth it: without it the drift number is meaningless.
- Part B (splat) is a follow-on, outside Stage 0's acceptance.
- Install is `pip` plus a README, not an installer.
- Provisional pass and warn thresholds, set for a visual tour.
- The commercial app is compared by hand: scan the same room with the
  same markers, and measure the same three distances in its export using
  Blender. The pipeline gets no mode for scoring someone else's file.
- The code lives in this repository (`DD-GAME`) under `scanner/`, because
  it is the only repository this session can write to. The name does not
  fit; moving it later is cheap.
- Depth-fused dense cloud is deferred.
- One room per scan.

## Left to the builder

- Frame rate, blur threshold, COLMAP settings, and marker dictionary.
- How the synthetic room is rendered.
- Coverage cell size and the "too few points" threshold, provided the
  synthetic missing-wall test passes.
- Viewer implementation, provided it is one self-contained file that works
  when opened on a phone.
- Module layout, command-line argument names, and test framework.
- Tolerances in the synthetic tests, provided they are stated in the tests
  and are tight enough to catch a wrong scale.

## Open, needs Frank

- PC operating system and graphics card. Decides the Part B trainer and
  the README's install steps. Building Part A does not wait on it.
- Whether the scan is for looking (a tour) or for measuring (fitting
  furniture, building). Changes the thresholds only.
- What the house tour shell is and what file format it loads. Not needed
  for Stage 0, needed for the stage after.
