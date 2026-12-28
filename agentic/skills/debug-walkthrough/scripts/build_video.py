#!/usr/bin/env python3
"""Writes a HyperFrames project from a storyboard and unaltered debugger screenshots.
Format and options: references/storyboard.md. Narration runs locally through macOS `say`."""

import argparse
import hashlib
import html
import json
import math
import pathlib
import shutil
import struct
import subprocess
from datetime import UTC, datetime

W, H = 1920, 1080
CAPTION_TOP = 930
VO_LEAD = 0.5
VO_TAIL = 1.0
LAST_EVENT_HOLD = 1.5
ZOOM_END = 2.0
DISCLOSURE = "Debugger screenshots are unedited · zoom, boxes{} and captions were added"
GSAP = (
    '<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js" '
    'integrity="sha384-XmJ9SoHtVOHoQUcKvFAzVXwdkKo1Ie3bhmSoIAkcdsHGaIrVJIkmozyq0FJeb/Ly" '
    'crossorigin="anonymous"></script>'
)
COLOURS = {"red": "#FF5D5D", "green": "#3FB950", "amber": "#E3B341", "blue": "#58A6FF"}

BASE_CSS = """
#root { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; overflow: hidden; background: #0D1117;
  font-family: Inter, sans-serif; color: #E6EDF3; }
.cam { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; transform-origin: 0 0; }
.cam img { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; }
.box { position: absolute; border-radius: 8px; opacity: 0; }
.badge { position: absolute; left: 40px; top: 40px; padding: 10px 20px; border-radius: 10px;
  font-family: 'JetBrains Mono', monospace; font-size: 28px; font-weight: 700; color: #0D1117; }
.cap { position: absolute; left: 0; top: 930px; width: 1920px; height: 150px; padding: 28px 60px;
  background: rgba(13,17,23,0.92); border-top: 1px solid #30363D; display: flex; flex-direction: column;
  justify-content: center; gap: 8px; }
.cap .t1 { font-size: 40px; font-weight: 700; letter-spacing: -0.02em; }
.cap .t2 { font-family: 'JetBrains Mono', monospace; font-size: 28px; color: #9BA1A6; }
.red { color: #FF5D5D; } .green { color: #3FB950; } .amber { color: #E3B341; } .blue { color: #58A6FF; }
.line { position: absolute; left: 160px; font-weight: 700; letter-spacing: -0.025em; white-space: nowrap; }
.note { position: absolute; left: 160px; top: 1000px; font-size: 26px; color: #9BA1A6; }
.tag { position: absolute; left: 160px; font-family: 'JetBrains Mono', monospace; font-size: 30px; color: #9BA1A6; }
"""


def png_size(path: pathlib.Path) -> tuple[int, int]:
    with path.open("rb") as f:
        header = f.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    return struct.unpack(">II", header[16:24])


def colour(name: str) -> str:
    return COLOURS.get(name, name)


def rich(text: str) -> str:
    """Escapes text, then turns [red]...[/] style markers into coloured spans."""
    out = html.escape(text)
    for name in COLOURS:
        out = out.replace(f"[{name}]", f"<span class='{name}'>")
    return out.replace("[/]", "</span>")


def wrap(sid: str, body: str, script: str) -> str:
    return f"""<template>
  <style>
{BASE_CSS}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="{W}" data-height="{H}">
{body}
  </div>
  <script>
    (() => {{
      const tl = gsap.timeline({{ paused: true }});
{script}
      window.__timelines["{sid}"] = tl;
    }})();
  </script>
</template>
"""


def fade_out(sid: str, dur: float) -> str:
    return (
        f"      tl.fromTo('#{sid}-stage', {{ opacity: 1, filter: 'blur(0px)' }}, {{ opacity: 0, filter: 'blur(8px)', "
        f"duration: 0.22, ease: 'power3.in', immediateRender: false }}, {dur - 0.3});"
    )


def camera(cx: float, cy: float, s: float) -> tuple[int, int]:
    x = min(0, max(W - W * s, W / 2 - s * cx))
    y = min(0, max(H - H * s, (CAPTION_TOP / 2) - s * cy))
    return round(x), round(y)


