import cv2
import numpy as np
import pytest

from roomscan import frames


def make_clip(path, n, size=(640, 480), fps=10.0, blurred=()):
    """A test video of sharp random-texture frames; `blurred` frame indices are smeared."""
    rng = np.random.default_rng(0)
    w, h = size
    base = rng.integers(0, 255, (h + 200, w + 200, 3), dtype=np.uint8)
    base = cv2.resize(cv2.resize(base, None, fx=0.25, fy=0.25), (w + 200, h + 200), interpolation=cv2.INTER_NEAREST)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    assert writer.isOpened()
    for i in range(n):
        frame = base[i : i + h, i : i + w].copy()
        if i in blurred:
            frame = cv2.GaussianBlur(frame, (0, 0), 12)
        writer.write(frame)
    writer.release()
    return path


def test_extracts_one_sharp_frame_per_window(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 40)
    fs = frames.extract_frames(clip, tmp_path / "f", fps=5)
    assert len(fs.names) == 20 and fs.names == sorted(fs.names)
    assert fs.names[0] == "000000.jpg"
    assert fs.size == (640, 480)
    assert fs.candidates == 20 and fs.dropped_blurry == 0
    assert abs(fs.video_fps - 10.0) < 0.01
    assert sorted(p.name for p in fs.dir.iterdir()) == fs.names
    assert cv2.imread(str(fs.dir / fs.names[3])).shape == (480, 640, 3)


def test_blurry_frames_are_dropped_and_counted(tmp_path):
    # windows of two frames at fps=5; blur both frames of six windows
    blurred = {i for w in (2, 5, 8, 11, 14, 17) for i in (2 * w, 2 * w + 1)}
    clip = make_clip(tmp_path / "c.mp4", 40, blurred=blurred)
    fs = frames.extract_frames(clip, tmp_path / "f", fps=5)
    assert fs.candidates == 20
    assert fs.dropped_blurry == 6 and len(fs.names) == fs.candidates - 6


def test_sharpest_frame_in_a_window_is_the_one_kept(tmp_path):
    # blur only the first frame of every window: nothing should be dropped
    clip = make_clip(tmp_path / "c.mp4", 40, blurred=set(range(0, 40, 2)))
    fs = frames.extract_frames(clip, tmp_path / "f", fps=5)
    assert fs.dropped_blurry == 0 and len(fs.names) == 20


def test_max_frames_cap(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 40)
    fs = frames.extract_frames(clip, tmp_path / "f", fps=10, max_frames=12)
    assert 10 <= len(fs.names) <= 12


def test_portrait_video_keeps_its_shape(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 20, size=(480, 640))
    fs = frames.extract_frames(clip, tmp_path / "f", fps=10)
    assert fs.size == (480, 640)
    assert cv2.imread(str(fs.dir / fs.names[0])).shape == (640, 480, 3)


def test_long_side_is_capped(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 20)
    fs = frames.extract_frames(clip, tmp_path / "f", fps=10, max_side=320)
    assert fs.size == (320, 240)


def test_rerun_into_same_folder_leaves_no_stale_frames(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 40)
    frames.extract_frames(clip, tmp_path / "f", fps=10)
    fs = frames.extract_frames(clip, tmp_path / "f", fps=5)
    assert sorted(p.name for p in fs.dir.iterdir()) == fs.names and len(fs.names) == 20


@pytest.mark.parametrize("bad", ["missing.mp4", "not_a_video.mp4", "three_frames.mp4"])
def test_bad_video_raises_video_error(bad, tmp_path):
    (tmp_path / "not_a_video.mp4").write_text("this is not a video")
    make_clip(tmp_path / "three_frames.mp4", 3)
    with pytest.raises(frames.VideoError) as err:
        frames.extract_frames(tmp_path / bad, tmp_path / "f")
    assert "\n" not in str(err.value) and bad in str(err.value)
