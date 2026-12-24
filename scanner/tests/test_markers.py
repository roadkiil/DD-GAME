import cv2
import numpy as np
import pytest

from roomscan import markers, sfm

F, W, H = 500.0, 640, 480
EDGE, DEPTH = 18.0, 100.0


def toy_scene(tmp_path, sightings):
    """Cameras in a row along x, all looking down +z at a wall 100 cm away.

    `sightings` maps marker id -> (centre x on the wall, frame indices it is
    drawn in). Returns (solve, frames_dir, true centres).
    """
    d = tmp_path / "frames"
    d.mkdir()
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    side = int(F * EDGE / DEPTH)  # the marker's size in pixels at this depth
    n = 1 + max(i for _, idxs in sightings.values() for i in idxs)
    names, cam_from_world, centres = [], {}, {}
    for i in range(n):
        c = np.array([10.0 * i, 0.0, 0.0])
        img = np.full((H, W, 3), 255, np.uint8)
        for marker_id, (x_wall, idxs) in sightings.items():
            if i not in idxs:
                continue
            u = W / 2 + F * (x_wall - c[0]) / DEPTH
            x0, y0 = int(round(u - side / 2)), int(round(H / 2 - side / 2))
            img[y0 : y0 + side, x0 : x0 + side] = cv2.cvtColor(
                cv2.aruco.generateImageMarker(dictionary, marker_id, side), cv2.COLOR_GRAY2BGR
            )
        name = f"{i:06d}.jpg"
        cv2.imwrite(str(d / name), img)
        names.append(name)
        cam_from_world[name] = np.hstack([np.eye(3), -c[:, None]])
        centres[name] = c
    solve = sfm.Solve(
        all_names=names, names=names, cam_from_world=cam_from_world, centres=centres,
        width=W, height=H, camera_model="SIMPLE_PINHOLE", camera_params=[F, W / 2, H / 2],
        points=np.zeros((0, 3)), colors=np.zeros((0, 3), np.uint8), reproj_error=0.0, n_models=1, model_dir=None,
    )
    truth = {m: np.array([x, 0.0, DEPTH]) for m, (x, _) in sightings.items()}
    return solve, d, truth


def test_triangulates_a_marker_seen_from_several_places(tmp_path):
    solve, d, truth = toy_scene(tmp_path, {0: (20.0, [0, 1, 2, 3, 4])})
    found, seen = markers.find_markers(solve, d)
    assert set(found) == {0} and seen == {0: 5}
    m = found[0]
    assert m.id == 0 and m.n_frames == 5 and m.corners.shape == (4, 3)
    assert np.linalg.norm(m.centre - truth[0]) < 0.5
    assert abs(m.edge - EDGE) < 0.5


def test_marker_seen_in_too_few_frames_is_rejected(tmp_path):
    solve, d, _ = toy_scene(tmp_path, {0: (20.0, [0, 1, 2, 3, 4]), 1: (-10.0, [0, 1])})
    found, seen = markers.find_markers(solve, d)
    assert 0 in found
    assert 1 not in found and seen[1] == 2


def test_unregistered_frames_are_not_used(tmp_path):
    solve, d, _ = toy_scene(tmp_path, {0: (20.0, [0, 1, 2, 3, 4])})
    solve.names = solve.names[:2]  # the solver only placed two of the frames
    found, seen = markers.find_markers(solve, d)
    assert found == {} and seen == {0: 2}


def test_marker_pages_are_detectable(tmp_path):
    pages = markers.write_marker_pages(tmp_path)
    assert [p.name for p in pages] == ["marker_0.png", "marker_1.png", "marker_2.png"]
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
    for i, page in enumerate(pages):
        img = cv2.imread(str(page), cv2.IMREAD_GRAYSCALE)
        assert img.shape == (3508, 2480)  # A4 at 300 dpi
        corners, ids, _ = detector.detectMarkers(cv2.resize(img, None, fx=0.25, fy=0.25))
        assert ids is not None and [int(v) for v in ids.ravel()] == [i]
        edge_px = np.linalg.norm(corners[0][0][0] - corners[0][0][1]) * 4
        assert abs(edge_px / 300 * 2.54 - 16.0) < 0.2  # a 16 cm marker


@pytest.mark.slow
def test_finds_all_three_markers_in_full_scene(scene_full):
    found, seen = markers.find_markers(scene_full.closed, scene_full.frames.dir)
    assert set(found) == {0, 1, 2} and all(m.n_frames >= 3 for m in found.values())
    assert seen == {i: m.n_frames for i, m in found.items()}
