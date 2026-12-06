"""Slack approval before a meme can be posted.

Flow (config/bot.json → "approval": true):
1. The writing task queues memes into queue/review/ (not queue/ itself) with
   `queue_lines.py meme ...`.
2. `slack_review.py render` renders a preview JPEG next to each new item, and
   the workflow pushes it so Slack can load it from raw.githubusercontent.com.
3. `slack_review.py send` posts each preview to the Slack channel and records
   the message (channel, ts) in the item.
4. The owner reacts on the message: ✅ (or 👍 ⭕) approves, ❌ (or 👎) rejects.
5. `slack_review.py sync` reads the reactions. Approved items move to queue/,
   where post.yml posts them in order (3/day); rejected items are deleted. The
   Slack message is edited to show the decision.

Approval only decides what enters the queue. Publishing is unchanged, so a
Slack click can never publish twice (lesson from the Semifeed/jdnote5
duplicate posts). Reactions instead of buttons: buttons need a public endpoint
(a Worker); reactions only need a bot token that GitHub Actions reads.

Env: SLACK_BOT_TOKEN (scopes chat:write, reactions:read), SLACK_REVIEW_CHANNEL
(channel id, e.g. C0123...). The bot must be invited to that channel.

Usage: python scripts/slack_review.py render|send|sync|list
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import common

APPROVE = {"white_check_mark", "heavy_check_mark", "ballot_box_with_check", "+1", "o", "ok"}
REJECT = {"x", "-1", "negative_squared_cross_mark", "no_entry_sign", "no_entry"}


def items() -> list[Path]:
    return sorted(common.REVIEW_DIR.glob("*.json"))


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, item: dict) -> None:
    path.write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")


def slack_api(method: str, params: dict) -> dict:
    token = os.environ.get("SLACK_BOT_TOKEN")
    if not token:
        raise RuntimeError("SLACK_BOT_TOKEN is not set.")
    auth = {"Authorization": f"Bearer {token}"}
    if method == "reactions.get":
        req = urllib.request.Request(
            f"https://slack.com/api/{method}?" + urllib.parse.urlencode(params), headers=auth)
    else:
        req = urllib.request.Request(
            f"https://slack.com/api/{method}", data=json.dumps(params).encode(),
            headers={**auth, "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    if not data.get("ok"):
        raise RuntimeError(f"Slack {method} failed: {data.get('error')}")
    return data


def preview_url(path: Path) -> str:
    base = common.load_config()["cards_raw_base"].rstrip("/").rsplit("/", 1)[0]
    return f"{base}/queue/review/{path.with_suffix('.jpg').name}"


def caption_lines(item: dict) -> str:
    return "\n".join(f"> {t}" for t in item["texts"])


def render(render_meme=None) -> int:
    """Render a preview for every item that has none yet. Returns how many."""
    cfg = common.load_config()
    n = 0
    for path in items():
        jpg = path.with_suffix(".jpg")
        if jpg.exists():
            continue
        item = read(path)
        if render_meme is None:
            from render_meme import render as render_meme
        render_meme(item["template"], item["texts"], jpg, handle=cfg["handle"])
        n += 1
    return n


def send(api=slack_api, wait=None) -> int:
    """Post every rendered, not-yet-sent item to Slack. Returns how many."""
    channel = os.environ.get("SLACK_REVIEW_CHANNEL")
    if not channel:
        raise RuntimeError("SLACK_REVIEW_CHANNEL is not set.")
    if wait is None:
        from publish import wait_until_public as wait
    n = 0
    for path in items():
        item = read(path)
        if item.get("slack") or not path.with_suffix(".jpg").exists():
            continue
        url = preview_url(path)
        wait(url)
        res = api("chat.postMessage", {
            "channel": channel, "unfurl_links": False,
            "text": f"[{item['template']}] 게시할까요? ✅ 승인 / ❌ 반려\n{caption_lines(item)}",
            "blocks": [
                {"type": "section", "text": {"type": "mrkdwn", "text":
                    f"*shitposts98 밈 검토* `{item['template']}`\n{caption_lines(item)}"}},
                {"type": "image", "image_url": url, "alt_text": " / ".join(item["texts"])[:1900]},
                {"type": "context", "elements": [{"type": "mrkdwn", "text":
                    "✅ 리액션 = 승인 (게시 대기열로)  ·  ❌ 리액션 = 반려 (삭제)"}]},
            ]})
        item["slack"] = {"channel": res["channel"], "ts": res["ts"]}
        write(path, item)  # saved one by one, so a later failure never re-sends this one
        n += 1
    return n


def decide(reactions: list[dict]) -> str | None:
    names = {r["name"].split("::")[0] for r in reactions if r.get("count")}
    if names & REJECT:
        return "rejected"
    if names & APPROVE:
        return "approved"
    return None


def sync(api=slack_api) -> dict:
    """Apply the owner's reactions. Returns {"approved": n, "rejected": n, "waiting": n}."""
    counts = {"approved": 0, "rejected": 0, "waiting": 0}
    for path in items():
        item = read(path)
        msg = item.get("slack")
        if not msg:
            counts["waiting"] += 1
            continue
        res = api("reactions.get", {"channel": msg["channel"], "timestamp": msg["ts"], "full": "true"})
        verdict = decide(res.get("message", {}).get("reactions", []))
        if verdict is None:
            counts["waiting"] += 1
            continue
        if verdict == "approved":
            common.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
            write(common.QUEUE_DIR / path.name,
                  {"template": item["template"], "texts": item["texts"], "slack": msg})
            label = "✅ 승인됨: 게시 대기열에 넣었어요"
        else:
            label = "❌ 반려됨: 삭제했어요"
        path.unlink()
        path.with_suffix(".jpg").unlink(missing_ok=True)
        counts[verdict] += 1
        try:  # Cosmetic only; the decision is already applied.
            api("chat.update", {"channel": msg["channel"], "ts": msg["ts"],
                                "text": f"{label}\n{caption_lines(item)}",
                                "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text":
                                    f"{label} `{item['template']}`\n{caption_lines(item)}"}}]})
        except Exception as exc:
            print(f"[review] could not edit Slack message: {exc}")
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["render", "send", "sync", "list"])
    cmd = ap.parse_args().cmd
    if cmd == "render":
        print(f"[review] rendered {render()} preview(s)")
    elif cmd == "send":
        print(f"[review] sent {send()} preview(s) to Slack")
    elif cmd == "sync":
        if not os.environ.get("SLACK_BOT_TOKEN"):
            print("[review] SLACK_BOT_TOKEN not set; skipping sync.")
        else:
            print(f"[review] {sync()}")
    else:
        for path in items():
            item = read(path)
            state = "sent" if item.get("slack") else "not sent"
            print(f"{path.name}: [{item['template']}] ({state}) " + " | ".join(item["texts"]))
        print(f"[review] {len(items())} item(s) awaiting review")
    sys.exit(0)


if __name__ == "__main__":
    main()
