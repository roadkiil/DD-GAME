import numpy as np
import pytest

from roomscan import markers, scale


def marker(marker_id, centre, edge=1.8, n_frames=5):
    c = np.array(centre, dtype=float)
    h = edge / 2
    corners = c + np.array([[-h, -h, 0], [h, -h, 0], [h, h, 0], [-h, h, 0]])
    return markers.Marker(id=marker_id, corners=corners, centre=c, edge=edge, n_frames=n_frames,
                          n_outliers=1 if marker_id == 2 else 0, residual_px=0.4)


# three markers in solve units; one solve unit is 10 cm
FOUND = {0: marker(0, [0, 0, 0]), 1: marker(1, [30, 0, 0]), 2: marker(2, [0, 40, 0])}
SEEN = {0: 5, 1: 5, 2: 5}


def test_longest_distance_sets_scale_and_the_others_are_checks():
    r = scale.compute_scale(FOUND, SEEN, {(0, 1): 303.0, (0, 2): 400.0, (1, 2): 500.0}, edge_cm=18.0)
    assert r.status == "ok" and r.basis == (1, 2) and np.isclose(r.factor, 10.0)
    assert [c["pair"] for c in r.checks] == [[0, 1], [0, 2]]
    c01 = r.checks[0]
    assert np.isclose(c01["measured_cm"], 303.0) and np.isclose(c01["computed_cm"], 300.0)
    assert np.isclose(c01["error_cm"], -3.0) and np.isclose(c01["error_pct"], -3.0 / 303.0 * 100)
    assert np.isclose(r.checks[1]["error_pct"], 0.0)
    assert [e["id"] for e in r.edge_checks] == [0, 1, 2]
    assert all(np.isclose(e["computed_cm"], 18.0) and np.isclose(e["error_pct"], 0.0) for e in r.edge_checks)
    assert r.markers_found == [0, 1, 2] and r.markers_rejected == {} and r.unused == []


def test_no_edge_given_means_no_edge_checks():
    r = scale.compute_scale(FOUND, SEEN, {(0, 1): 300.0, (0, 2): 400.0}, edge_cm=None)
    assert r.status == "ok" and r.edge_checks == []


def test_no_markers_gives_unknown_scale():
    r = scale.compute_scale({}, {}, {(0, 1): 260.0}, None)
    assert r.status == "unknown" and r.factor is None and r.basis is None
    assert r.unused == [{"pair": [0, 1], "reason": "marker 0 and marker 1 not found"}]


def test_no_distances_gives_unknown_scale():
    r = scale.compute_scale(FOUND, SEEN, {}, 18.0)
    assert r.status == "unknown" and r.factor is None and r.edge_checks == []


def test_two_markers_one_distance_has_no_independent_check():
    found = {0: FOUND[0], 1: FOUND[1]}
    r = scale.compute_scale(found, {0: 5, 1: 5}, {(0, 1): 300.0}, None)
    assert r.status == "no_independent_check" and r.checks == [] and np.isclose(r.factor, 10.0)


def test_distance_naming_unseen_marker_is_listed_unused():
    found = {0: FOUND[0], 1: FOUND[1]}
    r = scale.compute_scale(found, {0: 5, 1: 5}, {(0, 1): 300.0, (0, 2): 400.0}, None)
    assert r.basis == (0, 1)
    assert r.unused == [{"pair": [0, 2], "reason": "marker 2 not found"}]


def test_rejected_marker_is_reported_with_its_sighting_count():
    found = {0: FOUND[0], 1: FOUND[1]}
    r = scale.compute_scale(found, {0: 5, 1: 5, 2: 2}, {(0, 1): 300.0, (0, 2): 400.0}, None)
    assert r.markers_rejected == {2: 2}
    assert r.unused == [{"pair": [0, 2], "reason": "marker 2 seen in only 2 frames"}]


@pytest.mark.parametrize("bad", ["0-1", "0-1=abc", "0-0=10", "0-1=0", "0-1=-5", "a-b=3", "", "0-1=nan", "0-1=inf", "-1-2=5"])
def test_parse_dist_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        scale.parse_dist(bad)


def test_parse_dist_sorts_ids():
    assert scale.parse_dist("2-0=371.5") == ((0, 2), 371.5)
    assert scale.parse_dist(" 0-1 = 260 ") == ((0, 1), 260.0)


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
    d = {tuple(map(int, k.split("-"))): v for k, v in scene_full.truth["marker_dists_cm"].items()}
    shortest = min(d, key=d.get)
    d[shortest] *= 1.05  # one tape distance written down 5% too long
    found, seen = markers.find_markers(scene_full.closed, scene_full.frames.dir)
    r = scale.compute_scale(found, seen, d, edge_cm=None)
    wrong = next(c for c in r.checks if tuple(c["pair"]) == shortest)
    assert -5.5 < wrong["error_pct"] < -4.0


def test_marker_quality_is_reported():
    r = scale.compute_scale(FOUND, SEEN, {(0, 1): 300.0, (0, 2): 400.0}, None)
    assert r.marker_quality == [
        {"id": 0, "frames": 5, "outlier_frames": 0, "residual_px": 0.4},
        {"id": 1, "frames": 5, "outlier_frames": 0, "residual_px": 0.4},
        {"id": 2, "frames": 5, "outlier_frames": 1, "residual_px": 0.4},
    ]
