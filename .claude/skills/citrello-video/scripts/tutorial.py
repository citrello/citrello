#!/usr/bin/env python3
"""Citrello tutorials: wide (1920x1080) videos in the style of a software company's YouTube tutorials: a title card,
one-word chapter cards, screens on a coloured background with zooms and a moving cursor, stacked text boxes, a closing
card. Made from screenshots (assets/screens), Armin's screen recordings, and his voice.

  python tutorial.py plan.json [--preview] [--out file.mp4]   # --preview: half size and quick
  python tutorial.py plan.json --script                       # the voice lines with times, to record
  python tutorial.py plan.json --chapters                     # "0:00 - Introduction" lines for YouTube
  python tutorial.py plan.json --thumb thumb.png              # the thumbnail: the title card at 1920x1080

plan.json:
{
  "title": "Check your references", "voice": "voice.mp3", "words": "voice.words.json",     # both optional
  "music": {"file": "music.mp3", "volume": 0.08},                                           # optional
  "scenes": [
    {"type": "title", "dur": 3, "text": "Check your *references*", "screen": "app-home", "say": "..."},
    {"type": "chapter", "dur": 1.4, "text": "Import", "color": "cobalt", "chapter": "Bring your library in"},
    {"type": "screen", "dur": 7, "screen": "app-import", "say": "Click Import, then Zotero.",
     "steps": [{"t": 1.0, "click": "import"}, {"t": 3.0, "zoom": "zotero"}, {"t": 4.2, "click": "zotero"},
               {"t": 6.0, "zoom": null}], "label": "Library > Import"},
    {"type": "screen", "dur": 8, "video": "raw/claim-check.mp4", "at": 12, "speed": 1, "text": "Boxes *beside* it",
     "steps": [{"t": 2, "zoom": [900, 300, 700, 400]}]},
    {"type": "words", "dur": 2, "lines": ["Real papers.", "Real quotes."], "color": "lemon"},
    {"type": "end", "dur": 4, "text": "Try it free", "url": "citrello.app/app"}
  ]
}
screen: a picture's name in assets/screens (or a path to one). video: a recording ("at": where it starts; "speed" 2+
gets the "sped up" label by itself). A tall picture (the Word panel) stands beside the "text".
steps: "zoom" and "click"/"point" take a spot's name from screens.json or [x, y, w, h] in the picture's pixels; "t" is
from the scene's start; "zoom": null goes back out. bg: sky | lemon | leaf | cobalt | white.
"dur" can be left out when there's "say": it's then as long as Armin needs to say it. "record": "what to record" marks
a scene that still needs his recording: put it in "video". Until that file exists, --preview shows a card in its place
and the full render refuses.
"voice" is one recording for the whole video: a scene with "in"/"out" (seconds in the voice) lasts exactly that long
and plays it; "dur" scenes are silent (music only). Without a voice, the video has "say" as captions if "captions": true.
A picture stamped LAYOUT ONLY is refused: Claude's answers must come from a real recording.
"""
import argparse
import functools
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv  # noqa: E402
from cv import COBALT, INK, LEAF, LEMON, WHITE, ease, font, wrap  # noqa: E402

FPS, W, H = 30, 1920, 1080
SCREENS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "screens")
SKY = (223, 231, 250)
COLORS = {"cobalt": (COBALT, WHITE, LEMON), "lemon": (LEMON, COBALT, COBALT), "leaf": (LEAF, WHITE, LEMON),
          "sky": (SKY, COBALT, COBALT), "white": (WHITE, COBALT, COBALT)}


# ---------------------------------------------------------------- pieces
def index():
    p = os.path.join(SCREENS, "screens.json")
    return json.load(open(p, encoding="utf-8"))["screens"] if os.path.exists(p) else {}


