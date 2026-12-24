# Room Scanner Stage 0 (Part A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command turns a phone walkthrough video into a coloured point cloud in centimetres, a phone-friendly viewer page, and an accuracy report that is checked against a synthetic room of known size.

**Architecture:** A Python package, `roomscan`, in `scanner/`. A pipeline of small stages (frames, solve, markers, scale, drift, coverage, outputs), each a module with plain-data inputs and outputs so it can be tested alone. COLMAP (through `pycolmap`) does the camera solve twice: once normally ("closed") and once with only near-in-time frames allowed to match ("open"), so drift can be measured. A synthetic room renderer produces test videos with known truth.

**Tech Stack:** Python 3.10+, `numpy`, `opencv-python-headless` (video reading, ArUco markers), `pycolmap` 4.x (structure from motion, CPU), `pytest`. No GPU, no ffmpeg binary, no network at run time.

**Spec:** `docs/superpowers/specs/2026-12-24-room-scanner-stage0-design.md`

## Global Constraints

- Python `>=3.10`. Dependencies: `numpy`, `opencv-python-headless>=4.8`, `pycolmap>=4.0`. Test-only: `pytest`.
- Must run on CPU only. Every `pycolmap` call sets `use_gpu = False`.
- No external binaries. Video is read and written with OpenCV, not the `ffmpeg` command.
- All user-facing lengths are centimetres. `room.ply` is in centimetres, Z up.
- Scale is never guessed. Without a usable tape distance the outputs say "scale unknown" and stay in arbitrary units.
- Markers: OpenCV dictionary `DICT_4X4_50`, ids `0`, `1`, `2`.
- Report thresholds, printed beside each mark and labelled provisional: scale check `<= 1%` PASS, `<= 3%` MARGINAL, `> 3%` WARN; frames placed `>= 90%` PASS, else WARN.
- Part B (splat) is out of scope. `colmap/` must hold what a splat trainer needs: the frames and the closed sparse model.
- Commit messages end with the session's attribution lines.

## Spike findings these decisions rest on

Run in the build container on 4 CPU cores, `pycolmap` 4.2.1, OpenCV 5.1:

- A 60-frame, 640x480 synthetic room solves in about 30 s (extract 8, match 7, map 14) with `sift.max_num_features = 2000` and the mapper options in Task 4. With defaults and 90 frames at 960x720 it took over 6 minutes.
- Marker centre distances came out within 0.1% of truth. Marker edges came out 1.5% short. This is why tape distances set scale and edges are a secondary check.
- `extract_features` takes the camera model through `ImageReaderOptions.camera_model`, not a keyword argument.
- A marker rendered mirrored is not detected. Wall textures must be oriented as seen from inside the room.
- Open-solve drift on the clean synthetic loop was 0.4 cm.

## Review Focus

1. Portrait video (taller than wide): frames keep their aspect and orientation, not stretched to landscape. Pinned in Task 3.
2. Video path missing, unreadable, or with no frames: a one-line error and exit code 2, not a traceback. Pinned in Tasks 3 and 8.
3. COLMAP cannot reconstruct (featureless footage): a clear "could not reconstruct" failure, no partial outputs presented as a scan. Pinned in Tasks 4 and 8.
4. Bad `--dist` input (malformed, zero, negative, same marker twice): rejected before the slow solve starts. A distance naming a marker that was never seen is listed in the report as unused. Pinned in Tasks 5 and 8.
5. A marker seen in too few frames: it is left out and the report names it as not found, instead of using a poor triangulation. Pinned in Task 5.

---

## File Structure

```
scanner/
  pyproject.toml            package metadata, deps, `roomscan` entry point
  README.md                 install, capture guide, how to read the report
  src/roomscan/
    __init__.py
    geometry.py             similarity fit and transform helpers
    ply.py                  write and read coloured PLY
    synth.py                synthetic room renderer (test tool)
    frames.py               video to sharp frames
    sfm.py                  pair lists, COLMAP solve, Solve data class
    markers.py              detect and triangulate markers, printable pages
    scale.py                tape distances to scale and checks
    drift.py                open versus closed solve
    coverage.py             not-filmed and few-points lists
    report.py               report.json and report.txt
    viewer.py               self-contained viewer.html
    pipeline.py             runs the stages in order
    cli.py                  argument parsing, exit codes
  tests/
    conftest.py             session fixtures: rendered scenes and their solves
    test_*.py               one per module
```

Run all commands from `scanner/`. Fast tests: `pytest -m "not slow"`. Everything: `pytest`.

---

### Task 1: Package scaffold, geometry, PLY

**Files:**
- Create: `scanner/pyproject.toml`, `scanner/src/roomscan/__init__.py`, `scanner/src/roomscan/geometry.py`, `scanner/src/roomscan/ply.py`
- Test: `scanner/tests/test_geometry.py`, `scanner/tests/test_ply.py`

