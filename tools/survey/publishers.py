#!/usr/bin/env python3
"""Each archive.org item's title, original publisher and year, from two public lists of Atari ST games.

Usage: publishers.py

Reads src/survey/archive.tsv (archive_set.py) and writes src/survey/publishers.tsv, one line per item:

  archive        the download (archive.tsv)
  title          the game's full title: as Atarimania or TOSEC write it when they know the game (the pages in
                 the mirror have typos), else as its page in the mirror gives it (the list's names are often
                 cut: "Batman Caped Cr."), or the list's name
  version        what tells two items of one title apart ("original disk", "crack", the publisher); usually empty
  publisher     the original release's publisher; empty when unknown or not settled
  year           that release's year, when the sources give one
  status         auto (one publisher after re-releases and spellings are set aside), proposed (several:
                 the earliest release's, see pick()), settled (chosen in
                 src/survey/publishers-settled.tsv), unknown (no source knows the game), doubtful (several
                 candidates, not settled yet)
  candidates     what the sources say: Atarimania's releases, then TOSEC's (publisher year, ...)

The sources, read from tools/dev/builds/ (git-ignored):

  atarimania/st-NN.html   Atarimania's list of Atari ST games, 50 pages of 200
                          (https://www.atarimania.com/machines/atari-st?all=1&per=200&page=N); it marks
                          re-releases, which are set aside (budget releases, previews and demos stay)
  tosec/st/TOSEC/         TOSEC's Atari ST games DAT files (the DAT pack of 2025-03-13, tosecdev.org):
                          "Title (year)(publisher)"

A game is matched by its title, folded: case, accents, articles, apostrophes, "&", roman numerals,
dotted initials (H.Q.), a bracketed remark and spaces. Atarimania is preferred: one original release there
decides. Otherwise one publisher in TOSEC decides. Anything else is doubtful until
publishers-settled.tsv says (archive, title, version, publisher, year, why); a settled empty publisher means
blank, a settled empty title keeps the one found (a title is settled where the match found another game).
"""

from __future__ import annotations

import csv
import glob
import html
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SURVEY = REPO / "src" / "survey"
BUILDS = REPO / "tools" / "dev" / "builds"
OUT = SURVEY / "publishers.tsv"
SETTLED = SURVEY / "publishers-settled.tsv"
FIELDS = ["archive", "title", "version", "publisher", "year", "status", "candidates"]
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8"}
# Magazines whose cover disks carried a game, and public domain libraries: its publisher only when
# nothing else published it (a cover disk's own game: Derrick the Droid, ST User).
COVER_DISKS = {"st action", "the one", "st format", "zero", "st amiga format", "amiga format", "games x",
               "st deluxe disk magazine", "atari world", "st news", "st review", "new atari user", "pc hits",
               "zero magazine", "tos", "st user", "atari st user", "pd pool", "power play"}
# TOSEC's short names of a company Atarimania writes in full (company() folds the other spellings)
ALIASES = {"ERE": "Ère Informatique", "Sierra": "Sierra On-Line", "Origin": "Origin Systems",
           "Mp Lord": "M.P. Lord"}
# A matched title as each source writes it (the game pages have typos: "Princ of Persia")
AM_TITLE: dict[str, str] = {}
TS_TITLE: dict[str, str] = {}
TOSEC_ENTRY = re.compile(r"^(.*?) (?:v[\d.]+\w* )?\((\d{4}|19xx|199x|198x|20xx|-)[^)]*\)\(([^)]+)\)")


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", html.unescape(s)).encode("ascii", "ignore").decode().lower().strip()
    s = re.sub(r"^(.*), (the|a|an|le|la|les|l|der|die|das)$", r"\2 \1", s)
    s = re.sub(r"\b([a-z])\.(?=[a-z]\.?)", r"\1", s)
    s = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", s)
    s = s.replace("&", " and ").replace("'", "")
    s = re.sub(r"\b(ii|iii|iv|vi|vii|viii)\b", lambda m: ROMAN[m.group(1)], s)
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)  # spaces too: "Supersports" and "Super Sports"


def company(s: str) -> str:
    """A publisher's spellings folded together: "Core" and "Core Design", "Code Masters" and "Codemasters"."""
    s = fold(s).replace(" ", "")
    for tail in ("software", "design", "games", "entertainment", "ltd", "inc", "international", "gmbh", "sa"):
        if s.endswith(tail) and len(s) > len(tail) + 2:
            s = s[: -len(tail)]
    return s


