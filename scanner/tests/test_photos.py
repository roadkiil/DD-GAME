import shutil

import cv2
import numpy as np
import pytest

from roomscan import frames, photos, pipeline, sfm


def picture(seed: int, w: int = 800, h: int = 600) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return cv2.resize(rng.integers(0, 255, (h // 20, w // 20, 3), dtype=np.uint8), (w, h))


def save(path, image):
    ok, data = cv2.imencode(path.suffix, image)
    assert ok
    data.tofile(str(path))


def folder_of(tmp_path, count, **kw):
    d = tmp_path / "shots"
    d.mkdir()
    for i in range(count):
        save(d / f"IMG_{i:03d}.{'png' if i % 4 == 0 else 'JPG'}", picture(i, **kw))
    return d


def test_import_keeps_name_order_and_shrinks(tmp_path):
    d = folder_of(tmp_path, 12)
    (d / "notes.txt").write_text("not a photo")
    fs = photos.import_photos(d, tmp_path / "out", max_side=400)
    assert fs.names == [f"{i:06d}.jpg" for i in range(12)]
    assert fs.size == (400, 300) and fs.candidates == 12 and fs.dropped_blurry == 0
    first = cv2.imread(str(tmp_path / "out" / "000000.jpg"))
    assert first.shape[:2] == (300, 400)
    # name order is kept: output 0 is IMG_000, output 5 is IMG_005
    want = cv2.resize(picture(5), (400, 300), interpolation=cv2.INTER_AREA).astype(float)
    got = cv2.imread(str(tmp_path / "out" / "000005.jpg")).astype(float)
    assert np.abs(got - want).mean() < 12


def test_small_photos_are_not_enlarged(tmp_path):
    fs = photos.import_photos(folder_of(tmp_path, 10, w=320, h=240), tmp_path / "out", max_side=1600)
    assert fs.size == (320, 240)


def test_too_few_photos_says_how_many(tmp_path):
    with pytest.raises(frames.VideoError) as err:
        photos.import_photos(folder_of(tmp_path, 4), tmp_path / "out")
    assert "4" in str(err.value) and "10" in str(err.value)
    assert not (tmp_path / "out").exists()


def test_heic_only_folder_says_heic_is_not_supported(tmp_path):
    d = tmp_path / "shots"
    d.mkdir()
    for i in range(12):
        (d / f"IMG_{i}.HEIC").write_bytes(b"\x00" * 50)
    with pytest.raises(frames.VideoError) as err:
        photos.import_photos(d, tmp_path / "out")
    assert "HEIC" in str(err.value)


def test_undecodable_photo_is_named(tmp_path):
    d = folder_of(tmp_path, 11)
    (d / "IMG_005.JPG").write_text("this is not a picture")
    with pytest.raises(frames.VideoError) as err:
        photos.import_photos(d, tmp_path / "out")
    assert "IMG_005.JPG" in str(err.value)


def test_mixed_sizes_are_refused(tmp_path):
    d = folder_of(tmp_path, 11)
    save(d / "IMG_900.JPG", picture(99, w=600, h=800))
    with pytest.raises(frames.VideoError) as err:
        photos.import_photos(d, tmp_path / "out")
    assert "800x600" in str(err.value) and "600x800" in str(err.value)


def test_photo_pairs_all_then_sequential():
    assert len(photos.photo_pairs(30)) == 435
    assert len(set(photos.photo_pairs(80))) == 80 * 79 // 2
    assert photos.photo_pairs(81) == sfm.make_pairs(81, loop=False)


@pytest.mark.slow
def test_photo_folder_scans_end_to_end(tmp_path, scene_full):
    photo_dir = tmp_path / "Sam - test room"
    photo_dir.mkdir()
    for i, name in enumerate(scene_full.frames.names[::2]):
        shutil.copy(scene_full.frames.dir / name, photo_dir / f"IMG_{i:04d}.jpg")
    r = pipeline.run_scan(pipeline.ScanOptions(video=photo_dir, out=tmp_path / "scan"), log=lambda _: None)
    assert r["status"] == "ok" and r["frames"]["placed"] >= 27
    assert r["drift"]["drift"] is None and "photos have no walk" in r["drift"]["note"]
    assert (tmp_path / "scan" / "viewer.html").exists()
    assert len(list(photo_dir.iterdir())) == 30  # the originals are untouched


def test_missing_source_is_still_a_clear_error(tmp_path):
    with pytest.raises(frames.VideoError) as err:
        pipeline.run_scan(pipeline.ScanOptions(video=tmp_path / "nope.mp4", out=tmp_path / "scan"), log=lambda _: None)
    assert "not found" in str(err.value)
