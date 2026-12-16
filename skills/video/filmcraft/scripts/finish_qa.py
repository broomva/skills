#!/usr/bin/env python3
"""Deterministic video Finish Gap and WCAG 2.3.1 spatial-luminance flash QA.

Ported from MIT-licensed primitives in kunchenguid/reav:
  - skills/reav/scripts/finish.py (de-grained picture texture, intra-shot motion,
    30-band third-octave audio spectrum, stereo width, crest factor)
  - skills/reav/scripts/compare.py (reference-relative Finish Gap thresholds)
  - docs/launch-film/assemble.py (WCAG 2.3.1 10-degree spatial-luminance flash gate)

Zero third-party Python dependencies are required: uses system ffmpeg/ffprobe
plus pure Python 3.11+ stdlib, accelerating automatically with numpy when present.
"""

from __future__ import annotations

import json
import math
import shutil
import statistics
import struct
import subprocess
from pathlib import Path
from typing import Any, Callable

try:
    import numpy as _np
    _HAVE_NUMPY = True
except Exception:
    _np = None
    _HAVE_NUMPY = False

# Reference-relative Finish Gap thresholds (matching kunchenguid/reav compare.py)
SHADED_RATIO_MIN = 0.50
SHADED_REF_FLOOR = 0.05
STILL_ABOVE_MAX = 0.25
BANDS_FEWER_MAX = 6
SIDE_LOWER_DB_MAX = 6.0
SIDE_REF_FLOOR_DB = -30.0

DEFAULT_MAX_FLASHES_PER_SEC = 3

# 30 third-octave center frequencies (25 Hz .. 20 kHz)
_THIRD_OCTAVE_CENTERS: tuple[float, ...] = tuple(
    1000.0 * (2.0 ** (k / 3.0)) for k in range(-16, 14)
)
_MACRO_BANDS: tuple[tuple[str, float, float], ...] = (
    ("sub", 20.0, 60.0),
    ("bass", 60.0, 250.0),
    ("mid", 250.0, 2000.0),
    ("presence", 2000.0, 6000.0),
    ("air", 6000.0, 20000.0),
)

# Precomputed sRGB (0..255) -> linear relative luminance LUT
_SRGB_LUT: tuple[float, ...] = tuple(
    (v / 255.0) / 12.92 if (v / 255.0) <= 0.04045 else (((v / 255.0) + 0.055) / 1.055) ** 2.4
    for v in range(256)
)


def _probe_video_meta(
    mp4_path: Path,
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    ffprobe = which_fn("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height,avg_frame_rate,r_frame_rate:format=duration",
            "-of",
            "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed (exit {proc.returncode}): {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    if v_stream is None:
        raise RuntimeError(f"no video stream found in {mp4_path}")
    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"invalid video dimensions ({width}x{height}) in {mp4_path}")

    fps = 0.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = str(v_stream.get(key) or "")
        if not raw or raw in ("0/0", "N/A"):
            continue
        try:
            if "/" in raw:
                n_s, d_s = raw.split("/", 1)
                d_v = float(d_s)
                if d_v > 0:
                    cand = float(n_s) / d_v
                    if 0.1 <= cand <= 240.0:
                        fps = cand
                        break
            else:
                cand = float(raw)
                if 0.1 <= cand <= 240.0:
                    fps = cand
                    break
        except ValueError:
            continue
    if fps <= 0.0:
        fps = 24.0

    dur_raw = (data.get("format") or {}).get("duration")
    try:
        duration = float(dur_raw) if dur_raw not in (None, "N/A", "") else 0.0
    except ValueError:
        duration = 0.0

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "has_audio": has_audio,
    }


def _settle_y_np(y):
    """5x5 edge-padded median then 3x3 edge-padded float mean (matching REAV finish.py)."""
    view = _np.lib.stride_tricks.sliding_window_view
    med = _np.median(view(_np.pad(y, 2, mode="edge"), (5, 5)), axis=(2, 3))
    return view(_np.pad(med, 1, mode="edge"), (3, 3)).mean(axis=(2, 3))


