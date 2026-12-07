"""The line queue: Claude writes lines ahead of time, the workflow posts them.

Design intent:
- Writing a joke is the one step that needs taste, so a Claude Code scheduled
  task does it once a day (see docs/WRITE.md) and commits the lines here.
  Rendering and publishing stay on GitHub Actions, where the Instagram token
  already lives — the Claude task needs no Instagram token and no extra
  network access, only push access to this repo.
- One file per line (queue/<timestamp>-<hash>.txt) so the Claude task adding
  lines and the workflow consuming one never edit the same file, and a git
  rebase between them can't conflict. Oldest file is posted first.
- Lines go through the same writer.check() on the way in (so Claude sees a
  rejection while it can still rewrite) and again on the way out (past posts
  may have changed since it was queued). A line that fails on the way out is
  dropped rather than posted.

- Image memes are queued the same way, as a .json file holding the template
  key (config/templates.json) and one caption per box. Their captions are
  checked as one text, so the same filters and dedupe apply.

- Our own pictures (made by an image model, docs/CODEX.md) are queued with
  `image`: the file must already be in assets/generated/, and the layout says
  where our caption goes (render_meme.IMAGE_LAYOUTS). With layout "none" the
  text is part of the picture; pass it anyway so dedupe and Slack can show it.

Usage (from the Claude task):
  python scripts/queue_lines.py add "line one" "nobody: / me at 3am: ..."
  python scripts/queue_lines.py meme drake "doing it now" "doing it at 3am for no reason"
  python scripts/queue_lines.py image assets/generated/penguin.png bottom "aura."
  python scripts/queue_lines.py list
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import common
import writer
from common import all_cards

KST = timezone(timedelta(hours=9))


def pending() -> list[Path]:
    return sorted([*common.QUEUE_DIR.glob("*.txt"), *common.QUEUE_DIR.glob("*.json")])


def in_review() -> list[Path]:
    """Memes waiting for Slack approval (scripts/slack_review.py)."""
    return sorted(common.REVIEW_DIR.glob("*.json"))


def _target_dir() -> Path:
    """New memes wait in queue/review/ for Slack approval when bot.json "approval" is on."""
    return common.REVIEW_DIR if common.load_config().get("approval") else common.QUEUE_DIR


def read_item(path: Path) -> dict:
    """{"text": ...} for a text post; memes add "template" and "texts"."""
    if path.suffix == ".json":
        item = json.loads(path.read_text(encoding="utf-8"))
        return {**item, "text": "\n".join(item["texts"])}
    return {"text": path.read_text(encoding="utf-8").strip()}


def _text(path: Path) -> str:
    return read_item(path)["text"]


def _new_path(i: int, text: str, suffix: str, folder: Path | None = None) -> Path:
    stamp = datetime.now(KST).strftime("%Y%m%d%H%M%S%f")  # µs: keeps add order
    digest = hashlib.sha1(f"{time.time()}:{i}:{text}".encode()).hexdigest()[:6]
    return (folder or common.QUEUE_DIR) / f"{stamp}-{i:02d}-{digest}{suffix}"


def add_meme(template: str, texts: list[str], templates: dict | None = None,
             image: str | None = None) -> tuple[str, str | None]:
    """Queue one image meme if it passes the checks. Returns (text, rejection or None)."""
    if templates is None:
        from render_meme import load_templates
        templates = load_templates()
    texts = [writer.clean(t) for t in texts]
    text = "\n".join(texts)
    from render_meme import image_template
    t = image_template(template) or templates.get(template)
    if t is None:
        return text, f"unknown template {template!r} (see config/templates.json)"
    slots = max(1, len(t.get("boxes", []))) if t.get("layout") == "boxes" else 1
    if not texts or len(texts) > slots or not all(texts):
        return text, f"{template} takes 1 to {slots} non-empty caption(s), got {len(texts)}"
    if template.startswith("image:"):
        reason = _check_image(image)
        if reason:
            return text, reason
    elif image:
        return text, "--image only goes with an image:<layout> template"
    history = [c["text"] for c in all_cards()] + [_text(p) for p in pending() + in_review()]
    reason = writer.check(text, history)
    if reason is None:
        folder = _target_dir()
        folder.mkdir(parents=True, exist_ok=True)
        item = {"template": template, "texts": texts}
        if image:
            item["image"] = Path(image).resolve().relative_to(common.ROOT).as_posix()
        _new_path(0, text, ".json", folder).write_text(
            json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")
    return text, reason


IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def _check_image(image: str | None) -> str | None:
    """Our own pictures must be a reasonably small image file in assets/generated/."""
    from render_meme import IMAGE_DIR
    if not image:
        return "image:<layout> needs a picture file"
    path = Path(image).resolve()
    if not path.is_relative_to(IMAGE_DIR.resolve()):
        return f"put the picture in {IMAGE_DIR.relative_to(common.ROOT)}/ first"
    if not path.is_file():
        return f"no such file: {image}"
    if path.suffix.lower() not in IMAGE_TYPES:
        return f"picture must be one of {sorted(IMAGE_TYPES)}"
    if path.stat().st_size > MAX_IMAGE_BYTES:
        return "picture is over 8 MB; save it smaller"
    return None


def add(lines: list[str]) -> list[tuple[str, str | None]]:
    """Queue each line that passes the checks. Returns (line, rejection or None)."""
    history = [c["text"] for c in all_cards()] + [_text(p) for p in pending()]
    common.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for i, raw in enumerate(lines):
        text = writer.clean(raw)
        reason = writer.check(text, history)
        if reason is None:
            _new_path(i, text, ".txt").write_text(text + "\n", encoding="utf-8")
            history.append(text)
        results.append((text, reason))
    return results


def take(history: list[str], consume: bool = True) -> dict | None:
    """Return the oldest queued item that still passes the checks, or None.

    With consume=False (dry run) nothing is deleted."""
    for path in pending():
        item = read_item(path)
        reason = writer.check(item["text"], history)
        if consume:
            path.unlink()
        if reason is None:
            return item
        print(f"[queue] dropped {path.name} ({reason}): {item['text']!r}")
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("add").add_argument("lines", nargs="+")
    meme = sub.add_parser("meme")
    meme.add_argument("template")
    meme.add_argument("texts", nargs="+")
    img = sub.add_parser("image")
    img.add_argument("path")
    img.add_argument("layout")
    img.add_argument("texts", nargs="+")
    sub.add_parser("list")
    args = ap.parse_args()

    if args.cmd == "add":
        if not common.load_config().get("text_posts", True):
            sys.exit("text posts are off (config/bot.json text_posts=false); queue memes with `meme`.")
        rejected = 0
        for text, reason in add(args.lines):
            flat = text.replace("\n", " / ")
            if reason:
                rejected += 1
                print(f"REJECTED ({reason}): {flat}")
            else:
                print(f"queued: {flat}")
        print(f"[queue] {len(pending())} line(s) pending")
        sys.exit(1 if rejected else 0)
    if args.cmd == "image":
        args.template, args.image = f"image:{args.layout}", args.path
    if args.cmd in ("meme", "image"):
        text, reason = add_meme(args.template, args.texts, image=getattr(args, "image", None))
        flat = text.replace("\n", " | ")
        where = "for Slack review" if _target_dir() == common.REVIEW_DIR else "meme"
        print(f"REJECTED ({reason}): {flat}" if reason else f"queued {where} [{args.template}]: {flat}")
        print(f"[queue] {len(pending())} approved + {len(in_review())} in review = "
              f"{len(pending()) + len(in_review())} pending")
        sys.exit(1 if reason else 0)
    for path in pending():
        item = read_item(path)
        kind = f"[{item['template']}] " if "template" in item else ""
        sep = " | " if kind else " / "
        print(f"{path.name}: {kind}{item['text'].replace(chr(10), sep)}")
    for path in in_review():
        item = read_item(path)
        print(f"{path.name}: (in review) [{item['template']}] {item['text'].replace(chr(10), ' | ')}")
    print(f"[queue] {len(pending())} approved + {len(in_review())} in review = "
          f"{len(pending()) + len(in_review())} pending")


if __name__ == "__main__":
    main()
