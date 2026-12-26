import dataclasses
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest

from roomscan import cli, frames, library, pipeline
from test_pack import toy_report

NOW = datetime(2026, 12, 27, 12, 0).timestamp()
DAY = "2026-12-27"


def put(path, size=100, age=3600.0, text=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if text is None:
        path.write_bytes(b"x" * size)
    else:
        path.write_text(text, encoding="utf-8")
    os.utime(path, (NOW - age, NOW - age))
    return path


def put_real(path):
    """A file last modified an hour ago by the real clock, for tests that do not pass `now`."""
    put(path)
    old = time.time() - 3600
    os.utime(path, (old, old))
    return path


class Stub:
    """Stands in for the real scan: writes the files a scan writes and returns its report."""

    def __init__(self, fail=None, report=None):
        self.calls, self.fail, self.report = [], fail, report

    def __call__(self, opts, log=print):
        self.calls.append(opts)
        assert Path(opts.video).exists(), "the footage must still be in the inbox while it is scanned"
        out = Path(opts.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "junk-from-a-crash.bin").write_text("x")
        if self.fail:
            self.fail(opts)
        (out / "junk-from-a-crash.bin").unlink()
        rep = self.report or toy_report()
        (out / "report.json").write_text(json.dumps(rep), encoding="utf-8")
        for name in ("report.txt", "viewer.html", "room.ply"):
            (out / name).write_text("x", encoding="utf-8")
        return rep


def run(folder, stub, now=NOW):
    return library.run_pass(folder, now=now, log=lambda _: None, scan=stub)


def manifest(folder, name):
    return json.loads((folder / "library" / name / "pack.json").read_text(encoding="utf-8"))


def test_ready_video_becomes_a_package_and_leaves_the_inbox(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    stub = Stub()
    result = run(tmp_path, stub)
    name = f"{DAY}_sam_garage"
    assert result == {"scanned": [name], "failed": [], "waiting": []}
    pack = tmp_path / "library" / name
    assert (pack / "source" / "Sam - garage.mp4").read_bytes() == b"x" * 100
    assert (pack / "pack.json").exists() and (pack / "AI-BRIEFING.md").exists() and (pack / "viewer.html").exists()
    assert list((tmp_path / "inbox").iterdir()) == []
    m = manifest(tmp_path, name)
    assert (m["who"], m["what"], m["status"], m["source"]["type"]) == ("Sam", "garage", "ok", "video")
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert f"library/{name}/viewer.html" in page and "garage" in page
    assert not list((tmp_path / "library").glob("*.partial"))


def test_notes_file_travels_with_the_footage_and_sets_distances(tmp_path):
    put(tmp_path / "inbox" / "clip.mp4")
    put(tmp_path / "inbox" / "clip.txt", text="who = Sam\nwhat = garage\ndist 0-1 = 317.8\nedge = 16\noops\n")
    stub = Stub()
    run(tmp_path, stub)
    assert stub.calls[0].dists == {(0, 1): 317.8} and stub.calls[0].edge_cm == 16.0
    pack = tmp_path / "library" / f"{DAY}_sam_garage"
    assert (pack / "source" / "clip.txt").exists() and (pack / "source" / "clip.mp4").exists()
    assert list((tmp_path / "inbox").iterdir()) == []
    assert manifest(tmp_path, pack.name)["problems"] == ["line 5 not understood: oops"]


def test_photo_folder_is_scanned_as_a_folder_and_moved_whole(tmp_path):
    for i in range(3):
        put(tmp_path / "inbox" / "Sam - vase" / f"{i}.jpg")
    stub = Stub()
    result = run(tmp_path, stub)
    assert Path(stub.calls[0].video).name == "Sam - vase"
    pack = tmp_path / "library" / result["scanned"][0]
    assert len(list((pack / "source" / "Sam - vase").iterdir())) == 3
    assert manifest(tmp_path, pack.name)["source"] == {"name": "Sam - vase", "type": "photos"}


def test_still_arriving_item_is_left_alone_and_shown_waiting(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4", age=5)
    stub = Stub()
    result = run(tmp_path, stub)
    assert result == {"scanned": [], "failed": [], "waiting": ["Sam - garage.mp4"]} and stub.calls == []
    assert (tmp_path / "inbox" / "Sam - garage.mp4").exists()
    assert "still arriving" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_package_is_dated_by_when_the_footage_was_first_seen(tmp_path):
    video = put(tmp_path / "inbox" / "Sam - garage.mp4", age=5)
    stub = Stub()
    run(tmp_path, stub)
    later = NOW + 2 * 86400
    os.utime(video, (NOW, NOW))
    result = run(tmp_path, stub, now=later)
    assert result["scanned"] == [f"{DAY}_sam_garage"]
    state = json.loads((tmp_path / "library" / library.STATE_FILE).read_text(encoding="utf-8"))
    assert state == {}  # a filed item is forgotten


def test_same_name_twice_gets_a_suffix(tmp_path):
    stub = Stub()
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    run(tmp_path, stub)
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    result = run(tmp_path, stub)
    assert result["scanned"] == [f"{DAY}_sam_garage-2"]
    assert (tmp_path / "library" / f"{DAY}_sam_garage" / "pack.json").exists()


def test_unsafe_names_become_a_safe_folder(tmp_path):
    put(tmp_path / "inbox" / "Sam - <b>x & 'y'.mp4")
    result = run(tmp_path, Stub())
    assert result["scanned"] == [f"{DAY}_sam_b-x-y"]
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<b>x" not in page and "&lt;b&gt;x" in page


def test_unknown_file_is_filed_as_failed(tmp_path):
    put(tmp_path / "inbox" / "plan.pdf")
    stub = Stub()
    result = run(tmp_path, stub)
    name = f"{DAY}_unknown_plan"
    assert result == {"scanned": [], "failed": [name], "waiting": []} and stub.calls == []
    m = manifest(tmp_path, name)
    assert m["status"] == "failed" and m["failure"] == "not a video or a folder of photos"
    pack = tmp_path / "library" / name
    assert (pack / "source" / "plan.pdf").exists() and "not a video" in (pack / "report.txt").read_text()
    assert "FAILED: not a video or a folder of photos" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_unusable_video_is_filed_as_failed_with_the_reason(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")

    def fail(_):
        raise frames.VideoError("no frames")

    result = run(tmp_path, Stub(fail=fail))
    pack = tmp_path / "library" / result["failed"][0]
    assert manifest(tmp_path, pack.name)["failure"] == "no frames"
    assert (pack / "source" / "Sam - garage.mp4").exists() and not (pack / "junk-from-a-crash.bin").exists()
    assert json.loads((pack / "report.json").read_text())["status"] == "failed"


def test_scan_that_could_not_reconstruct_is_filed_as_failed(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    rep = {"status": "failed", "failure": "the solver placed too few frames", "units": None,
           "inputs": {"video": "Sam - garage.mp4"}, "frames": {"used": 30, "placed": 0, "dropped_blurry": 0}}
    result = run(tmp_path, Stub(report=rep))
    assert result["scanned"] == [] and len(result["failed"]) == 1
    assert manifest(tmp_path, result["failed"][0])["failure"] == "the solver placed too few frames"


def test_unexpected_error_is_filed_and_the_next_item_still_runs(tmp_path):
    put(tmp_path / "inbox" / "a - one.mp4")
    put(tmp_path / "inbox" / "b - two.mp4")

    def fail(opts):
        if Path(opts.video).name.startswith("a"):
            raise RuntimeError("boom")

    result = run(tmp_path, Stub(fail=fail))
    assert result == {"scanned": [f"{DAY}_b_two"], "failed": [f"{DAY}_a_one"], "waiting": []}
    assert manifest(tmp_path, f"{DAY}_a_one")["failure"] == "unexpected error: RuntimeError: boom"


def test_failed_item_is_not_retried_on_the_next_pass(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")

    def fail(_):
        raise frames.VideoError("no frames")

    stub = Stub(fail=fail)
    run(tmp_path, stub)
    result = run(tmp_path, stub, now=NOW + 30)
    assert len(stub.calls) == 1 and result == {"scanned": [], "failed": [], "waiting": []}
    assert "FAILED: no frames" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_leftover_partial_folder_is_removed_and_the_item_rescanned(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    put(tmp_path / "library" / f"{DAY}_sam_garage.partial" / "colmap" / "half.bin")
    result = run(tmp_path, Stub())
    assert result["scanned"] == [f"{DAY}_sam_garage"]
    assert not list((tmp_path / "library").glob("*.partial"))


def test_footage_stranded_in_a_leftover_partial_goes_back_to_the_inbox(tmp_path):
    stranded = tmp_path / "library" / f"{DAY}_sam_garage.partial" / "source"
    put(stranded / "Sam - garage.mp4", size=77)
    put(stranded / "Sam - garage.txt", text="kind = object\n")
    stub = Stub()
    result = run(tmp_path, stub)
    assert len(stub.calls) == 1 and len(result["scanned"]) == 1
    pack = tmp_path / "library" / result["scanned"][0]
    assert (pack / "source" / "Sam - garage.mp4").stat().st_size == 77
    assert manifest(tmp_path, pack.name)["kind"] == "object"
    assert not list((tmp_path / "library").glob("*.partial"))


def test_footage_that_cannot_be_moved_is_not_filed_or_lost(tmp_path, monkeypatch):
    video = put(tmp_path / "inbox" / "Sam - garage.mp4")

    def locked(src, dst):
        raise PermissionError("file is in use")

    monkeypatch.setattr(library.shutil, "move", locked)
    result = run(tmp_path, Stub())
    assert result == {"scanned": [], "failed": [], "waiting": ["Sam - garage.mp4"]}
    assert video.exists() and list((tmp_path / "library").glob("*sam*")) == []
    assert "could not be moved" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_corrupt_state_file_is_treated_as_empty(tmp_path):
    put(tmp_path / "inbox" / "Sam - garage.mp4")
    put(tmp_path / "library" / library.STATE_FILE, text="{not json")
    assert run(tmp_path, Stub())["scanned"] == [f"{DAY}_sam_garage"]
    put(tmp_path / "inbox" / "Sam - shed.mp4")
    put(tmp_path / "library" / library.STATE_FILE, text='["a list"]')
    assert run(tmp_path, Stub())["scanned"] == [f"{DAY}_sam_shed"]


def test_empty_folder_gets_inbox_library_and_a_page(tmp_path):
    folder = tmp_path / "new" / "VLPS"
    assert run(folder, Stub()) == {"scanned": [], "failed": [], "waiting": []}
    assert (folder / "inbox").is_dir() and (folder / "library").is_dir()
    assert "No scans yet" in (folder / "index.html").read_text(encoding="utf-8")


def test_watch_runs_the_requested_number_of_passes(tmp_path):
    sleeps = []
    put_real(tmp_path / "inbox" / "Sam - garage.mp4")
    stub = Stub()
    library.watch(tmp_path, log=lambda _: None, sleep=sleeps.append, passes=3, scan=stub)
    assert sleeps == [30.0, 30.0] and len(stub.calls) == 1
    assert len(list((tmp_path / "library").glob("*_sam_garage"))) == 1


def test_watch_keeps_going_when_a_pass_breaks(tmp_path, monkeypatch):
    seen, lines = [], []

    def flaky(folder, **kw):
        seen.append(folder)
        if len(seen) == 1:
            raise OSError("drive went away")
        return {"scanned": [], "failed": [], "waiting": []}

    monkeypatch.setattr(library, "run_pass", flaky)
    library.watch(tmp_path, log=lines.append, sleep=lambda _: None, passes=2)
    assert len(seen) == 2 and any("drive went away" in line for line in lines)


def test_cli_library_runs_a_pass_and_exits_zero(tmp_path, capsys):
    put_real(tmp_path / "inbox" / "plan.pdf")
    code = cli.main(["library", str(tmp_path), "--quiet-seconds", "1"])
    out = capsys.readouterr().out
    assert code == 0 and "1 failed" in out and "index.html" in out
    assert (tmp_path / "index.html").exists()


def test_cli_library_refuses_a_file_as_the_folder(tmp_path, capsys):
    target = put(tmp_path / "notafolder.txt")
    assert cli.main(["library", str(target)]) == 2
    assert "error:" in capsys.readouterr().err


def test_cli_library_refuses_non_positive_timings(tmp_path, capsys):
    assert cli.main(["library", str(tmp_path), "--every", "0"]) == 2
    assert cli.main(["library", str(tmp_path), "--quiet-seconds", "-1"]) == 2
    assert capsys.readouterr().err.count("error:") == 2 and not (tmp_path / "index.html").exists()


@pytest.mark.slow
def test_real_video_dropped_in_the_inbox_ends_up_viewable(tmp_path, scene_full):
    folder = tmp_path / "VLPS"
    video = folder / "inbox" / "Frank - test room.mp4"
    video.parent.mkdir(parents=True)
    shutil.copy(scene_full.video, video)
    dists = scene_full.truth["marker_dists_cm"]
    notes = folder / "inbox" / "Frank - test room.txt"
    notes.write_text("".join(f"dist {k} = {v}\n" for k, v in dists.items()), encoding="utf-8")
    old = video.stat().st_mtime - 3600
    os.utime(video, (old, old))
    os.utime(notes, (old, old))

    def real_scan(opts, log=print):
        # the test video is 6 seconds long; take every frame, as the other end-to-end tests do
        return pipeline.run_scan(dataclasses.replace(opts, fps=10), log=log)

    result = library.run_pass(folder, log=lambda _: None, scan=real_scan)
    assert len(result["scanned"]) == 1 and result["failed"] == []
    pack = folder / "library" / result["scanned"][0]
    m = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    assert m["status"] == "ok" and m["units"] == "cm" and m["marks"]["warn"] == 0
    assert (pack / "viewer.html").exists() and (pack / "thumb.jpg").exists()
    assert (pack / "source" / "Frank - test room.mp4").exists() and (pack / "source" / "Frank - test room.txt").exists()
    assert "Frank" in (folder / "index.html").read_text(encoding="utf-8")
    assert all((pack / f["path"]).exists() for f in m["files"])
    assert "Scale is in centimetres" in (pack / "AI-BRIEFING.md").read_text(encoding="utf-8")


def test_page_is_kept_current_while_a_pass_is_running(tmp_path):
    put(tmp_path / "inbox" / "a - one.mp4")
    put(tmp_path / "inbox" / "b - two.mp4")
    put(tmp_path / "inbox" / "c - three.mp4", age=5)
    seen = {}

    def look(opts):
        seen[Path(opts.video).name] = (tmp_path / "index.html").read_text(encoding="utf-8")

    run(tmp_path, Stub(fail=look))
    first, second = seen["a - one.mp4"], seen["b - two.mp4"]
    assert first.count("being scanned now") == 1 and first.count("waiting to be scanned") == 1
    assert first.count("still arriving") == 1 and "library/" not in first
    assert f"library/{DAY}_a_one/viewer.html" in second and second.count("being scanned now") == 1
    assert "waiting to be scanned" not in second
    final = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "being scanned now" not in final and final.count("still arriving") == 1
