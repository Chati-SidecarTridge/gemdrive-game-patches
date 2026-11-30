#!/usr/bin/env python3
"""The games that go to archive.org: one item per download that runs from a GEMDOS drive.

Usage: archive_set.py [--patched <run>]

Writes src/survey/archive.tsv from src/survey/patches.tsv and migration.csv, one line per item:

  archive        the download, its path in the mirror's site/ (patches.tsv)
  rows, names    the catalogue rows it is the download of (two for ARBOTARG.ZIP, FUTUREWG.ZIP, MOONPATR.ZIP)
  kind           original (the game runs as it is: the ZIP goes up byte for byte) or patched (the ZIP the
                 patcher page gives back)
  action         the patcher's action: none, gos5, gos4, gdbpb, fastload, rody2
  bytes, sha256  the original ZIP
  upload_bytes, upload_sha256   the ZIP that goes up: the original's, or the patched one's

The patched ZIPs are the patcher page's own: --patched names a run of src/probes/patcher/patch_test.py
(tools/dev/builds/patcher/test-<time>/), whose ZIPs are copied to tools/dev/builds/archive/patched/.
Without it, the patched ZIPs already there are used.

Left out: the downloads the patcher refuses (unsure, not feasible), the other downloads of a game
(another version, another RAM size, a floppy image) and those that are not games of the list (tools,
documents). The table holds names, sizes and hashes only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SURVEY = REPO / "src" / "survey"
OUT = SURVEY / "archive.tsv"
PATCHED = REPO / "tools" / "dev" / "builds" / "archive" / "patched"
FIELDS = ["archive", "rows", "names", "kind", "action", "bytes", "sha256", "upload_bytes", "upload_sha256"]
BUILT = ("gos5", "gos4", "gdbpb", "fastload", "rody2")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--patched", type=Path, help="a patch_test.py run whose ZIPs are the patched ones")
    a = ap.parse_args()
    if a.patched:
        zips = a.patched / "zips"
        if not zips.is_dir():
            sys.exit(f"error: no {zips}")
        PATCHED.mkdir(parents=True, exist_ok=True)
        for z in zips.iterdir():
            shutil.copy2(z, PATCHED / z.name)
    patches = list(csv.DictReader(open(SURVEY / "patches.tsv", newline=""), delimiter="\t"))
    games = {r["row"]: r for r in csv.DictReader(open(SURVEY / "migration.csv", newline=""))}
    items = []
    for p in patches:
        if p["action"] != "none" and p["action"] not in BUILT:
            continue
        rows = p["rows"].split(";")
        items.append({"archive": p["archive"], "rows": p["rows"],
                      "names": " and ".join(dict.fromkeys(games[r]["name"] for r in rows)),
                      "kind": "original" if p["action"] == "none" else "patched",
                      "action": p["action"], "bytes": p["bytes"], "sha256": p["sha256"],
                      "upload_bytes": p["bytes"], "upload_sha256": p["sha256"]})
        if p["action"] != "none":
            z = PATCHED / p["archive"].replace("/", "__")
            if not z.is_file():
                sys.exit(f"error: no patched {z.relative_to(REPO)}: run patch_test.py, then --patched")
            data = z.read_bytes()
            items[-1].update(upload_bytes=str(len(data)), upload_sha256=hashlib.sha256(data).hexdigest())

    # Every game of the catalogue is in the set or has its reason: its verdict is not "as it is" or
    # "fix", or its fix has no build.
    covered = {r for i in items for r in i["rows"].split(";")}
    for row, g in games.items():
        if g["verdict"] in ("as it is", "fix") and row not in covered:
            print(f"left out: row {row}, {g['name']}: {g['verdict']}, no build")
        if row in covered and g["verdict"] not in ("as it is", "fix"):
            sys.exit(f"error: row {row} ({g['name']}) is {g['verdict']!r} but in the set")

    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(items)
    kinds = Counter(i["kind"] for i in items)
    verdicts = Counter(g["verdict"] for g in games.values())
    print(f"{len(items)} items ({kinds['original']} original, {kinds['patched']} patched) for {len(covered)} "
          f"of {len(games)} games ({', '.join(f'{v} {n}' for v, n in verdicts.items())}); "
          f"{sum(int(i['bytes']) for i in items) / 1e6:.0f} MB of originals; {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
