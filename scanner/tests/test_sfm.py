import cv2
import numpy as np
import pytest

from roomscan import frames, geometry, sfm


def test_make_pairs_open_has_no_far_apart_pairs():
    pairs = sfm.make_pairs(100, loop=False)
    assert max(j - i for i, j in pairs) == 32
    assert (0, 1) in pairs and (0, 8) in pairs and (0, 9) not in pairs
    assert (0, 16) in pairs and (0, 32) in pairs


def test_make_pairs_loop_links_start_to_end():
    pairs = sfm.make_pairs(100, loop=True)
    assert (0, 99) in pairs and (9, 90) in pairs and (10, 99) not in pairs
    assert len(pairs) == len(set(pairs)) and all(i < j for i, j in pairs)
    assert pairs == sorted(pairs)


def test_make_pairs_short_sequence_has_no_duplicates():
    pairs = sfm.make_pairs(12, loop=True)
    assert len(pairs) == len(set(pairs)) and all(0 <= i < j < 12 for i, j in pairs)


def _toy_solve():
    # one pinhole camera at (1, 2, 3) looking down +x in the world
    R = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]])  # rows: cam x, y, z in world
    c = np.array([1.0, 2.0, 3.0])
    return sfm.Solve(
        all_names=["a.jpg"],
        names=["a.jpg"],
        cam_from_world={"a.jpg": np.hstack([R, (-R @ c)[:, None]])},
        centres={"a.jpg": c},
        width=640,
        height=480,
        camera_model="SIMPLE_PINHOLE",
        camera_params=[500.0, 320.0, 240.0],
        points=np.array([[11.0, 2.0, 3.0], [6.0, 1.0, 3.0]]),
        colors=np.zeros((2, 3), np.uint8),
        reproj_error=0.0,
        n_models=1,
        model_dir=None,
    )


def test_project_puts_a_point_ahead_at_the_image_centre():
    px, depth = _toy_solve().project(np.array([[11.0, 2.0, 3.0], [6.0, 1.0, 3.0]]), "a.jpg")
    assert np.allclose(px[0], [320, 240]) and np.isclose(depth[0], 10.0)
    assert np.allclose(px[1], [320 + 500 * 1 / 5, 240]) and np.isclose(depth[1], 5.0)


def test_project_marks_points_behind_the_camera():
    px, depth = _toy_solve().project(np.array([[-5.0, 2.0, 3.0]]), "a.jpg")
    assert depth[0] < 0 and np.isnan(px[0]).all()


def test_normalize_inverts_project():
    s = _toy_solve()
    px, depth = s.project(s.points, "a.jpg")
    cam = s.points @ s.cam_from_world["a.jpg"][:, :3].T + s.cam_from_world["a.jpg"][:, 3]
    assert np.allclose(s.normalize(px), cam[:, :2] / cam[:, 2:3])


def test_transformed_keeps_projections_and_moves_centres():
    s = _toy_solve()
    R = geometry.rotation_to_z_up(np.array([0.6, 0.0, 0.8]))
    t = np.array([5.0, -1.0, 2.0])
    s2 = s.transformed(3.0, R, t)
    assert np.allclose(s2.centres["a.jpg"], 3.0 * R @ s.centres["a.jpg"] + t)
    assert np.allclose(s2.points, geometry.apply_similarity(s.points, 3.0, R, t))
    px, depth = s.project(s.points, "a.jpg")
    px2, depth2 = s2.project(s2.points, "a.jpg")
    assert np.allclose(px, px2) and np.allclose(depth2, 3.0 * depth)
    assert np.allclose(s.centres["a.jpg"], [1.0, 2.0, 3.0])  # the original is untouched


@pytest.mark.slow
def test_full_scene_registers_every_frame(scene_full):
    s = scene_full.closed
    assert len(s.names) == len(s.all_names) == 60
    assert s.names == s.all_names
    assert s.n_models == 1
    assert s.reproj_error < 1.0 and len(s.points) > 3000
    assert s.colors.dtype == np.uint8 and s.colors.shape == s.points.shape
    assert (s.model_dir / "images.bin").exists()


@pytest.mark.slow
def test_solve_matches_truth_up_to_similarity(scene_full, scene_full_cm):
    truth = np.array(scene_full.truth["camera_centres_cm"])
    solved = np.array([scene_full_cm.centres[n] for n in scene_full_cm.names])
    rms = np.sqrt(((solved - truth) ** 2).sum(axis=1).mean())
    assert rms < 1.0


@pytest.mark.slow
def test_open_solve_also_registers_every_frame(scene_full):
    assert len(scene_full.open.names) == 60


@pytest.mark.slow
def test_project_and_normalize_agree_on_a_real_solve(scene_full):
    s = scene_full.closed
    name = s.names[10]
    px, depth = s.project(s.points, name)
    inside = (depth > 0) & (px[:, 0] > 0) & (px[:, 0] < s.width) & (px[:, 1] > 0) & (px[:, 1] < s.height)
    assert inside.sum() > 100
    pts = s.points[inside]
    cam = pts @ s.cam_from_world[name][:, :3].T + s.cam_from_world[name][:, 3]
    assert np.allclose(s.normalize(px[inside]), cam[:, :2] / cam[:, 2:3], atol=1e-6)


@pytest.mark.slow
def test_featureless_frames_raise_reconstruction_failed(tmp_path):
    d = tmp_path / "frames"
    d.mkdir()
    names = [f"{i:06d}.jpg" for i in range(12)]
    for n in names:
        cv2.imwrite(str(d / n), np.full((240, 320, 3), 128, np.uint8))
    fs = frames.FrameSet(dir=d, names=names, candidates=12, dropped_blurry=0, video_fps=10.0, size=(320, 240))
    with pytest.raises(sfm.ReconstructionFailed):
        sfm.solve(fs, tmp_path / "work", loop=True)
