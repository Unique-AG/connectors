# Storyboard format

`build_video.py` reads one JSON file. `example-storyboard.json` is a full example.

```json
{
  "badges": {
    "before": { "text": "BEFORE · main", "colour": "red" },
    "after": { "text": "AFTER · fix abc1234", "colour": "green" }
  },
  "scenes": [ ... ]
}
```

Scenes play in order. The last scene must be a `words` scene: the builder adds a line to it saying that the screenshots are unedited and that zoom, boxes, captions and, with a voice, narration were added. The storyboard cannot turn this off. Every scene has an `id`, which must be unique and is also used as a file name. It also has a `type`, and an optional `say` and `seconds`.

## `shot`: a screenshot

| Field | Meaning |
|-------|---------|
| `image` | a file name in the captures directory |
| `badge` | a key of `badges`: which side this screenshot shows |
| `title` | the caption's first line. One sentence: what this stop proves. |
| `detail` | the caption's second line, in monospace: the line number and the values seen |
| `focus` | `[x, y, scale]`. After 0.9 s the camera zooms to `scale` around (x, y). Use 1.4 to 1.6 so code is readable. Leave it out to stay at full frame. |
| `boxes` | `[[x, y, w, h, colour, at], ...]`. A box appears around the value at `at` seconds. |

`focus` and `boxes` use pixels of the screenshot itself, whatever its size; the script scales them to 1920×1080. To measure them, open the PNG and read the coordinates of the value. Leave about 2 seconds between boxes so the narration can catch up.

## `words`: a text slide

Use it for the intro, the switch between sides, and the outro.

| Field | Meaning |
|-------|---------|
| `lines` | `[{ "text": ..., "size": 64 }, ...]`. The first line shows from frame 0; the others fade in. |
| `tag` | a small monospace line under the text: the test name, the capture date, the PR |
| `times` | `times[i]` is the second at which line `i` appears, counting from 0. `times[0]` is ignored, because line 0 shows from frame 0; put `0` there. The entry after the last line, `times[len(lines)]`, is when the tag appears. Leave it out and the tag follows 0.9 s after the last line. Line up each entry with the moment the narration says that line. |

## Text markup

`title`, `detail`, `lines[].text` and `tag` are escaped. `[red]...[/]`, `[green]...[/]`, `[amber]...[/]` and `[blue]...[/]` colour a span. Use red for the bug, green for the fix and amber for the neutral facts.

## Narration and timing

`say` is the narration for the scene. A scene lasts at least `seconds` (default 6). It also lasts until 1.5 s after its last box, line or tag appears. With narration, it lasts until the narration ends, plus 1.5 s. Write numbers the way they are spoken ("two hundred", "U N thirty-two one eighteen"). Say only what the screenshot shows.

Narration is cached in `<project>/assets/vo/` per scene and voice. Editing one scene's text renders only that scene again. Pass `--silent` for a video without voice.
