# Nano Banana re-renders: Card file (contacts CRM) screens

Made 2026-12-14 on the mini. All data in the screenshots is fictional sample data; no names were added.

## Route

Same as `records-room/nano-banana/out/README.md`: Antigravity's own CLI, headless,
`~/.local/bin/agy --model gemini-4-neon-medium --mode accept-edits --sandbox -p "<prompt>"`
(note: `-p` must come last, or agy takes the next flag as the prompt). The agent passed the screenshot
to Antigravity's built-in image tool (Nano Banana). No Gemini API, no API key read.

- 6 runs in parallel, 2 takes per screen. Each prompt = the screen's prompt from `../PROMPTS.md` +
  the shared style line + "keep the layout and every word of text".
- Antigravity saved JPGs in `~/.gemini/antigravity-cli/brain/<conversation>/`; `sips` converted them to PNG here.
- Sizes: 01/02 are **1344×756 (16:9)**, 16:10 isn't offered. 03 is **756×1344 (9:16)**, 9:19.5 isn't offered.
- Images are gitignored (`../.gitignore`); only this README and PROMPTS.md are tracked.

## Text check (I looked at each output beside its reference at full 1344 px; no zoomed crops)

| Screen | Take | File | Text survived? | Notes |
|---|---|---|---|---|
| 01 Desk | 1 | 01-desk-nb.png | Yes, every line I read matches | Brass rail + manila tags with grommets, walnut tray with brass search plate, card on leather blotter, stamp. The green lamp is **in** frame top right (the prompt said just out of frame). |
| 01 Desk | 2 | 01-desk-nb-2.png | Yes | Same treatment, quieter. A green lamp edge shows in the top-left corner. Tag bullets kept. **Calmer of the pair.** |
| 02 Card | 1 | 02-card-nb.png | Yes, all labels, fields and buttons | Next step is a manila tag on a brass clip; tray is leather. Lamp edge top left. |
| 02 Card | 2 | 02-card-nb-2.png | Yes | Names and inputs switch to a typewriter face; reads well but changes the type system. Stitched-leather tray. |
| 03 Phone | 1 | 03-phone-nb.png | Yes | Next-step tags became ruled index cards (not manila). Brass-framed drawer for the filters. |
| 03 Phone | 2 | 03-phone-nb-2.png | Yes | Gold headline; filter pills get small radio dots; search box in a monospace face. Index cards again, not tags. |

Rule of thumb from both packs: headings, labels and body text come through; watch dense small type.
These six had no garbles I could see at this size. Use as mood/texture reference only, never as a source for any data.
