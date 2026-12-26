import json
import shutil
import subprocess
from pathlib import Path

import pytest

from roomscan import index_page
from roomscan.inbox import Item

NOW = 1_798_380_000.0
ALL_FILES = ["AI-BRIEFING.md", "pack.json", "viewer.html", "room.ply", "report.txt", "report.json", "thumb.jpg"]


def pack(folder, who="Sam", what="garage", received="2026-12-27T10:00:00+00:00", status="ok", **over):
    m = {
        "pack_version": 1, "folder": folder, "who": who, "what": what, "kind": "room",
        "source": {"name": "x.mp4", "type": "video"}, "received": received, "scanned": received,
        "status": status, "failure": None, "units": "cm", "marks": {"pass": 3, "marginal": 0, "warn": 1},
        "frames_placed": 55, "frames_total": 58, "points": 20714, "scale_status": "ok", "problems": [],
        "files": [{"path": p, "what": "w"} for p in ALL_FILES],
    }
    m.update(over)
    return m


def failed(folder, reason, **over):
    files = [{"path": p, "what": "w"} for p in ("AI-BRIEFING.md", "pack.json", "report.txt")]
    return pack(folder, status="failed", failure=reason, marks=None, units=None, files=files, **over)


def waiting(name, ready, problems=(), received=NOW - 300, who="Sam", what="kitchen", hold=None):
    return Item(path=Path("inbox") / name, kind="video", hold=hold, who=who, what=what, ready=ready,
                received=received, problems=list(problems))


def test_lists_packs_newest_first_with_marks_and_links():
    page = index_page.render_index(
        [pack("2026-12-26_frank_den", who="Frank", what="attic", received="2026-12-26T09:00:00+00:00"),
         pack("2026-12-27_sam_garage")], [], NOW)
    assert page.index("garage") < page.index("attic")
    assert "3 pass" in page and "1 warn" in page
    for link in ("viewer.html", "report.txt", "AI-BRIEFING.md", "thumb.jpg"):
        assert f"library/2026-12-27_sam_garage/{link}" in page
    assert "2 scans" in page and "27 Dec 2026" in page


def test_scale_unknown_and_object_are_shown():
    page = index_page.render_index([pack("a", units="arbitrary", kind="object")], [], NOW)
    assert "scale unknown" in page and "object" in page
    plain = index_page.render_index([pack("a")], [], NOW)
    assert "scale unknown" not in plain and "object" not in plain


def test_failed_pack_shows_reason_and_no_viewer_link():
    page = index_page.render_index([failed("2026-12-26_frank_sti-car", "too few sharp frames")], [], NOW)
    assert "FAILED: too few sharp frames" in page
    assert "viewer.html" not in page and "library/2026-12-26_frank_sti-car/report.txt" in page
    assert "1 failed" in page


def test_waiting_items_show_their_state():
    page = index_page.render_index([], [
        waiting("a.mp4", ready=False),
        waiting("b.mp4", ready=True, what="hall"),
        waiting("c.txt", ready=False, hold="notes file with no footage yet", what="loft"),
    ], NOW)
    assert "received, still arriving" in page and "received, waiting to be scanned" in page
    assert "notes file with no footage yet" in page
    assert "3 waiting" in page and "kitchen" in page and "hall" in page


def test_no_waiting_section_when_nothing_waits():
    assert "Waiting" not in index_page.render_index([pack("a")], [], NOW)


def test_names_are_escaped():
    page = index_page.render_index(
        [pack("a", who="<script>alert(1)</script>", what='"><img src=x>'),
         failed("b", "<script>bad()</script>")],
        [waiting("x.mp4", ready=False, who="<b>w</b>", hold="<i>p</i>")], NOW)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "<img src=x>" not in page and "<b>w</b>" not in page and "<i>p</i>" not in page


def test_folder_names_in_links_are_quoted():
    page = index_page.render_index([pack('a b#1"x')], [], NOW)
    assert "library/a%20b%231%22x/viewer.html" in page


def test_empty_library_explains_how_to_send_a_scan():
    page = index_page.render_index([], [], NOW)
    assert "inbox" in page and "No scans yet" in page


