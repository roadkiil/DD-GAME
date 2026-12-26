import os

from roomscan import inbox

NOW = 1_800_000_000.0


def put(path, size=100, age=3600.0):
    """Create a file of `size` bytes last modified `age` seconds before NOW."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (NOW - age, NOW - age))
    return path


def put_folder(path, count=12, age=3600.0, size=40, suffix=".jpg"):
    """A folder of `count` photos, the folder and every photo last changed `age` seconds before NOW."""
    for i in range(count):
        put(path / f"IMG_{i:03d}{suffix}", size=size, age=age)
    path.mkdir(parents=True, exist_ok=True)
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
    folder = put_folder(tmp_path / "Sam - vase", count=12)
    put(folder / "sub" / "x.jpg", size=10)
    os.utime(folder / "sub", (NOW - 3600, NOW - 3600))
    os.utime(folder, (NOW - 3600, NOW - 3600))
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    assert len(items) == 1 and items[0].kind == "photos" and items[0].size == 490 and items[0].ready


def test_photo_folder_waits_five_times_longer_than_a_file(tmp_path):
    # photos are added one at a time from a phone, with pauses a single file never has
    put_folder(tmp_path / "vase", age=299)
    put(tmp_path / "clip.mp4", age=299)
    got = by_name(inbox.list_items(tmp_path, {}, NOW)[0])
    assert got["clip.mp4"].ready and not got["vase"].ready
    assert by_name(inbox.list_items(tmp_path, {}, NOW + 2)[0])["vase"].ready


def test_photo_folder_that_gained_a_photo_is_not_ready(tmp_path):
    folder = put_folder(tmp_path / "vase", age=3600)
    _, state = inbox.list_items(tmp_path, {}, NOW)
    put(folder / "IMG_900.jpg", age=3600)  # the photo carries its old camera date
    os.utime(folder, (NOW - 3600, NOW - 3600))  # a sync tool that hides even the folder's change
    items, _ = inbox.list_items(tmp_path, state, NOW + 30)
    assert not items[0].ready


def test_folder_with_too_few_photos_is_held_not_scanned(tmp_path):
    put_folder(tmp_path / "Sam - vase", count=4, age=86400)
    (tmp_path / "empty").mkdir()
    os.utime(tmp_path / "empty", (NOW - 86400, NOW - 86400))
    put_folder(tmp_path / "iphone", count=15, age=86400, suffix=".HEIC")
    got = by_name(inbox.list_items(tmp_path, {}, NOW)[0])
    assert not any(i.ready for i in got.values())
    assert got["Sam - vase"].hold == "folder has 4 photos so far; at least 10 are needed"
    assert got["empty"].hold == "folder has 0 photos so far; at least 10 are needed"
    assert "0 photos" in got["iphone"].hold and "HEIC" in got["iphone"].hold


def test_loose_photo_is_held_with_what_to_do(tmp_path):
    put(tmp_path / "IMG_0001.jpg", age=86400)
    put(tmp_path / "IMG_0002.HEIC", age=86400)
    items, _ = inbox.list_items(tmp_path, {}, NOW)
    assert [i.ready for i in items] == [False, False]
    assert all("folder" in i.hold for i in items)


def test_item_that_cannot_be_read_is_listed_with_the_reason(tmp_path):
    folder = put_folder(tmp_path / "vase")
    (folder / "broken.jpg").symlink_to(tmp_path / "nowhere.jpg")
    items, state = inbox.list_items(tmp_path, {}, NOW)
    assert len(items) == 1 and not items[0].ready and "could not be read" in items[0].hold
    assert "vase" in state


def test_state_keeps_its_extra_marks_while_the_item_is_unchanged(tmp_path):
    put(tmp_path / "a.mp4", size=100)
    _, state = inbox.list_items(tmp_path, {}, NOW)
    state["a.mp4"].update(attempts=1, filing="2026-12-27_x")
    _, state = inbox.list_items(tmp_path, state, NOW + 30)
    assert state["a.mp4"]["attempts"] == 1 and state["a.mp4"]["filing"] == "2026-12-27_x"
    put(tmp_path / "a.mp4", size=150)  # different footage under the same name
    _, state = inbox.list_items(tmp_path, state, NOW + 60)
    assert "attempts" not in state["a.mp4"] and "filing" not in state["a.mp4"]


def test_nonsense_in_the_state_is_ignored(tmp_path):
    put(tmp_path / "a.mp4")
    for bad in ("yesterday", None, 1e30, float("nan"), -5, True):
        state = {"a.mp4": {"size": 100, "first_seen": bad}}
        items, new = inbox.list_items(tmp_path, state, NOW)
        assert items[0].received == NOW and new["a.mp4"]["first_seen"] == NOW
    items, _ = inbox.list_items(tmp_path, {"a.mp4": {"size": "big", "first_seen": NOW - 9}}, NOW)
    assert items[0].received == NOW
    assert inbox.list_items(tmp_path, ["not", "a", "dict"], NOW)[0][0].ready


def test_notes_file_saved_with_a_byte_order_mark_keeps_its_first_line(tmp_path):
    put(tmp_path / "clip.mp4")
    notes = tmp_path / "clip.txt"
    notes.write_bytes(b"\xef\xbb\xbfdist 0-1 = 317.8\r\nwho = Sam\r\n")
    os.utime(notes, (NOW - 3600, NOW - 3600))
    item = inbox.list_items(tmp_path, {}, NOW)[0][0]
    assert item.dists == {(0, 1): 317.8} and item.who == "Sam" and item.problems == []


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
