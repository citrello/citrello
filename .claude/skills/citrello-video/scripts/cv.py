#!/usr/bin/env python3
"""Citrello short-video editor: a talking recording (the voice and face) plus optional screen recordings and images
-> vertical videos with word-by-word captions, a text hook, zooms on the screen and an end card.

  python cv.py fonts                              # fetch Figtree + Gloock into ~/.cache/citrello-video (once)
  python cv.py transcribe talk.mp4 [words.json]   # word timings (faster-whisper)
  python cv.py transcript words.json [--gap 0.45] # numbered lines with times, pauses and fillers marked: to plan cuts
  python cv.py render plan.json [--formats tiktok,li] [--out DIR] [--preview]
  python cv.py card end.png [--size tiktok|li] [--title "Headline with *lemon* words"] [--lines "a|b|c"]
                    [--url citrello.app] [--foot "Free and open source"] [--kicker "References, the sweet part."]
  python cv.py sheet video.mp4 [sheet.jpg] [--every 3]   # contact sheet to check the result

plan.json (times in seconds; "in"/"out" are on the talking recording, so its voice plays):
{
  "talk": "talk.mp4", "words": "words.json",
  "screens": {"demo": "screen.mp4"}, "music": {"file": "music.mp3", "volume": 0.10},
  "progress": true, "end_card": "end.png", "end_seconds": 3,
  "fix": {"wierd": "weird"},                        # caption corrections (word -> word), whole words
  "segments": [
    {"in": 0.4, "out": 2.6, "show": "face", "hook": "My reviewer: \"This paper doesn't say that.\""},
    {"in": 2.6, "out": 7.9, "show": "split", "screen": "demo", "at": 12.0,
     "zoom": [{"t": 1.0, "rect": [900, 300, 700, 400]}], "label": "Checking the full paper"},
    {"in": 7.9, "out": 12.0, "show": "screen", "screen": "demo", "at": 30.0, "speed": 3, "label": "sped up"},
    {"dur": 2.5, "show": "image", "image": "verdict.png"},          # no voice (music only)
    {"in": 12.0, "out": 15.0, "show": "face", "text": "100 free credits · about 33 papers"}
  ]
}
show: face (the talking video, full frame) | screen (the screen recording, full width, face bubble if "pip": true)
      | split (screen on top, face below) | image (a still: "image": path).
zoom rects are in the screen recording's pixels, "t" from the segment's start; each zoom eases in over 0.4 s and
holds until the next one ({"t": .., "rect": null} zooms back out). "speed" plays the screen faster (the voice never).
"""
import json
import math
import os
import re
import subprocess
import sys
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FPS = 30
COBALT, LEMON, LEAF, INK, WHITE = (29, 63, 143), (246, 214, 70), (62, 123, 79), (16, 24, 48), (255, 255, 255)
FONT_DIR = os.path.expanduser("~/.cache/citrello-video")
FONTS = {"Figtree": "https://fonts.googleapis.com/css2?family=Figtree:wght@600;800;900",
         "Gloock": "https://fonts.googleapis.com/css2?family=Gloock"}

# Frame layouts. Safe zone (TikTok/Reels): keep text inside x 60-900, y 220-1400 on 1080x1920 (the right-hand buttons
# and the bottom fifth are covered by the app). LinkedIn 4:5 has no overlays but is cropped in the feed preview.
FORMATS = {
    "tiktok": dict(W=1080, H=1920, cap_y=1230, cap_w=820, cap_x=480, hook_y=330, hook_w=820, hook_x=480,
                   split=960, label_y=250, pip=(700, 1450, 300)),
    "li": dict(W=1080, H=1350, cap_y=1110, cap_w=900, cap_x=540, hook_y=120, hook_w=900, hook_x=540,
               split=675, label_y=60, pip=(760, 980, 260)),
}
FILLERS = {"um", "uh", "erm", "uhm", "hmm", "mm", "ah"}


# ---------------------------------------------------------------- fonts
def fonts():
    os.makedirs(FONT_DIR, exist_ok=True)
    ua = {"User-Agent": "Mozilla/5.0"}  # without a browser name the CSS lists .ttf files (what PIL reads)
    for fam, url in FONTS.items():
        css = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "curl/8"})).read().decode()
        for weight, src in re.findall(r"font-weight:\s*(\d+);.*?src:\s*url\((\S+?\.ttf)\)", css, re.S):
            path = os.path.join(FONT_DIR, f"{fam}-{weight}.ttf")
            if not os.path.exists(path):
                with open(path, "wb") as f:
                    f.write(urllib.request.urlopen(urllib.request.Request(src, headers=ua)).read())
            print(path)