**Interfaces:**
- Produces:
  - `geometry.fit_similarity(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]` returns `(s, R, t)` minimising `|dst - (s * R @ src + t)|` (Umeyama). `src`, `dst` are `(N, 3)`, `N >= 3`.
  - `geometry.apply_similarity(pts: np.ndarray, s: float, R: np.ndarray, t: np.ndarray) -> np.ndarray` for `(N, 3)` or `(3,)`.
  - `geometry.rotation_to_z_up(up: np.ndarray) -> np.ndarray` returns a 3x3 rotation taking unit vector `up` to `(0, 0, 1)`.
  - `ply.write_ply(path: Path, xyz: np.ndarray, rgb: np.ndarray) -> None` binary little-endian, properties `x y z` float32 and `red green blue` uchar.
  - `ply.read_ply(path: Path) -> tuple[np.ndarray, np.ndarray]` reads files written by `write_ply`.

- [ ] **Step 1: Write the failing tests**

```python
def test_fit_similarity_recovers_known_transform():
    rng = np.random.default_rng(1)
    src = rng.normal(size=(20, 3))
    R = geometry.rotation_to_z_up(np.array([1.0, 2.0, 3.0]) / np.sqrt(14))
    dst = 2.5 * src @ R.T + np.array([1.0, -2.0, 3.0])
    s, R2, t = geometry.fit_similarity(src, dst)
    assert abs(s - 2.5) < 1e-9
    assert np.allclose(geometry.apply_similarity(src, s, R2, t), dst)

def test_rotation_to_z_up_handles_already_up_and_straight_down():
    for up in ([0, 0, 1.0], [0, 0, -1.0]):
        R = geometry.rotation_to_z_up(np.array(up))
        assert np.allclose(R @ np.array(up), [0, 0, 1])
        assert np.isclose(np.linalg.det(R), 1.0)

def test_ply_round_trip(tmp_path):
    xyz = np.array([[0, 0, 0], [100.5, -20, 3]], dtype=np.float32)
    rgb = np.array([[255, 0, 0], [1, 2, 3]], dtype=np.uint8)
    ply.write_ply(tmp_path / "a.ply", xyz, rgb)
    head = (tmp_path / "a.ply").read_bytes()[:200]
    assert head.startswith(b"ply\nformat binary_little_endian 1.0\n")
    assert b"element vertex 2" in head and b"property uchar red" in head
    xyz2, rgb2 = ply.read_ply(tmp_path / "a.ply")
    assert np.array_equal(xyz2, xyz) and np.array_equal(rgb2, rgb)
```

- [ ] **Step 2: Create the package and run the tests to see them fail**

`pyproject.toml`: name `roomscan`, version `0.1.0`, `requires-python = ">=3.10"`, the three dependencies, optional extra `dev = ["pytest"]`, script `roomscan = "roomscan.cli:main"`, `src` layout, pytest marker `slow`. Create a virtual environment, `pip install -e ".[dev]"`.
Run: `pytest tests/test_geometry.py tests/test_ply.py -v`. Expected: FAIL, functions not defined.

- [ ] **Step 3: Implement `geometry.py` and `ply.py`**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `scanner/pyproject.toml scanner/src scanner/tests` with message "Add roomscan package scaffold, geometry and PLY".

---

### Task 2: Synthetic room

**Files:**
- Create: `scanner/src/roomscan/synth.py`
- Test: `scanner/tests/test_synth.py`

**Interfaces:**
- Produces:
  - `synth.SceneSpec` data class: `sweep_deg: float = 360.0`, `n_frames: int = 60`, `width: int = 640`, `height: int = 480`, `focal: float = 470.0`, `with_markers: bool = True`, `seed: int = 0`.
  - `synth.render_scene(spec: SceneSpec, out_dir: Path) -> dict` writes `out_dir/video.mp4` (10 fps) and `out_dir/truth.json`, and returns the truth dict.
  - Truth dict keys: `room_cm` (`[400, 300, 250]`), `marker_edge_cm` (`18.0`), `marker_centres_cm` (`{"0": [x,y,z], ...}`), `marker_dists_cm` (`{"0-1": d, "0-2": d, "1-2": d}`), `camera_centres_cm` (list per frame), `end_start_gap_cm`, `blank_wall_centre_cm`, `unfilmed_wall_centre_cm` (`null` for a 360 sweep).

**The room (fixed, so tests can rely on it):** a box 400 x 300 x 250 cm. Every surface has a feature-rich random texture except a blank vertical band 140 cm wide, full height, centred on the wall at `x = 0`. Markers, 18 cm edge with a 3 cm white border: id 0 on the wall `y = 300`, id 1 on the wall `x = 400`, id 2 on the wall `y = 0`, none on `x = 0`. Each marker appears un-mirrored from inside the room. The camera walks an ellipse (semi-axes 70 and 50 cm) around the room centre at 150 cm height, looking outward. With `sweep_deg = 360` the last frame has the same pose as the first. With a smaller sweep it is centred on the `+x` direction, so the wall `x = 0` is never in view.

