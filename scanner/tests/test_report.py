import json

import numpy as np

from roomscan import coverage, drift, frames, report, scale, sfm


def toy_inputs(tmp_path, scale_result=None, drift_result=None, n_models=1, placed=10):
    names = [f"{i:06d}.jpg" for i in range(10)]
    centres = {n: np.array([float(i), 0.0, 0.0]) for i, n in enumerate(names)}
    closed = sfm.Solve(
        all_names=names, names=names[:placed],
        cam_from_world={n: np.hstack([np.eye(3), -c[:, None]]) for n, c in centres.items()},
        centres=centres, width=640, height=480, camera_model="SIMPLE_PINHOLE", camera_params=[500.0, 320.0, 240.0],
        points=np.zeros((7, 3)), colors=np.zeros((7, 3), np.uint8), reproj_error=0.42, n_models=n_models, model_dir=None,
    )
    b1 = coverage.Bin((12, 5), 180.0, -7.5, coverage.describe(180, -7.5), 0, 0, [0.0, 0.0, 0.0])
    b2 = coverage.Bin((6, 6), 90.0, 7.5, coverage.describe(90, 7.5), 0, 9, [0.0, 0.0, 0.0])
    cov = coverage.CoverageResult(not_filmed=[b1], few_points=[b2], n_bins=288, filmed_fraction=0.44, bins=[b1, b2])
    if scale_result is None:
        scale_result = scale.ScaleResult(
            status="ok", factor=10.0, basis=(0, 2),
            checks=[{"pair": [0, 1], "measured_cm": 260.0, "computed_cm": 262.6, "error_cm": 2.6, "error_pct": 1.0},
                    {"pair": [1, 2], "measured_cm": 100.0, "computed_cm": 96.5, "error_cm": -3.5, "error_pct": -3.5}],
            edge_checks=[{"id": 0, "measured_cm": 18.0, "computed_cm": 17.7, "error_pct": -1.67}],
            markers_found=[0, 1, 2],
            marker_quality=[{"id": 0, "frames": 12, "outlier_frames": 1, "residual_px": 0.42}],
        )
    if drift_result is None:
        drift_result = drift.DriftResult(drift=0.06, end_start_offset=0.5, path_length=40.0, drift_pct_of_path=0.15, note="compared over 10 frames")
    if placed < 10:
        drift_result.ends_placed = False
    return dict(
        video_name="room.mp4", options={"fps": 3.0}, dists={(0, 1): 260.0, (0, 2): 371.0, (1, 2): 100.0}, edge_cm=18.0,
        frame_set=frames.FrameSet(tmp_path, names, candidates=12, dropped_blurry=2, video_fps=30.0, size=(640, 480)),
        closed=closed, scale=scale_result, drift=drift_result, coverage=cov,
        transform=(10.0, np.eye(3), np.zeros(3)),
    )


def test_marks_follow_the_thresholds():
    assert report.mark_scale(0.4) == "PASS" and report.mark_scale(-1.0) == "PASS"
    assert report.mark_scale(2.0) == "MARGINAL" and report.mark_scale(3.0) == "MARGINAL"
    assert report.mark_scale(-3.1) == "WARN"
    assert report.mark_placed(90.0) == "PASS" and report.mark_placed(89.9) == "WARN"


def test_report_is_json_serialisable_and_has_the_agreed_keys(tmp_path):
    r = report.build_report(**toy_inputs(tmp_path))
    r2 = json.loads(json.dumps(r))
    for key in ("status", "failure", "units", "inputs", "versions", "frames", "reprojection_error_px", "models_found",
                "points", "scale", "drift", "coverage", "transform", "checks", "thresholds_provisional"):
        assert key in r2
    assert r2["status"] == "ok" and r2["failure"] is None and r2["units"] == "cm"
    assert r2["frames"] == {"candidates": 12, "dropped_blurry": 2, "used": 10, "placed": 10, "placed_pct": 100.0}
    assert r2["inputs"]["dists"] == {"0-1": 260.0, "0-2": 371.0, "1-2": 100.0}
    assert r2["thresholds_provisional"] is True and r2["points"] == 7
    assert set(r2["versions"]) == {"roomscan", "pycolmap", "opencv", "numpy", "python"}


def test_drift_is_converted_to_centimetres_and_kept_apart_from_the_offset(tmp_path):
    d = report.build_report(**toy_inputs(tmp_path))["drift"]
    assert d["units"] == "cm"
    assert np.isclose(d["drift_cm"], 0.6) and np.isclose(d["end_start_offset_cm"], 5.0)
    assert np.isclose(d["path_length_cm"], 400.0) and np.isclose(d["drift_pct_of_path"], 0.15)