def font(fam, weight, size):
    path = os.path.join(FONT_DIR, f"{fam}-{weight}.ttf")
    if not os.path.exists(path):
        fonts()
    return ImageFont.truetype(path, size)


# ---------------------------------------------------------------- transcription
def transcribe(src, out=None):
    from faster_whisper import WhisperModel
    out = out or os.path.splitext(src)[0] + ".words.json"
    wav = os.path.splitext(out)[0] + ".16k.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", wav], check=True)
    import wave
    with wave.open(wav) as wf:  # passed as samples: some versions of PyAV can't open files for faster-whisper
        audio = np.frombuffer(wf.readframes(wf.getnframes()), np.int16).astype(np.float32) / 32768
    model = WhisperModel(os.environ.get("CV_WHISPER", "small.en"), compute_type="int8")
    segs, _ = model.transcribe(audio, word_timestamps=True, vad_filter=False, language="en")
    words = [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)} for s in segs for w in s.words]
    json.dump(words, open(out, "w"), indent=0)
    print(f"{len(words)} words -> {out}")
    return out


def transcript(path, gap=0.45):
    """Lines broken at pauses, with times: what Claude reads to plan the cuts (retakes, fillers, long pauses)."""
    words = json.load(open(path))
    line, start, prev = [], None, None
    for w in words:
        if prev is not None and line and (w["s"] - prev > gap or re.search(r"[.?!]$", line[-1])):
            print(f"{start:7.2f}-{prev:7.2f}  {' '.join(line)}")
            if w["s"] - prev > gap:
                print(f"{'':16}[pause {w['s'] - prev:.1f}s]")
            line = []
        if not line:
            start = w["s"]
        tok = w["w"]
        line.append(f"({tok})" if re.sub(r"\W", "", tok.lower()) in FILLERS else tok)
        prev = w["e"]
    if line:
        print(f"{start:7.2f}-{prev:7.2f}  {' '.join(line)}")


# ---------------------------------------------------------------- video in
def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:stream_side_data=rotation", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    st = json.loads(out)["streams"][0]
    w, h = st["width"], st["height"]
    rot = next((abs(int(d.get("rotation", 0))) for d in st.get("side_data_list", []) if "rotation" in d), 0)
    return (h, w) if rot in (90, 270) else (w, h)


def reader(path, start, dur, w, h, speed=1.0, crop=None):
    """Frames (RGB arrays w x h) of a video from `start` for `dur` seconds of output, at FPS."""
    vf = (f"setpts=PTS/{speed}," if speed != 1 else "") + (crop + "," if crop else "") + f"scale={w}:{h},fps={FPS}"
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur * speed + 0.5:.3f}", "-i", path,
           "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)  # (stopping early: "broken pipe")
    n, last = 0, None
    total = int(round(dur * FPS))
    while n < total:
        buf = p.stdout.read(w * h * 3)
        if len(buf) < w * h * 3:
            break
        last = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        n += 1
        yield last
    p.stdout.close()
    p.wait()
    while n < total:  # source ran out: hold the last frame
        n += 1
        yield last if last is not None else np.zeros((h, w, 3), np.uint8)


def cover_crop(sw, sh, w, h, focus_y=0.4):
    """ffmpeg crop expression that fills w x h from a sw x sh source (keeps faces: slightly above centre)."""
    if sw / sh > w / h:
        cw, ch = int(sh * w / h), sh
        return f"crop={cw}:{ch}:{(sw - cw) // 2}:0"
    cw, ch = sw, int(sw * h / w)
    y = int(max(0, min(sh - ch, sh * focus_y - ch / 2)))
    return f"crop={cw}:{ch}:0:{y}"


# ---------------------------------------------------------------- drawing
def ease(x):
    x = max(0.0, min(1.0, x))
    return 0.5 - 0.5 * math.cos(math.pi * x)


