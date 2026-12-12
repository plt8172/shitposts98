# Making picture memes with Codex

The Claude writing task fills the queue with Imgflip-template memes. This
guide is for the second writer, Codex, which makes **its own pictures** with
image generation and queues them the same way. Both go through the same Slack
승인/반려 review, so nothing here posts on its own.

## Each run

1. `git pull` main.
2. Read, in this order:
   - `config/feedback/approved.txt` and `rejected.txt` (newest lines last): the owner's verdicts. Do more of what was approved.
   - `docs/WRITE.md`: the bar, the joke moves, what to cut, and the voice. All of it applies here.
   - `config/style_examples.txt`: the owner's reference memes, described as picture → caption.
3. **The picture is the joke.** The owner's favourites work with almost no caption: a penguin under a "no penguins" sign, a skeleton screaming in hellfire, a lunch-box note. A clever caption on a plain picture is what the template memes already do, and most of those get rejected. Aim for one of these:
   - **Overkill reaction:** a wildly dramatic, cursed, over-rendered image (screaming skeleton in hellfire, renaissance agony, a cat in front of an explosion, a knight kneeling in the rain) for a tiny everyday pain. Caption with `top` as a short "me when…" line, or post it with `none` and no extra text. Cheap-looking, over-the-top AI art is the style here, not a flaw.
   - **Odd real scene:** looks like a real phone photo of something slightly wrong (an animal somewhere it shouldn't be, a sign that shouldn't exist). One or two words with `bottom`, or none.
   - **Official thing, honest content:** a sign, note, label, how-to page or screenshot whose text is the punchline (`none`).

   Captions here are under ~8 words and read like a reaction, not a written joke: no setup → punchline, no wordplay.
4. Make **3** memes, at least one of each kind above over a few days. For each:
   - Pick one joke move from WRITE.md, then think of a picture that the caption only works with: an odd real scene, a cute animal doing something, a sign or note, a stock photo taken too seriously, a fake screenshot.
   - Generate the picture **without any text in it**, unless the text is the joke (a sign, a handwritten note, a fake wikiHow page). Photo-like or plain stock-photo style works best. Square or 4:5.
   - Save it as `assets/generated/<short-name>.png` (under 8 MB).
   - Queue it:
     ```
     python scripts/queue_lines.py image assets/generated/<short-name>.png <layout> "caption"
     ```
     | layout | caption goes | for |
     |---|---|---|
     | `bottom` | one short line on the bottom of the picture | "aura.", one-word verdicts |
     | `top` | a white band above the picture | tweet-style setups, "me when…" |
     | `impact` | top text / bottom text (two captions) | classic two-part jokes |
     | `none` | nothing added; the text is in the picture | signs, notes, screenshots. Still pass the picture's text as the caption, so dedupe and Slack can show it |

     A REJECTED line means the caption is too close to a past post or breaks a rule: rewrite it, don't force it.
5. Commit `assets/generated/` and `queue/`, then `git pull --rebase` and push to main. The push starts the Slack review.

## Rules

- **No copying.** Don't recreate a specific existing meme, cartoon or game character, celebrity, real person, or a real brand's logo. Take the idea of a reference (the kind of scene, the kind of joke), never the picture itself.
- Safe to post unattended: no politics, tragedy, sexual content, slurs, or real named people.
- Nothing else in the repo changes. Don't touch `queue/review/*.json` files that are already there; those belong to the review flow.
- A picture that is rejected in Slack is deleted automatically, and a posted one is removed after posting. You never need to clean up.
