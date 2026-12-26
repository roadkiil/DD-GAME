# Scan Library Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One shared folder where dropped videos or photo folders become scan packages, with one page listing everything received, scanned and failed.

**Architecture:** `roomscan library FOLDER` does one pass: list the inbox, scan each ready item with the existing pipeline into a staging folder, add a briefing and manifest, move it into `library/`, then rebuild `index.html` from the manifests. The page is built only from `pack.json` files, so it is cheap and never re-judges a report.

**Tech Stack:** Python 3.10+, the existing `roomscan` package (numpy, OpenCV, pycolmap), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-26-scan-library-design.md`

## Global Constraints

- Work in `scanner/`. Run tests with `.venv/bin/pytest -q` from `scanner/`.
- `roomscan scan` and every existing test keep passing unchanged.
- No new dependencies, no network, no GPU.
- Folder layout is fixed: `FOLDER/index.html`, `FOLDER/inbox/`, `FOLDER/library/<pack>/`.
- Quiet period before an item is ready: 60 seconds. Watch interval: 30 seconds.
- Photos: JPEG and PNG only, at least 10, every-pair matching up to 80 photos, name order above that.
- Anything in the inbox appears on the page. A failed scan becomes a package and is not retried.
- The briefing and page copy marks from the report; they never compute their own.
- All text files are written as UTF-8. All names shown in HTML are escaped.
- Commit after each task, by path, with the session's attribution lines.

## Review Focus

1. A file still arriving when a pass runs (its size differs from the last pass, or it was modified under 60 s ago): it is listed as still arriving and not scanned. (Task 1)
2. Names carrying HTML or path characters (`<b>`, `../`, slashes, emoji): shown as plain text on the page, and the package folder name is a safe slug. (Tasks 1, 4)
3. Junk in the inbox (hidden files, `desktop.ini`, an unknown file type, an empty folder, a notes file with no footage): ignored by a stated rule or shown as a failed package; the pass never crashes. (Tasks 1, 5)
4. One item raising an unexpected error: it is filed as failed with the error text, and the other items are still processed. (Task 5)
5. A corrupt `pack.json` or a stray folder in `library/`: the page still builds and lists it as unreadable. (Task 4)

---

### Task 1: Inbox listing

**Files:**
- Create: `src/roomscan/inbox.py`
- Test: `tests/test_inbox.py`

**Interfaces:**
- Produces:
  - `QUIET_SECONDS = 60.0`
  - `slug(text: str) -> str`: lowercase; runs of anything other than letters and digits become one `-`; trimmed; empty gives `"unnamed"`; at most 40 characters.
  - `parse_name(stem: str) -> tuple[str, str]`: `"Sam - garage"` gives `("Sam", "garage")`; with no `" - "` gives `("unknown", stem)`.
  - `parse_notes(text: str) -> tuple[dict, list[str]]`: returns `({"who", "what", "kind", "dists": {(a, b): cm}, "edge_cm"}` holding only keys present`, problems)`. Lines are `key = value`; `dist A-B = CM` goes through `scale.parse_dist`; blank lines and lines starting `#` are skipped; any other line adds `"line N not understood: <line>"` to problems. `kind` must be `room` or `object`.
  - `@dataclass Item`: `path: Path`, `kind: str` (`"video" | "photos" | "unknown"`), `who: str`, `what: str`, `scan_kind: str` (`"room" | "object"`), `dists: dict`, `edge_cm: float | None`, `notes: Path | None`, `problems: list[str]`, `received: float` (epoch seconds), `ready: bool`, `size: int`.
  - `list_items(inbox: Path, state: dict, now: float, quiet: float = QUIET_SECONDS) -> tuple[list[Item], dict]`: returns items sorted by name and the new state `{name: {"size": int, "first_seen": float}}`.

Rules for `list_items`:
- Skipped entirely: names starting with `.`, and `desktop.ini`, `Thumbs.db`.
- Video: suffix in `.mp4 .mov .m4v .avi .mkv .webm` (any case). Photos: a directory. A `.txt` whose stem matches another entry is that entry's notes; a `.txt` with no match is an `unknown` item that is never ready, with the problem `"notes file with no footage yet"`. Suffixes `.tmp .part .crdownload .partial` are `unknown` and never ready. Anything else is `unknown` and ready (it will be filed as failed).
- `size`: file size, or the total of a directory's files. `received`: the state's `first_seen` if present, else `now`.
- `ready`: newest modified time in the item is at least `quiet` seconds before `now`, and the size equals the state's recorded size when there is one.

