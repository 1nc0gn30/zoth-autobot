#!/usr/bin/env bash
set -euo pipefail

# Reproducible Media Production Pipeline for Zoth AutoBot v4.3.0
# Zero third-party runtime deps: Node >= 22 + system Chrome + ffmpeg + stdlib Python + claude-motion sfx

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

echo "=== [1/5] Rendering 15s 60fps Beat-Synced Showreel + -14 LUFS Procedural Audio ==="
node scripts/media/render_showreel.mjs

echo "=== [2/5] Capturing Live UI Walkthrough Demos #1-#2 & Product Screenshots ==="
node scripts/media/capture_demos.mjs

echo "=== [3/5] Capturing Live UI Walkthrough #3 (Handoff Brief, Replay & Bot Builder) ==="
node scripts/media/capture_handoff_builder.mjs

echo "=== [4/5] Rendering 12s 60fps Animated CLI Terminal Demo + -14 LUFS Procedural Audio ==="
node scripts/media/render_cli_demo.mjs

echo "=== [5/5] Building Visual Self-Review Contact Sheets ==="
python3 scripts/media/build_review_sheet.py \
  --video docs/media/zoth-autobot-showreel.mp4 \
  --timeline scripts/media/timeline.json \
  --out /tmp/showreel-review/beats.png

python3 scripts/media/build_review_sheet.py \
  --video docs/media/demo-cli-terminal.mp4 \
  --timeline scripts/media/cli_timeline.json \
  --out /tmp/showreel-review/cli-beats.png

echo "=== Media Pipeline Complete ==="
ls -lh docs/media/ public/media/
