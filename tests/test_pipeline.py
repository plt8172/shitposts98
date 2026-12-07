"""Pipeline tests with a stub LLM and stub Instagram: python -m pytest -q tests"""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import common  # noqa: E402
import make_card  # noqa: E402
import publish  # noqa: E402
import queue_lines  # noqa: E402
import writer  # noqa: E402


@pytest.fixture
def cards_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(make_card, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(make_card, "STOP_FILE", tmp_path / "STOP")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "test-token")
    # Outside the cards dir, like in the repo, so queued .json memes are never read as cards.
    monkeypatch.setattr(common, "QUEUE_DIR", tmp_path.parent / f"{tmp_path.name}-queue")
    monkeypatch.setattr(common, "REVIEW_DIR", tmp_path.parent / f"{tmp_path.name}-review")
    real_cfg = common.load_config()
    # Older tests queue straight to queue/; test_approval_flow turns approval on.
    monkeypatch.setattr(common, "load_config", lambda: {**real_cfg, "approval": False})
    cfg = {**common.load_config(), "ig_user_id": "17841400000000000"}
    monkeypatch.setattr(publish, "load_config", lambda: cfg)
    # Most tests drive the LLM path with a stub; queue tests switch it back.
    monkeypatch.setattr(make_card, "load_config", lambda: {**cfg, "writer": "llm"})
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    return tmp_path


def fake_render(text, out, **kw):
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\xff\xd8fake")
    return out


def test_writer_checks():
    assert writer.check("vote for trump lol", []).startswith("banned")
    assert writer.check("outfit repeater meal repeater movie rewatcher i know what i like", []) is not None
    assert writer.check("socks vanish in the dryer", ["socks vanish in the dryer"]) is not None
    assert writer.check("x" * 300, []).startswith("too long")
    assert writer.check("follow @someone", []) is not None
    assert writer.check("my fridge has more going on than my social life", []) is None


def test_writer_gives_up_instead_of_posting_bad_line():
    calls = []
    assert writer.write_post([], llm=lambda p: calls.append(p) or "election day vibes") is None
    assert len(calls) == writer.MAX_ATTEMPTS


def test_make_then_publish(cards_dir):
    path = make_card.make(llm=lambda p: "my plants are thriving and i take that personally",
                          render=fake_render)
    card = json.loads(path.read_text())
    assert card["status"] == "made" and path.with_suffix(".jpg").exists()

    seen = {}
    def fake_publisher(url, caption, **kw):
        seen.update(url=url, host=kw["host"], user_id=kw["user_id"])
        return {"media_id": "1", "permalink": "https://instagram.com/p/x"}

    publish.publish(path, publisher=fake_publisher)
    assert seen["host"] == "https://graph.facebook.com" and seen["user_id"].isdigit()
    card = json.loads(path.read_text())
    assert card["status"] == "published" and card["permalink"].endswith("/x")
    assert seen["url"].endswith(f"/{card['date']}/{card['id']}.jpg")

    # Publishing twice is a no-op, not a duplicate post.
    publish.publish(path, publisher=lambda *a, **k: pytest.fail("published twice"))


def test_failed_publish_is_recorded(cards_dir):
    path = make_card.make(llm=lambda p: "the wifi goes out and suddenly i'm a philosopher",
                          render=fake_render)
    def boom(*a, **k):
        raise RuntimeError("instagram said no")
    with pytest.raises(RuntimeError):
        publish.publish(path, publisher=boom)
    card = json.loads(path.read_text())
    assert card["status"] == "failed" and "instagram said no" in card["error"]


def test_stop_file_and_daily_cap(cards_dir):
    (cards_dir / "STOP").touch()
    assert make_card.make(llm=lambda p: pytest.fail("should not write"), render=fake_render) is None
    (cards_dir / "STOP").unlink()

    day = cards_dir / "2026-10-30"
    day.mkdir()
    for i in range(common.load_config()["daily_cap"]):
        (day / f"c{i}.json").write_text(json.dumps({
            "id": f"c{i}", "date": "2026-10-30", "text": f"post {i}",
            "created_at": time.time(), "status": "published", "published_at": time.time()}))
    assert make_card.make(llm=lambda p: pytest.fail("cap ignored"), render=fake_render) is None


def test_real_render_is_jpeg(tmp_path):
    pytest.importorskip("playwright")
    from render import render
    out = render("me when the code works on the first try 💀", tmp_path / "c.jpg",
                 name="shitposts98", handle="shitposts98")
    assert out.read_bytes()[:2] == b"\xff\xd8"


