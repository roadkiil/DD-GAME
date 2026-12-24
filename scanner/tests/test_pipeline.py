import json

import cv2
import numpy as np
import pytest

from roomscan import cli, pipeline, ply

OUTPUTS = ("room.ply", "report.json", "report.txt", "viewer.html", "colmap/sparse/0/images.bin", "colmap/images/000000.jpg")


def truth_dists(scene):
    return {tuple(map(int, k.split("-"))): v for k, v in scene.truth["marker_dists_cm"].items()}


def run(scene, out, **kw):
    opts = pipeline.ScanOptions(video=scene.video, out=out, dists=kw.pop("dists", truth_dists(scene)),
                                edge_cm=kw.pop("edge_cm", 18.0), **kw)
    return pipeline.run_scan(opts, log=lambda _: None, _precomputed=scene)


@pytest.mark.slow
def test_scan_full_scene_end_to_end_through_the_command_line(tmp_path, scene_full):
    out = tmp_path / "scan"
    args = ["scan", str(scene_full.video), "--out", str(out), "--edge", "18", "--fps", "10"]
    for pair, cm in scene_full.truth["marker_dists_cm"].items():
        args += ["--dist", f"{pair}={cm:.2f}"]
    assert cli.main(args) == 0
    for f in OUTPUTS:
        assert (out / f).exists(), f
    assert not (out / "_work").exists()
    r = json.loads((out / "report.json").read_text())
    assert r["status"] == "ok" and r["units"] == "cm" and r["frames"]["placed_pct"] == 100.0
    assert r["scale"]["status"] == "ok" and len(r["scale"]["checks"]) == 2
    assert all(abs(c["error_pct"]) < 0.5 for c in r["scale"]["checks"])
    assert r["drift"]["drift_cm"] is not None and 0 <= r["drift"]["drift_cm"] < 5.0
    assert r["drift"]["end_start_offset_cm"] < 1.0
    assert r["drift"]["drift_cm"] != r["drift"]["end_start_offset_cm"]
    assert (out / "report.txt").read_text() == __import__("roomscan.report", fromlist=["x"]).render_text(r)

    xyz, rgb = ply.read_ply(out / "room.ply")
    assert len(xyz) == r["points"] > 3000 and rgb.std() > 10
    span = np.percentile(xyz, 98, axis=0) - np.percentile(xyz, 2, axis=0)
    assert abs(span[0] - 400) < 20 and abs(span[1] - 300) < 15  # +X is where the video starts looking
    assert 150 < span[2] < 255  # Z is up; the level camera never sees the floor


@pytest.mark.slow
def test_precomputed_run_matches_the_command_line_outputs(tmp_path, scene_full):
    r = run(scene_full, tmp_path / "scan")
    for f in OUTPUTS:
        assert (tmp_path / "scan" / f).exists(), f
    assert r["units"] == "cm" and all(abs(c["error_pct"]) < 0.5 for c in r["scale"]["checks"])
    assert any("behind the starting view, at eye level" in line for line in r["coverage"]["few_points_summary"])


@pytest.mark.slow
def test_scan_partial_scene_reports_gap_and_unfilmed_wall(tmp_path, scene_partial):
    r = run(scene_partial, tmp_path / "scan")
    assert abs(r["drift"]["end_start_offset_cm"] - scene_partial.truth["end_start_gap_cm"]) < 2.0
    assert r["drift"]["drift"] is None and "did not close" in r["drift"]["note"]
    eye_level_gaps = [b for b in r["coverage"]["not_filmed"] if abs(b["elevation_deg"]) < 15]
    assert eye_level_gaps, "the unfilmed wall should leave eye-level patches in the not-filmed list"
    text = (tmp_path / "scan" / "report.txt").read_text()
    assert "at eye level" in text.split("Not filmed")[1].split("Filmed but few points")[0]
    assert "did not close" in text.split("Not checked")[1]
    assert "every check ran" not in text


@pytest.mark.slow
def test_scan_without_dists_is_scale_unknown(tmp_path, scene_full):
    out = tmp_path / "scan"
    r = run(scene_full, out, dists={}, edge_cm=None)
    assert r["status"] == "ok" and r["units"] == "arbitrary" and r["scale"]["status"] == "unknown"
    assert r["drift"]["drift_cm"] is None and r["drift"]["drift"] is not None
    assert (out / "report.txt").read_text().splitlines()[2].startswith("SCALE UNKNOWN")
    assert "SCALE UNKNOWN" in (out / "viewer.html").read_text()
    xyz, _ = ply.read_ply(out / "room.ply")
    assert len(xyz) > 3000