def _settle_y_py(y: list[float], w: int, h: int) -> list[float]:
    """Exact pure-stdlib 5x5 edge-padded median followed by 3x3 edge-padded float mean."""
    med = [0.0] * (w * h)
    for row in range(h):
        r_idx = [
            0 if row + dr < 0 else (h - 1 if row + dr >= h else row + dr)
            for dr in (-2, -1, 0, 1, 2)
        ]
        row_bases = [rr * w for rr in r_idx]
        out_base = row * w
        for col in range(w):
            c_idx = [
                0 if col + dc < 0 else (w - 1 if col + dc >= w else col + dc)
                for dc in (-2, -1, 0, 1, 2)
            ]
            patch = [y[rb + cc] for rb in row_bases for cc in c_idx]
            patch.sort()
            med[out_base + col] = patch[12]

    out = [0.0] * (w * h)
    inv9 = 1.0 / 9.0
    for row in range(h):
        r0 = (row - 1 if row > 0 else 0) * w
        r1 = row * w
        r2 = (row + 1 if row + 1 < h else h - 1) * w
        for col in range(w):
            c0 = col - 1 if col > 0 else 0
            c1 = col
            c2 = col + 1 if col + 1 < w else w - 1
            out[r1 + c1] = (
                med[r0 + c0] + med[r0 + c1] + med[r0 + c2]
                + med[r1 + c0] + med[r1 + c1] + med[r1 + c2]
                + med[r2 + c0] + med[r2 + c1] + med[r2 + c2]
            ) * inv9
    return out


def _picture_frame_metrics_np(rgb_bytes: bytes, w: int, h: int) -> dict[str, float] | None:
    arr = _np.frombuffer(rgb_bytes, dtype=_np.uint8).reshape(h, w, 3).astype(_np.float32)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if float(y.max()) < 16.0:
        return None
    y = _settle_y_np(y)

    # 64-bin Shannon entropy of settled luminance
    hist, _ = _np.histogram(y, bins=64, range=(0.0, 256.0))
    p = hist[hist > 0].astype(_np.float64) / float(y.size)
    tones_bits = max(0.0, float(-_np.sum(p * _np.log2(p))))

    # Soft shading share (0.75 < neighbor step < 8.0)
    dx = _np.abs(y[:, 1:] - y[:, :-1])
    dy = _np.abs(y[1:, :] - y[:-1, :])
    grad = _np.maximum(dx[:-1, :], dy[:, :-1])
    shaded_share = float(_np.mean((grad > 0.75) & (grad < 8.0)))

    # 3x3 flatness share (local range <= 1.5)
    if h >= 3 and w >= 3:
        box = _np.lib.stride_tricks.sliding_window_view(y, (3, 3))
        flat_share = float(_np.mean((box.max(axis=(2, 3)) - box.min(axis=(2, 3))) <= 1.5))
    else:
        flat_share = 1.0

    # Hasler & Susstrunk (2003) colourfulness on raw RGB
    rg = r - g
    yb = 0.5 * (r + g) - b
    colourfulness = float(
        math.hypot(float(rg.std()), float(yb.std()))
        + 0.3 * math.hypot(float(rg.mean()), float(yb.mean()))
    )

    return {
        "tones_bits": tones_bits,
        "shaded_share": shaded_share,
        "flat_share": flat_share,
        "colourfulness": colourfulness,
    }


