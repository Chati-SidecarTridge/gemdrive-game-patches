#!/usr/bin/env python3
"""Each archive.org item's metadata, generated from the survey's tables.

Usage: archive_items.py [--sample N]

Reads src/survey/archive.tsv (archive_set.py), publishers.tsv (publishers.py), patches.tsv, migration.csv,
catalogue.csv and hardware.tsv, and writes src/survey/archive-items.tsv, one line per item:

  identifier     the item's name on archive.org: atarist-hd-gemdos-gemdrive-<the download's name>, lower case
  archive        the download (archive.tsv), the one file of the item
  title          "<the game's title> (Atari ST)", or "(Atari ST, <version>)" where two items share a title;
                 no two items have the same title
  creator, date  the original publisher and the year (publishers.tsv); empty when unknown
  subject        archive.org's keywords, separated by ";"
  picture        the snapshot the catalogue shows (tools/dev/builds/survey/snapshots/, git-ignored)
  catalogue      the game's row in the catalogue
  description    the item's text, short: "patched and" when patched, ready to run from a hard disk or a GEMDOS/GEMDRIVE
                 drive, the program to start, what it needs; no link

The credit is the game's original publisher, never who packaged, cracked or adapted it, and no link to the
8bitchip.info website. --sample N prints N items' metadata as archive.org would show it.
"""

from __future__ import annotations

import argparse
import csv
import html
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SURVEY = REPO / "src" / "survey"
OUT = SURVEY / "archive-items.tsv"
SITE = "https://gemdrive.sidecartridge.com"
FIELDS = ["identifier", "archive", "title", "creator", "date", "subject", "picture", "catalogue", "description"]
SUBJECTS = "Atari ST;game;hard disk;GEMDOS drive;GEMDRIVE"

sys.path.insert(0, str(REPO / "tools" / "site"))
import build_site  # noqa: E402  (the catalogue's snapshots)


def read(name: str, delimiter: str = "\t") -> list[dict]:
    return list(csv.DictReader(open(SURVEY / name, newline=""), delimiter=delimiter))


def ram(text: str) -> str:
    return {"512K": "512 KB", "1M": "1 MB", "2M": "2 MB", "4M": "4 MB"}.get(text[:4].strip(), "")


def description(item: dict, patch: dict, game: dict, cat: dict) -> str:
    """Short, as archive.org's software items read: what it is, how to start it, what it needs."""
    e = html.escape
    text = "Atari ST game, " + ("patched and " if item["kind"] == "patched" else "")
    text += "ready to run from a hard disk or a GEMDOS/GEMDRIVE drive."
    folder, _, prog = patch["start"].rpartition("/")
    if prog:
        first = "Run GDBPB.PRG, then start " if patch["action"] == "gdbpb" else "Start "
        text += f" {first}{e(folder + chr(92) if folder else '')}{e(prog)}."
    needs = [ram(cat.get("min_ram", "")) + " RAM"] if ram(cat.get("min_ram", "")) else []
    if game.get("reason", "").startswith("needs a blitter"):
        needs.append("an STE (it uses the blitter)")
    if game.get("monitor") == "mono only":
        needs.append("a monochrome monitor")
    if "--floppy" in patch.get("options", ""):
        needs.append("any floppy disk in drive A")
    if needs:
        text += " Needs " + ", ".join(needs) + "."
    return text



def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0)
    a = ap.parse_args()
    pubs = {r["archive"]: r for r in read("publishers.tsv")}
    patches = {r["archive"]: r for r in read("patches.tsv")}
    games = {r["row"]: r for r in read("migration.csv", ",")}
    cat = {r["row"]: r for r in read("catalogue.csv", ",")}
    shots = build_site.snapshot_names(list(games.values()))
    out, seen, titles = [], set(), {}
    for item in read("archive.tsv"):
        rows = item["rows"].split(";")
        ident = "atarist-hd-gemdos-gemdrive-" + Path(item["archive"]).stem.lower()
        if ident in seen:
            sys.exit(f"error: two items named {ident}")
        seen.add(ident)
        pub, patch, first = pubs[item["archive"]], patches[item["archive"]], rows[0]
        url = f"{SITE}/catalogue.html#g-{int(first):04d}"
        title = f"{pub['title']} (Atari ST" + (f", {pub['version']})" if pub["version"] else ")")
        if title in titles:
            sys.exit(f"error: {item['archive']} and {titles[title]} are both {title!r}: settle a version "
                     "in publishers-settled.tsv")
        titles[title] = item["archive"]
        out.append({"identifier": ident, "archive": item["archive"], "title": title,
                    "creator": pub["publisher"], "date": pub["year"], "subject": SUBJECTS,
                    "picture": next((shots[r] for r in rows if r in shots), ""), "catalogue": url,
                    "description": description(item, patch, games[first], cat[first])})
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print(f"{len(out)} items, {sum(1 for o in out if o['creator'])} with a publisher, "
          f"{sum(1 for o in out if o['picture'])} with a picture; {OUT.relative_to(REPO)}")
    for o in random.Random(1).sample(out, min(a.sample, len(out))):
        print(f"\n{o['identifier']}  ({o['archive']})\n  title    {o['title']}\n  creator  {o['creator']}\n"
              f"  date     {o['date']}\n  picture  {o['picture']}")
        for p in o["description"].replace("</p>", "").split("<p>")[1:]:
            print("  | " + html.unescape(p.replace('<a href="', "").split('">')[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
