import os

from roomscan import inbox

NOW = 1_800_000_000.0


def put(path, size=100, age=3600.0):
    """Create a file of `size` bytes last modified `age` seconds before NOW."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (NOW - age, NOW - age))
    return path


def by_name(items):
    return {i.path.name: i for i in items}


def test_slug_is_safe():
    assert inbox.slug("Sam's <b>Garage</b> ../x") == "sam-s-b-garage-b-x"
    assert inbox.slug("  ") == "unnamed" and len(inbox.slug("a" * 99)) == 40


def test_parse_name():
    assert inbox.parse_name("Sam - garage") == ("Sam", "garage")
    assert inbox.parse_name("living room") == ("unknown", "living room")


def test_parse_notes_reads_fields_and_reports_bad_lines():
    meta, problems = inbox.parse_notes(
        "who = Sam\nkind = object\ndist 0-1 = 317.8\nedge = 16\n# c\nbanana\ndist 0-0 = 5\nkind = boat\n"
    )
    assert meta == {"who": "Sam", "kind": "object", "dists": {(0, 1): 317.8}, "edge_cm": 16.0}
    assert len(problems) == 3 and problems[0].startswith("line 6 not understood")


def test_parse_notes_rejects_a_bad_edge():
    meta, problems = inbox.parse_notes("edge = -3\nedge = wide\n")
    assert "edge_cm" not in meta and len(problems) == 2


def test_old_quiet_video_is_ready_and_new_one_is_not(tmp_path):
    put(tmp_path / "Sam - garage.mp4", age=3600)
    put(tmp_path / "Frank - den.MOV", age=5)
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    got = by_name(items)
    assert got["Sam - garage.mp4"].ready and got["Sam - garage.mp4"].kind == "video"
    assert (got["Sam - garage.mp4"].who, got["Sam - garage.mp4"].what) == ("Sam", "garage")
    assert not got["Frank - den.MOV"].ready and got["Frank - den.MOV"].kind == "video"


def test_size_change_since_last_pass_means_still_arriving(tmp_path):
    put(tmp_path / "a.mp4", size=100, age=3600)
    _, state = inbox.list_items(tmp_path, {}, NOW)
    put(tmp_path / "a.mp4", size=250, age=3600)  # a sync tool that keeps the original timestamp
    items, state = inbox.list_items(tmp_path, state, NOW + 30)
    assert not items[0].ready and items[0].size == 250
    items, _ = inbox.list_items(tmp_path, state, NOW + 60)
    assert items[0].ready


def test_notes_file_attaches_to_its_footage_and_overrides_the_name(tmp_path):
    put(tmp_path / "clip.mp4")
    notes = put(tmp_path / "clip.txt")
    notes.write_text("who = Sam\nwhat = garage\nkind = object\ndist 0-1 = 317.8\nedge = 16\nnonsense\n", encoding="utf-8")
    os.utime(notes, (NOW - 3600, NOW - 3600))
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    assert len(items) == 1
    item = items[0]
    assert (item.who, item.what, item.scan_kind) == ("Sam", "garage", "object")
    assert item.dists == {(0, 1): 317.8} and item.edge_cm == 16.0 and item.notes == notes
    assert len(item.problems) == 1 and item.ready


def test_new_notes_file_holds_back_its_footage(tmp_path):
    put(tmp_path / "clip.mp4", age=3600)
    put(tmp_path / "clip.txt", age=5)
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    assert not items[0].ready


def test_hidden_and_os_files_are_skipped(tmp_path):
    for name in (".DS_Store", ".exmu-cfg1.data", "desktop.ini", "Thumbs.db"):
        put(tmp_path / name)
    assert inbox.list_items(tmp_path, {}, NOW)[0] == []


def test_unknown_file_is_listed_ready_and_temp_file_is_not(tmp_path):
    put(tmp_path / "plan.pdf")
    put(tmp_path / "x.mp4.part")
    got = by_name(inbox.list_items(tmp_path, {}, NOW)[0])
    assert got["plan.pdf"].kind == "unknown" and got["plan.pdf"].ready
    assert got["x.mp4.part"].kind == "unknown" and not got["x.mp4.part"].ready


def test_orphan_notes_file_is_listed_and_never_ready(tmp_path):
    put(tmp_path / "Sam - garage.txt")
    item = inbox.list_items(tmp_path, {}, NOW)[0][0]
    assert item.kind == "unknown" and not item.ready
    assert item.problems == ["notes file with no footage yet"] and item.hold == item.problems[0]


def test_photo_folder_is_one_item_sized_by_its_files(tmp_path):
    for i in range(3):
        put(tmp_path / "Sam - vase" / f"{i}.jpg", size=40)
    put(tmp_path / "Sam - vase" / "sub" / "x.jpg", size=10)
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    assert len(items) == 1 and items[0].kind == "photos" and items[0].size == 130 and items[0].ready


def test_photo_folder_with_a_fresh_file_is_not_ready(tmp_path):
    put(tmp_path / "vase" / "0.jpg", age=3600)
    put(tmp_path / "vase" / "1.jpg", age=3)
    assert not inbox.list_items(tmp_path, {}, NOW)[0][0].ready


def test_received_time_comes_from_first_sighting(tmp_path):
    put(tmp_path / "a.mp4")
    items, state = inbox.list_items(tmp_path, {}, NOW)
    assert items[0].received == NOW
    items, state = inbox.list_items(tmp_path, state, NOW + 500)
    assert items[0].received == NOW and state["a.mp4"]["first_seen"] == NOW


def test_state_forgets_items_that_left_the_inbox(tmp_path):
    put(tmp_path / "a.mp4")
    _, state = inbox.list_items(tmp_path, {}, NOW)
    (tmp_path / "a.mp4").unlink()
    assert inbox.list_items(tmp_path, state, NOW + 1) == ([], {})


def test_missing_inbox_is_empty(tmp_path):
    assert inbox.list_items(tmp_path / "nope", {}, NOW) == ([], {})


def test_footage_dated_in_the_future_is_not_stuck_forever(tmp_path):
    # a phone or PC with a wrong clock: the timestamp cannot be trusted, so go by what was seen
    put(tmp_path / "a.mp4", age=-86400)
    items, state = inbox.list_items(tmp_path, {}, NOW)
    assert not items[0].ready
    items, state = inbox.list_items(tmp_path, state, NOW + 30)
    assert not items[0].ready
    items, state = inbox.list_items(tmp_path, state, NOW + 61)
    assert items[0].ready