def _picture_frame_metrics_py(rgb_bytes: bytes, w: int, h: int) -> dict[str, float] | None:
    if not rgb_bytes:
        return None
    n_pix = w * h
    y_raw = [0.0] * n_pix
    max_y = 0.0
    sum_rg = 0.0
    sum_rg2 = 0.0
    sum_yb = 0.0
    sum_yb2 = 0.0

    for idx in range(n_pix):
        off = idx * 3
        r = rgb_bytes[off]
        g = rgb_bytes[off + 1]
        b = rgb_bytes[off + 2]
        yv = 0.2126 * r + 0.7152 * g + 0.0722 * b
        y_raw[idx] = yv
        if yv > max_y:
            max_y = yv
        rg = r - g
        yb = 0.5 * (r + g) - b
        sum_rg += rg
        sum_rg2 += rg * rg
        sum_yb += yb
        sum_yb2 += yb * yb

    if max_y < 16.0:
        return None
    y = _settle_y_py(y_raw, w, h)

    hist = [0] * 64
    for yv in y:
        b_idx = int(yv * 0.25)
        if b_idx < 0:
            b_idx = 0
        elif b_idx >= 64:
            b_idx = 63
        hist[b_idx] += 1

    inv_n = 1.0 / n_pix
    tones_bits = 0.0
    for count in hist:
        if count:
            p = count * inv_n
            tones_bits -= p * math.log2(p)
    tones_bits = max(0.0, tones_bits)

    shaded = 0
    total_grad = max(1, (h - 1) * (w - 1))
    for row in range(h - 1):
        r0 = row * w
        r1 = r0 + w
        for col in range(w - 1):
            c0 = y[r0 + col]
            dx = abs(y[r0 + col + 1] - c0)
            dy = abs(y[r1 + col] - c0)
            gv = dx if dx >= dy else dy
            if 0.75 < gv < 8.0:
                shaded += 1
    shaded_share = shaded / total_grad

    if h >= 3 and w >= 3:
        flat_cnt = 0
        total_flat = (h - 2) * (w - 2)
        for row in range(1, h - 1):
            r_prev = (row - 1) * w
            r_cur = row * w
            r_next = (row + 1) * w
            for col in range(1, w - 1):
                vals = (
                    y[r_prev + col - 1], y[r_prev + col], y[r_prev + col + 1],
                    y[r_cur + col - 1], y[r_cur + col], y[r_cur + col + 1],
                    y[r_next + col - 1], y[r_next + col], y[r_next + col + 1],
                )
                if max(vals) - min(vals) <= 1.5:
                    flat_cnt += 1
        flat_share = flat_cnt / total_flat
    else:
        flat_share = 1.0

    m_rg = sum_rg * inv_n
    m_yb = sum_yb * inv_n
    v_rg = max(0.0, sum_rg2 * inv_n - m_rg * m_rg)
    v_yb = max(0.0, sum_yb2 * inv_n - m_yb * m_yb)
    colourfulness = math.sqrt(v_rg + v_yb) + 0.3 * math.sqrt(m_rg * m_rg + m_yb * m_yb)

    return {
        "tones_bits": tones_bits,
        "shaded_share": shaded_share,
        "flat_share": flat_share,
        "colourfulness": colourfulness,
    }