Rendering: per-pixel ray cast against the six planes, texture sampled with `cv2.remap`. Video written with `cv2.VideoWriter` (`mp4v`).

- [ ] **Step 1: Write the failing tests**

```python
def test_scene_writes_video_and_truth(tmp_path):
    truth = synth.render_scene(synth.SceneSpec(n_frames=8), tmp_path)
    cap = cv2.VideoCapture(str(tmp_path / "video.mp4"))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 8
    assert truth["room_cm"] == [400, 300, 250]
    assert set(truth["marker_dists_cm"]) == {"0-1", "0-2", "1-2"}
    assert truth["end_start_gap_cm"] < 0.01
    assert json.loads((tmp_path / "truth.json").read_text()) == truth

def test_all_three_markers_are_detectable(tmp_path):
    synth.render_scene(synth.SceneSpec(n_frames=24), tmp_path)
    seen = set()   # read every frame, detect DICT_4X4_50, collect ids
    ...
    assert seen == {0, 1, 2}

def test_partial_sweep_leaves_a_gap_and_an_unfilmed_wall(tmp_path):
    truth = synth.render_scene(synth.SceneSpec(sweep_deg=250, n_frames=8), tmp_path)
    assert truth["end_start_gap_cm"] > 50
    assert truth["unfilmed_wall_centre_cm"] == [0, 150, 125]

def test_without_markers_none_are_detected(tmp_path):
    ...  # with_markers=False, n_frames=24 -> seen == set()
```

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_synth.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `synth.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add synthetic room renderer".

---

### Task 3: Video to frames

**Files:**
- Create: `scanner/src/roomscan/frames.py`
- Test: `scanner/tests/test_frames.py`

**Interfaces:**
- Produces:
  - `frames.VideoError(Exception)`.
  - `frames.FrameSet` data class: `dir: Path`, `names: list[str]` (in time order, `000000.jpg` style), `candidates: int`, `dropped_blurry: int`, `video_fps: float`, `size: tuple[int, int]` (width, height of saved frames).
  - `frames.extract_frames(video: Path, out_dir: Path, fps: float = 3.0, max_frames: int = 400, max_side: int = 1600, blur_ratio: float = 0.3) -> FrameSet`.

Behaviour: split the video into time windows of `1 / fps` seconds. In each window keep the sharpest frame (variance of the Laplacian). If that gives more than `max_frames`, widen the windows until it fits. Then drop frames whose sharpness is below `blur_ratio` times the median sharpness. Downscale so the long side is at most `max_side`, keeping aspect. Raise `VideoError` with a one-line message if the file is missing, cannot be opened, or yields fewer than 10 frames.

- [ ] **Step 1: Write the failing tests**

```python
def test_extracts_one_sharp_frame_per_window(tmp_path):      # 40-frame 10 fps synthetic clip, fps=5
    fs = frames.extract_frames(clip, tmp_path / "f", fps=5)
    assert len(fs.names) == 20 and fs.names == sorted(fs.names)
    assert fs.size == (640, 480)

def test_blurry_frames_are_dropped_and_counted(tmp_path):    # clip with 6 heavily blurred windows
    assert fs.dropped_blurry == 6 and len(fs.names) == fs.candidates - 6

def test_max_frames_cap(tmp_path):
    assert len(frames.extract_frames(clip, out, fps=10, max_frames=12).names) <= 12

def test_portrait_video_keeps_its_shape(tmp_path):           # 480x640 clip
    assert fs.size == (480, 640)

def test_long_side_is_capped(tmp_path):
    assert max(frames.extract_frames(clip, out, max_side=320).size) == 320

@pytest.mark.parametrize("bad", ["missing.mp4", "not_a_video.mp4", "three_frames.mp4"])
def test_bad_video_raises_video_error(bad, ...):
    with pytest.raises(frames.VideoError): ...
