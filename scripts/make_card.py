"""Step 1 of a run: write a line and render it into cards/<date>/<id>.{json,jpg}.

The card is only *made* here; publishing is a separate step because Instagram
fetches the image from its raw.githubusercontent.com URL, so the JPEG has to
be committed and pushed in between (the workflow does that).

Exit without making anything when:
- a STOP file exists at the repo root (pause the bot from the GitHub app by
  adding a file named STOP; delete it to resume),
- the daily cap of published posts is already reached,
- there is no acceptable line: the queue is empty (or every queued line
  fails the checks) and LLM fallback is off, or every LLM line is rejected.

Where the line comes from is config/bot.json → "writer":
- "queue" (default): the oldest item Claude queued (scripts/queue_lines.py):
  a text line (tweet-style card, render.py) or an image meme (template +
  captions, render_meme.py).
  With "llm_fallback": true, an empty queue falls back to the LLM API.
- "llm": the LLM API every run (the original setup).

Prints the card JSON path, and exposes it as the `card` step output.
"""
from __future__ import annotations

import argparse
import os
import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import queue_lines
import writer
from common import (CARDS_DIR, ROOT, STOP_FILE, all_cards, load_config,
                    notify_slack, published_last_24h, set_output)

KST = timezone(timedelta(hours=9))


def make(llm=writer.call_llm, render=None, render_meme=None) -> Path | None:
    if STOP_FILE.exists():
        print("[make] STOP file present; not posting.")
        return None

    cfg = load_config()
    cards = all_cards()
    # A dry run posts nothing, so it shouldn't be blocked by the posting cap.
    dry_run = os.environ.get("DRY_RUN") == "true"
    if not dry_run and published_last_24h(cards) >= cfg["daily_cap"]:
        print(f"[make] daily cap {cfg['daily_cap']} reached; not posting.")
        return None

    history = [c["text"] for c in cards]
    text, source, meme = None, None, None
    if cfg.get("writer", "llm") == "queue":
        item = queue_lines.take(history, consume=not dry_run)
        source = "claude (queue)"
        if item is None:
            print("[make] queue empty.")
        else:
            text = item["text"]
            if "template" in item:
                meme = {"template": item["template"], "texts": item["texts"]}
                if item.get("image"):
                    meme["image"] = item["image"]
                # Lets publish.py update the Slack review message (slack_review.py).
                meme.update({k: item[k] for k in ("slack", "review_id") if item.get(k)})
    if text is None and (cfg.get("writer", "llm") == "llm" or cfg.get("llm_fallback")):
        text = writer.write_post(history, llm=llm)
        source = writer.LAST_MODEL
    if text is None:
        waiting = len(queue_lines.in_review())
        if cfg.get("writer", "llm") == "queue" and not cfg.get("llm_fallback"):
            why = (f"no approved meme in the queue ({waiting} waiting for 승인/반려 in Slack)"
                   if waiting else "the queue is empty — the Claude writing task may have stopped")
        else:
            why = "every generated line was rejected"
        notify_slack(f"⚠️ shitposts98: {why}; nothing posted.")
        print(f"[make] {why}; nothing posted.")
        return None

    now = time.time()
    card_id = hashlib.sha1(f"{now}:{text}".encode()).hexdigest()[:10]
    day = datetime.fromtimestamp(now, KST).strftime("%Y-%m-%d")
    json_path = CARDS_DIR / day / f"{card_id}.json"
    jpg_path = json_path.with_suffix(".jpg")

    if meme:
        if render_meme is None:
            from render_meme import render_item as render_meme
        render_meme(meme, jpg_path, handle=cfg["handle"])
    else:
        if render is None:
            from render import render
        avatar = ROOT / cfg["avatar"] if cfg.get("avatar") else None
        render(text, jpg_path, name=cfg["name"], handle=cfg["handle"],
               theme=cfg["theme"], avatar=avatar)

    card = {"id": card_id, "date": day, "text": text, "created_at": now, "status": "made",
            "llm_model": source, **(meme or {})}
    json_path.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[make] {json_path.relative_to(ROOT) if json_path.is_relative_to(ROOT) else json_path}\n{text}")
    annotate(text, source)
    return json_path


def annotate(text: str, model: str | None) -> None:
    """On GitHub Actions, show the line on the run's summary page (as a notice
    annotation), so it can be read without downloading the artifact."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    body = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::notice title=card ({model or 'unknown model'})::{body}")


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    path = make()
    set_output("card", str(path.relative_to(ROOT)) if path else "")
    sys.exit(0)


if __name__ == "__main__":
    main()