def test_corrupt_or_missing_pack_json_is_listed_unreadable(tmp_path):
    lib = tmp_path / "library"
    (lib / "good").mkdir(parents=True)
    m = pack("ignored")
    del m["folder"]
    (lib / "good" / "pack.json").write_text(json.dumps(m), encoding="utf-8")
    (lib / "broken").mkdir()
    (lib / "broken" / "pack.json").write_text("{not json", encoding="utf-8")
    (lib / "empty").mkdir()
    (lib / "wrong").mkdir()
    (lib / "wrong" / "pack.json").write_text("[1, 2]", encoding="utf-8")
    (lib / "stray.txt").write_text("x")
    packs = index_page.load_packs(lib)
    by = {p["folder"]: p for p in packs}
    assert set(by) == {"good", "broken", "empty", "wrong"}
    assert by["good"]["status"] == "ok"
    assert all(by[n]["status"] == "unreadable" and by[n]["failure"] for n in ("broken", "empty", "wrong"))
    page = index_page.render_index(packs, [], NOW)
    assert page.count("UNREADABLE") == 3 and "broken" in page


def test_hand_edited_manifest_with_wrong_types_still_renders():
    page = index_page.render_index(
        [pack("a", marks="lots", files="none", received=12, who=None, what=["x"])], [], NOW)
    assert "VLPS scans" in page and "library/a/viewer.html" not in page


def test_partial_and_hidden_folders_are_not_listed(tmp_path):
    lib = tmp_path / "library"
    for name in ("2026-12-27_sam_garage.partial", ".sync"):
        (lib / name).mkdir(parents=True)
    assert index_page.load_packs(lib) == []
    assert index_page.load_packs(tmp_path / "missing") == []


def test_page_has_no_external_references():
    page = index_page.render_index([pack("a"), failed("b", "r")], [waiting("x.mp4", ready=True)], NOW)
    assert "http" not in page and "<script" not in page.lower()


def test_write_index_writes_utf8_page_from_the_library(tmp_path):
    lib = tmp_path / "library" / "2026-12-27_zoe_kuche"
    lib.mkdir(parents=True)
    m = pack("x", who="Zoë", what="küche 漢")
    del m["folder"]
    (lib / "pack.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    out = index_page.write_index(tmp_path, [], NOW)
    assert out == tmp_path / "index.html"
    text = out.read_bytes().decode("utf-8")
    assert "Zoë" in text and "küche 漢" in text and 'charset="utf-8"' in text


BROWSER_CHECK = r"""
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto('file://' + process.argv[2]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  const rows = await page.locator('.scan').count();
  const visible = await page.getByText('garage').first().isVisible();
  await page.screenshot({ path: process.argv[3], fullPage: true });
  await browser.close();
  console.log(JSON.stringify({ overflow, rows, visible, errors }));
})().catch(e => { console.log('LAUNCH ' + e); process.exit(2); });
"""


def test_page_renders_in_a_real_browser_at_phone_width(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    packs = [
        pack("2026-12-27_sam_garage"),
        pack("b", who="Frank", what="a very long name for a room " * 4, units="arbitrary", kind="object"),
        failed("c", "the video gave only 3 usable frames; at least 10 are needed " * 2),
        {"folder": "d" * 60, "status": "unreadable", "failure": "pack.json is missing"},
    ]
    page, shot, script = tmp_path / "index.html", tmp_path / "shot.png", tmp_path / "check.js"
    page.write_text(index_page.render_index(packs, [waiting("x.mp4", ready=False)], NOW), encoding="utf-8")
    script.write_text(BROWSER_CHECK)
    run = subprocess.run(["node", str(script), str(page), str(shot)], capture_output=True, text=True, timeout=120)
    if run.returncode == 2 or "Cannot find module" in run.stderr:
        pytest.skip("playwright is not available: " + (run.stdout + run.stderr)[-200:])
    got = json.loads(run.stdout.strip().splitlines()[-1])
    assert got == {"overflow": 0, "rows": 4, "visible": True, "errors": []}, got


def test_unconfirmed_scale_is_shown_on_the_row():
    page = index_page.render_index([pack("a", scale_status="no_independent_check")], [], NOW)
    assert "scale unchecked" in page
    assert "scale unchecked" not in index_page.render_index([pack("a")], [], NOW)