```

Test clips are built in the test file with `cv2.VideoWriter` from random-texture images.

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_frames.py -v`.
- [ ] **Step 3: Implement `frames.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add frame extraction with blur filtering".

---

### Task 4: Camera solve

**Files:**
- Create: `scanner/src/roomscan/sfm.py`, `scanner/tests/conftest.py`
- Test: `scanner/tests/test_sfm.py`

**Interfaces:**
- Consumes: `frames.FrameSet`, `synth.render_scene`.
- Produces:
  - `sfm.ReconstructionFailed(Exception)`.
  - `sfm.make_pairs(n: int, loop: bool, window: int = 8, far: tuple[int, ...] = (16, 32), loop_span: int = 10) -> list[tuple[int, int]]`. Always: `(i, i + k)` for `k` in `1..window` and in `far`. With `loop=True` also every pair between the first `loop_span` and last `loop_span` frames. Pairs are `i < j`, unique, sorted.
  - `sfm.Solve` data class: `all_names: list[str]`, `names: list[str]` (registered, time order), `cam_from_world: dict[str, np.ndarray]` (3x4), `centres: dict[str, np.ndarray]`, `width: int`, `height: int`, `camera_model: str`, `camera_params: list[float]`, `points: np.ndarray` (M,3), `colors: np.ndarray` (M,3 uint8), `reproj_error: float`, `n_models: int`, `model_dir: Path | None`.
  - `Solve.normalize(pts_px: np.ndarray) -> np.ndarray` pixel to undistorted normalised camera coordinates, `(N, 2)`.
  - `Solve.project(world: np.ndarray, name: str) -> tuple[np.ndarray, np.ndarray]` returns pixel positions `(N, 2)` and depths `(N,)`.
  - `Solve.transformed(s: float, R: np.ndarray, t: np.ndarray) -> Solve` the same solve in a new world frame (`X' = s R X + t`); `model_dir` carried over unchanged.
  - `sfm.solve(frame_set: FrameSet, work_dir: Path, loop: bool) -> Solve`. Uses the largest model. Raises `ReconstructionFailed` when COLMAP returns no model or the largest has fewer than 5 registered frames.
  - `conftest.py` session fixtures: `scene_full` and `scene_partial`, each a namespace with `dir`, `truth`, `frames` (FrameSet), `closed` (Solve), `open` (Solve). `scene_full` is `SceneSpec()`; `scene_partial` is `SceneSpec(sweep_deg=250)`. Frames extracted with `fps=10` so all 60 are kept.

COLMAP settings (from the spike): camera mode `SINGLE`, model `SIMPLE_RADIAL`; `sift.max_num_features = 4000` (2000 when the frame long side is under 800); matching through `ImportedPairingOptions` with a pairs file from `make_pairs`; mapper `ba_global_frames_ratio = 1.4`, `ba_global_points_ratio = 1.4`, `ba_local_max_num_iterations = 15`, `ba_global_max_num_iterations = 20`, `ba_global_max_refinements = 2`.

- [ ] **Step 1: Write the failing tests**

