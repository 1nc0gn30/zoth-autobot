"""Procedural -14 LUFS sound design cue sheet for Zoth AutoBot v4.2.0 Showreel.

Reads beat timestamps directly from scripts/media/timeline.json and synthesizes
all audio using the zero-dependency claude-motion pure-Python sfx engine.
"""

from sfx.synth import blip, chime, click, envelope, impact, pad, pop, riser, whoosh

TIMELINE = "scripts/media/timeline.json"
OUT = "/tmp/zoth-autobot-showreel-sfx.wav"
TARGET_LUFS = -14.0
SEED = 42

# Musical Key: D Minor / Dorian Modern Tech (warm obsidian + sovereign gold harmonic bed)
# D2=73.42, A2=110.0, D3=146.83, F3=174.61, A3=220.0, C4=261.63, D4=293.66, E4=329.63, F#4=369.99, A4=440.0, D5=587.33
CHORDS = [
    (0.0,  [146.83, 220.00, 293.66, 329.63, 440.00]),   # Dsus2 (tense poised opening)
    (2.70, [130.81, 196.00, 261.63, 329.63, 392.00]),   # Cmaj7 (analytical precision)
    (4.25, [146.83, 220.00, 293.66, 369.99, 440.00]),   # Dmaj (hero FORGE_BOT lift!)
    (5.88, [164.81, 246.94, 329.63, 392.00, 493.88]),   # Em7 (multi-runtime routing flow)
    (9.28, [174.61, 220.00, 261.63, 329.63, 440.00]),   # Fmaj7 (fleet studio expansion)
    (12.50,[146.83, 220.00, 293.66, 369.99, 554.37]),   # Dmaj9 (sovereign golden resolve)
]