def wrap(draw, text, f, maxw):
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def text_block(img, text, cx, y, maxw, size=78, fill=WHITE, stroke=COBALT, accent=None, fam="Figtree", weight=900,
               anchor_top=True, alpha=1.0):
    """Outlined headline text (no box), centred on cx. Words wrapped in *stars* use the accent colour."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(fam, weight, size)
    plain = text.replace("*", "")
    lines = wrap(d, plain, f, maxw)
    marked = set(w.strip(".,!?:;\"'").lower() for w in re.findall(r"\*([^*]+)\*", text) for w in w.split())
    lh = int(size * 1.12)
    y0 = y if anchor_top else y - lh * len(lines)
    sw = max(4, size // 9)
    for i, ln in enumerate(lines):
        x = cx - d.textlength(ln, font=f) / 2
        for word in ln.split(" "):
            col = (accent or LEMON) if word.strip(".,!?:;\"'").lower() in marked else fill
            d.text((x + 4, y0 + i * lh + 6), word, font=f, fill=(0, 0, 0, 90), stroke_width=sw, stroke_fill=(0, 0, 0, 90))
            d.text((x, y0 + i * lh), word, font=f, fill=col, stroke_width=sw, stroke_fill=stroke)
            x += d.textlength(word + " ", font=f)
    if alpha < 1:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    img.alpha_composite(layer)
    return y0 + lh * len(lines)


def pill(img, text, cx, y, size=40, bg=LEMON, fg=INK):
    d = ImageDraw.Draw(img)
    f = font("Figtree", 800, size)
    tw = d.textlength(text, font=f)
    pad = size * 0.6
    d.rounded_rectangle([cx - tw / 2 - pad, y, cx + tw / 2 + pad, y + size * 1.6], radius=size * 0.8, fill=bg)
    d.text((cx - tw / 2, y + size * 0.25), text, font=f, fill=fg)


def caption_chunks(words, maxchars=18, maxwords=4):
    """Group words into short caption lines (2-4 words), never across a pause of 0.6 s."""
    chunks, cur = [], []
    for w in words:
        if cur and (len(" ".join(x["w"] for x in cur + [w])) > maxchars or len(cur) >= maxwords
                    or w["s"] - cur[-1]["e"] > 0.6 or re.search(r"[.?!]$", cur[-1]["w"])):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def draw_caption(img, chunk, t, F, scale=1.0):
    """Word-by-word: the whole chunk in white, the word being said in lemon, slightly bigger."""
    d = ImageDraw.Draw(img)
    size = int(68 * scale)
    f = font("Figtree", 900, size)
    texts = [w["w"] for w in chunk]
    widths = [d.textlength(x, font=f) for x in texts]
    space = d.textlength(" ", font=f)
    total = sum(widths) + space * (len(texts) - 1)
    if total > F["cap_w"]:  # too wide: smaller
        return draw_caption(img, chunk, t, F, scale * F["cap_w"] / total)
    x = F["cap_x"] - total / 2
    sw = max(5, size // 8)
    for w, tx, wd in zip(chunk, texts, widths):
        on = w["s"] <= t < w["e"] + 0.05
        d.text((x, F["cap_y"]), tx, font=f, fill=LEMON if on else WHITE, stroke_width=sw, stroke_fill=INK)
        x += wd + space


# ---------------------------------------------------------------- render
def plan_words(plan):
    words = json.load(open(plan["words"]))
    fix = {k.lower(): v for k, v in (plan.get("fix") or {}).items()}
    out = []
    for w in words:
        if re.sub(r"\W", "", w["w"].lower()) in FILLERS:
            continue
        core = re.sub(r"^\W+|\W+$", "", w["w"])
        if core.lower() in fix:
            w = dict(w, w=w["w"].replace(core, fix[core.lower()]))
        out.append(w)
    return out


def timeline(plan):
    """Segments with output start times; words mapped to output time."""
    t, segs = 0.0, []
    words = plan_words(plan) if plan.get("words") else []
    for s in plan["segments"]:
        dur = s["dur"] if "dur" in s else s["out"] - s["in"]
        seg = dict(s, t0=t, dur=dur)
        if "in" in s:
            seg["words"] = [dict(w, s=w["s"] - s["in"] + t, e=min(w["e"], s["out"]) - s["in"] + t)
                            for w in words if w["s"] >= s["in"] - 0.05 and w["s"] < s["out"] - 0.05]
        segs.append(seg)
        t += dur
    if plan.get("end_card"):
        segs.append({"show": "image", "image": plan["end_card"], "t0": t, "dur": plan.get("end_seconds", 3), "end": True})
        t += plan.get("end_seconds", 3)
    return segs, t


def zoom_rect(seg, lt, sw, sh):
    """The screen-recording rectangle shown at local time lt (eased between zoom keys)."""
    full = (0, 0, sw, sh)
    keys = [(0.0, full)] + [(z["t"], tuple(z["rect"]) if z.get("rect") else full) for z in seg.get("zoom", [])]
    cur = full
    for i, (kt, rect) in enumerate(keys):
        if lt >= kt:
            prev = keys[i - 1][1] if i else full
            a = ease((lt - kt) / 0.4)
            cur = tuple(p + (r - p) * a for p, r in zip(prev, rect))
    return cur


def fit_rect(rect, aspect, sw, sh):
    """Grow rect to the panel's aspect ratio (centred), kept inside the source."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    w, h = min(w, sw), min(h, sh)
    x, y = min(max(0, cx - w / 2), sw - w), min(max(0, cy - h / 2), sh - h)
    return x, y, w, h


