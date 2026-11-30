#!/usr/bin/env python3
"""The archive.org items of src/survey/archive-items.tsv uploaded, one at a time, and checked.

Usage: tools/dev/builds/ia-venv/bin/python tools/survey/archive_upload.py [--dry-run] [--check]
           [--only IDENTIFIER ...] [--limit N] [--pause SECONDS] [--retry-pause SECONDS]

Runs with the internetarchive package (pinned at 5.12.0, in the virtual environment above, git-ignored:
python3 -m venv tools/dev/builds/ia-venv && tools/dev/builds/ia-venv/bin/pip install internetarchive==5.12.0)
and the archive.org login `ia configure` writes; the key stays outside the repository.

Each item gets two files: the game's ZIP under its download's name (the original from the mirror, MIRROR
in tools/dev/dev.cfg, or the patched one from tools/dev/builds/archive/patched/, archive_set.py), checked
against archive.tsv's upload_sha256 before it goes; and the catalogue's snapshot as <download>.png. Its
metadata: mediatype software, collection atarist-hd-gemdos-gemdrive (the project's own), title,
creator (the publisher, left out when unknown), date, subject, description.

An item already on archive.org is not uploaded again: a file whose MD5 is the local one is skipped, and
metadata that differ are updated. A file still in archive.org's queue (a task other than the derive pending
on the item) is waited for, not sent again. An upload that archive.org refuses or times out is tried once
more, --retry-pause seconds later (10 minutes by default), with only the files still missing
then; a second refusal stops the run. --check uploads nothing and compares every item with archive.org: the
files' MD5 and the metadata. --dry-run prints what would be done, without a network request. Every action
is appended to tools/dev/builds/archive/upload.log (one JSON line each).

Uploading publishes: an item is public once archive.org has processed it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SURVEY = REPO / "src" / "survey"
BUILDS = REPO / "tools" / "dev" / "builds"
PATCHED = BUILDS / "archive" / "patched"
SNAPSHOTS = BUILDS / "survey" / "snapshots"
LOG = BUILDS / "archive" / "upload.log"
COLLECTION = "atarist-hd-gemdos-gemdrive"


def mirror_site() -> Path:
    for line in (REPO / "tools" / "dev" / "dev.cfg").read_text().splitlines():
        if line.startswith("MIRROR="):
            return Path(line.split("=", 1)[1].strip()) / "site"
    sys.exit("error: MIRROR not set in tools/dev/dev.cfg")


def digest(path: Path, kind: str) -> str:
    h = hashlib.new(kind)
    h.update(path.read_bytes())
    return h.hexdigest()


def plan(item: dict, entry: dict, site: Path) -> tuple[dict[str, Path], dict]:
    """The item's files (name on archive.org -> local path) and its metadata."""
    name = Path(entry["archive"]).name
    zip_path = site / entry["archive"] if entry["kind"] == "original" else PATCHED / entry["archive"].replace("/", "__")
    if not zip_path.is_file():
        sys.exit(f"error: {item['identifier']}: no {zip_path}")
    if digest(zip_path, "sha256") != entry["upload_sha256"]:
        sys.exit(f"error: {item['identifier']}: {zip_path} is not the table's file (upload_sha256)")
    files = {name: zip_path}
    if item["picture"] and (SNAPSHOTS / item["picture"]).is_file():
        files[Path(name).stem + ".png"] = SNAPSHOTS / item["picture"]
    meta = {"mediatype": "software", "collection": COLLECTION, "title": item["title"],
            "subject": item["subject"].split(";"), "description": item["description"]}
    if item["creator"]:
        meta["creator"] = item["creator"]
    if item["date"]:
        meta["date"] = item["date"]
    return files, meta


def differs(remote: dict, meta: dict) -> dict:
    """The metadata fields whose value on archive.org is not ours (collection left alone once set)."""
    out = {}
    for k, v in meta.items():
        if k == "collection":
            continue
        have = remote.get(k)
        if k == "description" and isinstance(have, str):
            have = have.replace(' rel="ugc nofollow"', "")  # archive.org adds it to every link
        if isinstance(v, list):
            have = have if isinstance(have, list) else [have] if have else []
        if have != v:
            out[k] = v
    return out


def settle(session, ident: str, wait: float = 120, limit: float = 3600) -> bool:
    """Wait until no upload of the item is still queued or running (its derive does not count)."""
    end = time.time() + limit
    while True:
        try:
            pending = [t for t in session.get_tasks(ident, params={"catalog": 1, "history": 0})
                       if t.cmd != "derive.php"]
        except Exception:
            pending = [None]
        if not pending:
            return True
        if time.time() > end:
            return False
        time.sleep(wait)