def test_checks_carry_marks_and_thresholds(tmp_path):
    checks = {c["name"]: c for c in report.build_report(**toy_inputs(tmp_path))["checks"]}
    assert checks["frames placed"]["mark"] == "PASS"
    assert checks["scale check 0-1"]["mark"] == "PASS" and checks["scale check 1-2"]["mark"] == "WARN"
    assert "1%" in checks["scale check 0-1"]["threshold"] and "3%" in checks["scale check 0-1"]["threshold"]
    assert checks["drift"]["mark"] == "n/a" and checks["end-to-start offset"]["mark"] == "n/a"
    assert checks["marker 0 edge"]["mark"] == "n/a"
    assert checks["single model"]["mark"] == "PASS"


def test_split_solve_and_lost_frames_are_warned(tmp_path):
    checks = {c["name"]: c for c in report.build_report(**toy_inputs(tmp_path, n_models=3, placed=6))["checks"]}
    assert checks["single model"]["mark"] == "WARN" and "3" in checks["single model"]["value"]
    assert checks["frames placed"]["mark"] == "WARN" and "6 of 10" in checks["frames placed"]["value"]


def test_unknown_scale_reports_arbitrary_units_and_no_cm_values(tmp_path):
    unknown = scale.ScaleResult(status="unknown", factor=None, basis=None,
                                unused=[{"pair": [0, 1], "reason": "marker 0 and marker 1 not found"}])
    inputs = toy_inputs(tmp_path, scale_result=unknown)
    inputs["transform"] = (1.0, np.eye(3), np.zeros(3))
    r = report.build_report(**inputs)
    assert r["units"] == "arbitrary"
    assert r["drift"]["drift_cm"] is None and r["drift"]["end_start_offset_cm"] is None
    assert np.isclose(r["drift"]["drift"], 0.06) and r["drift"]["units"] == "arbitrary"
    text = report.render_text(r)
    assert text.splitlines()[2].startswith("SCALE UNKNOWN")
    assert "marker 0 and marker 1 not found" in text


def test_known_scale_text_has_no_scale_unknown_line(tmp_path):
    text = report.render_text(report.build_report(**toy_inputs(tmp_path)))
    assert "SCALE UNKNOWN" not in text
    assert "provisional" in text


def test_text_keeps_the_two_coverage_lists_apart(tmp_path):
    lines = report.render_text(report.build_report(**toy_inputs(tmp_path))).splitlines()
    nf = next(i for i, line in enumerate(lines) if line.startswith("Not filmed"))
    fp = next(i for i, line in enumerate(lines) if line.startswith("Filmed but few points"))
    assert nf < fp
    assert any("behind the starting view" in line for line in lines[nf:fp])
    assert not any("to the right of the starting view" in line for line in lines[nf:fp])
    assert any("to the right of the starting view" in line for line in lines[fp:fp + 3])


def test_text_says_when_there_is_no_independent_check(tmp_path):
    one = scale.ScaleResult(status="no_independent_check", factor=10.0, basis=(0, 1), markers_found=[0, 1])
    text = report.render_text(report.build_report(**toy_inputs(tmp_path, scale_result=one)))
    assert "no independent" in text.lower()


def test_text_says_when_drift_was_not_measured(tmp_path):
    none = drift.DriftResult(None, 0.5, 40.0, None, "drift not measured: the open solve was skipped or failed")
    text = report.render_text(report.build_report(**toy_inputs(tmp_path, drift_result=none)))
    assert "drift not measured: the open solve was skipped or failed" in text


def test_failure_report(tmp_path):
    r = report.failure_report(video_name="room.mp4", options={}, dists={}, edge_cm=None, frame_set=None,
                              message="COLMAP found no camera positions")
    assert r["status"] == "failed" and r["failure"] == "COLMAP found no camera positions"
    text = report.render_text(json.loads(json.dumps(r)))
    assert "COULD NOT RECONSTRUCT" in text and "COLMAP found no camera positions" in text


def test_text_lists_marker_quality(tmp_path):
    text = report.render_text(report.build_report(**toy_inputs(tmp_path)))
    assert "marker 0: located from 12 frames (1 disagreeing frame ignored), fit error 0.42 px" in text


def test_text_says_when_the_videos_ends_were_not_placed(tmp_path):
    r = report.build_report(**toy_inputs(tmp_path, placed=6))
    offset = next(c for c in r["checks"] if c["name"] == "end-to-start offset")
    assert "first and last placed frames" in offset["value"]
    assert "the video's own first or last frame was not placed" in report.render_text(r)