def screen_panel(frame, seg, lt, pw, ph):
    sh, sw = frame.shape[:2]
    x, y, w, h = fit_rect(zoom_rect(seg, lt, sw, sh), pw / ph, sw, sh)
    im = Image.fromarray(frame).crop((int(x), int(y), int(x + w), int(y + h)))
    return im.resize((pw, ph), Image.LANCZOS)


def render(plan_path, formats=("tiktok", "li"), out_dir=None, preview=False):
    plan = json.load(open(plan_path))
    base = os.path.dirname(os.path.abspath(plan_path))
    P = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    for k in ("talk", "words", "end_card"):
        if plan.get(k):
            plan[k] = P(plan[k])
    screens = {k: P(v) for k, v in (plan.get("screens") or {}).items()}
    for s in plan["segments"]:
        if s.get("image"):
            s["image"] = P(s["image"])
    segs, total = timeline(plan)
    out_dir = out_dir or base
    talk_wh = probe(plan["talk"])
    audio = os.path.join(out_dir, "_voice.m4a")
    build_audio(plan, segs, total, audio, P)
    outs = []
    for fmt in formats:
        F = FORMATS[fmt]
        W, H = F["W"], F["H"]
        if preview:
            W, H = W // 2, H // 2
        out = os.path.join(out_dir, f"{os.path.splitext(os.path.basename(plan_path))[0]}-{fmt}.mp4")
        enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                                "-r", str(FPS), "-i", "-", "-i", audio, "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
                                "-preset", "veryfast" if preview else "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out],
                               stdin=subprocess.PIPE)
        sc = 0.5 if preview else 1.0
        Fs = {k: (int(v * sc) if isinstance(v, (int, float)) else tuple(int(x * sc) for x in v)) for k, v in F.items()}
        for seg in segs:
            for frame in seg_frames(seg, Fs, W, H, talk_wh, plan, screens, total, sc):
                enc.stdin.write(frame.tobytes())
        enc.stdin.close()
        enc.wait()
        print("wrote", out)
        outs.append(out)
    return outs


