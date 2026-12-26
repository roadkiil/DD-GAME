import ast
from pathlib import Path

import roomscan
from roomscan import pipeline, report


def test_every_text_read_and_write_names_its_encoding():
    # Windows defaults to a legacy encoding that cannot hold an emoji or Cyrillic file name
    missing = []
    for path in sorted(Path(roomscan.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("read_text", "write_text")
                    and not any(k.arg == "encoding" for k in node.keywords)):
                missing.append(f"{path.name}:{node.lineno}")
    assert missing == []


def test_report_for_footage_with_an_emoji_name_is_written_as_utf8(tmp_path):
    rep = report.failure_report(video_name="\U0001f697 \u043c\u0430\u0448\u0438\u043d\u0430.mp4", options={},
                                dists={}, edge_cm=None, frame_set=None, message="no frames")
    pipeline.write_reports(tmp_path, rep)
    assert "\U0001f697 \u043c\u0430\u0448\u0438\u043d\u0430.mp4" in (tmp_path / "report.txt").read_bytes().decode("utf-8")
