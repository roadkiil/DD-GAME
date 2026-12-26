"""The scan library: footage dropped in an inbox becomes packages on one page.

    FOLDER/index.html           the page listing everything
    FOLDER/inbox/               drop a video or a folder of photos here
    FOLDER/library/<package>/   one folder per scan, kept forever

One pass looks at the inbox, scans whatever has finished arriving, files
each result (a failure too) as a package, and rebuilds the page. Footage
stays in the inbox until its scan has finished, so an interrupted pass
loses nothing: the next pass starts that item again.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import inbox, index_page, pack, pipeline, report
from .frames import VideoError

STATE_FILE = ".inbox-state.json"
WATCH_SECONDS = 30.0
PARTIAL = ".partial"
NOT_FOOTAGE = "not a video or a folder of photos"


def _load_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _save_state(path: Path, state: dict) -> None:
    staging = path.with_name(path.name + ".tmp")
    staging.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(staging, path)


def _free_path(folder: Path, name: str) -> Path:
    """`folder/name`, or with -2, -3 ... before the suffix when that is taken."""
    stem, suffix = (name, "") if (folder / name).is_dir() else (Path(name).stem, Path(name).suffix)
    path, n = folder / name, 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}{suffix}"
    return path


def _recover_partials(library: Path, inbox_dir: Path, log) -> None:
    """Clear staging folders an interrupted pass left behind.

    Footage only reaches a staging folder in the last moments of filing. If
    the pass died right then, the footage is put back in the inbox first.
    """
    for partial in sorted(library.glob("*" + PARTIAL)):
        if not partial.is_dir():
            continue
        try:
            source = partial / "source"
            for stranded in sorted(source.iterdir()) if source.is_dir() else []:
                shutil.move(str(stranded), str(_free_path(inbox_dir, stranded.name)))
                log(f"Put {stranded.name} back in the inbox: an earlier pass stopped while filing it.")
            shutil.rmtree(partial)
        except OSError as exc:
            log(f"Could not clear {partial.name} ({exc}). It is left as it is.")


def _package_name(library: Path, item: inbox.Item) -> str:
    day = datetime.fromtimestamp(item.received).strftime("%Y-%m-%d")
    base = f"{day}_{inbox.slug(item.who)}_{inbox.slug(item.what)}"
    name, n = base, 1
    while (library / name).exists() or (library / (name + PARTIAL)).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def _run_one(item: inbox.Item, staging: Path, log, scan) -> tuple[dict, str | None]:
    """Scan one item into `staging`. Returns (its report, the failure reason or None)."""
    reason = None
    result = None
    if item.kind == "unknown":
        reason = NOT_FOOTAGE
    else:
        opts = pipeline.ScanOptions(video=item.path, out=staging, dists=dict(item.dists), edge_cm=item.edge_cm)
        try:
            result = scan(opts, log=log)
        except VideoError as exc:
            reason = str(exc)
        except Exception as exc:  # one bad item must not stop the others
            reason = f"unexpected error: {type(exc).__name__}: {exc}"
    if reason is None:
        return result, (None if result.get("status") == "ok" else result.get("failure") or "the scan did not finish")

    # nothing usable was written: leave a clean folder holding only a failure report
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    result = report.failure_report(
        video_name=item.path.name, options={}, dists=item.dists, edge_cm=item.edge_cm, frame_set=None, message=reason
    )
    (staging / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (staging / "report.txt").write_text(report.render_text(result), encoding="utf-8")
    return result, reason


def run_pass(
    folder: Path,
    now: float | None = None,
    quiet: float = inbox.QUIET_SECONDS,
    log=print,
    scan=pipeline.run_scan,
) -> dict:
    """Look at the inbox once: scan and file what is ready, then rebuild the page.

    Returns {"scanned": [package names], "failed": [package names], "waiting": [inbox names]}.
    """
    folder = Path(folder)
    started = time.time()
    now = started if now is None else now
    inbox_dir, library = folder / "inbox", folder / "library"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    library.mkdir(parents=True, exist_ok=True)
    _recover_partials(library, inbox_dir, log)

    state_path = library / STATE_FILE
    items, state = inbox.list_items(inbox_dir, _load_state(state_path), now, quiet)
    _save_state(state_path, state)

    def clock() -> float:
        return now + (time.time() - started)

    scanned, failed = [], []
    waiting = [i for i in items if not i.ready]
    ready = [i for i in items if i.ready]
    for position, item in enumerate(ready):
        # a scan can take many minutes: keep the page true while it runs
        item.hold = "received, being scanned now"
        in_view = sorted(waiting + ready[position:], key=lambda i: i.path.name)
        index_page.write_index(folder, in_view, clock())
        item.hold = None
        name = _package_name(library, item)
        staging = library / (name + PARTIAL)
        staging.mkdir(parents=True)
        log(f"Scanning {item.path.name} ...")
        result, reason = _run_one(item, staging, log, scan)

        # file it: footage and notes go into the package, then the package takes its final name
        problems = list(item.problems)
        try:
            (staging / "source").mkdir(exist_ok=True)
            shutil.move(str(item.path), str(staging / "source" / item.path.name))
            if item.notes is not None:
                try:
                    shutil.move(str(item.notes), str(staging / "source" / item.notes.name))
                except OSError as exc:
                    problems.append(f"the notes file could not be moved out of the inbox ({exc})")
            manifest = pack.build_manifest(
                item_meta={
                    "who": item.who,
                    "what": item.what,
                    "kind": item.scan_kind,
                    "source_name": item.path.name,
                    "source_type": item.kind,
                    "problems": problems,
                },
                report=result,
                failure=reason,
                received=item.received,
                scanned=clock(),
                pack_dir=staging,
            )
            pack.write_pack(staging, manifest, result)
            os.rename(staging, library / name)
        except OSError as exc:
            # Could not file it (a sync tool holding the file open, a full disk). Put back
            # anything already moved and leave the item waiting; the next pass tries again.
            _recover_partials(library, inbox_dir, lambda _: None)
            shutil.rmtree(staging, ignore_errors=True)
            item.ready = False
            item.hold = f"scanned, but could not be moved out of the inbox ({exc}); it will be tried again"
            waiting.append(item)
            log(f"Could not file {item.path.name}: {exc}")
            continue

        state.pop(item.path.name, None)
        _save_state(state_path, state)
        if reason is None:
            scanned.append(name)
            log(f"Filed {item.path.name} as {name}.")
        else:
            failed.append(name)
            log(f"Filed {item.path.name} as {name}: FAILED: {reason}")

    index_page.write_index(folder, sorted(waiting, key=lambda i: i.path.name), clock())
    return {"scanned": scanned, "failed": failed, "waiting": [i.path.name for i in waiting]}


def watch(
    folder: Path,
    every: float = WATCH_SECONDS,
    quiet: float = inbox.QUIET_SECONDS,
    log=print,
    sleep=time.sleep,
    passes: int | None = None,
    scan=pipeline.run_scan,
) -> None:
    """Run a pass, wait `every` seconds, and repeat: forever, or `passes` times."""
    done = 0
    while passes is None or done < passes:
        if done:
            sleep(every)
        try:
            run_pass(folder, quiet=quiet, log=log, scan=scan)
        except Exception as exc:  # a drive that drops out for a minute must not end the watch
            log(f"This check failed and will be tried again: {type(exc).__name__}: {exc}")
        done += 1