def display(publisher: str) -> str:
    """As a reader writes it: TOSEC's "Shlien, Seymour" is Seymour Shlien, Atarimania's "Software
    Toolworks (The)" The Software Toolworks."""
    publisher = re.sub(r" \((UK|USA|US|Germany|France|Spain|Italy)\)$", "", publisher)
    if " - " in publisher:  # TOSEC's "Skon, Mandus - Sprang, Johan"
        return " and ".join(display(p) for p in publisher.split(" - "))
    m = re.fullmatch(r"([^,]+), ([^,]+)", publisher)
    if m and " " not in m.group(1).strip() and not re.fullmatch(r"(Inc|Ltd)\.?", m.group(2).strip()):
        return f"{m.group(2).strip()} {m.group(1).strip()}"
    return re.sub(r"^(.*) \((The|La|Le|Les)\)$", r"\2 \1", publisher)


def atarimania() -> dict[str, list[tuple[str, str]]]:
    """Title -> [(publisher, year)] of the original releases (re-releases set aside)."""
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    pages = sorted(glob.glob(str(BUILDS / "atarimania" / "st-*.html")))
    if not pages:
        sys.exit("error: no tools/dev/builds/atarimania/st-*.html (see the usage)")
    for page in pages:
        text = Path(page).read_text(encoding="utf-8")
        for li in re.findall(r'<li class="tap flex.*?</li>', text, re.S):
            cells = [c.strip() for c in html.unescape(re.sub(r"<[^>]+>", "|", li)).split("|") if c.strip()]
            if len(cells) < 2:
                continue
            title, publisher = cells[0], cells[1]
            if re.search(r"\[re-release\]", title, re.I):
                continue
            year = cells[2] if len(cells) > 2 and re.fullmatch(r"\d{4}", cells[2]) else ""
            title = re.sub(r" \d+(\.\d+)+\w*$", "", re.sub(r"\s*\[[^\]]*\]", "", title))
            out[fold(title)].append(("" if publisher.startswith("[") else publisher, year))  # [no publisher], [unknown]
            AM_TITLE.setdefault(fold(title), re.sub(r"^(.*) \((The|A|An|Le|La|Les|L'|Der|Die|Das)\)(.*)$",
                                                    r"\2 \1\3", title.strip()))  # "Addams Family (The)"
    return out


def tosec() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    dats = glob.glob(str(BUILDS / "tosec" / "st" / "TOSEC" / "Atari ST - Games - *.dat"))
    if not dats:
        sys.exit("error: no TOSEC Atari ST games DATs under tools/dev/builds/tosec/st/TOSEC/")
    for dat in dats:
        if "Save Disks" in dat:
            continue
        for name in re.findall(r'<game name="([^"]+)"', Path(dat).read_text(encoding="utf-8", errors="replace")):
            m = TOSEC_ENTRY.match(html.unescape(name))
            if not m or m.group(3) == "-" or "(demo" in m.group(1):  # a demo release: not the game
                continue
            year = m.group(2) if m.group(2).isdigit() else ""
            for key in {fold(m.group(1)), fold(m.group(1).split(" - ")[0])}:
                out[key].append((m.group(3), year))
            TS_TITLE.setdefault(fold(m.group(1)), re.sub(r"^(.*), (The|A|An)\b(.*)$", r"\2 \1\3", m.group(1)))
    return out


def page_title(page: str, site: Path) -> str:
    try:
        text = (site / page).read_text(encoding="latin-1")
    except OSError:
        return ""
    text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))
    m = re.search(r"SCRSHs (.{2,80}?) (?:screenshots?|video|download)\b", text)
    if not m:
        return ""
    title = m.group(1).strip(" ,")
    title = re.sub(r"^(.*), (The|A|An)$", r"\2 \1", title)
    return " ".join(title.split())


def mirror_site() -> Path:
    for line in (REPO / "tools" / "dev" / "dev.cfg").read_text().splitlines():
        if line.startswith("MIRROR="):
            return Path(line.split("=", 1)[1].strip()) / "site"
    sys.exit("error: MIRROR not set in tools/dev/dev.cfg")


def lookup(index: dict, titles: list[str], prefixes: dict | None = None) -> tuple[str, list[tuple[str, str]]]:
    """(the source's key, its releases), or ("", [])."""
    for t in titles:
        # "Tetris by Mirrorsoft", "Space Invaders by R. Leong", "3D Galax aka Galax": the title alone
        for key in (fold(t), fold(t.split(" - ")[0]), fold(re.sub(r" (by|aka) .*$", "", t))):
            if key in index:
                return key, index[key]
    # a title the source writes longer ("Jahangir Khan World Championship Squash"): the one title that
    # starts with both of the game's first and last words, folded
    for t in titles if prefixes is not None else []:
        words = [fold(w) for w in t.split() if fold(w)]
        if len(words) < 2 or len("".join(words)) < 8:
            continue
        hits = [k for k in prefixes.get(words[0], ()) if k.endswith(words[-1])]
        if len(hits) == 1:
            return hits[0], index[hits[0]]
    return "", []


