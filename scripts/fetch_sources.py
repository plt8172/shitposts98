"""Refresh meme sources: Imgflip's popular templates and Lemmy's top meme titles.

Design intent:
- The writing task (a Claude Code scheduled task) has no open internet, but
  GitHub Actions does. So a weekly workflow fetches here and commits plain
  JSON under sources/, and the writer only reads files from the repo.
- Imgflip `get_memes` is free and needs no key. It only tells us which
  templates are popular right now (rank) and where their blank image lives.
  Where captions go on each template is curated by hand in
  config/templates.json, because Imgflip doesn't publish box positions.
- Lemmy titles are for inspiration only (what topics are funny this week).
  The images there belong to whoever posted them, so we never download or
  repost them, and the writer is told not to copy titles.

Usage: python scripts/fetch_sources.py [--previews DIR]
  --previews downloads each popular template image into DIR (for curating
  box positions by eye; not used by the pipeline).
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

from common import ROOT

SOURCES_DIR = ROOT / "sources"
UA = "shitposts98-bot/1.0 (+https://github.com/plt8172/shitposts98)"
IMGFLIP_URL = "https://api.imgflip.com/get_memes"
LEMMY_FEEDS = [
    ("https://lemmy.world", "memes"),
    ("https://lemmy.world", "lemmyshitpost"),
    ("https://programming.dev", "programmer_humor"),
]


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def fetch_imgflip() -> list[dict]:
    body = get_json(IMGFLIP_URL)
    if not body.get("success"):
        raise RuntimeError(f"imgflip get_memes failed: {str(body)[:200]}")
    return [{"rank": i + 1, "id": m["id"], "name": m["name"], "url": m["url"],
             "width": m["width"], "height": m["height"], "box_count": m["box_count"]}
            for i, m in enumerate(body["data"]["memes"])]


def fetch_lemmy(limit: int = 25) -> list[dict]:
    out = []
    for host, community in LEMMY_FEEDS:
        q = urllib.parse.urlencode({"community_name": community, "sort": "TopWeek",
                                    "limit": limit, "type_": "All"})
        try:
            posts = get_json(f"{host}/api/v3/post/list?{q}").get("posts", [])
        except Exception as exc:  # one dead instance shouldn't sink the refresh
            print(f"[sources] lemmy {community}@{host} failed: {exc}")
            continue
        for p in posts:
            title = (p.get("post", {}).get("name") or "").strip()
            if title:
                out.append({"community": community, "title": title,
                            "score": p.get("counts", {}).get("score", 0)})
        time.sleep(1)
    return sorted(out, key=lambda t: -t["score"])


def write(name: str, data) -> Path:
    SOURCES_DIR.mkdir(exist_ok=True)
    path = SOURCES_DIR / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--previews", type=Path)
    a = ap.parse_args()

    templates = fetch_imgflip()
    stamp = time.strftime("%Y-%m-%d")
    print(f"[sources] imgflip: {len(templates)} templates -> {write('imgflip.json', {'fetched': stamp, 'templates': templates})}")
    trends = fetch_lemmy()
    print(f"[sources] lemmy: {len(trends)} titles -> {write('trends.json', {'fetched': stamp, 'titles': trends[:60]})}")

    if a.previews:
        a.previews.mkdir(parents=True, exist_ok=True)
        for t in templates:
            ext = Path(urllib.parse.urlparse(t["url"]).path).suffix or ".jpg"
            req = urllib.request.Request(t["url"], headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                (a.previews / f"{t['rank']:03d}-{t['id']}{ext}").write_bytes(r.read())


if __name__ == "__main__":
    main()