def test_publish_refuses_placeholder_account_id(cards_dir, monkeypatch):
    monkeypatch.setattr(publish, "load_config",
                        lambda: {**common.load_config(), "ig_user_id": "FILL_ME"})
    path = make_card.make(llm=lambda p: "my alarm and i are in a toxic relationship",
                          render=fake_render)
    with pytest.raises(RuntimeError, match="numeric"):
        publish.publish(path, publisher=lambda *a, **k: pytest.fail("should not call"))


def test_clean_strips_reasoning_blocks():
    assert writer.clean("<think>user wants a joke...</think>\n\"my fridge hums louder than my ambitions\"") \
        == "my fridge hums louder than my ambitions"
    assert writer.clean("planning the joke</think>my wifi has commitment issues") \
        == "my wifi has commitment issues"


def test_llm_errors_count_as_failed_attempts(monkeypatch):
    monkeypatch.setattr(writer.time, "sleep", lambda s: None)
    calls = iter([RuntimeError("429 rate limited"), "", "my calendar is just a list of things i will avoid"])
    def flaky(prompt):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item
    assert writer.write_post([], llm=flaky) == "my calendar is just a list of things i will avoid"


def test_slash_marker_becomes_line_break():
    assert writer.clean("nobody: / me at 3am: buying a lamp") == "nobody:\nme at 3am: buying a lamp"


def test_dry_run_ignores_daily_cap(cards_dir, monkeypatch):
    day = cards_dir / "2026-10-30"
    day.mkdir()
    for i in range(common.load_config()["daily_cap"]):
        (day / f"c{i}.json").write_text(json.dumps({
            "id": f"c{i}", "date": "2026-10-30", "text": f"post {i}",
            "created_at": time.time(), "status": "published", "published_at": time.time()}))
    monkeypatch.setenv("DRY_RUN", "true")
    assert make_card.make(llm=lambda p: "my toaster has more rizz than me", render=fake_render) is not None


def use_queue(monkeypatch, fallback=False):
    cfg = {**common.load_config(), "writer": "queue", "llm_fallback": fallback}
    monkeypatch.setattr(make_card, "load_config", lambda: cfg)


def test_queue_add_checks_lines(cards_dir):
    results = dict(queue_lines.add([
        "my wifi has commitment issues",
        "my wifi has commitment issues",          # duplicate of the line above
        "vote in the election bro",               # banned
        "nobody: / me at 3am: buying a lamp",
    ]))
    assert results["my wifi has commitment issues"] is not None  # second copy rejected
    assert results["vote in the election bro"].startswith("banned")
    assert [p.read_text().strip() for p in queue_lines.pending()] == [
        "my wifi has commitment issues", "nobody:\nme at 3am: buying a lamp"]


def test_make_takes_oldest_queued_line(cards_dir, monkeypatch):
    use_queue(monkeypatch)
    queue_lines.add(["first queued line about socks", "second queued line about toast"])
    path = make_card.make(llm=lambda p: pytest.fail("LLM called with a full queue"), render=fake_render)
    card = json.loads(path.read_text())
    assert card["text"] == "first queued line about socks" and card["llm_model"] == "claude (queue)"
    assert len(queue_lines.pending()) == 1


def test_dry_run_does_not_consume_queue(cards_dir, monkeypatch):
    use_queue(monkeypatch)
    monkeypatch.setenv("DRY_RUN", "true")
    queue_lines.add(["my toaster has more rizz than me"])
    assert make_card.make(render=fake_render) is not None
    assert len(queue_lines.pending()) == 1


def test_empty_queue_posts_nothing_unless_fallback(cards_dir, monkeypatch):
    use_queue(monkeypatch)
    assert make_card.make(llm=lambda p: pytest.fail("fallback is off"), render=fake_render) is None
    use_queue(monkeypatch, fallback=True)
    path = make_card.make(llm=lambda p: "my calendar is a list of things i avoid", render=fake_render)
    assert json.loads(path.read_text())["text"] == "my calendar is a list of things i avoid"


def test_queued_line_that_became_a_duplicate_is_dropped(cards_dir, monkeypatch):
    use_queue(monkeypatch)
    queue_lines.add(["socks vanish in the dryer every week"])
    day = cards_dir / "2026-10-30"
    day.mkdir()
    (day / "old.json").write_text(json.dumps({
        "id": "old", "date": "2026-10-30", "text": "socks vanish in the dryer every week",
        "created_at": time.time() - 9e5, "status": "published", "published_at": time.time() - 9e5}))
    assert make_card.make(render=fake_render) is None
    assert queue_lines.pending() == []