def seg_frames(seg, F, W, H, talk_wh, plan, screens, total, sc):
    n = int(round(seg["dur"] * FPS))
    show = seg.get("show", "face")
    tw, th = talk_wh
    face_h = H if show == "face" else H - F["split"]
    face = None
    if "in" in seg and show in ("face", "split") or seg.get("pip"):
        if show == "split":
            fw, fh = W, H - F["split"]
        elif seg.get("pip"):
            fw = fh = F["pip"][2]
        else:
            fw, fh = W, H
        face = reader(plan["talk"], seg["in"], seg["dur"], fw, fh, crop=cover_crop(tw, th, fw, fh))
    screen, sw_sh = None, None
    if seg.get("screen"):
        sp = screens[seg["screen"]]
        sw_, sh_ = probe(sp)
        scale = min(1.0, 1920 / sw_)
        sw_sh = (int(sw_ * scale) // 2 * 2, int(sh_ * scale) // 2 * 2)
        screen = reader(sp, seg.get("at", 0), seg["dur"], *sw_sh, speed=seg.get("speed", 1))
        # zoom rects are in the source's pixels: scale them like the frames
        seg = dict(seg, zoom=[dict(z, rect=[v * scale for v in z["rect"]] if z.get("rect") else None)
                              for z in seg.get("zoom", [])])
    still = None
    if show == "image":
        still = Image.open(seg["image"]).convert("RGB")
        still = still.resize((W, int(still.height * W / still.width)), Image.LANCZOS)
    chunks = caption_chunks(seg.get("words", []))
    for i in range(n):
        lt = i / FPS
        t = seg["t0"] + lt
        img = Image.new("RGBA", (W, H), INK + (255,))
        if show == "face":
            img.paste(Image.fromarray(next(face)), (0, 0))
        elif show == "split":
            img.paste(screen_panel(next(screen), seg, lt, W, F["split"]), (0, 0))
            img.paste(Image.fromarray(next(face)), (0, F["split"]))
            ImageDraw.Draw(img).rectangle([0, F["split"] - 3, W, F["split"] + 3], fill=LEMON)
        elif show == "screen":
            fr = next(screen)
            sh_, sw_ = fr.shape[:2]  # full width at the recording's own shape (at most 16:10), a little high
            ph = min(int(W * sh_ / sw_), int(W * 10 / 16))
            bg = Image.fromarray(fr).resize((W // 8, H // 8)).filter(ImageFilter.GaussianBlur(3)).resize((W, H))
            img.paste(bg, (0, 0))
            img.alpha_composite(Image.new("RGBA", (W, H), INK + (150,)))
            py = int(H * 0.42 - ph / 2)
            img.paste(screen_panel(fr, seg, lt, W, ph), (0, py))
            if face is not None:
                x, y, d_ = F["pip"]
                circ = Image.new("L", (d_, d_), 0)
                ImageDraw.Draw(circ).ellipse([0, 0, d_, d_], fill=255)
                ImageDraw.Draw(img).ellipse([x - 6, y - 6, x + d_ + 6, y + d_ + 6], fill=LEMON)
                img.paste(Image.fromarray(next(face)), (x, y), circ)
        elif show == "image":
            k = 1 + 0.04 * lt / max(seg["dur"], 0.1)  # slow push-in
            im = still.resize((int(W * k), int(still.height * k)), Image.LANCZOS)
            img.paste(im, (int((W - im.width) / 2), int((H - im.height) / 2)))
        if seg.get("hook"):
            a = min(1.0, lt / 0.15)  # on from the first frame (a short fade so it doesn't flash)
            text_block(img, seg["hook"], F["hook_x"], F["hook_y"], F["hook_w"], size=int(84 * sc), alpha=a)
        if seg.get("text"):
            text_block(img, seg["text"], F["hook_x"], F["hook_y"], F["hook_w"], size=int(70 * sc), stroke=INK,
                       alpha=min(1.0, lt / 0.2))
        if seg.get("label"):
            pill(img, seg["label"], F["hook_x"], F["label_y"], size=int(38 * sc))
        for ch in chunks:
            if ch[0]["s"] - 0.05 <= t < ch[-1]["e"] + 0.15:
                draw_caption(img, ch, t, F, sc)
                break
        if plan.get("progress") and not seg.get("end"):
            ImageDraw.Draw(img).rectangle([0, 0, int(W * t / total), int(10 * sc)], fill=LEMON)
        yield np.asarray(img.convert("RGB"))
    for g in (face, screen):
        if g is not None:
            g.close()


def build_audio(plan, segs, total, out, P):
    """The voice of each talking segment in order (silence for the others), levelled; music underneath, ducked."""
    parts, filt, i = [], [], 0
    for s in segs:
        if "in" in s:
            filt.append(f"[0:a]atrim={s['in']:.3f}:{s['out']:.3f},asetpts=PTS-STARTPTS,"
                        f"afade=t=in:d=0.02,afade=t=out:st={max(0, s['dur'] - 0.03):.3f}:d=0.03[a{i}]")
        else:
            filt.append(f"anullsrc=r=48000:cl=mono,atrim=0:{s['dur']:.3f}[a{i}]")
        parts.append(f"[a{i}]")
        i += 1
    filt.append("".join(parts) + f"concat=n={len(parts)}:v=0:a=1,aresample=48000,loudnorm=I=-15:TP=-1.5[v]")
    inputs = ["-i", plan["talk"]]
    mix = "[v]"
    if plan.get("music"):
        m = plan["music"]
        inputs += ["-stream_loop", "-1", "-i", P(m["file"])]
        filt.append(f"[1:a]volume={m.get('volume', 0.1)},atrim=0:{total:.3f},afade=t=out:st={max(0, total - 2):.3f}:d=2[m]")
        filt.append("[m][v]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[md]")
        filt.append("[v][md]amix=inputs=2:duration=first:normalize=0[mix]")
        mix = "[mix]"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filt), "-map", mix,
                    "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", out], check=True)


