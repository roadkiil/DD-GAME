# Scan library: one shared place for every scan

Date: 2026-12-26. Status: approved by Frank in conversation ("That sounds
right, run with it. I just want a place I can view and confirm I received
the model").

## Intent

Frank and a friend both scan things. Every scan, whoever shot it, should
land in one place, in one shape, with everything an AI needs to build a
finished 3D model from it. Frank needs one page where he can see every scan
and confirm that a scan someone sent has actually arrived.

The most important thing to him is the last part: **view, and confirm
receipt.**

## Goals

- One shared folder is the whole system. Dropping a file in is the upload.
- One page lists everything: scans waiting, scans done, scans that failed.
- A scan shows on the page as received before it has been processed.
- Each finished scan is a self-contained package with a briefing an AI can
  read cold.
- Video or a folder of photos both work as input.
- The friend installs nothing.

## Non-goals

- No server, no accounts, no hosted upload page, no phone app.
- No object-scanning mode. Scans of objects are accepted and packaged, but
  the "what was not filmed" check stays room-shaped and says so. A proper
  object mode is the next job.
- The AI step that builds the finished model is not part of this.
- No splat training.

## Anti-goals

- A scan that silently never shows up. Anything in the inbox appears on the
  page, even if it cannot be scanned.
- A failed scan that vanishes or retries forever.
- A package that makes a scan look more trustworthy than its report says.
- Half-synced files being scanned.

## Constraints

- Processing happens on one PC only (Frank's, "MotherShip"). The folder is
  synced by whatever cloud drive both people already use; the code must not
  care which.
- Same dependencies as today. No GPU, no network at run time.
- The existing `roomscan scan` command keeps working unchanged.

## Approaches

1. **Shared synced folder with an inbox and a library (chosen).** Zero
   hosting, zero accounts, works with any cloud drive, and the page is just
   a file in the folder so both people see it. Costs: the page only updates
   when the PC runs the command; cloud storage fills with source video.
2. **Hosted upload page with storage behind it.** Feels most like a real
   product and confirms receipt instantly, but needs hosting, storage that
   takes gigabyte videos, logins, and upkeep, before one real scan exists.
3. **A git repository as the library.** Free history, but git handles
   large video badly and the friend would need git.

Frank talks in outcomes and handed over the how; option 1 is my call and he
approved it as described.

## Design

### The folder

```
VLPS Scans/                  (any name; the shared, synced folder)
  index.html                 the page
  inbox/                     drop videos or photo folders here
  library/
    2026-12-27_sam_garage/   one package per scan
```

### Sending a scan

Put a video, or a folder of photos, into `inbox/`. Name it
`who - what` (for example `Sam - garage.mp4`). Optionally add a text file
of the same name (`Sam - garage.txt`) with any of:

```
who = Sam
what = garage
kind = room            (room or object; default room)
dist 0-1 = 317.8       (tape distances between markers, cm)
dist 1-2 = 205.2
edge = 16              (ruler-measured marker edge, cm)
```

Without the text file the scan still runs; scale is reported as unknown.

### Processing

`roomscan library FOLDER` does one pass: look at the inbox, scan what is
ready, rebuild the page. `--watch` repeats the pass every 30 seconds until
stopped.

- An item is **ready** when its size and modified time have not changed for
  60 seconds. Otherwise it is listed as still arriving and left alone.
- Each ready item is scanned with the existing pipeline and filed as a
  package named `date_who_what`. A second scan with the same name gets
  `-2`, `-3`.
- The original footage is moved into the package. The inbox empties as
  scans are filed.
- A scan that fails still becomes a package, holding the footage and a
  report with the reason. To retry, move the footage back to the inbox.
- Photos: JPEG and PNG. At least 10. Matched every-photo-to-every-photo up
  to 80 photos, in name order above that. Drift is reported as not measured
  for photos, because there is no walk to compare.

### The package

Everything `roomscan scan` writes today, plus:

- `source/`: the original video or photos, and the text file if any.
- `pack.json`: who, what, kind, when received, when scanned, status, the
  headline numbers, and a list of every file with what it is.
- `AI-BRIEFING.md`: written for an AI reading it cold. What was scanned,
  units and axes, which file is which, what passed, what was not filmed,
  and which numbers not to rely on. Copied from the report, never
  re-judged.
- `thumb.jpg`: a frame from the middle of the footage.

### The page

`index.html`, rebuilt on every pass, self-contained, relative links only.

```
VLPS scans                        3 scans · 1 waiting · updated 27 Dec 14:02
────────────────────────────────────────────────────────────────────────────
WAITING
27 Dec 13:58  Sam    kitchen      received, still arriving
SCANS
27 Dec  Frank  living room  [thumb]  4 pass 0 warn   view · report · briefing
27 Dec  Sam    garage       [thumb]  3 pass 1 warn   view · report · briefing
26 Dec  Frank  STI car      FAILED: too few sharp frames         report
```

Newest first. "Received" time is when the file landed in the inbox.

## My calls (not discussed with Frank)

- The point-cloud file keeps the name `room.ply` even for objects, so the
  existing command and its README stay true. The briefing names it plainly.
- `kind = object` changes only labels and adds a warning that the
  not-filmed list is room-shaped.
- No lock file. The README says to run the library command on one PC only.
- HEIC photos are not supported (OpenCV cannot read them); such a folder
  becomes a failed package saying so.
- The 60-second quiet period is a guess at what a cloud drive needs.

## Left to the builder

File layout inside the Python package, exact wording of the page and
briefing, and how tests fake the 60-second wait.

## Not verified by this work

Any real cloud drive's syncing behaviour, opening the page or viewer from a
drive's phone app, and real footage of any kind.