TEMPLATES = {
    "drake": {"layout": "boxes", "style": "label", "url": "x", "width": 10, "height": 10,
              "boxes": [{"at": [.5, 0, .5, .5]}, {"at": [.5, .5, .5, .5]}]},
    "this-is-fine": {"layout": "top", "url": "x", "width": 10, "height": 5},
}


def test_queue_meme_checks(cards_dir):
    assert queue_lines.add_meme("drake", ["doing chores", "reorganizing my desktop icons"],
                                templates=TEMPLATES)[1] is None
    assert "unknown template" in queue_lines.add_meme("nope", ["x"], templates=TEMPLATES)[1]
    assert "takes 1 to 1" in queue_lines.add_meme("this-is-fine", ["a", "b"], templates=TEMPLATES)[1]
    assert queue_lines.add_meme("drake", ["voting", "election memes"],
                                templates=TEMPLATES)[1].startswith("banned")
    # Dedupe covers memes too.
    assert queue_lines.add_meme("drake", ["doing chores", "reorganizing my desktop icons"],
                                templates=TEMPLATES)[1] is not None
    assert len(queue_lines.pending()) == 1


def test_make_renders_queued_meme_in_order(cards_dir, monkeypatch):
    monkeypatch.setattr(make_card, "load_config",
                        lambda: {**common.load_config(), "writer": "queue"})
    queue_lines.add(["a plain text line about spoons"])
    queue_lines.add_meme("drake", ["sleeping", "watching one more video about bridges"],
                         templates=TEMPLATES)
    calls = []
    def fake_meme(item, out, **kw):
        calls.append((item["template"], item["texts"]))
        return fake_render("", out)
    first = json.loads(make_card.make(render=fake_render, render_meme=fake_meme).read_text())
    assert "template" not in first and not calls
    second = json.loads(make_card.make(render=fake_render, render_meme=fake_meme).read_text())
    assert second["template"] == "drake" and calls == [("drake", second["texts"])]
    assert second["text"] == "sleeping\nwatching one more video about bridges"


def test_meme_html_places_boxes():
    from render_meme import build_html, load_templates
    real = load_templates()
    for key, t in real.items():
        assert t["layout"] in ("top", "boxes") and t["url"].startswith("https://i.imgflip.com/")
        for b in t.get("boxes", []):
            x, y, w, h = b["at"]
            assert 0 <= x and 0 <= y and x + w <= 1.001 and y + h <= 1.001, key
    page = build_html(real["drake"], ["a & b", "c"], "shitposts98")
    assert "a &amp; b" in page and page.count('class="box label"') == 2


@pytest.fixture
def review_dirs(cards_dir, monkeypatch):
    cfg = {**json.loads((common.CONFIG_DIR / "bot.json").read_text()), "approval": True}
    monkeypatch.setattr(common, "load_config", lambda: cfg)
    return common.REVIEW_DIR


