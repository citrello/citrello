# Tutorials for YouTube (wide, 1920x1080), in the way monday.com does them

## What monday.com's channel does
Looked at on 23 December 2026: titles, lengths, views, chapters, descriptions and four still frames each of about 18 videos.
**Not watched or listened to** (YouTube blocked playback), so nothing here is about their music, voice or exact cuts.
- **One feature per video**, 1:34 to 4:11, mostly 2:15 to 3:30. "How to get started" is 3:30; the one long overview, "Everything you
  can do with monday.com", is 6:02 and has 1.16 million views.
- **Shape:** 8 to 18 seconds on what you will be able to do, then 4 to 10 parts of 10 to 60 seconds, each named by the task ("Add a
  milestone", not "Milestones overview"), then a few seconds of goodbye. The parts are chapters in the description.
- **Look:** the first frame is the thumbnail (2 to 4 big words at the left, the product at the right on a soft colour). Full-screen
  colour cards with one word between parts. Text in stacked boxes, one phrase per line. Very large zooms on one
  part of the screen, on a coloured background; almost never the whole screen. A large cursor.
- **Ads** (13 to 50 seconds) are different: a person talking in a real room, the promise as text in the first frame, one typed prompt,
  the result, the logo. For those use patterns.md and cv.py.

Take the structure and pace, never their name, colours, shapes or characters. Citrello's: cobalt, lemon and leaf,
Gloock and Figtree, the lemon slice. `scripts/tutorial.py` does all of this.

## The rules for a Citrello tutorial
1. First sentence: what they can do at the end. No greeting, no history of the company.
2. One idea per scene, 4 to 9 seconds. Say the click while the cursor does it, and zoom before the click.
3. Use the button's exact words on screen in the voice line.
4. Short sentences Armin can say in one breath. About 2.4 words a second.
5. A chapter card between parts, 1.4 seconds, one or two words.
6. Something real in the first 15 seconds: a found mistake is better than an empty Home.
7. End with one thing to do: "Try it on your own paper." Add "ask me anything in the comments".

## The videos to make
1. **Everything you can do with Citrello** (about 4 minutes): ready in `assets/full-tutorial.json`; five recordings are missing.
2. Then one feature each, 2 to 3 minutes. Copy the scenes of that part from the full plan and add detail:
   Get started | Bring your Zotero library in | Check a paper before you submit | Check that your sources say what you wrote |
   Citrello in Word | Fix the references in a Word document | Review a paper in Word | Cite with Claude or ChatGPT | Overleaf with Citrello | Your research map |
   "The add-in store is blocked" (60 seconds).
   Title on YouTube: "Check your references | Citrello tutorials".

## How to make one
```bash
S=.claude/skills/citrello-video                       # or ~/.claude/skills/citrello-video
python $S/scripts/tutorial.py plan.json --preview     # half size: check timing (about twice the video's length)
python $S/scripts/cv.py sheet plan.mp4 sheet.jpg --every 5   # then look at it
python $S/scripts/tutorial.py plan.json --script      # the voice lines, for Armin to read out
python $S/scripts/tutorial.py plan.json --chapters    # for the YouTube description
python $S/scripts/tutorial.py plan.json --thumb thumb.png
python $S/scripts/tutorial.py plan.json --out final.mp4
```
The plan's format is at the top of tutorial.py. Render only the scenes you changed while working: copy them to a small plan.
1. Copy `assets/full-tutorial.json` or write a plan from `assets/screens/screens.json` (each picture, what it shows, its named spots).
2. Preview with captions, look at the contact sheet, fix, show Armin the preview and the script.
3. Armin records the missing screens (below) and his voice: one take, quiet room, a second between lines. Then
   `cv.py transcribe`, and give each scene its "in" and "out".
4. Full render, chapters, thumbnail, description. Armin uploads it himself.

## What Armin records himself, and how
Claude's answers must be real, so they are never made from pictures (those pictures are stamped LAYOUT ONLY and refused).
Save as `raw/<name>.mp4` next to the plan. Browser at 100-125% zoom, full screen, other tabs and bookmarks hidden,
notifications off, slow mouse, a second of stillness before and after each click.
- `extension.mp4`: a paper he can open, the Citrello button, Add to Citrello, "text saved".
- `claim-check.mp4`: Check on one claim, the steps, the verdict, More details with the quote.
- `find-another.mp4`: an unsupported claim, Find another reference, Use this instead.
- `word-add.mp4`: Home > Add-ins > More Add-ins, search Citrello, Add, the panel opens.
- `ai-writing.mp4`: Claude or ChatGPT asked to write a paragraph citing his library, and the answer.
Waiting is sped up with "speed", which puts "sped up" on screen by itself.

## Fresh pictures
Pictures taken on 23 December 2026 are in `assets/screens/`. When the app has changed, take them again (needs the
repository and its local servers, see the top of the script): `python scripts/capture.py site app claims word`.
Look at every new picture before using it.
