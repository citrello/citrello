---
name: citrello-video
description: Make Citrello's videos - wide YouTube tutorials of its features (full tutorial or one feature, in monday.com's style, from ready screenshots and screen recordings), and Armin's short videos for TikTok, Instagram Reels and LinkedIn - hooks, storylines, shot lists, scripts, captions and post copy based on what the most-viewed research/PhD/citation videos do, then cut his talking recording and screen recordings into vertical videos with word-by-word subtitles, a text hook, screen zooms and an end card. Use when Armin asks for a tutorial, a feature walkthrough or demo, a YouTube video, a video idea, a hook, a script or storyline, a video edit, platform versions, a cover, or captions/post text for a video.
---

# Citrello videos

**A tutorial, walkthrough or YouTube video?** Read `references/product.md`, then `references/tutorial.md` and follow it
(`scripts/tutorial.py`, `assets/screens/`, `assets/full-tutorial.json`). The hard rules below hold there too.
**A short vertical video?** Everything below.

Armin (founder, PhD researcher, English is his second language, not a video editor) records himself talking and
records the app's screen. This skill turns an idea into a plan he can record, and his footage into finished videos
and post text. Read `references/product.md` for what Citrello is and does (all features, prices, privacy wording,
links), and `references/patterns.md` before proposing anything: it holds the hook bank, six storyline
templates with timings, platform rules, caption rules, honest CTAs and the avoid list. `references/research.md` has
the evidence and sources behind them.

## What the research says, in five lines
1. Frame one: a specific, relatable pain in about 11 words of on-screen text, no logo, no brand name. Text-led hooks
   travelled far further than spoken-only hooks; POV and story formats beat talking heads.
2. A second or two of plain phone footage (face, or laptop over the shoulder), then a real screen recording that pays
   the hook off by about second 15. Plain beats polished.
3. Claim checking has a natural reveal (the quote agrees with the sentence, or doesn't): show the verdict and the
   quote, zoomed, from a real check. Never stage or exaggerate a result.
4. Views are not sign-ups. Judge each video by 3-second hold, sends/shares and sign-ups the day after (dashboard).
   Post several variants of one idea; repeat what holds as a numbered series.
5. Avoid what made competitors' videos backfire: cheating framing, staged "angry professor" skits, undisclosed ads,
   fake urgency, AI-sounding copy.

## Hard rules (check every plan, script, caption and frame against these)
- Product facts only as listed in product.md and patterns.md ("Product facts"). Every account gets 100 free credits **once, not
  for a limited time**: about 33 papers (3 credits per paper). Never "limited time", "today only", "unlimited".
  If Armin wants a real time-limited offer, it has to be built in the bridge first (`bridge/src/credits.js`), with
  his OK; until then the copy says what is true.
- Privacy wording: "your paper never leaves your computer" is true for the free paper check; "nothing leaves your laptop" is false for claim
  checks (passages go to Claude) - never say it in a claim-check video.
- Every verdict, quote, tally and number on screen comes from a real run, and sped-up parts carry a "sped up" label.
- Never "Refcite". No model names other than the products Claude and ChatGPT. Don't mock real colleagues' papers:
  use Armin's own drafts or clearly marked example sentences.
- Write copy in Armin's voice: short, plain, first person. Small non-native phrasing is fine and human; don't polish
  it into marketing English. No "game-changer", "insane", emoji walls, "In today's fast-paced...".
- Ask before posting or publishing anything anywhere; Armin posts himself.

## Workflow

### 1. Idea and hooks (before he records)
Ask (or infer from his message) the topic, the platform(s) and what he can show on screen. Then give:
- 3-5 hook variants from the hook bank, adapted to the idea, each tagged with its family and best platform, and one
  recommendation. The hook must be something the video then shows.
- The template (A-F in patterns.md) that fits, with the second-by-second plan filled in for this idea.
- A shot list split into **face lines** (what he says to camera, one short sentence each, written so he can read
  it) and **screen actions** (what to click, in order, with what must be visible: the sentence, the verdict, the
  quote). Tell him to record the screen at full size with a large cursor, and to pause a second between sentences
  (it makes clean cuts). Retakes are fine: say the line again, the edit keeps the best one.
- Length target per platform (TikTok 20-45 s, Reels 15-45 s, LinkedIn 30-75 s).
Keep this short and concrete; he records on his phone.

### 2. Getting the footage
**On Armin's own computer** (a local Claude Code session opened on his videos folder, e.g. `Citrello videos/` with
`raw/` for recordings and `finished/` for results): read the recordings from `raw/`, work in a temporary folder, and
save the finished videos, cover and post text in `finished/` with clear names (`2026-12-16 reviewer-catch tiktok.mp4`).
The script is wherever this skill is installed (e.g. `~/.claude/skills/citrello-video/scripts/cv.py`). If ffmpeg or
the Python packages are missing, say what you will install and install them after he agrees (Mac: Homebrew
`brew install ffmpeg`; Windows: `winget install ffmpeg`; then `pip install numpy pillow faster-whisper`).