# ---------------------------------------------------------------- cards
def card(out, title="Every paper you cited, *read and checked.*", lines=(), url="citrello.app",
         foot="Free and open source", fmt="tiktok", kicker=None):
    """A brand card (end card, or a title/verdict card): cobalt, the Gloock wordmark, a headline (*lemon* words),
    up to four bullet lines, the address."""
    F = FORMATS[fmt]
    W, H = F["W"], F["H"]
    img = Image.new("RGBA", (W, H), COBALT + (255,))
    d = ImageDraw.Draw(img)
    x = 90
    y = int(H * (0.27 if fmt == "tiktok" else 0.16))
    d.text((x, y), "citrello", font=font("Gloock", 400, 120), fill=WHITE)
    y += 150
    d.text((x, y), kicker or "References, the sweet part.", font=font("Figtree", 600, 40), fill=(220, 228, 245))
    y += 120
    hf = font("Gloock", 400, 76)
    marked = set(w.strip(".,!?:;").lower() for m in re.findall(r"\*([^*]+)\*", title) for w in m.split())
    for ln in wrap(d, title.replace("*", ""), hf, W - 2 * x):
        xx = x
        for word in ln.split(" "):
            d.text((xx, y), word, font=hf, fill=LEMON if word.strip(".,!?:;").lower() in marked else WHITE)
            xx += d.textlength(word + " ", font=hf)
        y += 88
    y += 50
    bf = font("Figtree", 600, 42)
    for ln in list(lines)[:4]:
        d.ellipse([x, y + 12, x + 26, y + 38], fill=LEMON)
        d.text((x + 50, y), ln, font=bf, fill=WHITE)
        y += 74
    y += 70
    d.text((x, y), url, font=font("Figtree", 800, 62), fill=LEMON)
    d.text((x, y + 84), foot, font=font("Figtree", 600, 38), fill=(220, 228, 245))
    img.convert("RGB").save(out)
    print("wrote", out)


# ---------------------------------------------------------------- checking
def sheet(video, out=None, every=3.0):
    out = out or os.path.splitext(video)[0] + "-sheet.jpg"
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                               capture_output=True, text=True).stdout)
    times = list(np.arange(0.2, dur, every))
    w, h = probe(video)
    tw = 270
    th = int(h * tw / w)
    cols = 6
    rows = math.ceil(len(times) / cols)
    sheet_im = Image.new("RGB", (cols * tw, rows * (th + 30)), WHITE)
    d = ImageDraw.Draw(sheet_im)
    for k, t in enumerate(times):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
                              "-vf", f"scale={tw}:{th}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        if len(raw) == tw * th * 3:
            sheet_im.paste(Image.frombytes("RGB", (tw, th), raw), ((k % cols) * tw, (k // cols) * (th + 30)))
        d.text(((k % cols) * tw + 6, (k // cols) * (th + 30) + th + 6), f"{t:.1f}s", fill=INK)
    sheet_im.save(out, quality=88)
    print("wrote", out)


def main(argv):
    if not argv:
        print(__doc__)
        return
    cmd, args = argv[0], argv[1:]
    opt = lambda name, default=None: (args[args.index(name) + 1] if name in args else default)
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or not args[i - 1].startswith("--"))]
    if cmd == "fonts":
        fonts()
    elif cmd == "transcribe":
        transcribe(pos[0], pos[1] if len(pos) > 1 else None)
    elif cmd == "transcript":
        transcript(pos[0], float(opt("--gap", 0.45)))
    elif cmd == "render":
        render(pos[0], opt("--formats", "tiktok,li").split(","), opt("--out"), "--preview" in args)
    elif cmd == "card":
        card(pos[0], opt("--title", "Every paper you cited, *read and checked.*"),
             [x for x in opt("--lines", "").split("|") if x], opt("--url", "citrello.app"),
             opt("--foot", "Free and open source"), opt("--size", "tiktok"), opt("--kicker"))
    elif cmd == "sheet":
        sheet(pos[0], pos[1] if len(pos) > 1 else None, float(opt("--every", 3)))
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
