#!/usr/bin/env python3
"""Publish the movie workbook to the website whenever it changes.

Usage: publish_movies.py WORKBOOK REPO_FOLDER

Copies the workbook into the repository as movies.xlsx, without the author
names, folder path and sensitivity label that Excel stores in it, then commits and pushes.
Does nothing when the website is already up to date.
"""
import fcntl
import io
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

NAME = "movies.xlsx"
# Parts that can hold a sensitivity label or other custom properties.
DROP = ("docMetadata/", "docProps/custom.xml")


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
        # Also sends a commit left over from a time when the Mac was offline.
        if git("rev-list", "--count", "@{upstream}..HEAD") != "0":
            git("push", "--quiet")
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "published")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(e.cmd)} failed: {e.stderr.strip()}")
