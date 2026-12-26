"""The scan library: footage dropped in an inbox becomes packages on one page.

    FOLDER/index.html           the page listing everything
    FOLDER/inbox/               drop a video or a folder of photos here
    FOLDER/library/<package>/   one folder per scan, kept forever

One pass looks at the inbox, scans whatever has finished arriving, files
each result (a failure too) as a package, and rebuilds the page.

Filing is done in an order that cannot lose or copy footage. The scan is
built in a staging folder while the footage stays in the inbox. The finished
package then takes its final name, and only after that is the footage moved
into it, by a plain rename. Each step is recorded, so a step that fails (a
file held open by a sync tool, say) is tried again on the next pass without
scanning again.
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
MAX_ATTEMPTS = 2  # scans started for one item before it is filed as failed
RENAME_TRIES = 5  # a sync tool can hold a new file open for a moment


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


def _recover_partials(library: Path, inbox_dir: Path, keep: set[str], log) -> None:
    """Clear staging folders an interrupted pass left behind.

    A staging folder named in `keep` holds a finished package still waiting
    for its final name, and is left alone. Footage is never put in a staging
    folder, but if any is found there it is moved back to the inbox, and a
    folder that still holds footage is never deleted.
    """
    for partial in sorted(library.glob("*" + PARTIAL)):
        if not partial.is_dir():
            continue
        if partial.name[: -len(PARTIAL)] in keep and (partial / "pack.json").is_file():
            continue
        try:
            source = partial / "source"
            for stranded in sorted(source.iterdir()) if source.is_dir() else []:
                shutil.move(str(stranded), str(_free_path(inbox_dir, stranded.name)))
                log(f"Put {stranded.name} back in the inbox: an earlier pass stopped while filing it.")
            shutil.rmtree(partial)
        except OSError as exc:
            log(f"Could not clear {partial.name} ({exc}). It is left as it is, with anything inside it.")


def _mark(entry) -> str | None:
    """The package an item is part-way through being filed as, if its record names one safely."""
    name = entry.get("filing") if isinstance(entry, dict) else None
    if not isinstance(name, str) or not name or name.startswith(".") or Path(name).name != name:
        return None
    return name


def _package_name(library: Path, item: inbox.Item) -> str:
    day = datetime.fromtimestamp(item.received).strftime("%Y-%m-%d")
    base = f"{day}_{inbox.slug(item.who)}_{inbox.slug(item.what)}"
    name, n = base, 1
    while (library / name).exists() or (library / (name + PARTIAL)).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def _failure(item: inbox.Item, staging: Path, reason: str) -> dict:
    """Leave `staging` holding only a failure report, and return that report."""
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    result = report.failure_report(
        video_name=item.path.name, options={}, dists=item.dists, edge_cm=item.edge_cm, frame_set=None, message=reason
    )
    pipeline.write_reports(staging, result)
    return result


def _run_one(item: inbox.Item, staging: Path, log, scan) -> tuple[dict, str | None]:
    """Scan one item into `staging`. Returns (its report, the failure reason or None)."""
    if item.kind == "unknown":
        return _failure(item, staging, NOT_FOOTAGE), NOT_FOOTAGE
    opts = pipeline.ScanOptions(video=item.path, out=staging, dists=dict(item.dists), edge_cm=item.edge_cm)
    try:
        result = scan(opts, log=log)
    except VideoError as exc:
        reason = str(exc)
    except Exception as exc:  # one bad item must not stop the others
        reason = f"unexpected error: {type(exc).__name__}: {exc}"
    else:
        return result, (None if result.get("status") == "ok" else result.get("failure") or "the scan did not finish")
    return _failure(item, staging, reason), reason


def _rename(src: Path, dst: Path, sleep) -> None:
    """Rename, trying a few times: on Windows a file that is briefly open elsewhere blocks it."""
    for attempt in range(RENAME_TRIES):
        try:
            os.rename(src, dst)
            return
        except OSError:
            if attempt == RENAME_TRIES - 1:
                raise
            sleep(1.0)


def run_pass(
    folder: Path,
    now: float | None = None,
    quiet: float = inbox.QUIET_SECONDS,
    log=print,
    scan=pipeline.run_scan,
    sleep=time.sleep,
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

    def clock() -> float:
        return now + (time.time() - started)

    state_path = library / STATE_FILE
    state = _load_state(state_path)
    filing = {_mark(e) for e in state.values()} - {None}
    _recover_partials(library, inbox_dir, filing, log)

    scanned, failed = [], []
    handled: set[str] = set()  # inbox names dealt with in this pass
    holds: dict[str, str] = {}  # why a handled item is still in the inbox
    while True:
        # Look again before every item: footage that arrived during the last scan goes on
        # the page now, and an item that changed while it waited its turn is not scanned.
        items, state = inbox.list_items(inbox_dir, state, clock(), quiet)
        _save_state(state_path, state)
        for item in items:
            if item.path.name in holds:
                item.hold, item.ready = holds[item.path.name], False
        todo = [i for i in items if i.ready and i.path.name not in handled]
        if not todo:
            break
        item = todo[0]
        key = item.path.name
        handled.add(key)
        entry = state[key]

        name = _mark(entry)
        staging = library / (name + PARTIAL) if name else None
        if name and (library / name / "pack.json").is_file():
            step = "move"  # an earlier pass filed the package but could not move the footage
        elif name and (staging / "pack.json").is_file():
            step = "rename"  # an earlier pass finished the package but could not give it its name
        else:
            step = "scan"
            entry.pop("filing", None)

        try:
            if step == "scan":
                name = _package_name(library, item)
                staging = library / (name + PARTIAL)
                item.hold = "received, being scanned now"  # a scan can take many minutes
                index_page.write_index(folder, items, clock())
                item.hold = None

                attempts = entry.get("attempts", 0) if isinstance(entry.get("attempts"), int) else 0
                staging.mkdir(parents=True)
                if attempts >= MAX_ATTEMPTS:
                    reason = f"scanning this was started {attempts} times and never finished, so it was not tried again"
                    result = _failure(item, staging, reason)
                else:
                    entry["attempts"] = attempts + 1  # written down first, in case the scan kills the program
                    _save_state(state_path, state)
                    log(f"Scanning {key} ...")
                    result, reason = _run_one(item, staging, log, scan)

                (staging / "source").mkdir(exist_ok=True)
                manifest = pack.build_manifest(
                    item_meta={
                        "who": item.who,
                        "what": item.what,
                        "kind": item.scan_kind,
                        "source_name": key,
                        "source_type": item.kind,
                        "problems": list(item.problems),
                    },
                    report=result,
                    failure=reason,
                    received=item.received,
                    scanned=clock(),
                    pack_dir=staging,
                )
                pack.write_pack(staging, manifest, result)
                entry["filing"] = name  # from here on the scan is never repeated
                _save_state(state_path, state)

            if step in ("scan", "rename"):
                _rename(staging, library / name, sleep)
            final = library / name
            (final / "source").mkdir(exist_ok=True)
            # a plain rename: same drive by construction, so never a copy, and never onto another file
            os.rename(item.path, _free_path(final / "source", key))
        except OSError as exc:
            if entry.get("filing"):
                where = f"scanned as {name}, but " if (library / name).is_dir() else "scanned, but "
                holds[key] = f"{where}could not be moved out of the inbox ({exc.strerror or exc}); it will be tried again"
            else:
                holds[key] = f"could not be scanned yet ({exc.strerror or exc}); it will be tried again"
            log(f"Could not file {key}: {exc}")
            continue

        if item.notes is not None:
            try:
                os.rename(item.notes, _free_path(final / "source", item.notes.name))
            except OSError as exc:
                log(f"Could not move {item.notes.name} out of the inbox: {exc}")
        state.pop(key, None)
        _save_state(state_path, state)
        try:
            filed = json.loads((final / "pack.json").read_text(encoding="utf-8"))
            ok, why = filed.get("status") == "ok", filed.get("failure")
        except (OSError, ValueError, AttributeError):
            ok, why = False, "its pack.json could not be read"
        (scanned if ok else failed).append(name)
        log(f"Filed {key} as {name}." if ok else f"Filed {key} as {name}: FAILED: {why}")

    index_page.write_index(folder, items, clock())
    return {"scanned": scanned, "failed": failed, "waiting": [i.path.name for i in items]}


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
            run_pass(folder, quiet=quiet, log=log, scan=scan, sleep=sleep)
        except Exception as exc:  # a drive that drops out for a minute must not end the watch
            log(f"This check failed and will be tried again: {type(exc).__name__}: {exc}")
        done += 1