def slice_of_lemon(img, cx, cy, r, turn=0.0):
    """The background shape: a big slice of lemon (Citrello's icon), quiet enough to sit behind things."""
    layer = Image.new("RGBA", (int(r * 2), int(r * 2)), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse([0, 0, r * 2 - 1, r * 2 - 1], fill=LEMON + (255,))
    d.ellipse([r * .09, r * .09, r * 1.91, r * 1.91], fill=(255, 247, 205, 255))
    for k in range(8):
        a = math.radians(turn + k * 45)
        m = math.radians(turn + k * 45 + 22.5)
        ox, oy = r + math.cos(m) * r * .09, r + math.sin(m) * r * .09
        pts = [(ox, oy)] + [(ox + math.cos(a + math.radians(3 + j * 3.9)) * r * .74, oy + math.sin(a + math.radians(3 + j * 3.9)) * r * .74)
                            for j in range(11)]
        d.polygon(pts, fill=LEMON + (255,))
    img.paste(layer, (int(cx - r), int(cy - r)), layer)


@functools.lru_cache(maxsize=12)
def background(name):
    bg = COLORS[name][0]
    img = Image.new("RGB", (W, H), bg)
    if name in ("sky", "white"):
        slice_of_lemon(img, W * .97, H * 1.02, 430, 10)
    return img


def rich(d, x, y, text, f, fill, accent, maxw, lh=1.12):
    """Left-aligned text, wrapped; *starred* words in the accent colour. Returns the y under it."""
    marked, words, on = set(), [], False
    for w in text.split():
        if w.startswith("*"):
            on = True
        words.append(w.replace("*", ""))
        if on:
            marked.add(len(words) - 1)
        if w.rstrip(".,!?:;").endswith("*"):
            on = False
    i = 0
    for ln in wrap(d, " ".join(words), f, maxw):
        cx = x
        for w in ln.split():
            d.text((cx, y), w, font=f, fill=accent if i in marked else fill)
            cx += d.textlength(w + " ", font=f)
            i += 1
        y += int(f.size * lh)
    return y


def shadow_card(img, pic, x, y, r=26):
    """A picture as a rounded card with a soft shadow, at whole pixels."""
    w, h = pic.size
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
    sh = Image.new("L", (w + 120, h + 120), 0)
    ImageDraw.Draw(sh).rounded_rectangle([60, 74, w + 60, h + 74], radius=r, fill=80)
    small = sh.resize((sh.width // 6, sh.height // 6)).filter(ImageFilter.GaussianBlur(4)).resize(sh.size)
    img.paste(Image.new("RGB", sh.size, INK), (int(x) - 60, int(y) - 60), small)
    img.paste(pic, (int(x), int(y)), m)


def boxes(img, lines, x, y, size, fill, box, prog, gap=10):
    """Stacked text boxes, one per line, each sliding in after the other (prog: seconds since they began)."""
    d = ImageDraw.Draw(img)
    f = font("Figtree", 800, size)
    for i, ln in enumerate(lines):
        a = ease((prog - i * .14) / .32)
        if a > 0:
            w = d.textlength(ln, font=f)
            bw = (w + size * 1.0) * a
            d.rectangle([x, y, x + bw, y + size * 1.62], fill=box)
            if a > .75:
                d.text((x + size * .5, y + size * .26), ln, font=f, fill=fill)
        y += int(size * 1.62) + gap


def cursor(img, x, y, press):
    """A big arrow pointer; press (0-1) draws the click's ring."""
    if 0 < press < 1:
        ring = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        r = 20 + 60 * press
        ImageDraw.Draw(ring).ellipse([100 - r, 100 - r, 100 + r, 100 + r], outline=LEMON + (int(255 * (1 - press)),), width=9)
        img.paste(ring, (int(x) - 100, int(y) - 100), ring)
    s = 2.5 * (0.88 if 0 < press < .3 else 1)
    pts = [(0, 0), (0, 17), (4.2, 13.2), (7, 19.6), (9.8, 18.4), (7.1, 12.2), (12.6, 12)]
    k = 4  # drawn four times bigger, then made smooth
    a = Image.new("RGBA", (80 * k, 80 * k), (0, 0, 0, 0))
    p = [((8 + px * s) * k, (8 + py * s) * k) for px, py in pts]
    ImageDraw.Draw(a).polygon(p, fill=INK + (255,))
    ImageDraw.Draw(a).line(p + p[:2], fill=(255, 255, 255, 255), width=3 * k, joint="curve")
    a = a.resize((80, 80), Image.LANCZOS)
    img.paste(a, (int(x) - 8, int(y) - 8), a)


# ---------------------------------------------------------------- scenes
class Pic:
    """A scene's picture: a still, or a recording's frames."""
    def __init__(self, scene, base):
        self.spots, self.frames = {}, None
        self.name = scene.get("screen") or scene.get("video")
        if scene.get("video"):
            path = self.name if os.path.isabs(self.name) else os.path.join(base, self.name)
            sw, sh = cv.probe(path)
            k = min(1.0, 2560 / sw)
            self.k, self.size = k, (int(sw * k) // 2 * 2, int(sh * k) // 2 * 2)
            self.frames = cv.reader(path, scene.get("at", 0), scene["dur"], *self.size, speed=scene.get("speed", 1))
            self.still = None
            return
        meta = index().get(self.name)
        if meta and meta.get("layout_only"):
            sys.exit(f"{self.name} shows a pretend answer from Claude (LAYOUT ONLY): use a real recording (\"video\") instead.")
        path = os.path.join(SCREENS, self.name + ".webp") if meta else (self.name if os.path.isabs(self.name) else os.path.join(base, self.name))
        if not os.path.exists(path):
            sys.exit(f"No picture called {self.name}. The ones there are: {', '.join(sorted(index()))}")
        self.still = Image.open(path).convert("RGB")
        self.spots, self.k, self.size = (meta or {}).get("spots", {}), 1, self.still.size

    def next(self):
        return self.still if self.still else Image.fromarray(next(self.frames))

    def rect(self, spot):
        if isinstance(spot, str):
            if spot not in self.spots:
                sys.exit(f"{self.name} has no spot called {spot}: {', '.join(self.spots) or 'none'}")
            return tuple(self.spots[spot])
        return tuple(v * self.k for v in spot)


def recorded(sc, base):
    v = sc.get("video")
    return bool(v) and os.path.exists(v if os.path.isabs(v) else os.path.join(base, v))


def camera(pic, steps, t):
    """What part of the picture is shown at time t: eased from zoom to zoom (0.7 s each), never closer than 2.6x."""
    sw, sh = pic.size
    full = (0, 0, sw, sh)
    cur, frm, t0 = full, full, None
    for s in steps:
        if "zoom" not in s or t < s["t"]:
            continue
        if s["zoom"] is None:
            to = full
        else:
            x, y, w, h = pic.rect(s["zoom"])
            nw = min(sw, max(w * 1.35, h * 1.35 * sw / sh, sw / s.get("max", 2.6)))
            nh = nw * sh / sw
            to = (min(max(0, x + w / 2 - nw / 2), sw - nw), min(max(0, y + h / 2 - nh / 2), sh - nh), nw, nh)
        if t0 is not None:
            a = ease((s["t"] - t0) / .7)
            frm = tuple(p + (q - p) * a for p, q in zip(frm, cur))
        cur, t0 = to, s["t"]
    a = ease((t - t0) / .7) if t0 is not None else 1
    return tuple(p + (q - p) * a for p, q in zip(frm, cur))


def pointer(pic, steps, t):
    """Where the cursor is (picture's pixels) and how far into a click: it arrives as the click happens."""
    at = [s for s in steps if "click" in s or "point" in s]
    if not at:
        return None
    pos = (pic.size[0] * .62, pic.size[1] * .92)
    press = 0
    for s in at:
        x, y, w, h = pic.rect(s.get("click") or s.get("point"))
        to = (x + min(w * .5, 260), y + min(h * .55, 160))
        a = ease((t - (s["t"] - .8)) / .8)
        pos = tuple(p + (q - p) * a for p, q in zip(pos, to))
        if "click" in s and s["t"] <= t < s["t"] + .5:
            press = max(.001, (t - s["t"]) / .5)
    return pos, press


def scene_frames(sc, base):
    n, kind = int(round(sc["dur"] * FPS)), sc.get("type", "screen")
    if kind in ("chapter", "words"):
        bg, fg, accent = COLORS[sc.get("color", "cobalt")]
        lines = sc.get("lines") or [sc["text"]]
        for i in range(n):
            t = i / FPS
            img = Image.new("RGB", (W, H), bg)
            d = ImageDraw.Draw(img)
            size = 190 if kind == "chapter" else 130
            f = font("Gloock", 400, size)
            while max(d.textlength(x.replace("*", ""), font=f) for x in lines) > W * .86:
                size -= 6
                f = font("Gloock", 400, size)
            y = H / 2 - size * 1.2 * len(lines) / 2 - size * .06
            for k, ln in enumerate(lines):
                a = ease((t - k * .45) / .35)
                if a > 0:
                    x = (W - d.textlength(ln.replace("*", ""), font=f)) / 2
                    col = tuple(int(b + (c - b) * a) for b, c in zip(bg, fg))
                    rich(d, x, y + (1 - a) * 46, ln, f, col, tuple(int(b + (c - b) * a) for b, c in zip(bg, accent)), W)
                y += size * 1.2
            yield img
        return
    if kind in ("title", "end"):
        pic = Pic(sc, base).next() if sc.get("screen") else None
        f, small = font("Gloock", 400, sc.get("size", 132)), font("Figtree", 800, 44)
        for i in range(n):
            t = i / FPS
            a = 1 if kind == "title" else ease(t / .5)      # the title is there from the first frame: it's the thumbnail too
            img = Image.new("RGB", (W, H), SKY)
            d = ImageDraw.Draw(img)
            left, wide = 110, 800 if pic else 1200
            if pic:
                slice_of_lemon(img, 1330, 1040, 520, 10 + t * 5)
                h = 860
                p = pic.resize((int(pic.width * h / pic.height), h), Image.LANCZOS)
                shadow_card(img, p, 1000 + (1 - ease(t / .6)) * 60 * (kind == "title"), 110)
            else:
                slice_of_lemon(img, 1560, 620, 420, t * 6)
            lines = wrap(d, sc["text"].replace("*", ""), f, wide)
            y = H / 2 - len(lines) * f.size * 1.1 / 2 - 40
            y = rich(d, left - (1 - a) * 60, y, sc["text"], f, COBALT, LEAF, wide, 1.1)
            if sc.get("sub"):
                y = rich(d, left, y + 22, sc["sub"], small, INK, LEAF, wide, 1.3)
            if sc.get("url"):
                w = d.textlength(sc["url"], font=small)
                d.rounded_rectangle([left, y + 34, left + w + 72, y + 34 + 92], radius=46, fill=COBALT)
                d.text((left + 36, y + 34 + 18), sc["url"], font=small, fill=WHITE)
            d.text((left, 84), "citrello", font=font("Gloock", 400, 60), fill=COBALT)
            yield img
        return
    if sc.get("record") and not recorded(sc, base):
        img = Image.new("RGB", (W, H), WHITE)
        d = ImageDraw.Draw(img)
        d.rectangle([20, 20, W - 21, H - 21], outline=(200, 30, 30), width=8)
        y = rich(d, 140, 300, "Still to record", font("Gloock", 400, 110), (200, 30, 30), LEAF, 1600)
        rich(d, 140, y + 30, sc["record"], font("Figtree", 800, 52), INK, LEAF, 1600, 1.3)
        for _ in range(n):
            yield img
        return
    pic, steps = Pic(sc, base), sorted(sc.get("steps", []), key=lambda s: s["t"])
    bg = background(sc.get("bg", "sky"))
    tall = pic.size[1] > pic.size[0]
    if tall:
        ph, x0, y0 = 980, 1190, 50
        pw = int(ph * pic.size[0] / pic.size[1])
    elif sc.get("text"):
        pw, x0 = 1230, 620
        ph = int(pw * pic.size[1] / pic.size[0])
        y0 = (H - ph) // 2
    else:
        pw = 1700
        ph = int(pw * pic.size[1] / pic.size[0])
        if ph > 960:
            pw, ph = int(960 * pic.size[0] / pic.size[1]), 960
        x0, y0 = (W - pw) // 2, (H - ph) // 2 - (18 if sc.get("label") else 0)
    label = sc.get("label")
    if sc.get("speed", 1) >= 1.5:
        label = (label + " · " if label else "") + "sped up"
    tf = font("Figtree", 800, 46)
    tlines = wrap(ImageDraw.Draw(bg), sc["text"].replace("*", ""), tf, (x0 - 190)) if sc.get("text") else []
    for i in range(n):
        t = i / FPS
        x, y, w, h = camera(pic, steps, t)
        k = pw / w
        fr = pic.next().crop((int(x), int(y), int(x + w), int(y + h))).resize((pw, ph), Image.BICUBIC)
        pt = pointer(pic, steps, t)
        if pt:
            (px, py), press = pt
            cursor(fr, (px - x) * k, (py - y) * k, press)
        img = bg.copy()
        shadow_card(img, fr, x0, y0)
        if tlines:
            boxes(img, tlines, 80, H / 2 - len(tlines) * 85 / 2, 46, WHITE, COBALT, t - .15)
        if label:
            cv.pill(img, label, W / 2 if not tlines else 80 + 200, H - 84, size=34)
        yield img


def caption(img, text, t, dur):
    """The spoken line at the bottom, a piece at a time (for watching without sound)."""
    d = ImageDraw.Draw(img)
    f = font("Figtree", 800, 40)
    lines = wrap(d, text, f, 1300)
    ln = lines[min(len(lines) - 1, int(t / max(dur, .1) * len(lines)))]
    w = d.textlength(ln, font=f)
    d.rounded_rectangle([W / 2 - w / 2 - 30, H - 104, W / 2 + w / 2 + 30, H - 34], radius=16, fill=INK)
    d.text((W / 2 - w / 2, H - 95), ln, font=f, fill=WHITE)


# ---------------------------------------------------------------- the whole video
def load(path):
    plan = json.load(open(path, encoding="utf-8"))
    t = 0.0
    for s in plan["scenes"]:
        if "in" in s:
            s["dur"] = s["out"] - s["in"]
        elif "dur" not in s:  # (2.4 words a second is an easy pace)
            s["dur"] = round(len(s["say"].split()) / 2.4 + .8, 1)
        s["t0"] = t
        t += int(round(s["dur"] * FPS)) / FPS
    return plan, t, os.path.dirname(os.path.abspath(path))


def stamp(t):
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def sound(plan, total, base, tmp):
    """The voice in its places and quiet music under it, as one file; silence when there's neither."""
    P = lambda p: p if os.path.isabs(p) else os.path.join(base, p)  # noqa: E731
    cmd, parts, mix = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"], [], ["[0:a]"]
    if plan.get("voice"):
        cmd += ["-i", P(plan["voice"])]
        said = [s for s in plan["scenes"] if "in" in s]
        if said:
            parts.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5,aresample=48000,asplit={len(said)}" + "".join(f"[v{i}]" for i in range(len(said))))
        for i, s in enumerate(said):
            ms = int(s["t0"] * 1000)
            parts.append(f"[v{i}]atrim={s['in']}:{s['out']},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,adelay={ms}|{ms}[a{i}]")
            mix.append(f"[a{i}]")
    if plan.get("music"):
        k = 2 if plan.get("voice") else 1
        cmd += ["-stream_loop", "-1", "-i", P(plan["music"]["file"])]
        parts.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},volume={plan['music'].get('volume', .08)},"
                     f"afade=t=out:st={max(0, total - 2):.2f}:d=2[m]")
        mix.append("[m]")
    parts.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first[out]")
    out = os.path.join(tmp, "sound.m4a")
    subprocess.run(cmd + ["-filter_complex", ";".join(parts), "-map", "[out]", "-c:a", "aac", "-b:a", "192k", out], check=True)
    return out


def render(path, out=None, preview=False):
    plan, total, base = load(path)
    out = out or os.path.splitext(path)[0] + ".mp4"
    todo = [f"  {stamp(s['t0'])}  {s['record']}" for s in plan["scenes"] if s.get("record") and not recorded(s, base)]
    if todo:
        print("Still to record:\n" + "\n".join(todo))
        if not preview:
            sys.exit("Record these first (or use --preview to see the rest).")
    for s in plan["scenes"]:  # find mistakes in the plan before spending time on it
        if s.get("screen"):
            p = Pic(s, base)
            for st in s.get("steps", []):
                for k in ("zoom", "click", "point"):
                    if st.get(k):
                        p.rect(st[k])
    with tempfile.TemporaryDirectory() as tmp:
        audio = sound(plan, total, base, tmp)
        size = (W // 2, H // 2) if preview else (W, H)
        enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r",
                                str(FPS), "-i", "-", "-i", audio, "-c:v", "libx264", "-preset", "veryfast" if preview else "medium", "-crf",
                                "23" if preview else "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out],
                               stdin=subprocess.PIPE)
        before = None
        for s in plan["scenes"]:
            for i, img in enumerate(scene_frames(s, base)):
                if before is not None and i < 6 and s.get("type") != "chapter":  # a quick dissolve; chapter cards cut in
                    img = Image.blend(before, img, (i + 1) / 7)
                if plan.get("captions") and s.get("say"):
                    caption(img, s["say"], i / FPS, s["dur"])
                enc.stdin.write((img.resize(size, Image.BILINEAR) if preview else img).tobytes())
                last = img
            before = last
        enc.stdin.close()
        if enc.wait():
            sys.exit("ffmpeg couldn't write the video")
    print(f"wrote {out} ({stamp(total)})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--out")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--script", action="store_true")
    ap.add_argument("--chapters", action="store_true")
    ap.add_argument("--thumb")
    a = ap.parse_args()
    plan, total, base = load(a.plan)
    if a.script:
        for s in plan["scenes"]:
            if s.get("say"):
                fast = len(s["say"].split()) / s["dur"] > 2.7
                print(f"{stamp(s['t0'])}  ({s['dur']:.0f} s{', TOO LONG to say in that time' if fast else ''})  {s['say']}")
    elif a.chapters:
        for i, s in enumerate(plan["scenes"]):
            if s.get("chapter") or i == 0:
                print(f"{stamp(s['t0'])} - {s.get('chapter') or 'Introduction'}")
    elif a.thumb:
        first = next(s for s in plan["scenes"] if s.get("type") == "title")
        for img in scene_frames(dict(first, dur=1), base):
            pass
        img.save(a.thumb)
        print("wrote", a.thumb)
    else:
        render(a.plan, a.out, a.preview)


if __name__ == "__main__":
    main()
