# Writing task (Claude Code scheduled task)

A Claude Code scheduled task follows this file once a day. Its only job is to
write good memes and queue them. It never renders or posts. New memes wait in
`review/` until the owner approves them in Slack (`.github/workflows/review.yml`
sends a preview; ✅ approves, ❌ rejects). Approved memes move to `queue/`, and
GitHub Actions (`.github/workflows/post.yml`) takes the oldest one on each
scheduled run, renders it and publishes it.

Why the split: the joke is the only step that needs taste. Everything after it
is deterministic and already works on Actions, which also holds the Instagram
token. So this task needs push access to this repo and nothing else: no
Instagram token, no Slack token, no network allowlist.

## Each run

The page posts **image memes only** (a curated template + our own captions).
Tweet-style text cards are retired: `config/bot.json` has `"text_posts": false`
and `queue_lines.py add` refuses text lines.

1. Sync with main (the workflow commits to it several times a day):
   ```bash
   git fetch origin main && git checkout -B main origin/main
   ```
2. If a `STOP` file exists at the repo root, stop here without writing.
3. See what's left: `python scripts/queue_lines.py list`.
   The target is **6 pending memes** (approved + in review, the last number
   it prints), so one missed run doesn't leave the account empty. Write `6 - pending`. If 6 or
   more are already pending, stop here.
4. Read before writing:
   - `config/templates.json`: the templates you can use. Each one's `use` says
     how the format works and each box's `hint` says what goes there.
   - `sources/imgflip.json`: this week's popularity rank. Prefer high-ranked templates.
   - The last 20 posts: `cat cards/*/*.json | grep -E '"(text|template)"' | tail -40`.
     Don't repeat a premise, and don't reuse a template used in the last 5 posts.
   - `config/style_examples.txt`: the owner's picks. They set the tone. Never reuse or paraphrase them.
   - `sources/trends.json`: this week's top meme titles from Lemmy. Use it
     only to sense what topics are funny right now; never copy a title.
5. Write about 3× as many candidates as you need, then keep the best ones by the bar below.
6. Queue each one with one caption per box, in box order (`" / "` = line break inside a box):
   ```bash
   python scripts/queue_lines.py meme drake "going to bed" "reading the wikipedia page for every bridge in ohio"
   python scripts/queue_lines.py meme this-is-fine "me at 2% battery with 3 tabs of the same recipe open"
   ```
   A `REJECTED` meme failed a check (unknown template, wrong number of
   captions, banned topic, hashtag or mention, too close to a past post).
   Write a replacement and add it.
7. Commit and push to main:
   ```bash
   git add queue review && git commit -m "queue: <n> memes" && git pull --rebase origin main && git push origin main
   ```

## The bar

The page is an English, chronically online shitpost account. Run each
candidate through these and cut anything that fails one:

- **It has a turn.** The last box flips, escalates or undercuts the setup. "Relatable observation, no punchline" fails.
- **The template does work.** The joke should fit how the format is used (its `use`), not just be a sentence pasted on a picture.
- **New joke.** Never recreate a caption you've seen on that template.
- **Deadpan or unhinged, not wholesome.** No motivational tone, no "we've all been there 😅" mom-page energy.
- **Short.** Most boxes fit 2–6 words. Cut every word the joke survives without.
- **Specific beats generic.** "a 2am Wikipedia article about medieval spoons" beats "doing random stuff late at night".
- **Mix templates** across a batch. No template twice in one batch.
- **Clean English.** Lowercase and slang (ts, js, cuh, bro, mfs, nd) are on purpose. Typos that aren't on purpose are not.
- **Safe to post unattended:** no real named people, politics, tragedy, sexual content or slurs. Everyday brands are fine.
- At most three emoji, and only when they add something.