- [ ] **Step 1: Write the failing tests** in `tests/test_inbox.py`:

```python
def test_slug_is_safe():
    assert inbox.slug("Sam's <b>Garage</b> ../x") == "sam-s-b-garage-b-x"
    assert inbox.slug("  ") == "unnamed" and len(inbox.slug("a" * 99)) == 40

def test_parse_name():
    assert inbox.parse_name("Sam - garage") == ("Sam", "garage")
    assert inbox.parse_name("living room") == ("unknown", "living room")

def test_parse_notes_reads_fields_and_reports_bad_lines():
    meta, problems = inbox.parse_notes("who = Sam\nkind = object\ndist 0-1 = 317.8\nedge = 16\n# c\nbanana\ndist 0-0 = 5\nkind = boat\n")
    assert meta == {"who": "Sam", "kind": "object", "dists": {(0, 1): 317.8}, "edge_cm": 16.0}
    assert len(problems) == 3 and problems[0].startswith("line 6 not understood")

def test_old_quiet_video_is_ready_and_new_one_is_not(tmp_path):      # os.utime sets the ages
def test_size_change_since_last_pass_means_still_arriving(tmp_path):
def test_notes_file_attaches_to_its_footage_and_overrides_the_name(tmp_path):
def test_hidden_and_os_files_are_skipped(tmp_path):                    # .DS_Store, .exmu-cfg1.data, desktop.ini
def test_unknown_file_is_listed_ready_and_temp_file_is_not(tmp_path):  # x.pdf ready; x.mp4.part not ready
def test_orphan_notes_file_is_listed_and_never_ready(tmp_path):
def test_photo_folder_is_one_item_sized_by_its_files(tmp_path):
def test_received_time_comes_from_first_sighting(tmp_path):            # second pass keeps the first pass's time
```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_inbox.py`. Expected: collection error, no module `roomscan.inbox`.
- [ ] **Step 3: Implement `inbox.py`** to the interface above.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `src/roomscan/inbox.py tests/test_inbox.py`.

### Task 2: Photos as input

**Files:**
- Create: `src/roomscan/photos.py`
- Modify: `src/roomscan/sfm.py` (`solve` gains `pairs`), `src/roomscan/pipeline.py` (a directory source)
- Test: `tests/test_photos.py`

**Interfaces:**
- Consumes: `frames.FrameSet`, `frames.VideoError`, `frames._write_jpeg`, `markers._read_gray`-style byte reading.
- Produces:
  - `photos.MAX_ALL_PAIRS = 80`
  - `photos.import_photos(folder: Path, out_dir: Path, max_side: int = 1600) -> FrameSet`: reads `.jpg .jpeg .png` (any case) in name order with `np.fromfile` + `cv2.imdecode`, shrinks to `max_side`, writes `000000.jpg ...`. `candidates` is the photo count, `dropped_blurry` 0, `video_fps` 0.0. Raises `VideoError` with one line when: fewer than 10 readable photos (naming how many were found, and saying HEIC is not supported if `.heic` files are present); a photo cannot be decoded (naming it); photos are not all the same size after shrinking (naming two sizes).
  - `photos.photo_pairs(n: int) -> list[tuple[int, int]]`: every pair `i < j` when `n <= 80`, else `sfm.make_pairs(n, loop=False)`.
  - `sfm.solve(frame_set, work_dir, loop, focal_factor=FOCAL_FACTOR, pairs: list[tuple[int, int]] | None = None)`: `pairs` replaces `make_pairs` when given; `loop_links` is `None` whenever `pairs` is given.
  - `pipeline.run_scan`: when `opts.video` is a directory, frames come from `import_photos`, the closed solve uses `photo_pairs`, no open solve runs, and `drift.note` is `"drift not measured: photos have no walk to compare"`. A missing path still raises `VideoError("video not found: ...")`.

- [ ] **Step 1: Write the failing tests** in `tests/test_photos.py`:

```python
def test_import_keeps_name_order_and_shrinks(tmp_path):           # 12 synthetic 800x600 JPEG+PNG, max_side=400 -> size (400, 300), 12 names
def test_too_few_photos_says_how_many(tmp_path):                  # 4 photos -> VideoError mentioning "4" and "10"
def test_heic_only_folder_says_heic_is_not_supported(tmp_path):
def test_undecodable_photo_is_named(tmp_path):                    # a .jpg full of text
def test_mixed_sizes_are_refused(tmp_path):                       # portrait + landscape
def test_photo_pairs_all_then_sequential():
    assert len(photos.photo_pairs(30)) == 435
    assert photos.photo_pairs(81) == sfm.make_pairs(81, loop=False)

