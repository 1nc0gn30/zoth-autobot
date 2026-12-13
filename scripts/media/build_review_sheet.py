#!/usr/bin/env python3
"""Build a 4x2 visual self-review beat contact sheet PNG from an MP4 + timeline.json."""

import argparse
import json
import os
import subprocess
import tempfile
from PIL import Image, ImageDraw, ImageFont


def load_font(size: int):
    for cand in (
        "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if os.path.exists(cand):
            return ImageFont.truetype(cand, size)
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser(description="Build 4x2 beat contact sheet from MP4.")
    ap.add_argument("--video", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tile-w", type=int, default=640)
    ap.add_argument("--tile-h", type=int, default=360)
    args = ap.parse_args()

    with open(args.timeline, "r", encoding="utf-8") as f:
        tl = json.load(f)

    beats = tl.get("reviewBeats", [])
    if len(beats) < 8:
        dur = tl.get("duration", 15.0)
        beats = [{"t": round(dur * i / 7, 2), "label": f"Beat {i}"} for i in range(8)]
    beats = beats[:8]

    cols, rows = 4, 2
    pad = 12
    header_h = 44
    sheet_w = cols * args.tile_w + (cols + 1) * pad
    sheet_h = rows * args.tile_h + (rows + 1) * pad + header_h
    sheet = Image.new("RGB", (sheet_w, sheet_h), (8, 9, 11))
    draw = ImageDraw.Draw(sheet)
    font_head = load_font(18)
    font_tag = load_font(15)

    draw.text((pad, 12), f"ZOTH AUTOBOT SHOWREEL — 4x2 BEAT SELF-REVIEW CONTACT SHEET ({os.path.basename(args.video)})", fill=(212, 175, 55), font=font_head)

    with tempfile.TemporaryDirectory() as tmp:
        for idx, b in enumerate(beats):
            out_png = os.path.join(tmp, f"b{idx}.png")
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-ss", f"{b['t']:.3f}",
                    "-i", args.video,
                    "-vframes", "1",
                    "-vf", f"scale={args.tile_w}:{args.tile_h}:flags=lanczos",
                    out_png,
                ],
                check=True,
            )
            im = Image.open(out_png).convert("RGB")
            r, c = divmod(idx, cols)
            x = pad + c * (args.tile_w + pad)
            y = header_h + pad + r * (args.tile_h + pad)
            sheet.paste(im, (x, y))
            draw.rectangle([x, y, x + args.tile_w - 1, y + args.tile_h - 1], outline=(212, 175, 55), width=2)
            tag = f" t={b['t']:.2f}s · {b['label']} "
            tb = draw.textbbox((0, 0), tag, font=font_tag)
            tw, th = tb[2] - tb[0] + 10, tb[3] - tb[1] + 8
            draw.rectangle([x + 6, y + 6, x + 6 + tw, y + 6 + th], fill=(8, 9, 11), outline=(212, 175, 55))
            draw.text((x + 11, y + 9), tag, fill=(243, 244, 246), font=font_tag)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    sheet.save(args.out, "PNG")
    print(f"wrote contact sheet: {args.out} ({sheet_w}x{sheet_h})")


if __name__ == "__main__":
    main()