```python
def test_make_pairs_open_has_no_far_apart_pairs():
    pairs = sfm.make_pairs(100, loop=False)
    assert max(j - i for i, j in pairs) == 32
    assert (0, 1) in pairs and (0, 8) in pairs and (0, 9) not in pairs

def test_make_pairs_loop_links_start_to_end():
    pairs = sfm.make_pairs(100, loop=True)
    assert (0, 99) in pairs and (9, 90) in pairs and (10, 99) not in pairs
    assert len(pairs) == len(set(pairs)) and all(i < j for i, j in pairs)

@pytest.mark.slow
def test_full_scene_registers_every_frame(scene_full):
    s = scene_full.closed
    assert len(s.names) == len(s.all_names) == 60
    assert s.reproj_error < 1.0 and len(s.points) > 3000
    assert s.colors.dtype == np.uint8 and s.colors.shape == s.points.shape

@pytest.mark.slow
def test_solve_matches_truth_up_to_similarity(scene_full):
    # fit_similarity(solved centres -> truth centres); residual RMS < 1.0 cm

@pytest.mark.slow
def test_project_and_normalize_agree(scene_full):
    # project a solved point into a frame, normalize the pixel, compare with cam_from_world @ X

@pytest.mark.slow
def test_featureless_frames_raise_reconstruction_failed(tmp_path):
    # 12 flat grey frames -> pytest.raises(sfm.ReconstructionFailed)
```

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_sfm.py -v`.
- [ ] **Step 3: Implement `sfm.py` and the fixtures.**
- [ ] **Step 4: Run the tests.** Expected: PASS, and the whole file under 4 minutes.
- [ ] **Step 5: Commit** "Add COLMAP camera solve with open and closed pairing".

---

### Task 5: Markers and scale

**Files:**
- Create: `scanner/src/roomscan/markers.py`, `scanner/src/roomscan/scale.py`
- Test: `scanner/tests/test_markers.py`, `scanner/tests/test_scale.py`

**Interfaces:**
- Consumes: `sfm.Solve`, `frames.FrameSet`.
- Produces:
  - `markers.Marker` data class: `id: int`, `corners: np.ndarray` (4,3), `centre: np.ndarray` (3,), `edge: float` (mean of four edges), `n_frames: int`.
  - `markers.find_markers(solve: Solve, frames_dir: Path, min_frames: int = 3) -> tuple[dict[int, Marker], dict[int, int]]`. Second value maps every detected id to the number of frames it was seen in, including ids rejected for being under `min_frames`. Triangulation is linear (DLT) on normalised coordinates, in the solve's own units.
  - `markers.write_marker_pages(out_dir: Path, ids: tuple[int, ...] = (0, 1, 2), dpi: int = 300) -> list[Path]` one A4-proportioned PNG per id: a 16 cm marker, white margin, the text `roomscan marker <id>` and `measure this black edge with a ruler`.
  - `scale.parse_dist(text: str) -> tuple[tuple[int, int], float]` parses `"0-1=260.2"` to `((0, 1), 260.2)` with the ids sorted. Raises `ValueError` on malformed text, a non-positive distance, or the same id twice.
  - `scale.ScaleResult` data class: `status: str` (`"ok"`, `"no_independent_check"`, `"unknown"`), `factor: float | None` (cm per solve unit), `basis: tuple[int, int] | None`, `checks: list[dict]` (each `pair`, `measured_cm`, `computed_cm`, `error_cm`, `error_pct`), `edge_checks: list[dict]` (each `id`, `measured_cm`, `computed_cm`, `error_pct`), `unused: list[dict]` (each `pair`, `reason`), `markers_found: list[int]`, `markers_rejected: dict[int, int]`.
  - `scale.compute_scale(found: dict[int, Marker], seen: dict[int, int], dists: dict[tuple[int, int], float], edge_cm: float | None) -> ScaleResult`. The basis is the longest tape distance whose two markers were both found. `status` is `"unknown"` with no usable distance, `"no_independent_check"` with exactly one, `"ok"` with two or more.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.slow
def test_finds_all_three_markers_in_full_scene(scene_full):
    found, seen = markers.find_markers(scene_full.closed, scene_full.frames.dir)
    assert set(found) == {0, 1, 2} and all(m.n_frames >= 3 for m in found.values())

@pytest.mark.slow
def test_scale_from_longest_distance_and_checks_within_half_percent(scene_full):
    d = {tuple(map(int, k.split("-"))): v for k, v in scene_full.truth["marker_dists_cm"].items()}
    found, seen = markers.find_markers(scene_full.closed, scene_full.frames.dir)
    r = scale.compute_scale(found, seen, d, edge_cm=18.0)
    assert r.status == "ok" and r.basis == max(d, key=d.get)
    assert len(r.checks) == 2 and all(abs(c["error_pct"]) < 0.5 for c in r.checks)
    assert len(r.edge_checks) == 3 and all(abs(c["error_pct"]) < 5 for c in r.edge_checks)

@pytest.mark.slow
def test_wrong_scale_would_be_caught(scene_full):
    # feed one tape distance 5% too long as a check distance -> that check's error_pct is about -5

def test_marker_seen_in_too_few_frames_is_rejected():        # hand-built Solve and frames, 2 sightings
    assert 1 not in found and seen[1] == 2

def test_no_markers_gives_unknown_scale():
    r = scale.compute_scale({}, {}, {(0, 1): 260.0}, None)
    assert r.status == "unknown" and r.factor is None
    assert r.unused == [{"pair": [0, 1], "reason": "marker 0 and marker 1 not found"}]

def test_two_markers_one_distance_has_no_independent_check():   # hand-built Marker objects
    assert r.status == "no_independent_check" and r.checks == []

def test_distance_naming_unseen_marker_is_listed_unused():
    # found {0, 1}, dists {(0,1): 200, (0,2): 300} -> unused has pair [0, 2], reason "marker 2 not found"

@pytest.mark.parametrize("bad", ["0-1", "0-1=abc", "0-0=10", "0-1=0", "0-1=-5", "a-b=3", ""])
def test_parse_dist_rejects_bad_input(bad):
    with pytest.raises(ValueError): scale.parse_dist(bad)

def test_parse_dist_sorts_ids():
    assert scale.parse_dist("2-0=371.5") == ((0, 2), 371.5)

def test_marker_pages_are_detectable(tmp_path):
    # write pages, read each PNG back, detect exactly the expected id
```

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_markers.py tests/test_scale.py -v`.
- [ ] **Step 3: Implement `markers.py` and `scale.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add marker triangulation and tape-distance scale".

---

### Task 6: Drift

**Files:**
- Create: `scanner/src/roomscan/drift.py`
- Test: `scanner/tests/test_drift.py`

**Interfaces:**
- Consumes: `sfm.Solve`, `geometry.fit_similarity`.
- Produces:
  - `drift.DriftResult` data class: `drift: float | None`, `end_start_offset: float`, `path_length: float`, `drift_pct_of_path: float | None`, `note: str`. All lengths in the closed solve's units.
  - `drift.measure_drift(closed: Solve, open_: Solve | None) -> DriftResult`.

Method: `end_start_offset` is the distance between the first and last registered camera centres of the closed solve. `path_length` is the summed distance between consecutive closed centres. For drift, take frames registered in both solves; fit a similarity from open to closed centres using the first third of those frames; apply it to the open solve's last common frame; `drift` is its distance from the closed solve's position for that frame. If `open_` is `None` or fewer than 9 frames are common, `drift` is `None` and `note` says why.

- [ ] **Step 1: Write the failing tests**

