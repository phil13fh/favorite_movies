#!/usr/bin/env python3
"""Publish the movie workbook to the website whenever it changes.

Usage: publish_movies.py WORKBOOK REPO_FOLDER

Copies the workbook into the repository as movies.xlsx, without the author
names, folder path and sensitivity label that Excel stores in it, then commits and pushes.
Does nothing when the website is already up to date.

Also looks up a poster for each movie on The Movie Database (TMDB) and keeps
the results in posters.json. This needs an API key in tmdb-key.txt, next to the
workbook. To correct a wrong poster, set that movie's entry in posters.json to
{"id": <number from the movie's TMDB address>}.

For the Map tab it collects each movie's cast, crew and themes the same way, in
links.json.
"""
import datetime
import difflib
import fcntl
import io
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree

NAME = "movies.xlsx"
# Parts that can hold a sensitivity label or other custom properties.
DROP = ("docMetadata/", "docProps/custom.xml")
POSTERS = "posters.json"
LINKS = "links.json"
CAST = 12
KEY_FILE = "tmdb-key.txt"
TMDB = "https://api.themoviedb.org/3"
RETRY_DAYS, REFRESH_DAYS = 7, 150


def clean(data):
    """Return the workbook's bytes without personal details."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if item.filename.startswith(DROP):
                continue
            body = src.read(item)
            if item.filename in ("_rels/.rels", "[Content_Types].xml"):
                # Remove the references to the dropped parts, or Excel would report a damaged file.
                body = re.sub(rb'<(?:Relationship|Override)\b[^>]*"/?(?:docMetadata/|docProps/custom\.xml)[^>]*/>', b"", body)
            elif item.filename == "docProps/core.xml":
                body = re.sub(rb"(<(dc:creator|cp:lastModifiedBy)\b[^>]*>)[^<]*", rb"\1", body)
            elif item.filename == "docProps/app.xml":
                body = re.sub(rb"(<(Company|Manager)>)[^<]*", rb"\1", body)
            elif item.filename == "xl/workbook.xml":
                body = re.sub(rb"<mc:AlternateContent\b(?:(?!</mc:AlternateContent>).)*?absPath.*?</mc:AlternateContent>", b"", body, flags=re.S)
            dst.writestr(item, body)
    return out.getvalue()


def read_when_saved(path):
    """Read the workbook, waiting for Excel to finish writing it."""
    for _ in range(10):
        try:
            data = path.read_bytes()
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if z.testzip() is None:
                    return data
        except (FileNotFoundError, zipfile.BadZipFile):
            pass
        time.sleep(2)
    raise SystemExit(f"Could not read {path}")


def movie_list(data):
    """Return (title, year, minutes) for each movie in the workbook.

    A movie that is only on the Rating tab so far has no year or minutes.
    """
    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        def xml(name):
            return ElementTree.fromstring(z.read(name))

        def text(node):
            return "".join(t.text or "" for t in node.findall(f"{m}t") + node.findall(f"{m}r/{m}t"))

        strings = [text(s) for s in xml("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in z.namelist() else []
        targets = {r.get("Id"): r.get("Target") for r in xml("xl/_rels/workbook.xml.rels")}
        sheets = {s.get("name"): targets[s.get(rid)] for s in xml("xl/workbook.xml").iter(f"{m}sheet")}

        def table(tab):
            """Return the tab's rows as dictionaries, using the row with the Title column as the headings."""
            target, head, rows = sheets[tab], None, []
            for row in xml(target[1:] if target.startswith("/") else "xl/" + target).iter(f"{m}row"):
                cells = {}
                for c in row.findall(f"{m}c"):
                    value, kind = c.findtext(f"{m}v"), c.get("t")
                    if kind == "s" and value:
                        value = strings[int(value)]
                    elif kind == "inlineStr":
                        value = text(c.find(f"{m}is"))
                    cells[re.sub(r"\d", "", c.get("r"))] = value
                if head:
                    rows.append({name: cells.get(col) for col, name in head.items()})
                elif "Title" in (names := {col: str(v or "").strip() for col, v in cells.items()}).values():
                    head = names
            return rows

        listed, rated = table("Movie List"), table("Rating")

    def number(value):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None

    names = {str(row["Title"] or "").strip().lower() for row in listed}
    for row in listed + [{"Title": row["Title"]} for row in rated if str(row["Title"] or "").strip().lower() not in names]:
        title = str(row["Title"] or "").strip()
        if title:
            yield title, number(row.get("Year")), number(row.get("Length (min)"))


