"""A synthesized 120 BPM score cut to the card plan. Every sound is synthesized; no samples.

Cards are whole bars (one bar is 2 s). The map, with ``drop`` the start of the drop
card (``drop_card``: agents answering agents, else the busiest day):

  0-4              intro: pad and hats, a riser into the first cut
  4 .. drop-4      groove: four-on-the-floor, claps, offbeat bass, chord stabs
  drop-4 .. drop   breakdown: pad, arpeggio, riser; the last half-second is air
  drop .. +16 s    the drop: full kit and lead arpeggio, easing down after 6 s
                   so the loudest second sits at the drop (soundcraft: 30-60%)
  .. end-4         groove
  last 4 s         resolve: the final chord rings out

Needs numpy (``pip install numpy``, or ``uv run --with numpy``). The rest of the
skill does not.
"""

from __future__ import annotations

import wave
from pathlib import Path

SR, BPM = 48000, 120
BEAT = 60 / BPM
CHORDS = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G
ROOTS = [45, 41, 36, 43]


def write_score(out: Path, seconds: float, drop: float, seed: int = 2026) -> Path:
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise RuntimeError("the score needs numpy: `pip install numpy` (or run under `uv run --with numpy`)") from exc

    rng = np.random.default_rng(seed)
    n_total = int(SR * (seconds + 1.5))
    mix = np.zeros((n_total, 2))

    def note(m):
        return 440.0 * 2 ** ((m - 69) / 12)

    def add(sig, t0, gain=1.0, pan=0.0):
        i = int(t0 * SR)
        if i >= n_total:
            return
        sig = sig[: n_total - i]
        mix[i:i + len(sig), 0] += sig * gain * np.sqrt(0.5 * (1 - pan))
        mix[i:i + len(sig), 1] += sig * gain * np.sqrt(0.5 * (1 + pan))

    def env(n, a, d):
        t = np.arange(n) / SR
        return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d)

    def lowpass(x, fc):
        # one-pole low-pass as a recursive filter, vectorised in blocks via cumulative products
        a = np.exp(-2 * np.pi * fc / SR)
        step = max(16, min(4096, int(300 / (2 * np.pi * fc / SR))))  # keep a**step far from underflow
        y = np.empty_like(x)
        acc = 0.0
        for k in range(0, len(x), step):
            blk = x[k:k + step] * (1 - a)
            pw = a ** np.arange(1, len(blk) + 1)
            y[k:k + len(blk)] = pw * (acc + np.cumsum(blk / pw))
            acc = y[k + len(blk) - 1]
        return y

    def saw(f, n, detune=0.0):
        t = np.arange(n) / SR
        return sum(2 * ((t * f * (1 + d)) % 1) - 1 for d in (-detune, 0, detune)) / 3

    def kick():
        n = int(0.45 * SR)
        t = np.arange(n) / SR
        f = 48 + 110 * np.exp(-t * 32)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7) + 0.15 * np.exp(-t * 200) * rng.uniform(-1, 1, n)

    def clap():
        n = int(0.25 * SR)
        x = rng.uniform(-1, 1, n)
        x = x - lowpass(x, 900)
        e = sum(np.roll(env(n, 0.001, 0.012), int(k * 0.011 * SR)) for k in range(3)) + env(n, 0.001, 0.08)
        return x * e * 0.5

    def hat(open_=False):
        n = int((0.25 if open_ else 0.06) * SR)
        x = rng.uniform(-1, 1, n)
        return (x - lowpass(x, 7000)) * env(n, 0.0005, 0.09 if open_ else 0.018)

    def riser(sec):
        n = int(sec * SR)
        x = rng.uniform(-1, 1, n)
        out = np.zeros(n)
        for s, e in ((0, 0.5), (0.5, 1.0)):
            seg = slice(int(s * n), int(e * n))
            out[seg] = x[seg] - lowpass(x[seg], 300 + 5000 * e)
        return out * np.linspace(0, 1, n) ** 2 * 0.5

    drop_end = min(drop + 16, seconds - 4)

    def section(t):
        if t < 4:
            return "intro"
        if t >= seconds - 4:
            return "end"
        if drop - 4 <= t < drop:
            return "break"
        if drop <= t < drop_end:
            return "drop"
        return "A"

    k_, c_, h_, o_ = kick(), clap(), hat(), hat(True)
    for bar in range(int(seconds / (4 * BEAT))):
        t_bar = bar * 4 * BEAT
        sec = section(t_bar)
        ch, root = CHORDS[bar % 4], ROOTS[bar % 4]
        bar_len = int(4 * BEAT * SR)
        pad = sum(saw(note(m), bar_len, 0.006) for m in ch) / 3
        pad = lowpass(pad, 900 if sec in ("A", "drop") else 1400) * env(bar_len, 0.4, 6.0)
        add(pad, t_bar, {"intro": 0.30, "break": 0.34, "end": 0.32}.get(sec, 0.16))
        for b in range(4):
            tb = t_bar + b * BEAT
            if sec in ("A", "drop") or (sec == "intro" and bar == 1 and b >= 2):
                add(k_, tb, 0.95 if sec == "drop" else 0.8)
            if sec in ("A", "drop") and b in (1, 3):
                add(c_, tb, 0.55 if sec == "drop" else 0.42, 0.1)
            if sec in ("A", "drop", "intro"):
                for h in (0, 1):
                    add(o_ if h else h_, tb + h * BEAT / 2, (0.16 if h else 0.11) * (0.6 if sec == "intro" else 1),
                        -0.3 if h else 0.3)
            if sec in ("A", "drop"):
                n = int(BEAT / 2 * SR)
                bass = lowpass(saw(note(root), n, 0.003), 260 if sec == "A" else 420) * env(n, 0.003, 0.16)
                add(bass, tb + BEAT / 2, 0.9 if sec == "drop" else 0.75)
                if b in (0, 2) or sec == "drop":
                    stab = sum(saw(note(m + 12), int(0.22 * SR), 0.01) for m in ch) / 3
                    add(lowpass(stab, 2200) * env(len(stab), 0.002, 0.07), tb + BEAT / 2, 0.22, 0.2 if b % 2 else -0.2)
        if sec in ("drop", "break"):
            seq = ch + [ch[0] + 12]
            for s in range(16):
                ts = t_bar + s * BEAT / 4
                if sec == "break" and ts >= drop - 0.5:
                    continue
                n = int(0.18 * SR)
                m = seq[(s * 3) % 4] + 12 + (12 if sec == "drop" and s % 8 == 7 else 0)
                t = np.arange(n) / SR
                tone = np.sin(2 * np.pi * note(m) * t) + 0.3 * np.sin(4 * np.pi * note(m) * t)
                add(tone * env(n, 0.002, 0.09), ts, 0.16 if sec == "drop" else 0.12, 0.35 if s % 2 else -0.35)

    add(riser(3.2), 0.8, 0.5)
    add(riser(3.4), drop - 3.9, 0.7)
    n = int(4.5 * SR)
    final = sum(saw(note(m), n, 0.006) + saw(note(m + 12), n, 0.004) * 0.5 for m in [48, 52, 55, 59]) / 6
    add(lowpass(final, 1600) * env(n, 0.02, 1.8), seconds - 4, 0.5)
    add(k_, seconds - 4, 0.9)

    g0, g1 = int((drop - 0.5) * SR), int(drop * SR)
    mix[g0:g1] *= np.linspace(1, 0, g1 - g0)[:, None] ** 3
    a, b = int((drop + 2) * SR), int(drop_end * SR)  # ease from the second bar, so the loudest second is the drop's
    if b > a:
        mix[a:b] *= np.linspace(1.0, 0.84, b - a)[:, None]
    mix = np.tanh(mix * 1.1) / np.tanh(1.1)
    mix = mix[: int(seconds * SR)]
    fi, fo = int(0.05 * SR), int(1.2 * SR)
    mix[:fi] *= np.linspace(0, 1, fi)[:, None]
    mix[-fo:] *= np.linspace(1, 0, fo)[:, None]
    mix -= mix.mean(axis=0)
    mix *= 0.8 / max(float(np.abs(mix).max()), 1e-9)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((mix * 32767).astype("<i2").tobytes())
    return out
