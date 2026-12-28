"""Raw source responses and stored feed items, kept between runs outside git.

The cache directory holds:
- responses/<sha256 of the URL>.json: {"url", "fetched_at", "body"}, the last response to each GET.
- items/<feed id>.json: [{"date", "title", "url"}], every AI item seen in a feed that keeps only recent items.

The workflows unpack the newest copy from the source-cache release before a run, and pack and upload a new
copy after it (see docs/running.md). Stored feed items exist nowhere else once a feed drops them.

The cache is off until start() is called, so tests and imports never write to disk.
A run with reuse=True answers each GET from a stored response when there is one, so a rerun sees the same
evidence as the run that stored it.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

_dir = None
_reuse = False


def start(path, reuse=False):
    global _dir, _reuse
    _dir = Path(path)
    (_dir / "responses").mkdir(parents=True, exist_ok=True)
    (_dir / "items").mkdir(parents=True, exist_ok=True)
    _reuse = reuse


def stop():
    global _dir, _reuse
    _dir, _reuse = None, False


def _response_path(url):
    return _dir / "responses" / f"{hashlib.sha256(url.encode()).hexdigest()}.json"


def load(url):
    """The stored body for the URL when this run reuses responses, else None."""
    if _dir is None or not _reuse:
        return None
    path = _response_path(url)
    if not path.exists():
        return None
    return json.loads(path.read_text())["body"]


def save(url, body):
    if _dir is None:
        return
    record = {"url": url, "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "body": body}
    path = _response_path(url)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False))
    tmp.replace(path)


def items(feed_id):
    """The stored items of a feed, oldest first. Empty when the cache is off or the feed has none yet."""
    if _dir is None:
        return []
    path = _dir / "items" / f"{feed_id}.json"
    return json.loads(path.read_text()) if path.exists() else []


def add_items(feed_id, new):
    """Add items to a feed's store, one per URL, and return all stored items, oldest first."""
    if _dir is None:
        return sorted(new, key=lambda i: i["date"])
    by_url = {i["url"]: i for i in items(feed_id)}
    for i in new:
        by_url.setdefault(i["url"], i)
    out = sorted(by_url.values(), key=lambda i: (i["date"], i["url"]))
    path = _dir / "items" / f"{feed_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    tmp.replace(path)  # a crash mid-write leaves the old file, never a truncated one
    return out