@pytest.mark.slow
def test_photo_folder_scans_end_to_end(tmp_path, scene_full):
    # every second frame of the synthetic room, copied out as photos
    r = pipeline.run_scan(pipeline.ScanOptions(video=photo_dir, out=tmp_path / "scan"), log=lambda _: None)
    assert r["status"] == "ok" and r["frames"]["placed"] >= 27
    assert r["drift"]["drift"] is None and "photos have no walk" in r["drift"]["note"]
```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_photos.py`. Expected: collection error.
- [ ] **Step 3: Implement** `photos.py`, the `pairs` parameter, and the directory branch in `run_scan`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_photos.py tests/test_sfm.py tests/test_pipeline.py`. Expected: all pass.
- [ ] **Step 5: Commit** the three source files and the test.

### Task 3: The package

**Files:**
- Create: `src/roomscan/pack.py`
- Test: `tests/test_pack.py`

**Interfaces:**
- Consumes: a scan report dict (`status`, `failure`, `units`, `checks[].mark`, `frames`, `points`, `scale`, `drift`, `coverage`), `inbox.Item`.
- Produces:
  - `PACK_VERSION = 1`
  - `FILE_NOTES: dict[str, str]`: one plain sentence for each of `room.ply`, `viewer.html`, `report.txt`, `report.json`, `colmap/images`, `colmap/sparse/0`, `source`, `AI-BRIEFING.md`, `pack.json`, `thumb.jpg`.
  - `build_manifest(*, item_meta: dict, report: dict | None, failure: str | None, received: float, scanned: float, pack_dir: Path) -> dict` with keys `pack_version`, `who`, `what`, `kind`, `source` (`{"name", "type"}`), `received`, `scanned` (ISO 8601, local time, seconds), `status` (`"ok" | "failed"`), `failure`, `units`, `marks` (`{"pass", "marginal", "warn"}`), `frames_placed`, `frames_total`, `points`, `scale_status`, `problems`, `files` (`[{"path", "what"}]` for entries of `FILE_NOTES` that exist in `pack_dir`).
  - `render_briefing(manifest: dict, report: dict | None) -> str` (Markdown).
  - `write_pack(pack_dir: Path, manifest: dict, report: dict | None) -> None`: writes `pack.json`, `AI-BRIEFING.md`, and `thumb.jpg` (the middle file of `colmap/images`, 320 px long side) when that folder exists.

`item_meta` is `{"who", "what", "kind", "source_name", "source_type", "problems"}`. With `report=None` the manifest is a failure with `failure` as given.

The briefing has these sections, in order: a one-paragraph summary; **Trust** (overall marks; a loud line when scale is unknown; a line when `kind` is `object` saying the not-filmed list assumes a room and should be ignored); **Files**; **Axes and units**; **Checks** (each check's name, mark and value, copied); **Not filmed** and **Filmed but few points** (copied from the report's coverage summary); **Not checked**; **Problems with the notes file** when any. A failed pack's briefing has the summary, the failure reason, and Files.

- [ ] **Step 1: Write the failing tests** in `tests/test_pack.py`, using a small hand-built report dict:

```python
def test_manifest_counts_marks_and_copies_headlines(tmp_path):
    assert m["marks"] == {"pass": 3, "marginal": 1, "warn": 0} and m["status"] == "ok" and m["units"] == "cm"
def test_manifest_lists_only_files_that_exist(tmp_path):
def test_failed_manifest_has_reason_and_no_marks(tmp_path):
    assert m["status"] == "failed" and m["failure"] == "too few sharp frames" and m["marks"] is None
def test_briefing_says_scale_unknown_loudly():           # "SCALE UNKNOWN" present
def test_briefing_warns_about_objects():                 # "assumes a room" present when kind == "object"
def test_briefing_copies_marks_not_rejudges():           # a WARN check appears as WARN with its exact value text
def test_briefing_lists_notes_problems():
def test_write_pack_writes_json_briefing_and_thumb(tmp_path):   # thumb long side == 320
def test_pack_json_round_trips_non_ascii_names(tmp_path):       # who="Zoë", read back with encoding="utf-8"
```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_pack.py`. Expected: collection error.
- [ ] **Step 3: Implement `pack.py`.**
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `src/roomscan/pack.py tests/test_pack.py`.

### Task 4: The page

**Files:**
- Create: `src/roomscan/index_page.py`
- Test: `tests/test_index_page.py`

