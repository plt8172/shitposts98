"""Render an image meme: a blank Imgflip template plus our own captions (JPEG).

Design intent:
- Only the blank template comes from outside; every word on it is written by
  us, so the post is a new joke on a shared format (how meme pages normally
  use templates), not a repost of someone else's meme. We draw the text
  ourselves instead of calling Imgflip's caption_image, so there is no
  Imgflip watermark and nothing is uploaded to a third party.
- Box positions per template are curated in config/templates.json as
  fractions of the image ("at": [x, y, w, h]), because Imgflip doesn't publish them.
  Two layouts:
    "top"   one caption on a white band above the image (modern meme style;
            works for any reaction image),
    "boxes" text placed on the image itself, either "outline" (white with a
            black edge, classic) or "label" (plain black, for white panels).
- Text auto-shrinks to fit its box in the browser, so long captions never
  overflow. Instagram only accepts aspect ratios from 4:5 to 1.91:1, so the
  final canvas is padded/shrunk into that range.

- Our own images (e.g. made with an image model, see docs/CODEX.md) use the
  same renderer: a queue item with "image" (a path in this repo) and
  "template": "image:<layout>", where layout is one of IMAGE_LAYOUTS. The
  image is drawn without text and we add the caption, so the words stay sharp.

Usage: python scripts/render_meme.py drake "writing tests" "shipping friday" -o out.jpg
       python scripts/render_meme.py image:bottom "aura." --image assets/generated/x.png
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

from common import CONFIG_DIR, ROOT

FONTS = ROOT / "fonts"
WIDTH = 1080
MAX_H = 1350               # 4:5
MIN_H = round(WIDTH / 1.91)  # 1.91:1
TEMPLATES_FILE = CONFIG_DIR / "templates.json"


def load_templates() -> dict:
    return json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))["templates"]


# Layouts for our own images ("template": "image:<layout>"). No width/height:
# the image's own ratio is read in the browser.
IMAGE_LAYOUTS = {
    "top": {"layout": "top", "use": "one caption on a white band above the picture (tweet style)"},
    "bottom": {"layout": "boxes", "style": "subtitle", "use": "one short caption on the bottom of the picture (\"aura.\")",
               "boxes": [{"at": [0.05, 0.8, 0.9, 0.17]}]},
    "impact": {"layout": "boxes", "style": "outline", "use": "classic top text / bottom text",
               "boxes": [{"at": [0.03, 0.02, 0.94, 0.2]}, {"at": [0.03, 0.78, 0.94, 0.2]}]},
    "none": {"layout": "boxes", "boxes": [], "use": "the text is already part of the picture (sign, note, screenshot)"},
}
IMAGE_DIR = ROOT / "assets" / "generated"


def image_template(key: str) -> dict | None:
    """The synthetic template for "image:<layout>", or None for other keys."""
    if not key.startswith("image:"):
        return None
    return IMAGE_LAYOUTS.get(key.split(":", 1)[1])


def render_item(item: dict, out: Path, handle: str = "shitposts98") -> Path:
    """Render a queue item: an Imgflip template or one of our own images."""
    if item.get("image"):
        src = (ROOT / item["image"]).resolve()
        return render(item["template"], item["texts"], out, handle, image_src=src.as_uri())
    return render(item["template"], item["texts"], out, handle)


def _box_html(text: str, box: dict, default_style: str) -> str:
    x, y, w, h = (round(v * 100, 3) for v in box["at"])
    style = box.get("style", default_style)
    body = html.escape(text).replace("\n", "<br>")
    return (f'<div class="box {style}" style="left:{x}%;top:{y}%;width:{w}%;height:{h}%">'
            f'<span>{body}</span></div>')


def build_html(template: dict, texts: list[str], handle: str, image_src: str | None = None) -> str:
    src = image_src or template["url"]
    ratio = template["height"] / template["width"] if template.get("width") else None
    layout = template.get("layout", "boxes")
    if layout == "top":
        top = f'<div class="top"><span>{html.escape(texts[0]).replace(chr(10), "<br>")}</span></div>'
        boxes = ""
    else:
        top = ""
        style = template.get("style", "outline")
        boxes = "".join(_box_html(t, b, style) for t, b in zip(texts, template["boxes"]) if t)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
  @font-face {{ font-family:'CardInter'; font-weight:400; src:url('{(FONTS / "Inter-Regular.otf").as_uri()}'); }}
  @font-face {{ font-family:'CardInter'; font-weight:700; src:url('{(FONTS / "Inter-Bold.otf").as_uri()}'); }}
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  html, body {{ width:{WIDTH}px; background:#fff; }}
  body {{ font-family:'CardInter','Noto Color Emoji',sans-serif; }}
  #frame {{ width:{WIDTH}px; display:flex; flex-direction:column; align-items:center; justify-content:center; }}
  .top {{ width:100%; padding:36px 44px 30px; color:#000; font-size:52px; line-height:1.25; }}
  .art {{ position:relative; width:{WIDTH}px; height:{round(WIDTH * (ratio or 1))}px; }}
  .art img {{ width:100%; height:100%; display:block; }}
  .box {{ position:absolute; display:flex; align-items:center; justify-content:center;
         text-align:center; overflow:hidden; padding:4px; line-height:1.1; font-weight:700; }}
  .box.outline {{ color:#fff; text-transform:uppercase;
         text-shadow: -3px -3px 0 #000, 3px -3px 0 #000, -3px 3px 0 #000, 3px 3px 0 #000,
                      0 3px 0 #000, 0 -3px 0 #000, 3px 0 0 #000, -3px 0 0 #000; }}
  .box.label {{ color:#000; }}
  .box.subtitle {{ color:#fff; font-weight:600;
         text-shadow: -2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000, 2px 2px 0 #000, 0 0 8px rgba(0,0,0,.6); }}
  .box span {{ overflow-wrap:normal; word-break:normal; hyphens:none; }}
  .handle {{ position:absolute; right:14px; bottom:10px; font-size:22px; color:rgba(255,255,255,.85);
            text-shadow:0 0 4px rgba(0,0,0,.8); }}
</style></head><body><div id="frame">{top}
  <div class="art"><img src="{html.escape(src)}">{boxes}<div class="handle">@{html.escape(handle)}</div></div>
</div><script>
function fit(el, max, min) {{
  let s = max; el.style.fontSize = s + 'px';
  while (s > min && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1)) {{
    s -= 2; el.style.fontSize = s + 'px';
  }}
}}
window.layoutMeme = () => {{
  const img = document.querySelector('.art img');
  const ratio = {ratio if ratio else 'img.naturalHeight / img.naturalWidth'};
  document.querySelector('.art').style.height = Math.round({WIDTH} * ratio) + 'px';
  document.querySelectorAll('.box').forEach(b => fit(b, Math.min(80, b.clientHeight * 0.8), 18));
  const frame = document.getElementById('frame'), art = document.querySelector('.art');
  // Too tall for 4:5: shrink the image (keeping its ratio) until it fits.
  let w = {WIDTH};
  while (frame.scrollHeight > {MAX_H} && w > 400) {{
    w -= 20; art.style.width = w + 'px'; art.style.height = Math.round(w * ratio) + 'px';
    document.querySelectorAll('.box').forEach(b => fit(b, Math.min(80, b.clientHeight * 0.8), 18));
  }}
  const h = Math.max({MIN_H}, Math.min({MAX_H}, frame.scrollHeight));
  frame.style.height = h + 'px';
  return h;
}};
</script></body></html>"""


