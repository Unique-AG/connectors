#!/usr/bin/env bash
# Lints, snapshots and renders a HyperFrames project, then compresses it under GitHub's 10 MB video limit.
# usage: render.sh <project-dir> <out.mp4> [snapshot-times]
#   snapshot-times: comma-separated seconds, as printed by build_video.py. The PNGs land in
#   <project-dir>/../snapshots so you can look at them before you trust the render.
set -euo pipefail

PROJECT="${1:?usage: render.sh <project-dir> <out.mp4> [snapshot-times]}"
OUT="${2:?missing output path}"
AT="${3:-}"
HF="hyperframes@${HYPERFRAMES_VERSION:-0.10.58}"
export HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1 HYPERFRAMES_NO_UPDATE_CHECK=1 HYPERFRAMES_SKIP_SKILLS=1

command -v ffmpeg >/dev/null || { echo "ffmpeg is required: brew install ffmpeg" >&2; exit 1; }
OUT=$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")
RAW="${OUT%.mp4}.raw.mp4"
cd "$PROJECT"

if ! npx -y "$HF" check >check.log 2>&1; then
  grep -E "✗|error" check.log >&2 || cat check.log >&2
  exit 1
fi
grep -E "⚠" check.log || true

if [[ -n "$AT" ]]; then
  npx -y "$HF" snapshot --no-end --keep -o ../snapshots --at "$AT" >/dev/null 2>&1
  echo "snapshots: $(cd ../snapshots && pwd)"
fi

npx -y "$HF" render -o "$RAW" 2>&1 | tail -2
ffmpeg -hide_banner -loglevel error -y -i "$RAW" -c:v libx264 -preset slow -crf 30 -pix_fmt yuv420p \
  -movflags +faststart -c:a aac -b:a 96k "$OUT"
size=$(stat -f %z "$OUT" 2>/dev/null || stat -c %s "$OUT")
echo "$OUT $((size / 1024 / 1024)) MB"
[[ "$size" -lt 10000000 ]] || echo "over 10 MB: GitHub will refuse it; raise -crf or shorten scenes" >&2