def score(mix, tl):
    s = tl["scenes"]
    s1, s2, s3, s4, s5 = s["s1"], s["s2"], s["s3"], s["s4"], s["s5"]
    dur = tl["duration"]

    # 1. Ambient stereo music bed — warm, present, ducked right before hero impact at s2.forgeSnap
    vol = envelope([
        (0.00, 0.72),
        (0.50, 1.00),
        (s2["riserStart"], 0.92),
        (s2["forgeSnap"] - 0.12, 0.35),
        (s2["forgeSnap"] + 0.05, 0.45),
        (s2["forgeSnap"] + 0.65, 1.00),
        (s5["start"] - 0.10, 0.90),
        (s5["dockHit"], 1.00),
        (dur - 0.60, 0.92),
        (dur, 0.0),
    ])
    mix.put_stereo(0.0, *pad(dur, CHORDS, volume=vol, detune=0.55, tremolo=0.28, xfade=0.40), gain=0.14)

    # ── SCENE 1: Live 3-runtime gauges pulsing toward 68% compaction cliff ──
    mix.put(0.02, blip(293.66, dur=0.45, tau=0.16), gain=0.22, pan=0.0)
    mix.put(0.08, chime([293.66, 440.00], dur=0.9, tau=0.35), gain=0.14, pan=0.0)
    mix.put(s1["surge"], whoosh(0.55, 380, 1850, peak=0.52), gain=0.16, pan=-0.2)
    mix.put(0.65, click(1600), gain=0.22, pan=-0.35)
    mix.put(0.85, click(1950), gain=0.22, pan=0.0)
    mix.put(1.00, click(2250), gain=0.22, pan=0.35)
    # 68% Compaction Rescue alert lock-in
    mix.put(s1["cliff"], pop(880, 520, dur=0.18), gain=0.32, pan=-0.35)
    mix.put(s1["cliff"] + 0.02, blip(440.00, dur=0.38, tau=0.12), gain=0.24, pan=-0.2)

    # Transition S1 -> S2
    mix.put(s1["exit"], whoosh(0.40, 1900, 460, peak=0.42), gain=0.18, pan=0.0)

    # ── SCENE 2: 5-Axis Equilibrium Pentagon & Hero FORGE_BOT Snap ──
    mix.put(s2["start"], whoosh(0.36, 420, 2100, peak=0.45), gain=0.16, pan=-0.25)
    mix.put(s2["qaCard"], pop(760, 420, dur=0.16), gain=0.28, pan=0.3)
    mix.put(s2["proofBadge"], click(2100), gain=0.24, pan=0.45)
    mix.put(s2["proofBadge"] + 0.03, blip(587.33, dur=0.30, tau=0.10), gain=0.20, pan=0.4)

    # One big riser -> Hero Impact + Golden Chime on Deep Sprint FORGE_BOT (0.91)
    riser_dur = s2["forgeSnap"] - s2["riserStart"]
    mix.put(s2["riserStart"], riser(riser_dur, f0=260, f1=4800), gain=0.24, pan=0.0)
    mix.put(s2["forgeSnap"], impact(1.15), gain=0.46, pan=0.0)
    mix.put(s2["forgeSnap"] + 0.02, chime([293.66, 369.99, 440.00, 587.33], dur=1.45, tau=0.55), gain=0.26, pan=0.0)
    mix.put(s2["forgeSnap"] + 0.04, click(2400), gain=0.24, pan=0.25)

    # Transition S2 -> S3
    mix.put(s2["exit"], whoosh(0.38, 2100, 500, peak=0.45), gain=0.17, pan=0.0)

    # ── SCENE 3: Multi-Runtime Auto-Router -> USE_EXISTING_BOT 98% ──
    mix.put(s3["start"], whoosh(0.34, 480, 2200, peak=0.48), gain=0.15, pan=-0.3)
    for i, t_node in enumerate(s3["nodes"]):
        mix.put(t_node, pop(860 + i * 160, 420 + i * 40, dur=0.15), gain=0.26, pan=-0.45 + i * 0.12)
        mix.put(t_node + 0.02, blip([293.66, 329.63, 440.00][i], dur=0.28, tau=0.09), gain=0.16, pan=-0.35 + i * 0.1)

    mix.put(s3["hubHit"], click(2000), gain=0.28, pan=0.0)
    mix.put(s3["hubHit"] + 0.01, blip(587.33, dur=0.35, tau=0.12), gain=0.22, pan=0.0)
    mix.put(s3["routeCard"], pop(1080, 640, dur=0.18), gain=0.30, pan=0.35)
    mix.put(s3["routeCard"] + 0.03, chime([329.63, 440.00, 659.25], dur=0.95, tau=0.35), gain=0.19, pan=0.35)

    # Context injection terminal typing synced to text stream
    mix.typing(s3["typeStart"], s3["typeEnd"], chars=34, gain=(0.14, 0.24), jitter=0.005, spread=0.25)

    # Transition S3 -> S4
    mix.put(s3["exit"], whoosh(0.36, 1800, 480, peak=0.44), gain=0.17, pan=0.0)

    # ── SCENE 4: Bot Fleet Studio & Full-History Backfill ──
    mix.put(s4["start"], whoosh(0.35, 450, 2300, peak=0.45), gain=0.16, pan=0.0)
    # Rapid counter ticks ramping into lock
    for k in range(6):
        tk = s4["counterStart"] + k * 0.11
        mix.put(tk, click(1450 + k * 140, dur=0.035), gain=0.16, pan=-0.25 + k * 0.1)
    mix.put(s4["counterLock"], blip(587.33, dur=0.40, tau=0.14), gain=0.24, pan=0.0)

    # 4 Bento feature cards popping in ascending pitch
    for i, t_card in enumerate(s4["bento"]):
        mix.put(t_card, pop(840 + i * 155, 430 + i * 45, dur=0.15), gain=0.27, pan=-0.42 + i * 0.28)

    # Transition S4 -> S5
    mix.put(s4["exit"], whoosh(0.38, 2200, 520, peak=0.45), gain=0.18, pan=0.0)

    # ── SCENE 5: Sovereign Final Resolve Hold ──
    mix.put(s5["start"], whoosh(0.42, 420, 2500, peak=0.52), gain=0.18, pan=0.0)
    mix.put(s5["dockHit"], chime([293.66, 369.99, 440.00, 554.37, 587.33], dur=2.1, tau=0.78), gain=0.34, pan=0.0)
    mix.put(s5["dockHit"], blip(146.83, dur=0.95, tau=0.38), gain=0.28, pan=0.0)
    for i, t_pill in enumerate(s5["pills"]):
        mix.put(t_pill, click(1900 + i * 240, dur=0.04), gain=0.15, pan=-0.25 + i * 0.25)