def render(template_key: str, texts: list[str], out: Path, handle: str = "shitposts98",
           templates: dict | None = None, image_src: str | None = None) -> Path:
    from playwright.sync_api import sync_playwright

    t = image_template(template_key) or (templates or load_templates())[template_key]
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    page_file = out.with_suffix(".render.html")
    page_file.write_text(build_html(t, texts, handle, image_src), encoding="utf-8")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": WIDTH, "height": MAX_H})
            page.goto(page_file.as_uri(), wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            if not page.evaluate("document.querySelector('.art img').naturalWidth"):
                raise RuntimeError(f"template image failed to load: {image_src or t.get('url')}")
            h = page.evaluate("window.layoutMeme()")
            page.screenshot(path=str(out), type="jpeg", quality=92,
                            clip={"x": 0, "y": 0, "width": WIDTH, "height": h})
            browser.close()
    finally:
        page_file.unlink(missing_ok=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Render a template meme with our captions.")
    ap.add_argument("template")
    ap.add_argument("texts", nargs="+")
    ap.add_argument("-o", "--out", type=Path, default=Path("meme.jpg"))
    ap.add_argument("--image", help="local image path/URL instead of the template URL")
    a = ap.parse_args()
    src = Path(a.image).resolve().as_uri() if a.image and Path(a.image).exists() else a.image
    print(render(a.template, [t.replace(" / ", "\n") for t in a.texts], a.out, image_src=src))


if __name__ == "__main__":
    main()