def shot(scene: dict, badges: dict, captures: pathlib.Path, dur: float) -> str:
    sid = scene["id"]
    img_w, img_h = png_size(captures / scene["image"])
    sx, sy = W / img_w, H / img_h
    boxes = [
        (x * sx, y * sy, w * sx, h * sy, colour(c), at)
        for x, y, w, h, c, at in scene.get("boxes", [])
    ]
    box_html = "\n".join(
        f'        <div class="box" id="{sid}-b{i}" style="left:{bx - 6:.0f}px;top:{by - 5:.0f}px;'
        f'width:{bw + 12:.0f}px;height:{bh + 10:.0f}px;border:4px solid {c};"></div>'
        for i, (bx, by, bw, bh, c, _) in enumerate(boxes)
    )
    box_tweens = "\n".join(
        f"      tl.fromTo('#{sid}-b{i}', {{ opacity: 0 }}, {{ opacity: 1, duration: 0.25, ease: 'power2.out' }}, {at});"
        for i, (*_, at) in enumerate(boxes)
    )
    badge = badges[scene["badge"]]
    focus = scene.get("focus")
    zoom = ""
    if focus:
        x, y = camera(focus[0] * sx, focus[1] * sy, focus[2])
        zoom = (
            f"      tl.fromTo('#{sid}-cam', {{ x: 0, y: 0, scale: 1 }}, "
            f"{{ x: {x}, y: {y}, scale: {focus[2]}, duration: 1.1, ease: 'power2.inOut' }}, 0.9);"
        )
    body = f"""    <div id="{sid}-stage">
      <div class="cam" id="{sid}-cam" data-hold>
        <img id="{sid}-img" src="assets/captures/{scene["image"]}" alt="debugger screenshot" />
{box_html}
      </div>
      <div class="badge" id="{sid}-badge" style="background:{colour(badge["colour"])}">{html.escape(badge["text"])}</div>
      <div class="cap" id="{sid}-cap"><div class="t1">{rich(scene["title"])}</div><div class="t2">{rich(scene.get("detail", ""))}</div></div>
    </div>"""
    script = f"""      tl.fromTo('#{sid}-stage', {{ opacity: 0, filter: 'blur(8px)' }}, {{ opacity: 1, filter: 'blur(0px)', duration: 0.3, ease: 'power3.out' }}, 0);
{zoom}
      tl.fromTo('#{sid}-cap', {{ opacity: 0, y: 20 }}, {{ opacity: 1, y: 0, duration: 0.45, ease: 'expo.out' }}, 0.4);
{box_tweens}
{fade_out(sid, dur)}"""
    return wrap(sid, body, script)


def word_times(scene: dict) -> list[float]:
    """Entry i is when line i appears (entry 0 is unused: line 0 shows from frame 0); the last is the tag."""
    count = len(scene["lines"])
    times = scene.get("times") or [0.3 + i * 0.9 for i in range(count + 1)]
    return times if len(times) > count else [*times, times[-1] + 0.9]


def last_event(scene: dict) -> float:
    if scene["type"] == "words":
        return word_times(scene)[len(scene["lines"])]
    box_times = [box[5] for box in scene.get("boxes", [])]
    return max([ZOOM_END if scene.get("focus") else 0.5, *box_times])


def words(scene: dict, dur: float, disclosure: str | None) -> str:
    sid = scene["id"]
    lines = scene["lines"]
    times = word_times(scene)
    rows, tweens, top = [], [], 300
    for i, line in enumerate(lines):
        size = line.get("size", 64 if i == 0 else 48)
        rows.append(
            f'      <div class="line" id="{sid}-l{i}" style="top:{top}px;font-size:{size}px">{rich(line["text"])}</div>'
        )
        if i > 0:
            tweens.append(
                f"      tl.fromTo('#{sid}-l{i}', {{ opacity: 0, filter: 'blur(8px)' }}, "
                f"{{ opacity: 1, filter: 'blur(0px)', duration: 0.2, ease: 'power3.out' }}, {times[i]});"
            )
        top += round(size * 1.8)
    tag_at = times[len(lines)]
    note = (
        f'\n      <div class="note" id="{sid}-note">{html.escape(disclosure)}</div>'
        if disclosure
        else ""
    )
    body = f"""    <div id="{sid}-stage" data-hold>
{chr(10).join(rows)}
      <div class="tag" id="{sid}-tag" style="top:{top + 60}px">{rich(scene.get("tag", ""))}</div>{note}
    </div>"""
    script = (
        "\n".join(tweens)
        + f"""
      tl.fromTo('#{sid}-tag', {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, {tag_at});
{fade_out(sid, dur)}"""
    )
    return wrap(sid, body, script)