def measure_picture_finish(
    mp4_path: Path,
    meta: dict[str, Any],
    *,
    use_numpy: bool | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any] | None:
    """Measure de-grained picture finish at 2 fps, width 320px.

    Applies floating-point 5x5 edge-padded median followed by 3x3 edge-padded
    mean (`_settle_y_*`, matching kunchenguid/reav finish.py) so synthetic film
    grain layered over a flat card cannot spoof smooth lighting/shading.
    """
    ffmpeg = which_fn("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    scaled_w = 320
    scaled_h = max(2, int(round(meta["height"] * scaled_w / meta["width"] / 2.0)) * 2)
    frame_bytes = scaled_w * scaled_h * 3
    want_np = _HAVE_NUMPY if use_numpy is None else (use_numpy and _HAVE_NUMPY)
    metrics: list[dict[str, float]] = []
    read = 0
    for rate, extra in (("fps=2,", []), ("", ["-frames:v", "1"])):
        vf = f"{rate}scale={scaled_w}:{scaled_h}:flags=area"
        proc = subprocess.Popen(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(mp4_path),
                "-vf",
                vf,
                *extra,
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdout is not None
        try:
            while True:
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                read += 1
                m = (
                    _picture_frame_metrics_np(buf, scaled_w, scaled_h)
                    if want_np
                    else _picture_frame_metrics_py(buf, scaled_w, scaled_h)
                )
                if m is not None:
                    metrics.append(m)
        finally:
            proc.stdout.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
        if proc.stderr is not None:
            proc.stderr.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg picture finish decode failed (exit {rc}): {stderr_out}")
        if read:
            break
    if not metrics:
        return None
    return {
        "frames": len(metrics),
        "tones_bits": round(statistics.median(m["tones_bits"] for m in metrics), 3),
        "shaded_share": round(statistics.median(m["shaded_share"] for m in metrics), 4),
        "flat_share": round(statistics.median(m["flat_share"] for m in metrics), 4),
        "colourfulness": round(statistics.median(m["colourfulness"] for m in metrics), 2),
    }


def measure_motion_finish(
    mp4_path: Path,
    meta: dict[str, Any],
    *,
    use_numpy: bool | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    """Measure intra-shot motion (share of still seconds < 0.3 MAD on 64x36 grey)."""
    ffmpeg = which_fn("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    w, h = 64, 36
    frame_size = w * h
    fps = float(meta["fps"])
    proc = subprocess.Popen(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            f"scale={w}:{h}:flags=area,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    want_np = _HAVE_NUMPY if use_numpy is None else (use_numpy and _HAVE_NUMPY)
    prev_py: bytes | None = None
    prev_np = None
    sec_sums: dict[int, float] = {}
    sec_counts: dict[int, int] = {}
    frame_idx = 0
    try:
        while True:
            buf = proc.stdout.read(frame_size)
            if len(buf) < frame_size:
                break
            if want_np:
                cur_np = _np.frombuffer(buf, dtype=_np.uint8)[::2].astype(_np.int16)
                if prev_np is not None:
                    mad = float(_np.abs(cur_np - prev_np).mean())
                    sec = int(frame_idx / fps)
                    sec_sums[sec] = sec_sums.get(sec, 0.0) + mad
                    sec_counts[sec] = sec_counts.get(sec, 0) + 1
                prev_np = cur_np
            else:
                cur_py = buf[::2]
                if prev_py is not None:
                    mad = sum(abs(a - b) for a, b in zip(cur_py, prev_py)) / len(cur_py)
                    sec = int(frame_idx / fps)
                    sec_sums[sec] = sec_sums.get(sec, 0.0) + mad
                    sec_counts[sec] = sec_counts.get(sec, 0) + 1
                prev_py = cur_py
            frame_idx += 1
    finally:
        proc.stdout.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg motion finish decode failed (exit {rc}): {stderr_out}")

    if not sec_counts:
        return {"seconds": 0, "still_share": 1.0, "change_median": 0.0}
    per_sec = [sec_sums[s] / sec_counts[s] for s in sorted(sec_counts)]
    still = sum(1 for v in per_sec if v < 0.3)
    return {
        "seconds": len(per_sec),
        "still_share": round(still / len(per_sec), 4),
        "change_median": round(statistics.median(per_sec), 3),
    }


def _rfft_power_py(samples: list[float]) -> list[float]:
    """Iterative radix-2 Cooley-Tukey FFT returning one-sided power spectrum."""
    n = len(samples)
    re_a = list(samples)
    im_a = [0.0] * n
    # Bit-reversal permutation
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            re_a[i], re_a[j] = re_a[j], re_a[i]
    length = 2
    while length <= n:
        half = length >> 1
        ang = -2.0 * math.pi / length
        w_re_step = math.cos(ang)
        w_im_step = math.sin(ang)
        for start in range(0, n, length):
            w_re = 1.0
            w_im = 0.0
            for k in range(half):
                u_re = re_a[start + k]
                u_im = im_a[start + k]
                idx2 = start + k + half
                v_re = re_a[idx2] * w_re - im_a[idx2] * w_im
                v_im = re_a[idx2] * w_im + im_a[idx2] * w_re
                re_a[start + k] = u_re + v_re
                im_a[start + k] = u_im + v_im
                re_a[idx2] = u_re - v_re
                im_a[idx2] = u_im - v_im
                nw_re = w_re * w_re_step - w_im * w_im_step
                w_im = w_re * w_im_step + w_im * w_re_step
                w_re = nw_re
        length <<= 1
    half_n = (n >> 1) + 1
    return [re_a[k] * re_a[k] + im_a[k] * im_a[k] for k in range(half_n)]


def measure_sound_finish(
    mp4_path: Path,
    meta: dict[str, Any],
    *,
    use_numpy: bool | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any] | None:
    """Measure 5 macro bands, 30 third-octave bands within 20 dB, stereo width, and crest."""
    if not meta.get("has_audio"):
        return None
    ffmpeg = which_fn("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    sr = 48000
    proc = subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-ac",
            "2",
            "-ar",
            str(sr),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg audio decode failed (exit {proc.returncode}): "
            f"{proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    raw = proc.stdout
    n_samples = len(raw) // 4
    if n_samples < 4096:
        return None

    want_np = _HAVE_NUMPY if use_numpy is None else (use_numpy and _HAVE_NUMPY)
    win_n = 4096
    hop = 2048
    ratio_half = 2.0 ** (1.0 / 6.0)

    if want_np:
        pcm = _np.frombuffer(raw[: n_samples * 4], dtype=_np.int16).reshape(-1, 2).astype(_np.float64) / 32768.0
        left = pcm[:, 0]
        right = pcm[:, 1]
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)
        rms_mid = float(_np.sqrt(_np.mean(mid * mid)))
        rms_side = float(_np.sqrt(_np.mean(side * side)))
        rms_all = float(_np.sqrt(_np.mean(pcm * pcm)))
        peak = float(_np.max(_np.abs(pcm)))
        if rms_all < 1e-8:
            return None
        side_to_mid_db = (
            max(-60.0, min(12.0, 20.0 * math.log10(rms_side / rms_mid)))
            if rms_mid > 1e-9 and rms_side > 1e-12
            else -60.0
        )
        crest_db = 20.0 * math.log10(peak / rms_all) if peak > 0 else 0.0

        hann = _np.hanning(win_n)
        starts = range(0, n_samples - win_n + 1, hop)
        frame_energies: list[float] = []
        frame_specs: list[Any] = []
        for s in starts:
            sl = _np.fft.rfft(left[s:s + win_n] * hann)
            sr_f = _np.fft.rfft(right[s:s + win_n] * hann)
            pwr = (sl.real * sl.real + sl.imag * sl.imag) + (sr_f.real * sr_f.real + sr_f.imag * sr_f.imag)
            tot = float(pwr.sum())
            frame_energies.append(tot)
            frame_specs.append(pwr)
        max_e = max(frame_energies) if frame_energies else 0.0
        if max_e <= 0.0:
            return None
        floor_e = max_e * 1e-4  # within 40 dB of loudest frame
        active = [sp for sp, e in zip(frame_specs, frame_energies) if e >= floor_e]
        mean_spec = _np.mean(active, axis=0)
        freqs = _np.fft.rfftfreq(win_n, 1.0 / sr)
        total_p = float(mean_spec.sum()) or 1e-18
        macro_db: dict[str, float] = {}
        for name, f_lo, f_hi in _MACRO_BANDS:
            bp = float(mean_spec[(freqs >= f_lo) & (freqs < f_hi)].sum())
            macro_db[name] = round(10.0 * math.log10(max(bp, 1e-18) / total_p), 2)
        oct_p = []
        for fc in _THIRD_OCTAVE_CENTERS:
            bp = float(mean_spec[(freqs >= fc / ratio_half) & (freqs < fc * ratio_half)].sum())
            oct_p.append(bp)
    else:
        total_i16 = n_samples * 2
        ints = struct.unpack(f"<{total_i16}h", raw[: total_i16 * 2])
        inv_s = 1.0 / 32768.0
        sum_mid2 = 0.0
        sum_side2 = 0.0
        sum_all2 = 0.0
        peak = 0.0
        for idx in range(0, total_i16, 2):
            lv = ints[idx] * inv_s
            rv = ints[idx + 1] * inv_s
            mv = 0.5 * (lv + rv)
            sv = 0.5 * (lv - rv)
            sum_mid2 += mv * mv
            sum_side2 += sv * sv
            sum_all2 += lv * lv + rv * rv
            al = abs(lv)
            ar = abs(rv)
            if al > peak:
                peak = al
            if ar > peak:
                peak = ar
        rms_all = math.sqrt(sum_all2 / total_i16)
        if rms_all < 1e-8:
            return None
        rms_mid = math.sqrt(sum_mid2 / n_samples)
        rms_side = math.sqrt(sum_side2 / n_samples)
        side_to_mid_db = (
            max(-60.0, min(12.0, 20.0 * math.log10(rms_side / rms_mid)))
            if rms_mid > 1e-9 and rms_side > 1e-12
            else -60.0
        )
        crest_db = 20.0 * math.log10(peak / rms_all) if peak > 0 else 0.0

        # Sample up to 64 evenly-spaced Hann-windowed 4096-sample frames
        max_start = n_samples - win_n
        all_starts = list(range(0, max_start + 1, hop))
        if len(all_starts) > 64:
            stride = len(all_starts) / 64.0
            all_starts = [all_starts[int(i * stride)] for i in range(64)]
        hann = [0.5 * (1.0 - math.cos(2.0 * math.pi * k / (win_n - 1))) for k in range(win_n)]
        frame_energies_py: list[float] = []
        frame_specs_py: list[list[float]] = []
        for s in all_starts:
            l_win = [ints[(s + k) * 2] * inv_s * hann[k] for k in range(win_n)]
            r_win = [ints[(s + k) * 2 + 1] * inv_s * hann[k] for k in range(win_n)]
            pl = _rfft_power_py(l_win)
            pr = _rfft_power_py(r_win)
            pwr = [a + b for a, b in zip(pl, pr)]
            frame_energies_py.append(sum(pwr))
            frame_specs_py.append(pwr)
        max_e = max(frame_energies_py) if frame_energies_py else 0.0
        if max_e <= 0.0:
            return None
        floor_e = max_e * 1e-4
        active_py = [sp for sp, e in zip(frame_specs_py, frame_energies_py) if e >= floor_e]
        n_bins = len(active_py[0])
        inv_act = 1.0 / len(active_py)
        mean_spec_py = [sum(sp[k] for sp in active_py) * inv_act for k in range(n_bins)]
        bin_hz = sr / float(win_n)
        total_p = sum(mean_spec_py) or 1e-18
        macro_db = {}
        for name, f_lo, f_hi in _MACRO_BANDS:
            k_lo = max(0, int(math.ceil(f_lo / bin_hz)))
            k_hi = min(n_bins, int(math.ceil(f_hi / bin_hz)))
            bp = sum(mean_spec_py[k_lo:k_hi])
            macro_db[name] = round(10.0 * math.log10(max(bp, 1e-18) / total_p), 2)
        oct_p = []
        for fc in _THIRD_OCTAVE_CENTERS:
            k_lo = max(0, int(math.ceil((fc / ratio_half) / bin_hz)))
            k_hi = min(n_bins, int(math.ceil((fc * ratio_half) / bin_hz)))
            oct_p.append(sum(mean_spec_py[k_lo:k_hi]))

    max_oct = max(oct_p) if oct_p else 0.0
    oct_floor = max_oct * 1e-2  # within 20 dB of loudest third-octave band
    bands_within_20db = sum(1 for p in oct_p if p >= oct_floor and max_oct > 0.0)

    return {
        "bands_within_20db": bands_within_20db,
        "side_to_mid_db": round(side_to_mid_db, 2),
        "crest_db": round(crest_db, 2),
        "macro_bands_db": macro_db,
    }


def measure_finish(
    mp4_path: Path,
    *,
    use_numpy: bool | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    """Run full finish measurement (picture texture, intra-shot motion, sound spectrum)."""
    meta = _probe_video_meta(mp4_path, which_fn=which_fn)
    picture = measure_picture_finish(mp4_path, meta, use_numpy=use_numpy, which_fn=which_fn)
    motion = measure_motion_finish(mp4_path, meta, use_numpy=use_numpy, which_fn=which_fn)
    sound = measure_sound_finish(mp4_path, meta, use_numpy=use_numpy, which_fn=which_fn)
    return {
        "mp4": str(mp4_path),
        "meta": meta,
        "picture": picture,
        "motion": motion,
        "sound": sound,
    }


def compare_finish(target: dict[str, Any], reference: dict[str, Any]) -> dict[str, Any]:
    """Evaluate deterministic Finish Gap diagnostics between target and reference."""
    gaps: list[dict[str, Any]] = []
    deltas: dict[str, Any] = {}

    t_pic = target.get("picture")
    r_pic = reference.get("picture")
    if r_pic is not None and float(r_pic.get("shaded_share", 0.0)) >= SHADED_REF_FLOOR:
        t_shaded = float(t_pic.get("shaded_share", 0.0)) if t_pic is not None else 0.0
        r_shaded = float(r_pic["shaded_share"])
        ratio = t_shaded / r_shaded
        deltas["shaded_ratio"] = round(ratio, 4)
        if ratio < SHADED_RATIO_MIN:
            gaps.append(
                {
                    "code": "picture_shading_gap",
                    "metric": "shaded_share",
                    "target": t_shaded,
                    "reference": r_shaded,
                    "ratio": round(ratio, 4),
                    "threshold": f"ratio >= {SHADED_RATIO_MIN}",
                    "message": (
                        f"Target picture shading ({t_shaded:.3f}) is below {SHADED_RATIO_MIN:.0%} "
                        f"of reference ({r_shaded:.3f}); flat-card / slide-deck finish gap."
                    ),
                }
            )

    t_mot = target.get("motion") or {}
    r_mot = reference.get("motion") or {}
    if "still_share" in t_mot and "still_share" in r_mot:
        still_above = float(t_mot["still_share"]) - float(r_mot["still_share"])
        deltas["still_above"] = round(still_above, 4)
        if still_above >= STILL_ABOVE_MAX:
            gaps.append(
                {
                    "code": "motion_stillness_gap",
                    "metric": "still_share",
                    "target": float(t_mot["still_share"]),
                    "reference": float(r_mot["still_share"]),
                    "delta": round(still_above, 4),
                    "threshold": f"delta < {STILL_ABOVE_MAX}",
                    "message": (
                        f"Target is still for {still_above * 100:.1f}pp more of its runtime "
                        f"than reference ({t_mot['still_share']:.2f} vs {r_mot['still_share']:.2f})."
                    ),
                }
            )

    t_snd = target.get("sound")
    r_snd = reference.get("sound")
    if r_snd is not None and t_snd is None:
        gaps.append(
            {
                "code": "missing_audio",
                "metric": "sound",
                "target": None,
                "reference": r_snd,
                "threshold": "audio present when reference has audio",
                "message": "Reference carries an active audio mix but target has no audible track.",
            }
        )
    elif r_snd is not None and t_snd is not None:
        bands_fewer = int(r_snd["bands_within_20db"]) - int(t_snd["bands_within_20db"])
        deltas["bands_fewer"] = bands_fewer
        if bands_fewer >= BANDS_FEWER_MAX:
            gaps.append(
                {
                    "code": "sound_spectrum_gap",
                    "metric": "bands_within_20db",
                    "target": int(t_snd["bands_within_20db"]),
                    "reference": int(r_snd["bands_within_20db"]),
                    "delta": bands_fewer,
                    "threshold": f"bands_fewer < {BANDS_FEWER_MAX}",
                    "message": (
                        f"Target fills {bands_fewer} fewer third-octave bands within 20 dB "
                        f"than reference ({t_snd['bands_within_20db']} vs {r_snd['bands_within_20db']})."
                    ),
                }
            )
        r_side = float(r_snd["side_to_mid_db"])
        t_side = float(t_snd["side_to_mid_db"])
        side_lower_db = r_side - t_side
        deltas["side_lower_db"] = round(side_lower_db, 2)
        if r_side > SIDE_REF_FLOOR_DB and side_lower_db >= SIDE_LOWER_DB_MAX:
            gaps.append(
                {
                    "code": "stereo_width_gap",
                    "metric": "side_to_mid_db",
                    "target": t_side,
                    "reference": r_side,
                    "delta_db": round(side_lower_db, 2),
                    "threshold": f"side_lower_db < {SIDE_LOWER_DB_MAX}",
                    "message": (
                        f"Target stereo side-to-mid ratio ({t_side:.1f} dB) is {side_lower_db:.1f} dB "
                        f"narrower than reference ({r_side:.1f} dB)."
                    ),
                }
            )

    return {
        "pass": len(gaps) == 0,
        "gap_count": len(gaps),
        "gaps": gaps,
        "deltas": deltas,
    }


def _flash_swings_from_frames_np(
    frames_rgb: list[bytes],
    qw: int,
    qh: int,
    fps: float,
) -> int:
    r = max(1, min(qw, qh, round(qh * 41 / 180)))
    step = max(1, round(qh * 8 / 180))
    ys = _np.arange(0, qh - r + 1, step)
    xs = _np.arange(0, qw - r + 1, step)
    lut = _np.asarray(_SRGB_LUT, dtype=_np.float32)

    swings = []
    anchor = None
    sign = None
    inv_area = 1.0 / float(r * r)
    for raw in frames_rgb:
        rgb = lut[_np.frombuffer(raw, dtype=_np.uint8).reshape(qh, qw, 3)]
        lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
        sat = _np.pad(lum, ((1, 0), (1, 0)), mode="constant").cumsum(0).cumsum(1)
        y = (
            sat[ys[:, None] + r, xs + r]
            - sat[ys[:, None], xs + r]
            - sat[ys[:, None] + r, xs]
            + sat[ys[:, None], xs]
        ) * inv_area
        if anchor is None:
            anchor = y
            sign = _np.zeros(y.shape, dtype=_np.int8)
            swings.append(_np.zeros(y.shape, dtype=_np.int16))
            continue
        way = _np.sign(y - anchor).astype(_np.int8)
        swing = (
            (_np.abs(y - anchor) >= 0.1)
            & (_np.minimum(y, anchor) < 0.8)
            & (way != sign)
            & (way != 0)
        )
        anchor = _np.where(swing | ((way == sign) & (sign != 0)), y, anchor)
        sign = _np.where(swing, way, sign)
        swings.append(swing.astype(_np.int16))

    if not swings:
        return 0
    win = max(1, round(fps))
    total = _np.concatenate(
        [_np.zeros((1,) + swings[0].shape, dtype=_np.int32), _np.cumsum(swings, axis=0)]
    )
    if len(swings) <= win:
        return int(total[-1].max())
    return int((total[win:] - total[:-win]).max())


def _flash_swings_from_frames_py(
    frames_rgb: list[bytes],
    qw: int,
    qh: int,
    fps: float,
) -> int:
    r = max(1, min(qw, qh, round(qh * 41 / 180)))
    step = max(1, round(qh * 8 / 180))
    ys = list(range(0, qh - r + 1, step))
    xs = list(range(0, qw - r + 1, step))
    n_reg = len(ys) * len(xs)
    lut = _SRGB_LUT
    inv_area = 1.0 / float(r * r)

    swings_per_frame: list[list[int]] = []
    anchor: list[float] | None = None
    sign: list[int] | None = None

    for raw in frames_rgb:
        # Build (qh+1) x (qw+1) integral image of relative luminance
        sat = [[0.0] * (qw + 1) for _ in range(qh + 1)]
        for row in range(qh):
            row_sat = sat[row + 1]
            prev_sat = sat[row]
            row_sum = 0.0
            base = row * qw * 3
            for col in range(qw):
                off = base + col * 3
                lum = (
                    0.2126 * lut[raw[off]]
                    + 0.7152 * lut[raw[off + 1]]
                    + 0.0722 * lut[raw[off + 2]]
                )
                row_sum += lum
                row_sat[col + 1] = prev_sat[col + 1] + row_sum

        vals: list[float] = []
        for y0 in ys:
            s_top = sat[y0]
            s_bot = sat[y0 + r]
            for x0 in xs:
                vals.append((s_bot[x0 + r] - s_top[x0 + r] - s_bot[x0] + s_top[x0]) * inv_area)

        if anchor is None:
            anchor = vals
            sign = [0] * n_reg
            swings_per_frame.append([0] * n_reg)
            continue
        assert sign is not None
        frame_swings = [0] * n_reg
        for i in range(n_reg):
            diff = vals[i] - anchor[i]
            way = 1 if diff > 0.0 else (-1 if diff < 0.0 else 0)
            low = vals[i] if vals[i] < anchor[i] else anchor[i]
            is_swing = abs(diff) >= 0.1 and low < 0.8 and way != sign[i] and way != 0
            if is_swing:
                frame_swings[i] = 1
                anchor[i] = vals[i]
                sign[i] = way
            elif way == sign[i] and sign[i] != 0:
                anchor[i] = vals[i]
        swings_per_frame.append(frame_swings)

    if not swings_per_frame:
        return 0
    win = max(1, round(fps))
    n_f = len(swings_per_frame)
    # Prefix sums per region
    prefix = [[0] * n_reg]
    cur = [0] * n_reg
    for fs in swings_per_frame:
        cur = [a + b for a, b in zip(cur, fs)]
        prefix.append(cur)
    if n_f <= win:
        return max(prefix[-1]) if prefix[-1] else 0
    best = 0
    for t in range(win, n_f + 1):
        p_hi = prefix[t]
        p_lo = prefix[t - win]
        for i in range(n_reg):
            v = p_hi[i] - p_lo[i]
            if v > best:
                best = v
    return best


def measure_flashes(
    mp4_path: Path,
    *,
    max_flashes: int = DEFAULT_MAX_FLASHES_PER_SEC,
    use_numpy: bool | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    """Check WCAG 2.3.1 spatial-luminance flash limit (<= max_flashes per second)."""
    if max_flashes < 1:
        raise ValueError(f"max_flashes must be >= 1, got {max_flashes}")
    ffmpeg = which_fn("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    meta = _probe_video_meta(mp4_path, which_fn=which_fn)
    qw = max(8, meta["width"] // 4)
    qh = max(8, meta["height"] // 4)
    fps = float(meta["fps"])
    frame_bytes = qw * qh * 3
    proc = subprocess.Popen(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            f"scale={qw}:{qh}:flags=area",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    frames_rgb: list[bytes] = []
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frames_rgb.append(buf)
    finally:
        proc.stdout.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg flash decode failed (exit {rc}): {stderr_out}")
    if not frames_rgb:
        raise RuntimeError(f"no video frames decoded from {mp4_path}")

    want_np = _HAVE_NUMPY if use_numpy is None else (use_numpy and _HAVE_NUMPY)
    most_swings = (
        _flash_swings_from_frames_np(frames_rgb, qw, qh, fps)
        if want_np
        else _flash_swings_from_frames_py(frames_rgb, qw, qh, fps)
    )
    limit_swings = 2 * max_flashes
    passed = most_swings <= limit_swings
    return {
        "pass": passed,
        "mp4": str(mp4_path),
        "frames": len(frames_rgb),
        "fps": round(fps, 3),
        "most_swings_in_a_second": most_swings,
        "limit_swings_per_second": limit_swings,
        "max_flashes_per_second": max_flashes,
    }