@pytest.mark.slow
def test_scan_with_unseen_marker_distance_lists_it_unused(tmp_path, scene_full):
    dists = truth_dists(scene_full)
    dists[(0, 7)] = 100.0
    r = run(scene_full, tmp_path / "scan", dists=dists)
    assert {"pair": [0, 7], "reason": "marker 7 not found"} in r["scale"]["unused"]
    assert "tape distance 0-7 was not used: marker 7 not found" in (tmp_path / "scan" / "report.txt").read_text()


@pytest.mark.slow
def test_skip_drift_is_reported_as_not_measured(tmp_path, scene_full):
    r = run(scene_full, tmp_path / "scan", skip_drift=True)
    assert r["drift"]["drift"] is None and "skipped" in r["drift"]["note"]
    assert "drift not measured" in (tmp_path / "scan" / "report.txt").read_text()


@pytest.mark.slow
def test_rerun_into_the_same_folder_replaces_old_outputs(tmp_path, scene_full):
    out = tmp_path / "scan"
    run(scene_full, out)
    (out / "notes.txt").write_text("mine")
    r = run(scene_full, out, dists={}, edge_cm=None)
    assert r["units"] == "arbitrary" and json.loads((out / "report.json").read_text())["units"] == "arbitrary"
    assert (out / "notes.txt").read_text() == "mine"  # files that are not ours are left alone


def test_bad_dist_exits_2_before_processing(tmp_path, capsys):
    assert cli.main(["scan", "nope.mp4", "--out", str(tmp_path / "o"), "--dist", "0-0=5"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "0-0=5" in err and err.count("\n") == 1
    assert not (tmp_path / "o").exists()


def test_same_pair_given_twice_exits_2(tmp_path, capsys):
    assert cli.main(["scan", "nope.mp4", "--out", str(tmp_path / "o"), "--dist", "0-1=5", "--dist", "1-0=6"]) == 2
    assert "twice" in capsys.readouterr().err


def test_missing_video_exits_2(tmp_path, capsys):
    assert cli.main(["scan", str(tmp_path / "nope.mp4"), "--out", str(tmp_path / "o")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: video not found") and "Traceback" not in err


def test_non_positive_edge_exits_2(tmp_path, capsys):
    assert cli.main(["scan", "nope.mp4", "--out", str(tmp_path / "o"), "--edge", "0"]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_no_command_prints_help_and_exits_2(capsys):
    assert cli.main([]) == 2


@pytest.mark.slow
def test_featureless_video_exits_3_with_failure_report(tmp_path, capsys):
    video = tmp_path / "grey.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
    for _ in range(30):
        writer.write(np.full((240, 320, 3), 128, np.uint8))
    writer.release()
    out = tmp_path / "scan"
    assert cli.main(["scan", str(video), "--out", str(out), "--fps", "10"]) == 3
    assert capsys.readouterr().err.startswith("error: could not reconstruct")
    r = json.loads((out / "report.json").read_text())
    assert r["status"] == "failed" and r["failure"]
    assert "COULD NOT RECONSTRUCT" in (out / "report.txt").read_text()
    assert sorted(p.name for p in out.iterdir()) == ["report.json", "report.txt"]


def test_markers_command_writes_three_pages(tmp_path, capsys):
    assert cli.main(["markers", "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.png"))) == 3
    assert "marker_0.png" in capsys.readouterr().out


@pytest.mark.slow
def test_frame_that_cannot_be_read_back_is_a_reported_failure(tmp_path, scene_full, monkeypatch):
    from roomscan import markers

    def broken(*_a, **_k):
        raise markers.FrameReadError("could not read frame 000003.jpg back from disk")

    monkeypatch.setattr(markers, "find_markers", broken)
    r = run(scene_full, tmp_path / "scan")
    assert r["status"] == "failed" and "000003.jpg" in r["failure"]
    assert sorted(p.name for p in (tmp_path / "scan").iterdir()) == ["report.json", "report.txt"]