def narrate(scenes: list[dict], out: pathlib.Path, voice: str) -> dict[str, float]:
    """Renders each scene's `say` text to a 48 kHz WAV and returns its length in seconds."""
    out.mkdir(parents=True, exist_ok=True)
    cache_file = out / "cache.json"
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    lengths = {}
    for scene in scenes:
        text = scene.get("say")
        if not text:
            continue
        key = hashlib.sha256(f"{voice}\n{text}".encode()).hexdigest()
        wav = out / f"{scene['id']}.wav"
        if cache.get(scene["id"], {}).get("key") != key or not wav.exists():
            aiff = out / f"{scene['id']}.aiff"
            subprocess.run(
                ["say", "-v", voice, "-r", "172", "-o", str(aiff), text], check=True
            )
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", "LEI16@48000", str(aiff), str(wav)],
                check=True,
            )
            aiff.unlink()
            info = subprocess.run(
                ["afinfo", str(wav)], check=True, capture_output=True, text=True
            ).stdout
            seconds = float(
                next(line for line in info.splitlines() if "estimated duration" in line)
                .split(":")[1]
                .split()[0]
            )
            cache[scene["id"]] = {"key": key, "seconds": seconds}
        lengths[scene["id"]] = cache[scene["id"]]["seconds"]
    cache_file.write_text(json.dumps(cache, indent=1))
    return lengths


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("storyboard", type=pathlib.Path)
    parser.add_argument("captures", type=pathlib.Path)
    parser.add_argument("project", type=pathlib.Path)
    parser.add_argument("--voice", default="Samantha")
    parser.add_argument("--silent", action="store_true")
    args = parser.parse_args()

    board = json.loads(args.storyboard.read_text())
    scenes = board["scenes"]
    project = args.project
    for sub in ("compositions", "assets/captures", "assets/vo"):
        (project / sub).mkdir(parents=True, exist_ok=True)
    for scene in scenes:
        if scene["type"] == "shot":
            shutil.copy(
                args.captures / scene["image"],
                project / "assets" / "captures" / scene["image"],
            )

    assert scenes[-1]["type"] == "words", (
        "the last scene must be a words scene: it carries the disclosure"
    )
    lengths = (
        {} if args.silent else narrate(scenes, project / "assets" / "vo", args.voice)
    )
    disclosure = DISCLOSURE.format(", narration (macOS say)" if lengths else "")
    start = 0.0
    hosts, snapshot_at = [], []
    for scene in scenes:
        sid = scene["id"]
        dur = max(
            scene.get("seconds", 6), math.ceil(last_event(scene) + LAST_EVENT_HOLD)
        )
        if sid in lengths:
            dur = max(dur, math.ceil(lengths[sid] + VO_LEAD + VO_TAIL))
        content = (
            shot(scene, board["badges"], args.captures, dur)
            if scene["type"] == "shot"
            else words(scene, dur, disclosure if scene is scenes[-1] else None)
        )
        (project / "compositions" / f"{sid}.html").write_text(content)
        hosts.append(
            f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" '
            f'data-start="{start}" data-duration="{dur}" data-track-index="1" data-track-kind="graphics" '
            f'data-width="{W}" data-height="{H}"></div>'
        )
        if sid in lengths:
            hosts.append(
                f'      <audio id="vo-{sid}" class="clip" src="assets/vo/{sid}.wav" data-start="{start + VO_LEAD}" '
                f'data-duration="{lengths[sid]:.2f}" data-track-index="2" data-volume="1"></audio>'
            )
        snapshot_at.append(round(start + min(dur - 0.5, 3.5), 1))
        start += dur

    name = project.name
    (project / "hyperframes.json").write_text(
        json.dumps(
            {
                "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                "paths": {
                    "blocks": "compositions",
                    "components": "compositions/components",
                    "assets": "assets",
                },
                "media": {"autoProxy": True},
            },
            indent=2,
        )
        + "\n"
    )
    meta = project / "meta.json"
    if not meta.exists():
        meta.write_text(
            json.dumps(
                {"id": name, "name": name, "createdAt": datetime.now(UTC).isoformat()},
                indent=2,
            )
            + "\n"
        )
    (project / "index.html").write_text(f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={W}, height={H}" />
    {GSAP}
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {W}px; height: {H}px; overflow: hidden; background: #0D1117; }}
      #root {{ position: relative; width: 100%; height: 100%; }}
      #ground {{ position: absolute; inset: 0; background: #0D1117; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{start}" data-width="{W}" data-height="{H}">
      <div id="ground"></div>
{chr(10).join(hosts)}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
""")
    print(
        json.dumps({"seconds": start, "snapshot_at": ",".join(map(str, snapshot_at))})
    )


if __name__ == "__main__":
    main()
