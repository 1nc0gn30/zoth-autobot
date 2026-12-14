"""Procedural -14 LUFS sound design cue sheet for Zoth AutoBot v4.3.0 CLI Terminal Demo.

Synthesizes subtle mechanical terminal typing, tactile enter snaps, row ticks,
gold routing pop, and emerald calibration payoff chime in pure Python stdlib
using the claude-motion sfx engine.
"""

from sfx.synth import blip, chime, click, envelope, pad, pop, whoosh

TIMELINE = "scripts/media/cli_timeline.json"
OUT = "/tmp/zoth-autobot-cli-sfx.wav"
TARGET_LUFS = -14.0
SEED = 430

# Warm Obsidian D-Dorian / D-Major harmonic pad (subtle terminal studio presence)
CHORDS = [
    (0.00, [146.83, 220.00, 293.66, 329.63]),          # Dsus2 (doctor)
    (3.00, [130.81, 196.00, 261.63, 329.63]),          # Cmaj7 (integrate)
    (5.80, [146.83, 220.00, 293.66, 369.99, 440.00]),  # Dmaj  (route 0.99!)
    (9.20, [146.83, 220.00, 293.66, 369.99, 554.37]),  # Dmaj9 (9/9 calibration resolve)
]


def score(mix, tl):
    c = tl["commands"]
    c1, c2, c3, c4 = c["c1"], c["c2"], c["c3"], c["c4"]
    dur = tl["duration"]

    # 1. Warm subtle ambient bed ducked cleanly around hero pops
    vol = envelope([
        (0.00, 0.70),
        (0.40, 0.92),
        (c3["verdictPop"] - 0.12, 0.85),
        (c3["verdictPop"], 0.45),
        (c3["verdictPop"] + 0.50, 0.95),
        (c4["heroPayoff"] - 0.10, 0.80),
        (c4["heroPayoff"] + 0.10, 1.00),
        (dur - 0.55, 0.90),
        (dur, 0.0),
    ])
    mix.put_stereo(0.0, *pad(dur, CHORDS, volume=vol, detune=0.45, tremolo=0.22, xfade=0.35), gain=0.11)

    # ── CMD 1: zoth-autobot doctor --table (0.00 - 3.00s) ──
    mix.typing(c1["typeStart"] + 0.02, c1["typeEnd"], chars=8, gain=(0.18, 0.28), jitter=0.004, spread=0.18)
    mix.put(c1["enter"], click(2150, dur=0.045), gain=0.30, pan=0.0)
    mix.put(c1["banner"], pop(820, 480, dur=0.15), gain=0.26, pan=-0.1)
    mix.put(c1["banner"] + 0.02, blip(293.66, dur=0.32, tau=0.12), gain=0.18, pan=0.0)
    for i in range(10):
        t_row = c1["rowsStart"] + i * c1["rowsStep"]
        mix.put(t_row, click(1500 + i * 75, dur=0.028), gain=0.13, pan=-0.22 + i * 0.048)
    mix.put(c1["rowsStart"] + 9 * c1["rowsStep"] + 0.04, chime([293.66, 440.00], dur=0.70, tau=0.26), gain=0.14, pan=0.15)
    mix.put(c1["exit"], whoosh(0.24, 1700, 520, peak=0.42), gain=0.12, pan=0.0)

    # ── CMD 2: zoth-autobot integrate --table (3.00 - 5.80s) ──
    mix.typing(c2["typeStart"] + 0.03, c2["typeEnd"], chars=24, gain=(0.16, 0.26), jitter=0.005, spread=0.22)
    mix.put(c2["enter"], click(2200, dur=0.045), gain=0.30, pan=0.0)
    mix.put(c2["banner"], pop(880, 520, dur=0.15), gain=0.25, pan=0.0)
    for i, t_row in enumerate(c2["rows"]):
        mix.put(t_row, pop(860 + i * 165, 440 + i * 40, dur=0.14), gain=0.24, pan=-0.30 + i * 0.30)
        mix.put(t_row + 0.02, blip([261.63, 329.63, 392.00][i], dur=0.26, tau=0.10), gain=0.15, pan=-0.25 + i * 0.25)
    mix.put(c2["chips"], chime([261.63, 329.63, 392.00], dur=0.75, tau=0.28), gain=0.16, pan=0.0)
    mix.put(c2["exit"], whoosh(0.24, 1800, 500, peak=0.42), gain=0.12, pan=0.0)

    # ── CMD 3: zoth-autobot route "fix hysteresis" --cwd ~/NullAITech/zoth-autobot --table (5.80 - 9.20s) ──
    mix.typing(c3["typeStart"] + 0.03, c3["typeEnd"], chars=36, gain=(0.15, 0.25), jitter=0.005, spread=0.25)
    mix.put(c3["enter"], click(2300, dur=0.045), gain=0.32, pan=0.0)
    # Hero gold confidence 0.99 pop + harmonic chord
    mix.put(c3["verdictPop"], pop(1120, 620, dur=0.18), gain=0.34, pan=0.0)
    mix.put(c3["verdictPop"] + 0.01, chime([293.66, 369.99, 440.00, 587.33], dur=1.15, tau=0.40), gain=0.24, pan=0.0)
    for i in range(8):
        t_line = c3["blockStart"] + i * c3["blockStep"]
        mix.put(t_line, click(1650 + i * 65, dur=0.025), gain=0.11, pan=-0.18 + i * 0.05)
    mix.put(c3["exit"], whoosh(0.24, 1900, 520, peak=0.44), gain=0.13, pan=0.0)

    # ── CMD 4: zoth-autobot calibration (9.20 - 12.00s) ──
    mix.typing(c4["typeStart"] + 0.02, c4["typeEnd"], chars=18, gain=(0.17, 0.27), jitter=0.005, spread=0.20)
    mix.put(c4["enter"], click(2350, dur=0.045), gain=0.32, pan=0.0)
    # Crisp emerald 9/9 PASS payoff chime + grounded warm bass blip
    mix.put(c4["heroPayoff"], blip(146.83, dur=0.85, tau=0.32), gain=0.26, pan=0.0)
    mix.put(c4["heroPayoff"] + 0.01, chime([293.66, 369.99, 440.00, 554.37, 587.33], dur=1.95, tau=0.72), gain=0.32, pan=0.0)
    for i in range(9):
        t_tile = c4["gridStart"] + i * c4["gridStep"]
        mix.put(t_tile, click(1850 + i * 80, dur=0.026), gain=0.12, pan=-0.32 + (i % 3) * 0.32)
    mix.put(c4["ctaBar"], pop(980, 580, dur=0.14), gain=0.22, pan=0.0)