**In a cloud session:** he uploads files to the draft GitHub release used for video files ("Video files (do not
publish)") or attaches them. Download release assets with
`gh api -H "Accept: application/octet-stream" repos/citrello/citrello/releases/assets/<id> > file`
(list them with `gh api repos/citrello/citrello/releases --jq '.[] | select(.draft) | .assets[] | "\(.id) \(.name)"'`).
Work in the scratchpad, never in the repository.

### 3. Edit with `scripts/cv.py`
Needs ffmpeg, numpy, Pillow and faster-whisper (`pip install faster-whisper` if missing); fonts download on first use.
```bash
S=.claude/skills/citrello-video/scripts/cv.py      # or ~/.claude/skills/citrello-video/scripts/cv.py
python $S transcribe talk.mp4 talk.words.json      # word timings of his talking recording
python $S transcript talk.words.json               # sentences with times, pauses and (fillers): plan the cuts
python $S card end.png --size tiktok --lines "Checks every claim against the full paper|100 free credits, about 33 papers"
# write plan.json (format in the script's docstring), then:
python $S render plan.json --preview               # half size, fast: check timing first
python $S sheet plan-tiktok.mp4 --every 1.5        # look at the contact sheet (Read the .jpg)
python $S render plan.json                         # full: plan-tiktok.mp4 (1080x1920) and plan-li.mp4 (1080x1350)
```
How to build plan.json:
- Segments are pieces of his talking recording (`in`/`out`), in the order of the story, so his voice is continuous.
  Cut retakes (keep the last good take), long pauses and false starts; start the first segment on the first word.
  Re-order lines when the template asks for the result first.
- `show` per segment: `face` for hook and personal lines; `split` (screen on top, face below) while he explains what
  is on screen; `screen` (with `"pip": true` for a face bubble) for the demo; `image` for a still (a verdict card, a
  tally card made with `card`). Change the picture every 2-4 seconds.
- First segment: `"hook"` = the on-screen hook text (wrap the key word in *stars* for lemon). Later: `"text"` for one
  idea per card (max ~2 lines), `"label"` for small pills ("sped up", "the full paper", "Verdict").
- `zoom` on the screen recording: rectangles in the recording's own pixels around what is being clicked or read
  (the sentence, the verdict, the quote), 150-250% magnification. Find coordinates by extracting a frame
  (`ffmpeg -ss T -i screen.mp4 -frames:v 1 f.png`) and reading it.
- `speed` (2-4) for waits, always with `"label": "sped up"`. `fix` corrects caption words (Citrelo -> Citrello,
  clause -> Claude); read the whole transcript for misheard words and names.
- `progress: true` draws a thin lemon progress bar; `end_card` adds the card for `end_seconds`.
- `music` only if he provides it; it is ducked under his voice automatically.
Check before sending: the hook is readable on frame one; subtitles match what he says; nothing important sits under
the right-hand buttons or the bottom fifth (TikTok/Reels); the payoff (verdict + quote) comes before the last 20%;
no black or frozen frames (contact sheet at transitions); the sound is level. Say plainly what you checked and that
he should watch it once on his phone with sound.

### 4. Deliver
- `-tiktok.mp4` is for TikTok and Instagram Reels (upload natively to each; never repost a TikTok with its
  watermark). `-li.mp4` (4:5) is for LinkedIn.
- A cover for each platform: use the zsky-thumbnails skill with a frame from the video and the hook text
  (TikTok profile grid shows a 3:4 centre crop; keep text in the middle).
- Post text per platform, following "On-screen text and caption rules" and the CTA table in patterns.md: two lines
  that work alone, one line of value, the honest offer and CTA, 3-5 specific hashtags (TikTok/IG) or 0-2 (LinkedIn,
  personal profile, link in the first comment). Offer a pinned comment and, for LinkedIn, a matching PDF carousel.
- Send files with SendUserFile; give each file's full path.

### 5. Afterwards
When he tells you when and where he posted, compare sign-ups and activity on the dashboard
(`curl https://mcp.citrello.app/admin/stats`: signups_by_day, active_by_day, features) before and after, and note
which hook he used, so the next video builds on what worked. Suggest the next variant or part 2 of a series.
