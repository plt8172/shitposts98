"""Slack approval (승인/반려 buttons) before a meme can be posted.

Flow (config/bot.json → "approval": true):
1. The writing task queues memes into queue/review/ (not queue/ itself) with
   `queue_lines.py meme ...`. They live under queue/ only because the writing
   task commits queue/.
2. review.yml (on that push) runs `render` to make a preview JPEG, pushes it so
   Slack can load it from raw.githubusercontent.com, then `send` posts it with
   [승인] [반려] buttons.
3. The buttons go to this repo's own Worker (worker/, the shitposts98 Slack
   app's Interactivity URL). It removes the buttons at once and starts
   review.yml with inputs item + decision.
4. review.yml runs `decide`: approve moves the meme to queue/ and starts
   post.yml, which posts it now unless the daily cap is reached (then the next
   scheduled run does); reject deletes it. publish.py edits the Slack message
   to the final state (posted link, or failure). Buttons never come back.

Env: SLACK_BOT_TOKEN (shitposts98 Slack app, chat:write), SLACK_REVIEW_CHANNEL (channel
id, e.g. C0123...). The bot must be invited to that channel.

Usage: python scripts/slack_review.py render|send|list
       python scripts/slack_review.py decide <item> approve|reject [<slack user id>]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import common

ITEM_RE = re.compile(r"^\d{20}-\d{2}-[0-9a-f]{6}$")  # same pattern as the Worker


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
    req = urllib.request.Request(
        f"https://slack.com/api/{method}", data=json.dumps(params).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    if not data.get("ok"):
        raise RuntimeError(f"Slack {method} failed: {data.get('error')}")
    return data


def raw_base() -> str:
    return common.load_config()["cards_raw_base"].rstrip("/").rsplit("/", 1)[0]


def preview_url(stem: str) -> str:
    return f"{raw_base()}/queue/review/{stem}.jpg"


def caption_lines(item: dict) -> str:
    return "\n".join(f"> {t}" for t in item["texts"])


def message_blocks(item: dict, image_url: str | None, status: str | None = None,
                   buttons_for: str | None = None) -> list[dict]:
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text":
               f"*shitposts98 밈* `{item['template']}`\n{caption_lines(item)}"}}]
    if image_url:
        blocks.append({"type": "image", "image_url": image_url,
                       "alt_text": " / ".join(item["texts"])[:1900]})
    if buttons_for:
        blocks.append({"type": "actions", "block_id": "sp98_review", "elements": [
            {"type": "button", "action_id": "sp98_approve", "style": "primary", "value": buttons_for,
             "text": {"type": "plain_text", "text": "승인"}},
            {"type": "button", "action_id": "sp98_reject", "style": "danger", "value": buttons_for,
             "text": {"type": "plain_text", "text": "반려"}}]})
    if status:
        blocks.append({"type": "context", "block_id": "sp98_status",
                       "elements": [{"type": "mrkdwn", "text": status}]})
    return blocks


def update_message(slack: dict, item: dict, status: str, image_url: str | None, api=slack_api) -> None:
    """Edit the review message to its new state. Cosmetic: never fails the run."""
    try:
        api("chat.update", {"channel": slack["channel"], "ts": slack["ts"],
                            "text": f"{status}\n{caption_lines(item)}",
                            "blocks": message_blocks(item, image_url, status)})
    except Exception as exc:
        print(f"[review] could not edit Slack message: {exc}")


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
            from render_meme import render_item as render_meme
        render_meme(item, jpg, handle=cfg["handle"])
        n += 1
    return n


def send(api=slack_api, wait=None) -> int:
    """Post every rendered, not-yet-sent item to Slack with buttons. Returns how many."""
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
        url = preview_url(path.stem)
        wait(url)
        res = api("chat.postMessage", {
            "channel": channel, "unfurl_links": False,
            "text": f"shitposts98 밈 검토 [{item['template']}]\n{caption_lines(item)}",
            "blocks": message_blocks(item, url, buttons_for=path.stem)})
        item["slack"] = {"channel": res["channel"], "ts": res["ts"]}
        write(path, item)  # saved one by one, so a later failure never re-sends this one
        n += 1
    return n


FEEDBACK_DIR = common.ROOT / "config" / "feedback"


def log_feedback(item: dict, verdict: str) -> None:
    """Keep the owner's verdicts so the writing task can learn their taste
    (docs/WRITE.md reads the newest lines of approved.txt / rejected.txt)."""
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    line = f"[{item['template']}] " + " | ".join(t.replace("\n", " ") for t in item["texts"])
    with open(FEEDBACK_DIR / f"{verdict}.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def decide(stem: str, decision: str, user: str = "", api=slack_api) -> str:
    """Apply a button click. Idempotent: an item already handled is left alone.
    Returns "approved", "rejected" or "missing"."""
    if not ITEM_RE.match(stem) or decision not in ("approve", "reject"):
        raise ValueError(f"bad item/decision: {stem!r} {decision!r}")
    path = common.REVIEW_DIR / f"{stem}.json"
    if not path.exists():
        print(f"[review] {stem} is not awaiting review (already handled?)")
        return "missing"
    item = read(path)
    who = f" · <@{user}>" if user else ""
    if decision == "approve":
        common.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        approved = {"template": item["template"], "texts": item["texts"],
                    "slack": item.get("slack"), "review_id": stem}
        if item.get("image"):
            approved["image"] = item["image"]
        write(common.QUEUE_DIR / path.name, approved)
        log_feedback(item, "approved")
        path.unlink()  # preview JPEG stays until the meme is posted (the message still shows it)
        if item.get("slack"):
            update_message(item["slack"], item, f"✅ 승인됨{who} · 곧 게시돼요 (하루 3개를 넘으면 다음 예약 시간에)",
                           preview_url(stem), api)
        return "approved"
    log_feedback(item, "rejected")
    path.unlink()
    if item.get("image"):  # a rejected picture is never used again
        (common.ROOT / item["image"]).unlink(missing_ok=True)
    path.with_suffix(".jpg").unlink(missing_ok=True)
    if item.get("slack"):
        update_message(item["slack"], item, f"❌ 반려됨{who}", None, api)
    return "rejected"


def after_publish(card: dict, ok: bool, detail: str, api=slack_api) -> None:
    """Called by publish.py: show the final state on the review message."""
    slack = card.get("slack")
    if not slack or not os.environ.get("SLACK_BOT_TOKEN") and api is slack_api:
        return
    item = {"template": card.get("template", ""), "texts": card.get("texts", [card.get("text", "")])}
    if ok:
        image = f"{common.load_config()['cards_raw_base'].rstrip('/')}/{card['date']}/{card['id']}.jpg"
        update_message(slack, item, f"✅ 게시 완료 · {detail}", image, api)
        if card.get("review_id"):
            (common.REVIEW_DIR / f"{card['review_id']}.jpg").unlink(missing_ok=True)
        if card.get("image"):  # posted; the rendered card in cards/ is the record
            (common.ROOT / card["image"]).unlink(missing_ok=True)
    else:
        update_message(slack, item, f"⚠️ 게시 실패: {detail[:300]}",
                       preview_url(card["review_id"]) if card.get("review_id") else None, api)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["render", "send", "decide", "list"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    if a.cmd == "render":
        print(f"[review] rendered {render()} preview(s)")
    elif a.cmd == "send":
        print(f"[review] sent {send()} preview(s) to Slack")
    elif a.cmd == "decide":
        result = decide(a.args[0], a.args[1], a.args[2] if len(a.args) > 2 else "")
        print(f"[review] {a.args[0]}: {result}")
        common.set_output("result", result)
    else:
        for path in items():
            item = read(path)
            state = "sent" if item.get("slack") else "not sent"
            print(f"{path.name}: [{item['template']}] ({state}) " + " | ".join(item["texts"]))
        print(f"[review] {len(items())} item(s) awaiting review")
    sys.exit(0)


if __name__ == "__main__":
    main()