```python
def test_identical_solves_have_zero_drift():                 # hand-built Solve on a circle
    r = drift.measure_drift(s, s)
    assert r.drift < 1e-9 and abs(r.path_length - expected) < 1e-6

def test_known_bend_in_open_solve_is_measured():
    # open = closed with the last two thirds of the path sheared so the end moves by exactly 4.0 units
    assert abs(r.drift - 4.0) < 0.05

def test_open_solve_in_another_frame_and_scale_gives_same_drift():
    # apply a similarity to the open solve; drift unchanged within 1e-6

def test_missing_open_solve_reports_none_with_note():
    r = drift.measure_drift(s, None)
    assert r.drift is None and "open solve" in r.note

@pytest.mark.slow
def test_closed_loop_scene_offset_near_zero_and_drift_small(scene_full):
    # scaled to cm with truth: end_start_offset < 1.0, 0 <= drift < 5.0

@pytest.mark.slow
def test_open_path_scene_offset_matches_true_gap(scene_partial):
    # abs(end_start_offset_cm - truth["end_start_gap_cm"]) < 2.0
```

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_drift.py -v`.
- [ ] **Step 3: Implement `drift.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add open-versus-closed drift measurement".

---

### Task 7: Coverage

**Files:**
- Create: `scanner/src/roomscan/coverage.py`
- Test: `scanner/tests/test_coverage.py`