def pick(releases: list[tuple[str, str]], other: list[tuple[str, str]]) -> tuple[str, str, str] | None:
    """(publisher, year, status) from these releases, spellings folded: "auto" when one publisher names
    them all; "proposed" when several do but one has the earliest year, or, of those tied there, only
    one is in the other source too; else None."""
    named = [(p, y) for p, y in releases if p and p.lower() not in COVER_DISKS]
    if not named and all(p for p, _ in releases):
        named = [(p, y) for p, y in releases if p]
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p, y in named:
        groups[company(p)].append((p, y))
    if not groups:
        return None

    def result(key: str, status: str) -> tuple[str, str, str]:
        publisher = Counter(p for p, _ in groups[key]).most_common(1)[0][0]
        years = sorted(y for _, y in groups[key] if y)
        return display(publisher), years[0] if years else "", status

    if len(groups) == 1:
        return result(next(iter(groups)), "auto")
    first = {k: min((y for _, y in v if y), default="9999") for k, v in groups.items()}
    earliest = [k for k, y in first.items() if y == min(first.values()) and y != "9999"]
    if len(earliest) > 1:
        elsewhere = {company(p) for p, _ in other if p}
        earliest = [k for k in earliest if k in elsewhere]
    return result(earliest[0], "proposed") if len(earliest) == 1 else None


def main() -> int:
    site = mirror_site()
    catalogue = {r["row"]: r for r in csv.DictReader(open(SURVEY / "catalogue.csv", newline=""))}
    settled = {}
    if SETTLED.exists():
        settled = {r["archive"]: r for r in csv.DictReader(open(SETTLED, newline=""), delimiter="\t")}
    am, ts = atarimania(), tosec()
    am_prefix: dict[str, list[str]] = defaultdict(list)
    for key in am:
        for n in range(3, len(key) + 1):
            am_prefix[key[:n]].append(key)
    out = []
    for item in csv.DictReader(open(SURVEY / "archive.tsv", newline=""), delimiter="\t"):
        rows = item["rows"].split(";")
        pages = [page_title(catalogue[r]["page"], site) if catalogue[r]["page"] else "" for r in rows]
        names = [catalogue[r]["name"] for r in rows]
        found_am, found_ts, titles = [], [], []
        for p, n in zip(pages, names):
            ka, ra = lookup(am, [x for x in (p, n) if x])
            if not ka:
                ka, ra = lookup(am, [x for x in (p, n) if x], am_prefix)
            kt, rt = lookup(ts, [x for x in (p, n) if x])
            found_am += ra
            found_ts += rt
            titles.append(AM_TITLE.get(ka) or TS_TITLE.get(kt) or p or n)
        title = " and ".join(dict.fromkeys(titles))
        cands = "; ".join(f"am {p or '[no publisher]'} {y}".strip() for p, y in dict.fromkeys(found_am))
        cands += (" | " if cands and found_ts else "") + "; ".join(
            f"tosec {p} {y}".strip() for p, y in sorted(set(found_ts)))
        line = {"archive": item["archive"], "title": title, "version": "", "publisher": "", "year": "",
                "candidates": cands}
        chosen = None
        if len(rows) == 1:
            chosen = pick(found_am, found_ts) or (None if any(p for p, _ in found_am) else pick(found_ts, found_am))
            if chosen is None and not [p for p, _ in found_am if p and p.lower() not in COVER_DISKS]:
                chosen = pick(found_ts, found_am)  # Atarimania knows only cover disks
        if item["archive"] in settled:
            s = settled[item["archive"]]
            line.update(title=s["title"] or title, version=s["version"], publisher=s["publisher"], year=s["year"],
                        status="settled")
        elif chosen:
            line.update(publisher=chosen[0], year=chosen[1], status=chosen[2])
        elif not found_am and not found_ts:
            line["status"] = "unknown"
        elif not any(p for p, _ in found_am + found_ts):
            line["status"] = "unknown"  # Atarimania knows it, with no publisher (public domain, shareware)
        else:
            line["status"] = "doubtful"
        out.append(line)

    # One company, one spelling: the one most items use ("US Gold", not also "U.S. Gold")
    for o in out:
        o["publisher"] = ALIASES.get(o["publisher"], o["publisher"])
    spellings: dict[str, Counter] = defaultdict(Counter)
    for o in out:
        if o["publisher"]:
            spellings[company(o["publisher"])][o["publisher"]] += 1
    for o in out:
        if o["publisher"]:
            o["publisher"] = max(spellings[company(o["publisher"])].items(), key=lambda kv: (kv[1], len(kv[0])))[0]
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    counts = Counter(o["status"] for o in out)
    print(f"{len(out)} items: " + ", ".join(f"{k} {counts[k]}" for k in ("auto", "proposed", "settled", "doubtful", "unknown"))
          + f"; {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
