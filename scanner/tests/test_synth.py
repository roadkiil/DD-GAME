import json

import cv2
import numpy as np

from roomscan import synth


def _ids_seen(video):
    det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
    cap = cv2.VideoCapture(str(video))
    seen = set()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        _, ids, _ = det.detectMarkers(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        if ids is not None:
            seen |= {int(i) for i in ids.ravel()}
    return seen


def test_scene_writes_video_and_truth(tmp_path):
    truth = synth.render_scene(synth.SceneSpec(n_frames=8), tmp_path)
    cap = cv2.VideoCapture(str(tmp_path / "video.mp4"))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 8
    assert int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) == 640
    assert truth["room_cm"] == [400, 300, 250]
    assert truth["marker_edge_cm"] == 18.0
    assert set(truth["marker_dists_cm"]) == {"0-1", "0-2", "1-2"}
    assert len(truth["camera_centres_cm"]) == 8
    assert truth["end_start_gap_cm"] < 0.01
    assert truth["blank_wall_centre_cm"] == [0, 150, 125]
    assert truth["unfilmed_wall_centre_cm"] is None
    assert json.loads((tmp_path / "truth.json").read_text()) == truth


def test_marker_distances_match_marker_centres(tmp_path):
    truth = synth.render_scene(synth.SceneSpec(n_frames=2), tmp_path)
    c = {k: np.array(v) for k, v in truth["marker_centres_cm"].items()}
    for pair, d in truth["marker_dists_cm"].items():
        a, b = pair.split("-")
        assert abs(np.linalg.norm(c[a] - c[b]) - d) < 1e-6
    # each marker sits on a wall, none on the blank x = 0 wall
    assert c["0"][1] == 300 and c["1"][0] == 400 and c["2"][1] == 0


def test_all_three_markers_are_detectable(tmp_path):
    synth.render_scene(synth.SceneSpec(n_frames=24), tmp_path)
    assert _ids_seen(tmp_path / "video.mp4") == {0, 1, 2}


def test_partial_sweep_leaves_a_gap_and_an_unfilmed_wall(tmp_path):
    truth = synth.render_scene(synth.SceneSpec(sweep_deg=250, n_frames=8), tmp_path)
    assert truth["end_start_gap_cm"] > 50
    assert truth["unfilmed_wall_centre_cm"] == [0, 150, 125]


def test_without_markers_none_are_detected(tmp_path):
    synth.render_scene(synth.SceneSpec(n_frames=24, with_markers=False), tmp_path)
    assert _ids_seen(tmp_path / "video.mp4") == set()


def test_same_seed_gives_same_truth(tmp_path):
    a = synth.render_scene(synth.SceneSpec(n_frames=2), tmp_path / "a")
    b = synth.render_scene(synth.SceneSpec(n_frames=2), tmp_path / "b")
    assert a == b