def log(record: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--pause", type=float, default=30)
    ap.add_argument("--retry-pause", type=float, default=600)
    a = ap.parse_args()
    site = mirror_site()
    entries = {r["archive"]: r for r in csv.DictReader(open(SURVEY / "archive.tsv", newline=""), delimiter="\t")}
    items = list(csv.DictReader(open(SURVEY / "archive-items.tsv", newline=""), delimiter="\t"))
    if a.only:
        unknown = set(a.only) - {i["identifier"] for i in items}
        if unknown:
            sys.exit(f"error: not in archive-items.tsv: {' '.join(sorted(unknown))}")
        items = [i for i in items if i["identifier"] in a.only]
    if a.limit:
        items = items[: a.limit]
    plans = [(i, *plan(i, entries[i["archive"]], site)) for i in items]
    if a.dry_run:
        for item, files, meta in plans:
            print(f"{item['identifier']}: {', '.join(f'{n} ({p.stat().st_size} bytes)' for n, p in files.items())}; "
                  f"{meta['title']} | {meta.get('creator', '')} | {meta.get('date', '')}")
        print(f"{len(plans)} items, {sum(len(f) for _, f, _ in plans)} files, "
              f"{sum(p.stat().st_size for _, f, _ in plans for p in f.values()) / 1e6:.0f} MB; nothing sent")
        return 0

    import internetarchive as ia  # the virtual environment's
    session = ia.get_session()
    if not a.check and not session.access_key:
        sys.exit("error: no archive.org login: run `ia configure` first")
    counts = {"uploaded": 0, "updated": 0, "same": 0, "problem": 0}
    for n, (item, files, meta) in enumerate(plans, 1):
        ident = item["identifier"]
        try:
            remote = session.get_item(ident)
        except Exception as exc:  # archive.org did not answer (502, timeout): stop, nothing else is sent
            log({"identifier": ident, "lookup": False, "error": str(exc)})
            print(f"[{n}/{len(plans)}] {ident}: archive.org did not answer, stopping: {exc}")
            counts["problem"] += 1
            break
        have = {f["name"]: f.get("md5") for f in remote.files} if remote.exists else {}
        missing = {k: p for k, p in files.items() if have.get(k) != digest(p, "md5")}
        changed = differs(remote.metadata, meta) if remote.exists else meta
        if a.check:
            status = "same" if not missing and not changed else "problem"
            counts[status] += 1
            if status == "problem":
                print(f"{ident}: files {sorted(missing) or 'ok'}, metadata {sorted(changed) or 'ok'}")
            log({"identifier": ident, "check": status, "files": sorted(missing), "metadata": sorted(changed)})
            continue
        if missing:
            responses = None
            for attempt in (1, 2):
                if not settle(session, ident):
                    print(f"[{n}/{len(plans)}] {ident}: an earlier upload still queued after an hour, stopping")
                    break
                try:
                    remote = session.get_item(ident)
                except Exception as exc:  # no answer (network down): stop, nothing else is sent
                    log({"identifier": ident, "lookup": False, "error": str(exc)})
                    print(f"[{n}/{len(plans)}] {ident}: archive.org did not answer, stopping: {exc}")
                    break
                have = {f["name"]: f.get("md5") for f in remote.files} if remote.exists else {}
                missing = {k: p for k, p in files.items() if have.get(k) != digest(p, "md5")}
                if not missing:
                    responses = []
                    break
                try:
                    responses = remote.upload({k: str(p) for k, p in missing.items()}, metadata=meta, retries=3,
                                              retries_sleep=30, verbose=False, checksum=True)
                    break
                except Exception as exc:  # archive.org refused it or timed out
                    log({"identifier": ident, "upload": sorted(missing), "ok": False, "attempt": attempt,
                         "error": str(exc)})
                    print(f"[{n}/{len(plans)}] {ident}: refused ({attempt}): {exc}")
                    if attempt == 1:
                        time.sleep(a.retry_pause)
            if responses is None:  # refused twice, or still queued: stop, nothing else is sent
                print(f"[{n}/{len(plans)}] {ident}: stopping")
                counts["problem"] += 1
                break
            if not responses:  # what had been queued arrived meanwhile
                counts["uploaded"] += 1
                print(f"[{n}/{len(plans)}] {ident}: arrived from the earlier upload")
                continue
            ok = all(r.status_code == 200 for r in responses)
            counts["uploaded" if ok else "problem"] += 1
            log({"identifier": ident, "upload": sorted(missing), "ok": ok,
                 "status": [r.status_code for r in responses]})
            print(f"[{n}/{len(plans)}] {ident}: uploaded {', '.join(sorted(missing))}" + ("" if ok else " FAILED"))
        elif changed:
            r = remote.modify_metadata(changed)
            ok = r.status_code == 200
            counts["updated" if ok else "problem"] += 1
            log({"identifier": ident, "metadata": sorted(changed), "ok": ok, "status": r.status_code})
            print(f"[{n}/{len(plans)}] {ident}: metadata {', '.join(sorted(changed))}" + ("" if ok else " FAILED"))
            if not ok:  # archive.org refused the change: stop, nothing else is sent
                break
        else:
            counts["same"] += 1
            print(f"[{n}/{len(plans)}] {ident}: already right")
            continue
        time.sleep(a.pause)
    print(", ".join(f"{k} {v}" for k, v in counts.items()))
    return 1 if counts["problem"] else 0


if __name__ == "__main__":
    sys.exit(main())
