#!/usr/bin/env bash
set -euo pipefail

# Reproducible Media Production Pipeline for Zoth AutoBot v4.2.0
# Zero third-party runtime deps: Node >= 22 + system Chrome + ffmpeg + stdlib Python + claude-motion sfx

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

echo "=== [1/3] Rendering 15s 60fps Beat-Synced Showreel + -14 LUFS Procedural Audio ==="
node scripts/media/render_showreel.mjs

echo "=== [2/3] Capturing Live UI Walkthrough Demos & High-Res Product Screenshots ==="
node scripts/media/capture_demos.mjs

echo "=== [3/3] Building Visual Self-Review Contact Sheet ==="
python3 scripts/media/build_review_sheet.py \
  --video docs/media/zoth-autobot-showreel.mp4 \
  --timeline scripts/media/timeline.json \
  --out /tmp/showreel-review/beats.png

echo "=== Media Pipeline Complete ==="
ls -lh docs/media/ public/media/