**Interfaces:**
- Consumes: manifests from Task 3, `inbox.Item` from Task 1.
- Produces:
  - `load_packs(library: Path) -> list[dict]`: one entry per subdirectory, newest `received` first. Each is the manifest plus `"folder": name`. A folder whose `pack.json` is missing or unreadable gives `{"folder": name, "status": "unreadable", "failure": "<why>"}`. Names ending `.partial` are skipped.
  - `render_index(packs: list[dict], waiting: list[Item], now: float) -> str`: a complete self-contained HTML page.
  - `write_index(folder: Path, waiting: list[Item], now: float) -> Path`: loads packs from `folder/"library"` and writes `folder/"index.html"` as UTF-8.

The page: title `VLPS scans`; a header line with counts (`N scans · M waiting · updated <date time>`); a **Waiting** section (received time, who, what, and one of `received, still arriving` / `received, waiting to be scanned` / the item's problem text) shown only when something is waiting; a **Scans** section with one row per pack (date, who, what, kind when `object`, thumbnail, marks or `FAILED: <reason>` or `UNREADABLE: <reason>`, links). Links are relative: `library/<folder>/viewer.html`, `report.txt`, `AI-BRIEFING.md`; a link appears only for a file the manifest lists. With no packs and nothing waiting the page says how to send a scan. Every value from a name or a file goes through `html.escape`; folder names in links go through `urllib.parse.quote`. No script tags, no external resources, readable at phone width.

- [ ] **Step 1: Write the failing tests** in `tests/test_index_page.py`:

```python
def test_lists_packs_newest_first_with_marks_and_links():
def test_failed_pack_shows_reason_and_no_viewer_link():
def test_waiting_items_show_their_state():               # arriving / waiting / orphan notes text
def test_names_are_escaped():
    assert "<script>" not in page and "&lt;script&gt;" in page
def test_folder_names_in_links_are_quoted():             # "a b#1" -> "library/a%20b%231/viewer.html"
def test_empty_library_explains_how_to_send_a_scan():
def test_corrupt_or_missing_pack_json_is_listed_unreadable(tmp_path):
def test_partial_folders_are_not_listed(tmp_path):
def test_page_has_no_external_references():              # no "http", no "<script"
def test_page_renders_in_a_real_browser_at_phone_width(tmp_path):   # Playwright, as tests/test_viewer.py does: rows visible, no horizontal scroll
```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_index_page.py`. Expected: collection error.
- [ ] **Step 3: Implement `index_page.py`.**
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `src/roomscan/index_page.py tests/test_index_page.py`.

### Task 5: The library pass and the command

**Files:**
- Create: `src/roomscan/library.py`
- Modify: `src/roomscan/cli.py` (the `library` command)
- Test: `tests/test_library.py`

**Interfaces:**
- Consumes: `inbox.list_items`, `pipeline.run_scan`, `pipeline.ScanOptions`, `frames.VideoError`, `report.failure_report`, `report.render_text`, `pack.build_manifest`, `pack.write_pack`, `index_page.write_index`.
- Produces:
  - `STATE_FILE = ".inbox-state.json"` (inside `library/`), `WATCH_SECONDS = 30.0`
  - `run_pass(folder: Path, now: float | None = None, quiet: float = inbox.QUIET_SECONDS, log=print, scan=pipeline.run_scan) -> dict` returning `{"scanned": [folder names], "failed": [folder names], "waiting": [item names]}`.
  - `watch(folder: Path, every: float = WATCH_SECONDS, quiet: float = inbox.QUIET_SECONDS, log=print, sleep=time.sleep, passes: int | None = None) -> None`.
  - CLI: `roomscan library FOLDER [--watch] [--every SECONDS] [--quiet-seconds SECONDS]`. Exit 0 after a pass, including when scans failed (they are filed); exit 2 when `FOLDER` is an existing file or `--every`/`--quiet-seconds` is not positive. Ctrl-C during `--watch` exits 0 with one line.

Order of work in `run_pass`, which is the part tests cannot infer:
1. Create `inbox/` and `library/` if missing. Delete any `library/*.partial` folder left by an interrupted run.
2. Load the state file (missing or corrupt means empty), call `list_items`, save the new state.
3. For each ready item, in name order: choose the package name `<YYYY-MM-DD of received>_<slug(who)>_<slug(what)>`, adding `-2`, `-3` when taken. Scan into `library/<name>.partial/`. The footage stays in the inbox until the scan has finished.
4. Outcomes: a report with status `ok` or `failed` is kept as is. `VideoError`, an `unknown` item, or any other exception gives a failure report written with `report.failure_report` + `report.render_text` and the reason `str(exc)`, or `"not a video or a folder of photos"`, or `"unexpected error: <type>: <message>"`.
5. Move the footage and its notes file into `<name>.partial/source/`, write the pack, then rename `.partial` to the final name. Only then drop the item from the state.
6. After all items, call `write_index` with the items that were not processed.

- [ ] **Step 1: Write the failing tests** in `tests/test_library.py`. Fast tests pass a stub `scan` that writes `report.json`, `report.txt`, `viewer.html` and returns a report dict:

```python
def test_ready_video_becomes_a_package_and_leaves_the_inbox(tmp_path):
    # library/2026-12-27_sam_garage/ holds source/Sam - garage.mp4, pack.json, AI-BRIEFING.md; inbox is empty; index.html lists it
def test_notes_file_travels_with_the_footage_and_sets_distances(tmp_path):   # stub records opts.dists == {(0, 1): 317.8}
def test_still_arriving_item_is_left_alone_and_shown_waiting(tmp_path):
def test_same_name_twice_gets_a_suffix(tmp_path):                            # ..._garage and ..._garage-2
def test_unknown_file_is_filed_as_failed(tmp_path):                          # failure == "not a video or a folder of photos"
def test_unusable_video_is_filed_as_failed_with_the_reason(tmp_path):        # stub raises VideoError("no frames")
def test_unexpected_error_is_filed_and_the_next_item_still_runs(tmp_path):   # stub raises RuntimeError on the first item only
def test_failed_item_is_not_retried_on_the_next_pass(tmp_path):              # second pass: stub not called again
def test_leftover_partial_folder_is_removed_and_the_item_rescanned(tmp_path):
def test_corrupt_state_file_is_treated_as_empty(tmp_path):
def test_empty_folder_gets_inbox_library_and_a_page(tmp_path):
def test_watch_runs_the_requested_number_of_passes(tmp_path):                # passes=3 with a fake sleep -> 3 passes, 2 sleeps of 30
def test_cli_library_runs_a_pass_and_exits_zero(tmp_path, capsys):
def test_cli_library_refuses_a_file_as_the_folder(tmp_path):                 # exit 2, "error:" line

@pytest.mark.slow
def test_real_video_dropped_in_the_inbox_ends_up_viewable(tmp_path, scene_full):
    # copies the synthetic video in as "Frank - test room.mp4" with a notes file of the true distances,
    # ages it past the quiet period, runs one real pass
    assert m["status"] == "ok" and m["units"] == "cm" and m["marks"]["warn"] == 0
    assert (pack / "viewer.html").exists() and (pack / "thumb.jpg").exists() and (pack / "source" / "Frank - test room.mp4").exists()
    assert "Frank" in (folder / "index.html").read_text(encoding="utf-8")
```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_library.py -m "not slow"`. Expected: collection error.
- [ ] **Step 3: Implement `library.py`** and the `library` command.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_library.py`. Expected: all pass.
- [ ] **Step 5: Commit** `src/roomscan/library.py src/roomscan/cli.py tests/test_library.py`.

### Task 6: README and whole-suite check

**Files:**
- Modify: `scanner/README.md`, `docs/roomscan-full-prompt.md`

- [ ] **Step 1: Add a "Shared scan library" section to the README**: setting up the shared folder, how to send a scan (naming, the notes file with every field), running `roomscan library FOLDER` and `--watch`, what the page shows, what a package holds, retrying a failed scan, the one-PC rule, and what is not verified (any real cloud drive, opening the page from a drive's phone app, object scans).
- [ ] **Step 2: Follow the README section exactly** in a temporary folder with the synthetic video, and confirm the page and package appear as described.
- [ ] **Step 3: Update `docs/roomscan-full-prompt.md`**: file list, the new command, the package contents, and the test count.
- [ ] **Step 4: Run** `rm -rf .test-cache && .venv/bin/pytest -q`. Expected: all pass, no existing test changed.
- [ ] **Step 5: Commit** both files.

---

## Self-review notes

- Spec coverage: folder layout (T5), sending and notes file (T1), readiness (T1), processing order and failure handling (T5), photos (T2), package contents (T3), page (T4), `--watch` (T5), README and the not-verified list (T6). `kind = object` is labels and a warning only (T3, T4), as the spec says.
- Decisions made here that the spec left open: the state file that remembers sizes and first-sighting times; scanning into a `.partial` folder so an interrupted run leaves nothing half-built; photos must share one size; temp-file suffixes count as still arriving.
