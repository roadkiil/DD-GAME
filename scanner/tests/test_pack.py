import json

import cv2
import numpy as np

from roomscan import pack

RECEIVED, SCANNED = 1_798_300_000.0, 1_798_300_600.0


def toy_report(**over):
    r = {
        "status": "ok",
        "failure": None,
        "units": "cm",
        "inputs": {"video": "Sam - garage.mp4"},
        "frames": {"candidates": 60, "dropped_blurry": 2, "used": 58, "placed": 55, "placed_pct": 94.8},
        "points": 20714,
        "scale": {
            "status": "ok", "basis": [0, 1], "unused": [], "markers_rejected": {}, "edge_checks": [],
            "marker_quality": [],
        },
        "drift": {"drift": 0.6, "note": "compared over 58 frames", "ends_placed": True},
        "coverage": {
            "filmed_fraction": 0.44,
            "not_filmed_summary": ["the ceiling, in every direction (24 patches)"],
            "few_points_summary": ["behind the starting view, at eye level (2 patches)"],
        },
        "checks": [
            {"name": "frames placed", "value": "55 of 58 (94.8%)", "mark": "PASS", "threshold": "t"},
            {"name": "single model", "value": "yes", "mark": "PASS", "threshold": "t"},
            {"name": "scale check 1-2", "value": "taped 205.2 cm, scan says 209.9 cm (+4.7 cm, +2.29%)",
             "mark": "MARGINAL", "threshold": "t"},
            {"name": "scale check 0-2", "value": "taped 100.0 cm, scan says 100.2 cm (+0.2 cm, +0.20%)",
             "mark": "PASS", "threshold": "t"},
            {"name": "drift", "value": "0.6 cm (0.13% of the path walked)", "mark": "n/a", "threshold": "none"},
        ],
    }
    r.update(over)
    return r


def meta(**over):
    m = {"who": "Sam", "what": "garage", "kind": "room", "source_name": "Sam - garage.mp4",
         "source_type": "video", "problems": []}
    m.update(over)
    return m


def scan_folder(tmp_path, with_frames=True):
    d = tmp_path / "pack"
    (d / "source").mkdir(parents=True)
    for name in ("room.ply", "viewer.html", "report.txt", "report.json"):
        (d / name).write_text("x")
    if with_frames:
        (d / "colmap" / "images").mkdir(parents=True)
        (d / "colmap" / "sparse" / "0").mkdir(parents=True)
        for i in range(5):
            image = np.full((480, 640, 3), 40 * i, np.uint8)
            cv2.imencode(".jpg", image)[1].tofile(str(d / "colmap" / "images" / f"{i:06d}.jpg"))
    return d


def manifest(tmp_path, report="default", failure=None, **kw):
    d = kw.pop("pack_dir", None) or scan_folder(tmp_path)
    rep = toy_report() if report == "default" else report
    return pack.build_manifest(
        item_meta=meta(**kw), report=rep, failure=failure, received=RECEIVED, scanned=SCANNED, pack_dir=d
    ), d


def test_manifest_counts_marks_and_copies_headlines(tmp_path):
    m, _ = manifest(tmp_path)
    assert m["marks"] == {"pass": 3, "marginal": 1, "warn": 0} and m["status"] == "ok" and m["units"] == "cm"
    assert (m["who"], m["what"], m["kind"]) == ("Sam", "garage", "room")
    assert m["source"] == {"name": "Sam - garage.mp4", "type": "video"}
    assert (m["frames_placed"], m["frames_total"], m["points"], m["scale_status"]) == (55, 58, 20714, "ok")
    assert m["pack_version"] == pack.PACK_VERSION and m["failure"] is None
    assert m["received"] < m["scanned"] and "T" in m["received"]


def test_manifest_lists_only_files_that_exist(tmp_path):
    d = scan_folder(tmp_path)
    (d / "viewer.html").unlink()
    m, _ = manifest(tmp_path, pack_dir=d)
    paths = [f["path"] for f in m["files"]]
    assert "viewer.html" not in paths and "room.ply" in paths and "source" in paths
    assert all(f["what"] for f in m["files"])
    pack.write_pack(d, m, toy_report())
    assert all((d / p).exists() for p in paths)


def test_failed_manifest_has_reason_and_no_marks(tmp_path):
    d = tmp_path / "pack"
    (d / "source").mkdir(parents=True)
    m, _ = manifest(tmp_path, report=None, failure="too few sharp frames", pack_dir=d)
    assert m["status"] == "failed" and m["failure"] == "too few sharp frames" and m["marks"] is None
    assert "thumb.jpg" not in [f["path"] for f in m["files"]]