**Interfaces:**
- Consumes: `sfm.Solve` already in the output frame (Z up, centimetres or arbitrary units).
- Produces:
  - `coverage.Bin` data class: `azimuth_deg: float` (bin centre, 0 is the first frame's viewing direction, increasing clockwise seen from above), `elevation_deg: float` (bin centre), `label: str`, `points: int`, `frames_seeing: int`, `centre: list[float]` (the estimated surface point).
  - `coverage.CoverageResult` data class: `not_filmed: list[Bin]`, `few_points: list[Bin]`, `n_bins: int`, `filmed_fraction: float`.
  - `coverage.measure_coverage(solve: Solve, az_bins: int = 12, el_bins: int = 6, min_frames: int = 3, sparse_ratio: float = 0.1) -> CoverageResult`.
  - `coverage.bin_for_direction(solve: Solve, world_point: np.ndarray, az_bins: int = 12, el_bins: int = 6) -> tuple[int, int]` the `(az_index, el_index)` of the bin a world point falls in, for tests and the viewer.

Method: directions are taken from the centroid of the camera centres. The sphere is cut into `az_bins x el_bins` equal-angle bins. Each bin gets a surface point: centroid plus the bin's centre direction times the median range of the bin's points, or the median range of all points when the bin has fewer than 5. A bin is filmed when its surface point projects inside the image, in front of the camera, for at least `min_frames` frames. Not filmed: every other bin. Few points: filmed bins whose points per steradian are below `sparse_ratio` times the median over filmed bins. `label` is plain language built from the two angles, for example `"to the right of the starting view, at eye level"` or `"behind the starting view, ceiling"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_labels_are_plain_language():
    assert coverage.describe(0, 0) == "straight ahead of the starting view, at eye level"
    assert coverage.describe(180, 75) == "behind the starting view, ceiling"
    assert coverage.describe(90, -75) == "to the right of the starting view, floor"

def test_bins_cover_the_sphere_once():                       # hand-built Solve, points on a sphere
    r = coverage.measure_coverage(s)
    assert r.n_bins == 72

def test_direction_with_no_camera_looking_is_not_filmed():   # hand-built cameras all facing +x
    # the bin behind them is in not_filmed and not in few_points

@pytest.mark.slow
def test_blank_wall_is_few_points_not_unfilmed(scene_full_cm):
    b = coverage.bin_for_direction(solve, blank_wall_centre)
    assert b in few and b not in unfilmed

@pytest.mark.slow
def test_unfilmed_wall_is_not_filmed(scene_partial_cm):
    b = coverage.bin_for_direction(solve, unfilmed_wall_centre)
    assert b in unfilmed and b not in few

@pytest.mark.slow
def test_textured_marker_wall_is_in_neither_list(scene_full_cm):
    ...
```

`scene_full_cm` and `scene_partial_cm` are fixtures added to `conftest.py`: the closed solve mapped onto the truth frame with `fit_similarity` on camera centres, so truth wall positions can be used directly. `coverage.describe(azimuth_deg, elevation_deg) -> str` is the labelling function.

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_coverage.py -v`.
- [ ] **Step 3: Implement `coverage.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add coverage report separating unfilmed from featureless areas".

---

### Task 8: Outputs, pipeline and command line

**Files:**
- Create: `scanner/src/roomscan/report.py`, `scanner/src/roomscan/viewer.py`, `scanner/src/roomscan/pipeline.py`, `scanner/src/roomscan/cli.py`
- Test: `scanner/tests/test_report.py`, `scanner/tests/test_viewer.py`, `scanner/tests/test_pipeline.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `report.build_report(...) -> dict` and `report.render_text(report: dict) -> str`.
  - `viewer.write_viewer(path: Path, xyz: np.ndarray, rgb: np.ndarray, camera_path: np.ndarray, markers: dict[int, np.ndarray], units: str, max_points: int = 300_000) -> None`. One self-contained HTML file: hand-written WebGL, no external scripts, data embedded as base64. One-finger or mouse drag orbits, pinch or wheel zooms. Shows the camera path as a line and marker centres as labelled dots. Subsamples above `max_points` and says so on the page.
  - `pipeline.ScanOptions` data class: `video: Path`, `out: Path`, `dists: dict[tuple[int, int], float]`, `edge_cm: float | None`, `fps: float = 3.0`, `max_frames: int = 400`, `max_side: int = 1600`, `skip_drift: bool = False`.
  - `pipeline.run_scan(opts: ScanOptions, log: Callable[[str], None] = print) -> dict` returns the report dict.
  - `cli.main(argv: list[str] | None = None) -> int`.

**Command line:**

```
roomscan scan VIDEO --out DIR [--dist A-B=CM]... [--edge CM] [--fps 3] [--max-frames 400] [--max-side 1600] [--skip-drift]
roomscan markers --out DIR
```

Exit codes: `0` success (including scale unknown), `2` bad input or video, `3` could not reconstruct. Errors print one line starting `error:` to stderr. `--dist` values are parsed before any processing.

**Output frame:** Z up, from the mean of the cameras' up directions. Origin at the centroid of camera centres. Units centimetres when scale is known, otherwise solve units.

**Output folder:** `room.ply`, `report.json`, `report.txt`, `viewer.html`, `colmap/frames/` (the extracted frames), `colmap/sparse/` (the closed model in COLMAP's own files and units). The open solve's working files are deleted. On exit code 3 the folder holds only `report.txt` and `report.json` stating the failure.

**`report.json` keys:** `status` (`"ok"` or `"failed"`), `failure` (text or null), `units` (`"cm"` or `"arbitrary"`), `inputs` (video name, dists, edge, options), `versions` (roomscan, pycolmap, opencv, numpy, python), `frames` (`candidates`, `dropped_blurry`, `used`, `placed`, `placed_pct`), `reprojection_error_px`, `models_found`, `points`, `scale` (the `ScaleResult` fields), `drift` (`drift_cm`, `drift_pct_of_path`, `end_start_offset_cm`, `path_length_cm`, `note`; values in solve units with `units` saying so when scale is unknown), `coverage` (`filmed_fraction`, `not_filmed`, `few_points`), `transform` (`scale`, `rotation`, `translation` from COLMAP's frame to the output frame), `checks` (list of `name`, `value`, `mark`, `threshold`), `thresholds_provisional: true`.

**`report.txt`:** a header with the overall line, then one line per check with its mark (`PASS`, `MARGINAL`, `WARN`, or `n/a`) and the threshold used, then the two coverage lists in plain language, then what was not checked and why. When scale is unknown the first line after the header is `SCALE UNKNOWN: lengths below are not real units.`

- [ ] **Step 1: Write the failing tests**

```python
def test_marks_follow_the_thresholds():
    assert report.mark_scale(0.4) == "PASS" and report.mark_scale(-1.0) == "PASS"
    assert report.mark_scale(2.0) == "MARGINAL" and report.mark_scale(-3.1) == "WARN"
    assert report.mark_placed(90.0) == "PASS" and report.mark_placed(89.9) == "WARN"

def test_text_says_scale_unknown_first():                     # hand-built report dict
    assert report.render_text(r).splitlines()[2].startswith("SCALE UNKNOWN")

def test_text_keeps_the_two_coverage_lists_apart():
    # "Not filmed" and "Filmed but few points" are separate headed sections

def test_viewer_is_self_contained(tmp_path):
    viewer.write_viewer(p, xyz, rgb, path, {0: np.zeros(3)}, "cm")
    html = p.read_text()
    assert "<script src" not in html and "http://" not in html and "https://" not in html
    assert "getContext" in html and 'name="viewport"' in html

def test_viewer_subsamples_and_says_so(tmp_path):            # 1000 points, max_points=100
    assert "showing 100 of 1,000 points" in html

def test_viewer_runs_in_a_real_browser(tmp_path):            # Playwright via node, skipped if unavailable
    # page loads with no console errors and the canvas is not blank

@pytest.mark.slow
def test_scan_full_scene_end_to_end(tmp_path, scene_full):
    code = cli.main(["scan", video, "--out", out, "--dist", ..., "--edge", "18", "--fps", "10"])
    assert code == 0
    for f in ("room.ply", "report.json", "report.txt", "viewer.html", "colmap/sparse", "colmap/frames"):
        assert (out / f).exists()
    r = json.loads((out / "report.json").read_text())
    assert r["units"] == "cm" and r["frames"]["placed_pct"] == 100.0
    assert all(abs(c["error_pct"]) < 0.5 for c in r["scale"]["checks"])
    assert r["drift"]["drift_cm"] is not None and r["drift"]["end_start_offset_cm"] < 1.0
    assert r["drift"]["drift_cm"] != r["drift"]["end_start_offset_cm"]
    xyz, rgb = ply.read_ply(out / "room.ply")
    # room extent: 2nd to 98th percentile spans within 5% of 400, 300, 250 cm (sorted), Z span is the 250

@pytest.mark.slow
def test_scan_partial_scene_reports_gap_and_unfilmed_wall(tmp_path, scene_partial):
    # end_start_offset_cm within 2 cm of truth gap; coverage.not_filmed non-empty and includes "behind the starting view"

@pytest.mark.slow
def test_scan_without_dists_is_scale_unknown(tmp_path, scene_full):
    # exit 0, units "arbitrary", scale.status "unknown", report.txt has SCALE UNKNOWN, room.ply still written

@pytest.mark.slow
def test_scan_with_unseen_marker_distance_lists_it_unused(tmp_path, scene_full):
    # --dist 0-7=100 -> scale.unused has pair [0, 7]

def test_bad_dist_exits_2_before_processing(tmp_path, capsys):
    assert cli.main(["scan", "nope.mp4", "--out", str(tmp_path), "--dist", "0-0=5"]) == 2
    assert capsys.readouterr().err.startswith("error:")

def test_missing_video_exits_2(tmp_path, capsys): ...

@pytest.mark.slow
def test_featureless_video_exits_3_with_failure_report(tmp_path):
    # exit 3; report.json status "failed"; no room.ply, no viewer.html

def test_markers_command_writes_three_pages(tmp_path):
    assert cli.main(["markers", "--out", str(tmp_path)]) == 0 and len(list(tmp_path.glob("*.png"))) == 3
```

To keep the end-to-end tests from repeating the solve, `run_scan` accepts the fixtures' cached work through an internal `_precomputed` argument (`frames`, `closed`, `open`); one test (`test_scan_full_scene_end_to_end`) runs with nothing precomputed.

- [ ] **Step 2: Run to see them fail.** `pytest tests/test_report.py tests/test_viewer.py tests/test_pipeline.py -v`.
- [ ] **Step 3: Implement the four modules.**
- [ ] **Step 4: Run the whole suite.** `pytest`. Expected: PASS.
- [ ] **Step 5: Look at the result.** Open the full-scene `viewer.html` in the pre-installed browser at a phone viewport, take a screenshot, and confirm the room, camera path and markers are visible. Read `report.txt` end to end for sense.
- [ ] **Step 6: Commit** "Add report, viewer, pipeline and command line".

---

### Task 9: README

**Files:**
- Create: `scanner/README.md`
- Modify: `.gitkeep` (delete)

Contents, in this order: what it does in three lines; install (Python 3.10+, virtual environment, `pip install -e .`), with Windows and macOS/Linux command variants; print the markers (`roomscan markers`), measure one edge, tape them up, measure the three centre-to-centre distances; filming guide (landscape, slow, lights on, lock exposure if the phone allows, keep moving sideways rather than spinning on the spot, end where you started, 1 to 2 minutes per room, keep all three markers in view at some point for several seconds each); run the scan, with a full example command; how to read `report.txt` line by line; opening `room.ply` in Blender (import scale 0.01 because the file is in centimetres); known limits copied from the spec's non-goals; what has and has not been verified (verified on a synthetic room in the build environment; not yet run on real footage or on Windows).

- [ ] **Step 1: Write the README.**
- [ ] **Step 2: Follow its install and scan commands exactly in a fresh virtual environment** against the synthetic full scene. Expected: exit 0 and the five outputs.
- [ ] **Step 3: Commit** "Add scanner README".

---

## Self-review notes

- Spec goals 1 to 4 and 6: Tasks 2 to 8. Goal 5 (folder ready for a splat trainer): `colmap/` in Task 8.
- Spec checks: frames placed and reprojection error (Tasks 4, 8), drift and end-to-start offset reported separately (Tasks 6, 8), scale check and edge check (Task 5), two coverage lists (Task 7), fewer-than-two and exactly-two marker cases (Task 5), thresholds (Task 8), install by README (Task 9).
- Spec synthetic tests: marker distance (Task 5), closed and open loop offset (Task 6), unfilmed wall and blank wall (Task 7), drift separate from offset (Task 8), no markers means scale unknown (Tasks 5, 8), valid PLY (Tasks 1, 8).
- Departure from the spec's wording: coverage uses direction bins around the camera path instead of cells in a bounding box, because COLMAP's frame has no reliable box orientation. The spec leaves cell layout to the builder and the required tests are unchanged.
- Acceptance items that need Frank (real room, Blender) cannot be closed in the build environment and are listed in the README as not yet verified.
