# Writing task (Claude Code scheduled task)

A Claude Code scheduled task follows this file once a day. Its only job is to
write good memes and queue them. It never renders or posts. New memes wait in
`queue/review/` until the owner approves them in Slack (`.github/workflows/review.yml`
sends a preview with 승인/반려 buttons). Approved memes move to `queue/`, and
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
   - **The owner's verdicts, most important input:** `tail -40 config/feedback/approved.txt config/feedback/rejected.txt`. Then `config/feedback/notes.md` for the reasons behind some of them.
     Approved = write more like these. Rejected = the owner found these unfunny; don't write in that register again.
   - `config/brainrot.md`: the voice the owner wants.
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
   git add queue && git commit -m "queue: <n> memes" && git pull --rebase origin main && git push origin main
   ```

## The bar

The page is an English, chronically online shitpost account. The owner's
reference memes (2026-12-06) all work the same way: **one weird, confident
take that only makes sense on that picture.** Not "relatable", not cozy.

### Where the joke comes from (use these moves)

- **Absurd literal reading.** Name what's on the picture as if it were something else, dead serious. (A tree through a house: "think moms gonna like my treehouse?". A big puppy standing over a tiny kitten: "my 4 digit PIN protecting my 2 digit account balance".)
- **Way too deep for something tiny.** Answer a trivial thing with nihilism or fake philosophy. ("drink water" / "for what? just to piss again" / "life is a prison". Kid caught touching wet paint: "'I' did nothing. the self doesn't exist.")
- **Unearned confidence / delusion.** The speaker is completely sure of a terrible plan. ("they have no idea what's coming" holding a Yu-Gi-Oh card at a poker table. "is it really narcissism / what if i'm just better than everyone?")
- **Broke.** Money jokes from someone with none. ("when i click 'confirm payment' and they take my money")
- **Mock-corporate / AI satire.** Office and tech-bro language applied where it doesn't belong. ("how tf did they build the pyramids without Teams calls, pitch decks, or AI powered workflow optimization programs")
- **Ironic boomer-inspirational.** Glittery Facebook-quote sincerity, slightly off. ("You Are not Fully Dressed Until You Wear A smile", "let that shi go")
- **Official format, honest content.** Dress the punchline as a sign, rule, label, how-to step or note, and let it say the quiet truth plainly. (wikiHow "How to Succeed As an Artist" / "1. Have Rich Parents." A school "no aura farming" sticker. A lunch-box note: "DO NOT EAT MY LUNCH! I have 9 chicken wings and 3,215 Rice".)
- **One-word verdict.** When the picture already does the work, stop at one or two words. (A baby penguin calmly sitting under a "no penguins" sign: "aura.")
- **Fake numbers that tell the story.** Absurdly exact counts or a ratio that is the joke. ("3,215 Rice". A parent's comment with 69K likes, 5M dislikes, 3M replies.)
- **Proud of the wrong thing.** Stock-photo seriousness refusing the obvious good option. (A man waving off a brain on a plate: "No thanks i use ai".)
- **Overkill reaction.** A huge, dramatic picture for a tiny, hyper-specific, very-online problem, captioned "When you…" with the exact situation. The bigger the gap, the better. (Owner's favourite: a skeleton screaming in hellfire, "When you watch a 'ur month ur random character memes' vid and you get a shit one". With templates: `absolute-cinema`, `this-is-fine`, `waiting-skeleton`, `disaster-girl`.)
- **Unhinged comment voice.** Reads like a real, slightly unwell comment. ("i was 5 years old when 67 first started out now i'm 6 and came back to remember my childhood 🥲")

### Cut anything that is

- **Millennial office "relatable":** to-do lists, "quick question" meetings, Monday, coffee, procrastination, sleep schedules, "me nodding when I didn't hear". These read as safe and flat. (The first batches were mostly this; that's why they weren't funny.)
- **An observation without a turn.** If the last box just restates the situation, cut it.
- **Explained.** The reader should get it a half-second late. Never spell out why it's funny.
- **The template's original caption with words swapped.**

### Always

- **The template does work.** Use how the format is read (its `use`), and twist it. Prefer 1–2 box templates; a single line usually lands harder than four.
- **Short.** Most boxes fit 2–8 words. Cut every word the joke survives without.
- **Specific beats generic.** "a 2am Wikipedia article about medieval spoons" beats "doing random stuff late at night".
- **Mix templates** across a batch. No template twice in one batch, and mix the moves above.
- **Readable in one glance.** Every caption must be understood in about two seconds by a stranger. Be specific about a familiar situation; don't invent an unfamiliar premise the reader has to decode (rejected: "LOST SOCKS ARE NOW ELIGIBLE FOR STORE CREDIT", "when part 2 of the 14-part rug cleaning is the only one missing").
- **Voice:** deadpan, short, mostly lowercase, with a light touch of brainrot (`config/brainrot.md`): at most one slang word or emoji cluster per meme. Overdoing it ("brother 😭🙏 generational 🍷 -10000 aura" in every box) was rejected as too much. Typos that aren't on purpose are not okay.
- **Safe to post unattended:** no real named people, politics, tragedy, sexual content or slurs. Everyday brands are fine.
- At most three emoji, and only when they add something.
- **Self-check before queueing:** would this get a "💀" in a group chat, or a polite "lol"? Only queue the 💀 ones.