def test_approval_flow(review_dirs, monkeypatch):
    import slack_review as review
    assert queue_lines.add_meme("drake", ["sleeping", "reading about medieval spoons"],
                                templates=TEMPLATES)[1] is None
    assert queue_lines.add_meme("drake", ["showering", "arguing with a fake person"],
                                templates=TEMPLATES)[1] is None
    assert len(queue_lines.in_review()) == 2 and not queue_lines.pending()
    # Still deduped against memes in review.
    assert queue_lines.add_meme("drake", ["sleeping", "reading about medieval spoons"],
                                templates=TEMPLATES)[1] is not None

    assert review.render(render_meme=lambda item, out, **kw: fake_render("", out)) == 2
    monkeypatch.setenv("SLACK_REVIEW_CHANNEL", "C1")
    calls = []
    def api(method, params):
        calls.append((method, params))
        return {"channel": "C1", "ts": f"1.{len(calls)}"}
    assert review.send(api=api, wait=lambda url: None) == 2
    first, second = [p.stem for p in queue_lines.in_review()]
    blocks = calls[0][1]["blocks"]
    assert "/queue/review/" in blocks[1]["image_url"]
    buttons = blocks[2]["elements"]
    assert [b["action_id"] for b in buttons] == ["sp98_approve", "sp98_reject"]
    assert buttons[0]["value"] == first and review.ITEM_RE.match(first)
    assert review.send(api=api, wait=lambda url: None) == 0  # never sent twice

    calls.clear()
    monkeypatch.setattr(review, "FEEDBACK_DIR", review_dirs.parent / "feedback")
    assert review.decide(first, "approve", "U1", api=api) == "approved"
    assert review.decide(first, "approve", "U1", api=api) == "missing"  # double click is a no-op
    assert review.decide(second, "reject", api=api) == "rejected"
    updates = [p for m, p in calls if m == "chat.update"]
    assert len(updates) == 2 and all(b["type"] != "actions" for u in updates for b in u["blocks"])
    assert "승인됨" in updates[0]["text"] and "반려됨" in updates[1]["text"]
    assert not queue_lines.in_review()
    fb = review_dirs.parent / "feedback"
    assert (fb / "approved.txt").read_text() == "[drake] sleeping | reading about medieval spoons\n"
    assert (fb / "rejected.txt").read_text() == "[drake] showering | arguing with a fake person\n"
    assert [p.name for p in review_dirs.glob("*.jpg")] == [f"{first}.jpg"]  # kept until posted
    [approved] = queue_lines.pending()
    item = queue_lines.read_item(approved)
    assert item["texts"] == ["sleeping", "reading about medieval spoons"] and item["review_id"] == first

    # Posting carries the Slack message along and marks it done.
    monkeypatch.setattr(make_card, "load_config", lambda: {**common.load_config(), "writer": "queue"})
    card_path = make_card.make(render_meme=lambda item, out, **kw: fake_render("", out))
    card = json.loads(card_path.read_text())
    assert card["slack"] == {"channel": "C1", "ts": "1.1"} and card["review_id"] == first
    calls.clear()
    review.after_publish(card | {"_path": str(card_path)}, True, "https://ig/p/x", api=api)
    assert "게시 완료" in calls[0][1]["text"] and "/cards/" in calls[0][1]["blocks"][1]["image_url"]
    assert not list(review_dirs.glob("*.jpg"))


def test_decide_rejects_bad_input(review_dirs):
    import slack_review as review
    with pytest.raises(ValueError):
        review.decide("../../etc/passwd", "approve")
    with pytest.raises(ValueError):
        review.decide("20261206104225219784-00-2eee3d", "delete")


def test_own_image_memes(review_dirs, tmp_path, monkeypatch):
    import render_meme
    import slack_review as review
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(render_meme, "IMAGE_DIR", tmp_path / "assets" / "generated")
    monkeypatch.setattr(review, "FEEDBACK_DIR", tmp_path / "feedback")
    pic = tmp_path / "assets" / "generated" / "penguin.png"
    pic.parent.mkdir(parents=True)
    pic.write_bytes(b"\x89PNG fake")
    outside = tmp_path / "elsewhere.png"
    outside.write_bytes(b"x")

    # Picture must exist, live in assets/generated/, and the layout must be known.
    assert "assets/generated" in queue_lines.add_meme("image:bottom", ["aura."], image=str(outside))[1]
    assert "needs a picture" in queue_lines.add_meme("image:bottom", ["aura."])[1]
    assert "unknown template" in queue_lines.add_meme("image:sideways", ["aura."], image=str(pic))[1]
    assert "only goes with" in queue_lines.add_meme("drake", ["a", "b"], templates=TEMPLATES, image=str(pic))[1]
    assert queue_lines.add_meme("image:bottom", ["aura."], image=str(pic))[1] is None
    [path] = queue_lines.in_review()
    item = queue_lines.read_item(path)
    assert item["image"] == "assets/generated/penguin.png" and item["template"] == "image:bottom"

    rendered = []
    review.render(render_meme=lambda it, out, **kw: rendered.append(it) or fake_render("", out))
    assert rendered[0]["image"] == item["image"]
    assert review.decide(path.stem, "approve", api=lambda m, p: {}) == "approved"
    [approved] = queue_lines.pending()
    assert queue_lines.read_item(approved)["image"] == item["image"]  # carried to posting

    monkeypatch.setattr(make_card, "load_config", lambda: {**common.load_config(), "writer": "queue"})
    card = json.loads(make_card.make(render_meme=lambda it, out, **kw: fake_render("", out)).read_text())
    assert card["image"] == item["image"]


def test_image_layout_html():
    from render_meme import IMAGE_LAYOUTS, build_html
    page = build_html(IMAGE_LAYOUTS["bottom"], ["aura."], "shitposts98", "file:///x.png")
    assert 'class="box subtitle"' in page and "naturalHeight" in page
    assert build_html(IMAGE_LAYOUTS["none"], ["DO NOT EAT"], "h", "file:///x.png").count('class="box') == 0