def plain(title):
    """Reduce a title to its letters and digits, so punctuation can't spoil a match."""
    folded = unicodedata.normalize("NFKD", title.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", folded.replace("&", "and")) or title.lower()


def tmdb(path, key, **query):
    url = f"{TMDB}{path}?{urllib.parse.urlencode({'api_key': key, **query})}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=20) as r:
        return json.load(r)


def find_movie(title, year, minutes, key):
    """Return (movie, note). The note says why a match deserves a look by a person."""
    found = {}
    for y in ([year, year - 1, year + 1] if year else [None]):
        query = {"query": title, **({"primary_release_year": y} if y else {})}
        for m in tmdb("/search/movie", key, **query)["results"]:
            alike = max(difflib.SequenceMatcher(None, plain(title), plain(m.get(k) or "")).ratio() for k in ("title", "original_title"))
            if alike >= 0.6:
                found.setdefault(m["id"], (alike, y == year, m.get("popularity") or 0))
        if any(alike == 1 for alike, _, _ in found.values()):
            break
    best = None
    for movie_id in sorted(found, key=found.get, reverse=True)[:4]:
        movie = tmdb(f"/movie/{movie_id}", key)
        gap = abs((movie.get("runtime") or 0) - minutes) if minutes and movie.get("runtime") else None
        # A close running time confirms the match, which matters for titles such as "It" or "Alone".
        if gap is not None and gap <= 5:
            return movie, None if found[movie_id][0] == 1 else f"title is {movie['title']!r}"
        if minutes is None and found[movie_id][0] == 1:
            return movie, None if year else f"only on the Rating tab, so matched by title: {movie['title']!r}, {movie.get('release_date') or 'no date'}"
        best = best or (movie, f"{movie['title']!r}, {movie.get('release_date') or 'no date'}: running time {movie.get('runtime') or 'unknown'}, workbook has {minutes}")
    return best or (None, "nothing found")


def update_posters(data, key, known):
    """Return the poster entries for every movie in the workbook."""
    today, entries = datetime.date.today(), {}
    offline = False
    for title, year, minutes in movie_list(data):
        name = f"{title.lower()}|{year or ''}"
        entry = known.get(name)
        if entry:
            age = (today - datetime.date.fromisoformat(entry.get("on", "2000-01-01"))).days
            if offline or age < (REFRESH_DAYS if entry.get("poster") else RETRY_DAYS):
                entries[name] = entry
                continue
        if offline:
            continue
        try:
            if entry and entry.get("id"):
                movie, note = tmdb(f"/movie/{entry['id']}", key), None
            else:
                movie, note = find_movie(title, year, minutes, key)
            entries[name] = {"id": movie and movie["id"], "poster": movie and movie.get("poster_path"), "on": today.isoformat()}
            if note:
                print(f"check poster: {title} ({year}): {note}")
        except (OSError, ValueError, KeyError) as e:
            # Report the kind of failure only, because the address in the error can contain the key.
            print("poster lookup stopped:", type(e).__name__, getattr(e, "code", ""))
            offline = True
            if entry:
                entries[name] = entry
    return entries


def update_links(posters, key, known):
    """Return the people and themes of every movie that has been found on TMDB."""
    today, entries, offline = datetime.date.today(), {}, False
    for name, found in posters.items():
        if not found.get("id"):
            continue
        entry = known.get(name)
        if entry and entry["id"] != found["id"]:
            entry = None
        if entry and (offline or (today - datetime.date.fromisoformat(entry["on"])).days < REFRESH_DAYS):
            entries[name] = entry
            continue
        if offline:
            continue
        try:
            movie = tmdb(f"/movie/{found['id']}", key, append_to_response="credits,keywords")

            def crew(*jobs):
                return list(dict.fromkeys(c["name"] for c in movie["credits"]["crew"] if c["job"] in jobs))

            entries[name] = {
                "id": found["id"],
                "cast": [c["name"] for c in sorted(movie["credits"]["cast"], key=lambda c: c["order"])[:CAST]],
                "directors": crew("Director"),
                "writers": crew("Writer", "Screenplay", "Story", "Novel", "Author"),
                "music": crew("Original Music Composer"),
                "camera": crew("Director of Photography"),
                "genres": [g["name"] for g in movie.get("genres") or []],
                "themes": [k["name"] for k in movie["keywords"]["keywords"]],
                "series": (movie.get("belongs_to_collection") or {}).get("name"),
                "countries": movie.get("origin_country") or [],
                "language": movie.get("original_language"),
                "overview": movie.get("overview"),
                "on": today.isoformat(),
            }
        except (OSError, ValueError, KeyError) as e:
            # Report the kind of failure only, because the address in the error can contain the key.
            print("cast and themes lookup stopped:", type(e).__name__, getattr(e, "code", ""))
            offline = True
            if entry:
                entries[name] = entry
    return entries


def main():
    workbook, repo = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    with open(repo / ".git" / "publish.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = clean(read_when_saved(workbook))
        git("pull", "--rebase", "--autostash", "--quiet")
        target = repo / NAME
        if not target.exists() or target.read_bytes() != data:
            target.write_bytes(data)
            git("add", NAME)
            git("commit", "--quiet", "-m", "Update movie list", "--", NAME)

        def update(file, label, collect):
            path = repo / file
            known = json.loads(path.read_text()) if path.exists() else {}
            entries = collect(known)
            if entries != known:
                path.write_text(json.dumps(entries, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
                git("add", file)
                git("commit", "--quiet", "-m", label, "--", file)
            return entries

        key_file = workbook.parent / KEY_FILE
        if key_file.exists():
            key = key_file.read_text().strip()
            posters = update(POSTERS, "Update posters", lambda known: update_posters(data, key, known))
            update(LINKS, "Update cast and themes", lambda known: update_links(posters, key, known))

        # Also sends a commit left over from a time when the Mac was offline.
        if git("rev-list", "--count", "@{upstream}..HEAD") != "0":
            git("push", "--quiet")
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "published")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(e.cmd)} failed: {e.stderr.strip()}")