def test_failed_reconstruction_report_gives_a_failed_manifest(tmp_path):
    rep = {"status": "failed", "failure": "the solver could not place the frames", "units": None,
           "inputs": {"video": "a.mp4"}, "frames": {"used": 40, "placed": 0, "dropped_blurry": 1}}
    m, _ = manifest(tmp_path, report=rep)
    assert m["status"] == "failed" and "could not place" in m["failure"] and m["marks"] is None
    text = pack.render_briefing(m, rep)
    assert "could not place" in text and "FAILED" in text


def test_briefing_says_scale_unknown_loudly(tmp_path):
    rep = toy_report(units="arbitrary")
    rep["scale"]["status"] = "unknown"
    m, _ = manifest(tmp_path, report=rep)
    assert "SCALE UNKNOWN" in pack.render_briefing(m, rep)
    m2, _ = manifest(tmp_path / "b")
    assert "SCALE UNKNOWN" not in pack.render_briefing(m2, toy_report())


def test_briefing_warns_about_objects(tmp_path):
    m, _ = manifest(tmp_path, kind="object")
    assert "assumes a room" in pack.render_briefing(m, toy_report())
    m2, _ = manifest(tmp_path / "b")
    assert "assumes a room" not in pack.render_briefing(m2, toy_report())


def test_briefing_copies_marks_not_rejudges(tmp_path):
    rep = toy_report()
    rep["checks"][2]["mark"] = "WARN"
    m, _ = manifest(tmp_path, report=rep)
    text = pack.render_briefing(m, rep)
    assert "[WARN] scale check 1-2: taped 205.2 cm, scan says 209.9 cm (+4.7 cm, +2.29%)" in text
    assert "3 PASS, 0 MARGINAL, 1 WARN" in text


def test_briefing_copies_coverage_and_not_checked(tmp_path):
    rep = toy_report()
    rep["drift"] = {"drift": None, "note": "drift not measured: the loop did not close", "ends_placed": True}
    m, _ = manifest(tmp_path, report=rep)
    text = pack.render_briefing(m, rep)
    assert "the ceiling, in every direction (24 patches)" in text.split("## Not filmed")[1]
    assert "behind the starting view" in text.split("## Filmed but few points")[1]
    assert "the loop did not close" in text.split("## Not checked")[1]


def test_briefing_lists_notes_problems(tmp_path):
    m, _ = manifest(tmp_path, problems=["line 3 not understood: banana"])
    assert "line 3 not understood: banana" in pack.render_briefing(m, toy_report())


def test_briefing_names_every_file_in_the_manifest(tmp_path):
    m, _ = manifest(tmp_path)
    text = pack.render_briefing(m, toy_report())
    assert all(f"`{f['path']}`" in text for f in m["files"])


def test_write_pack_writes_json_briefing_and_thumb(tmp_path):
    m, d = manifest(tmp_path)
    pack.write_pack(d, m, toy_report())
    assert json.loads((d / "pack.json").read_text(encoding="utf-8")) == m
    assert (d / "AI-BRIEFING.md").read_text(encoding="utf-8").startswith("# ")
    thumb = cv2.imdecode(np.fromfile(str(d / "thumb.jpg"), np.uint8), cv2.IMREAD_COLOR)
    assert max(thumb.shape[:2]) == 320 and abs(int(thumb.mean()) - 80) < 6  # the middle frame of five


def test_pack_json_round_trips_non_ascii_names(tmp_path):
    m, d = manifest(tmp_path, who="Zoë", what="küche 漢")
    pack.write_pack(d, m, toy_report())
    raw = (d / "pack.json").read_bytes().decode("utf-8")
    assert "Zoë" in raw and json.loads(raw)["what"] == "küche 漢"
    assert "Zoë" in (d / "AI-BRIEFING.md").read_text(encoding="utf-8")


def test_briefing_does_not_call_a_failed_scale_check_checked(tmp_path):
    rep = toy_report()
    rep["checks"][2]["mark"] = "WARN"
    m, _ = manifest(tmp_path, report=rep)
    trust = pack.render_briefing(m, rep).split("## Trust")[1].split("##")[0]
    assert "DISAGREES" in trust and "Do not take measurements" in trust and "was checked" not in trust


def test_briefing_says_when_the_scale_check_was_marginal(tmp_path):
    m, _ = manifest(tmp_path)  # the toy report has one MARGINAL scale check
    trust = pack.render_briefing(m, toy_report()).split("## Trust")[1].split("##")[0]
    assert "MARGINAL" in trust and "approximate" in trust


def test_briefing_says_scale_agreed_only_when_every_check_passed(tmp_path):
    rep = toy_report()
    rep["checks"][2]["mark"] = "PASS"
    m, _ = manifest(tmp_path, report=rep)
    trust = pack.render_briefing(m, rep).split("## Trust")[1].split("##")[0]
    assert "agreed with a second tape distance" in trust and "was MARGINAL" not in trust
