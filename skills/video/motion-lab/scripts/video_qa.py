#!/usr/bin/env python3
"""Inspect decoded video frames using Python's standard library and FFmpeg."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import count, islice
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryFile


@dataclass
class Video:
    width: int
    height: int
    fps: Fraction
    pix_fmt: str
    timestamps: list[float]
    fixed_size: bool


def probe(path: Path) -> Video:
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "V:0", "-show_frames",
        "-show_entries", "stream=width,height,avg_frame_rate,pix_fmt:frame=best_effort_timestamp_time,width,height",
        "-of", "json", str(path.resolve()),
    ]))
    if not data.get("streams"):
        raise ValueError("input has no video stream")
    stream = data["streams"][0]
    frames = data.get("frames", [])
    if not frames:
        raise ValueError("input has no decoded frames")
    try:
        fps = Fraction(stream["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError):
        fps = Fraction(0)
    width, height = int(stream["width"]), int(stream["height"])
    first = float(frames[0].get("best_effort_timestamp_time", 0))
    timestamps = [
        float(frame["best_effort_timestamp_time"]) - first if "best_effort_timestamp_time" in frame
        else float(i / fps) if fps > 0 else 0.0
        for i, frame in enumerate(frames)
    ]
    fixed_size = all((f.get("width"), f.get("height")) == (width, height) for f in frames)
    return Video(width, height, fps, stream.get("pix_fmt", ""), timestamps, fixed_size)


def ffmpeg(*args: str) -> list[str]:
    return ["ffmpeg", "-nostdin", "-v", "error", *args]


@contextmanager
def rgb_frames(inputs: list[str], width: int, height: int, *, filters: list[str], count: int):
    """Yield exactly count display-order rgb24 frames with bounded memory."""
    cmd = ffmpeg("-xerror", "-filter_threads", "1", *inputs, "-map", "0:V:0")
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += ["-frames:v", str(count), "-fps_mode", "passthrough", "-c:v", "rawvideo",
            "-threads:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    size = width * height * 3

    def read_frames(stream):
        for _ in range(count):
            frame = stream.read(size)
            if len(frame) != size:
                raise ValueError("FFmpeg returned fewer RGB frames than expected")
            yield frame

    with TemporaryFile() as stderr, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr) as proc:
        try:
            yield read_frames(proc.stdout)
            if proc.wait():
                raise ValueError("FFmpeg frame decode failed")
        except BaseException as exc:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            stderr.seek(0)
            detail = stderr.read().decode(errors="replace").strip()
            if detail and isinstance(exc, ValueError):
                raise ValueError(f"{exc}: {detail}") from exc
            raise


def video_input(path: Path) -> list[str]:
    return ["-noautorotate", "-i", str(path.resolve())]


def select_frames(indices: list[int]) -> str:
    return "select=" + "+".join(f"eq(n\\,{i})" for i in indices)


def tile_filter(w: int, h: int) -> str:
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1")


# Compact digits keep the contact sheets independent of fonts and FFmpeg drawtext.
DIGITS = dict(zip("0123456789:.-#", (
    ("111", "101", "101", "101", "111"), ("010", "110", "010", "010", "111"),
    ("111", "001", "111", "100", "111"), ("111", "001", "111", "001", "111"),
    ("101", "101", "111", "001", "001"), ("111", "100", "111", "001", "111"),
    ("111", "100", "111", "101", "111"), ("111", "001", "010", "010", "010"),
    ("111", "101", "111", "101", "111"), ("111", "101", "111", "001", "111"),
    ("0", "1", "0", "1", "0"), ("0", "0", "0", "0", "1"),
    ("000", "000", "111", "000", "000"), ("01010", "11111", "01010", "11111", "01010"),
)))


def timestamp(seconds: float) -> str:
    total_ms = round(seconds * 1000)
    sign = "-" if total_ms < 0 else ""
    minutes, millis = divmod(abs(total_ms), 60_000)
    return f"{sign}{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def sheet(path: Path, tiles: list[tuple[int, float, bytes]], cols: int, w: int, h: int) -> None:
    cols = min(cols, len(tiles))
    zoom = 2 if w < 320 else 3
    labels = [f"#{i} {timestamp(t)}" for i, t, _ in tiles]
    def label_width(label):
        return sum(len(DIGITS.get(c, ("00",))[0]) + 1 for c in label)

    # Narrow thumbnail options still get labels, with an expanded label band.
    if max(map(label_width, labels)) * zoom + 4 > w:
        zoom = 1
    cell_width = max(w, max(map(label_width, labels)) * zoom + 4)
    cell_height = h + 5 * zoom + 8
    width, height = cols * cell_width, math.ceil(len(tiles) / cols) * cell_height
    canvas = bytearray(width * height * 3)
    for pos, ((_, _, pixels), label) in enumerate(zip(tiles, labels)):
        row, col = divmod(pos, cols)
        x, y = col * cell_width, row * cell_height
        for dy in range(h):
            dest = ((y + dy) * width + x) * 3
            canvas[dest:dest + w * 3] = pixels[dy * w * 3:(dy + 1) * w * 3]
        x += 2
        for char in label:
            glyph = DIGITS.get(char, ("00",) * 5)
            for dy, dots in enumerate(glyph):
                for dx, dot in enumerate(dots):
                    if dot == "1":
                        for sy in range(zoom):
                            dest = ((y + h + 4 + dy * zoom + sy) * width + x + dx * zoom) * 3
                            canvas[dest:dest + zoom * 3] = b"\xff" * (zoom * 3)
            x += (len(glyph[0]) + 1) * zoom
    path.parent.mkdir(parents=True, exist_ok=True)
    is_png = path.suffix.lower() == ".png"
    enc_args = ("-c:v", "png", "-update", "1", "-f", "image2") if is_png else ("-q:v", "2", "-f", "mjpeg")
    subprocess.run(ffmpeg("-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size",
                          f"{width}x{height}", "-i", "pipe:0", "-frames:v", "1",
                          "-threads:v", "1", *enc_args, str(path.resolve())),
                   input=canvas, check=True)


def scan_pages(frames, args) -> None:
    page_size = args.cols * args.rows
    for page in count(1):
        tiles = list(islice(frames, page_size))
        if not tiles:
            break
        path = args.out / f"scan-{page:04}.jpg"
        sheet(path, tiles, args.cols, args.tile_w, args.tile_h)
        print(path)


def directory_frames(path: Path, fps: Fraction, w: int, h: int):
    files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"})
    if not files:
        raise ValueError("frames directory contains no PNG or JPEG images")
    numbered = all(re.fullmatch(r"[0-9]+", p.stem) for p in files)
    if numbered:
        files.sort(key=lambda p: int(p.stem))
    indices = [int(p.stem) for p in files] if numbered else list(range(len(files)))
    times = [float(i / fps) for i in indices]
    filters = [tile_filter(w, h)]
    start = indices[0]
    if all(p.name == f"{start + i:04}.png" for i, p in enumerate(files)):
        # Fast path for render.mjs sequences. Escape literal '%' in the directory.
        pattern = str(path.resolve()).replace("%", "%%") + "/%04d.png"
        inputs = ["-framerate", str(fps), "-start_number", str(start), "-i", pattern]
        with rgb_frames(inputs, w, h, filters=filters, count=len(files)) as frames:
            yield from zip(indices, times, frames)
    else:
        for idx, time, file in zip(indices, times, files):
            with rgb_frames(video_input(file), w, h, filters=filters, count=1) as frames:
                yield idx, time, next(frames)


def check_indices(indices: list[int], video: Video) -> None:
    if max(indices) >= len(video.timestamps):
        raise ValueError(f"frame index {max(indices)} is outside 0..{len(video.timestamps) - 1}")


def scan(args) -> None:
    w, h = args.tile_w, args.tile_h
    if args.input.is_dir():
        fps = args.fps
        if fps is None:
            manifest = args.input.parent / "manifest.json"
            fps = Fraction(str(json.loads(manifest.read_text())["fps"])) if manifest.is_file() else Fraction(24)
        if fps <= 0:
            raise ValueError("frames directory FPS must be positive")
        frames = directory_frames(args.input, fps, w, h)
        try:
            scan_pages(frames, args)
        finally:
            frames.close()
    else:
        if args.fps is not None:
            raise ValueError("--fps applies only to a frames directory")
        video = probe(args.input)
        with rgb_frames(video_input(args.input), w, h, filters=[tile_filter(w, h)],
                        count=len(video.timestamps)) as frames:
            scan_pages(((i, t, rgb) for i, (t, rgb) in enumerate(zip(video.timestamps, frames))), args)


def hero(args) -> None:
    if args.out.resolve() == args.input.resolve():
        raise ValueError("hero output must differ from the input")
    video = probe(args.input)
    indices = sorted(set(args.frames))
    check_indices(indices, video)
    w, h = args.tile_w, args.tile_h
    with rgb_frames(video_input(args.input), w, h,
                    filters=[select_frames(indices), tile_filter(w, h)], count=len(indices)) as frames:
        decoded = dict(zip(indices, frames))
    sheet(args.out, [(i, video.timestamps[i], decoded[i]) for i in args.frames], args.cols, w, h)
    print(args.out)


def srgb_linear(value: int) -> float:
    v = value / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


SRGB_LINEAR = tuple(srgb_linear(v) for v in range(256))


def lab_curve(value: float) -> float:
    delta = 6 / 29
    return math.cbrt(value) if value > delta ** 3 else value / (3 * delta ** 2) + 4 / 29


@lru_cache(maxsize=65536)
def pixel_lab(rgb: tuple[int, int, int]) -> tuple[float, float, float, float, float]:
    """8-bit sRGB to XYZ and Lab using the D65 reference white."""
    r, g, b = (SRGB_LINEAR[v] for v in rgb)
    x = lab_curve((0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047)
    y = lab_curve((0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.0000001)
    z = lab_curve((0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883)
    light, a, b_star = 116 * y - 16, 500 * (x - y), 200 * (y - z)
    luma = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255
    return light, a, b_star, math.hypot(a, b_star), luma


def frame_metrics(rgb: bytes) -> dict[str, float]:
    if not rgb or len(rgb) % 3:
        raise ValueError("expected a non-empty rgb24 frame")
    triples = iter(rgb)
    colors = Counter(zip(triples, triples, triples))
    pixels = len(rgb) // 3
    totals = [0.0] * 5
    histogram = Counter()
    for color, weight in colors.items():
        lab = pixel_lab(color)
        for i, value in enumerate(lab):
            totals[i] += value * weight
        histogram[lab[0]] += weight
    light, a, b, chroma, luma = (total / pixels for total in totals)
    sd_l = math.sqrt(sum((value - light) ** 2 * count for value, count in histogram.items()) / pixels)
    rank = (pixels + 19) // 20
    for p5 in sorted(histogram):
        rank -= histogram[p5]
        if rank <= 0:
            break
    return {"L*": light, "a*": a, "b*": b, "C*": chroma, "sd_L": sd_l, "p5_L": p5, "luma": luma}


def grade(args) -> int:
    video = probe(args.input)
    last = len(video.timestamps) - 1
    beats = sorted(set(args.beats if args.beats is not None else [0, last // 2, last]))
    check_indices(beats, video)
    errors = []
    if video.pix_fmt != "yuv420p":
        errors.append(f"pixel format {video.pix_fmt!r} must be yuv420p")
    if video.fps <= 0:
        errors.append("average frame rate must be positive")
    geometry_ok = video.width > 0 and video.height > 0 and video.fixed_size
    if not geometry_ok or video.width % 2 or video.height % 2:
        errors.append("resolution must be fixed, positive and even on both axes")
    report = {
        "stream": {"pixel_format": video.pix_fmt, "fps": float(video.fps), "fps_ratio": str(video.fps),
                   "width": video.width, "height": video.height, "frames": last + 1},
        "errors": errors, "beats": [],
    }
    if geometry_ok:
        indices = sorted({0, last, *beats})
        with rgb_frames(video_input(args.input), video.width, video.height,
                        filters=[select_frames(indices)], count=len(indices)) as frames:
            measured = {i: frame_metrics(rgb) for i, rgb in zip(indices, frames)}
        report["first_luma"], report["last_luma"] = measured[0]["luma"], measured[last]["luma"]
        for name, idx, minimum in (("first", 0, args.min_first_luma), ("last", last, args.min_last_luma)):
            if measured[idx]["luma"] < minimum:
                errors.append(f"{name} frame {idx} is blank: luma {measured[idx]['luma']:.4f} < {minimum:g}")
        for i in beats:
            metrics = measured[i]
            is_dark_key = metrics["L*"] < 50.0
            report["beats"].append({
                "frame": i,
                "time_s": video.timestamps[i],
                "polarity": "dark" if is_dark_key else "light",
                **metrics,
            })
            if is_dark_key and metrics["p5_L"] > args.max_dark_p5:
                errors.append(f"frame {i} washed-out blacks: p5_L {metrics['p5_L']:.2f} > {args.max_dark_p5:g}")
            if metrics["sd_L"] < args.min_sd_l:
                errors.append(f"frame {i} flatline contrast: sd_L {metrics['sd_L']:.2f} < {args.min_sd_l:g}")
    if getattr(args, "check_color", False):
        color_rep = probe_color_headers(args.input)
        report["color"] = color_rep
        errors.extend(color_rep["errors"])
    report["pass"] = not errors
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{'FAIL' if errors else 'PASS'} {video.width}x{video.height} {video.fps} fps {video.pix_fmt}")
        for beat in report["beats"]:
            numbers = " ".join(f"{key}={beat[key]:.2f}" for key in ("L*", "a*", "b*", "C*", "sd_L", "p5_L"))
            print(f"frame {beat['frame']} @ {timestamp(beat['time_s'])}  {numbers}")
        for error in errors:
            print(error)
    return int(bool(errors))


def _block_means(rgb: bytes, width: int, height: int, block: int) -> list[tuple[float, float, float]]:
    bw, bh = width // block, height // block
    area = float(block * block)
    out: list[tuple[float, float, float]] = []
    for by in range(bh):
        y0 = by * block
        for bx in range(bw):
            x0 = bx * block
            rs = gs = bs = 0
            for dy in range(block):
                row = ((y0 + dy) * width + x0) * 3
                for dx in range(block):
                    p = row + dx * 3
                    rs += rgb[p]
                    gs += rgb[p + 1]
                    bs += rgb[p + 2]
            out.append((rs / area, gs / area, bs / area))
    return out


def _block_diff(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return (abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])) / 3.0


def _validate_pops_thresholds(sudden: float, still: float, cut: float) -> None:
    if not (math.isfinite(sudden) and math.isfinite(still) and math.isfinite(cut)):
        raise ValueError("pops thresholds (sudden, still, cut) must be finite numbers")
    if still <= 0.0 or sudden <= still or sudden >= 255.0:
        raise ValueError(f"invalid thresholds: require 0 < still ({still}) < sudden ({sudden}) < 255")
    if not (0.0 <= cut <= 1.0):
        raise ValueError(f"invalid --cut ({cut}): must lie within [0.0, 1.0]")


def pops(args) -> int:
    """Detect single-frame visual Flash/Step discontinuities via 8x8 block 3/4-frame windows."""
    _validate_pops_thresholds(args.sudden, args.still, args.cut)
    video = probe(args.input)
    if video.fps <= 0 or video.width <= 0 or video.height <= 0:
        raise ValueError("video must have positive fps and dimensions")
    block = args.block
    grid_w = max(block, (args.grid_w // block) * block)
    grid_h = max(block, (args.grid_h // block) * block)
    total_blocks = (grid_w // block) * (grid_h // block)
    vf = [f"scale={grid_w}:{grid_h}:flags=area"]

    flashes: list[dict[str, object]] = []
    steps: list[dict[str, object]] = []
    prev2_b = prev_b = cur_b = None
    frames_checked = 0
    with rgb_frames(video_input(args.input), grid_w, grid_h, filters=vf, count=len(video.timestamps)) as decoded:
        for idx, rgb in enumerate(decoded):
            frames_checked += 1
            next_b = _block_means(rgb, grid_w, grid_h, block)
            if prev_b is not None and cur_b is not None:
                cur_idx = idx - 1
                d_prev = [_block_diff(prev_b[i], cur_b[i]) for i in range(total_blocks)]
                d_next = [_block_diff(cur_b[i], next_b[i]) for i in range(total_blocks)]
                cut_prev_frac = sum(1 for d in d_prev if d > args.sudden) / total_blocks
                cut_next_frac = sum(1 for d in d_next if d > args.sudden) / total_blocks
                t_sec = round(video.timestamps[cur_idx] if cur_idx < len(video.timestamps) else cur_idx / float(video.fps), 4)
                if cut_prev_frac <= args.cut and cut_next_frac <= args.cut:
                    d_span = [_block_diff(prev_b[i], next_b[i]) for i in range(total_blocks)]
                    flash_blocks = sum(
                        1 for i in range(total_blocks)
                        if d_prev[i] > args.sudden and d_next[i] > args.sudden and d_span[i] < args.still
                    )
                    if flash_blocks >= args.min_flash_blocks:
                        flashes.append({"frame": cur_idx, "time_s": t_sec, "kind": "flash", "blocks": flash_blocks})
                if cut_prev_frac <= args.cut and prev2_b is not None:
                    d_pre = [_block_diff(prev2_b[i], prev_b[i]) for i in range(total_blocks)]
                    step_blocks = sum(
                        1 for i in range(total_blocks)
                        if d_pre[i] < args.still and d_prev[i] > args.sudden and d_next[i] < args.still
                    )
                    if step_blocks >= args.min_step_blocks:
                        steps.append({"frame": cur_idx, "time_s": t_sec, "kind": "step", "blocks": step_blocks})
            prev2_b, prev_b, cur_b = prev_b, cur_b, next_b

    flash_evaluated = frames_checked >= 3
    step_evaluated = frames_checked >= 4
    insufficient_frames = not (flash_evaluated and step_evaluated)
    clean = (not insufficient_frames) and len(flashes) == 0 and len(steps) == 0
    report = {
        "input": str(args.input),
        "frames_checked": frames_checked,
        "evaluated": {"flash": flash_evaluated, "step": step_evaluated},
        "insufficient_frames": insufficient_frames,
        "grid": {"width": grid_w, "height": grid_h, "block": block, "blocks": total_blocks},
        "thresholds": {
            "sudden": args.sudden,
            "still": args.still,
            "cut": args.cut,
            "min_flash_blocks": args.min_flash_blocks,
            "min_step_blocks": args.min_step_blocks,
        },
        "flash_count": len(flashes),
        "step_count": len(steps),
        "flash_events": flashes,
        "step_events": steps,
        "pass": clean,
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "PASS" if clean else ("INSUFFICIENT_FRAMES" if insufficient_frames else "POPS")
        print(f"{status} {args.input}: {frames_checked} frames, {len(flashes)} flashes, {len(steps)} steps")
        for ev in flashes + steps:
            print(f"  {ev['kind']} frame {ev['frame']} ({ev['time_s']:.3f}s): {ev['blocks']} blocks")
    return 1 if (args.fail_on_pop and not clean) else 0


def blend_onion_frames(frames: list[bytes]) -> bytes:
    """Blend ordered RGB24 frames with monotonic weights (earlier fainter, latest strongest)."""
    if not frames:
        raise ValueError("onion requires at least one frame")
    n_bytes = len(frames[0])
    if any(len(f) != n_bytes for f in frames):
        raise ValueError("all onion frames must share the same byte length")
    m = len(frames)
    if m == 1:
        return bytes(frames[0])
    weights = [0.20 + 0.80 * ((k / (m - 1)) ** 1.5) for k in range(m)]
    w_sum = sum(weights)
    norm_w = [w / w_sum for w in weights]
    out = bytearray(n_bytes)
    for i in range(n_bytes):
        acc = 0.0
        for k in range(m):
            acc += frames[k][i] * norm_w[k]
        out[i] = int(acc + 0.5)
    return bytes(out)


def onion(args) -> int:
    """Render an alpha-weighted multi-frame trajectory PNG/JPG across [from_frame, to_frame]."""
    raw_ext = args.out.suffix.lower()
    if raw_ext not in (".png", ".jpg", ".jpeg"):
        raise ValueError(f"onion --out must end in .png, .jpg, or .jpeg (got {args.out.name!r})")
    out_path = args.out.resolve()
    ext = out_path.suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg"):
        raise ValueError(f"onion --out target must end in .png, .jpg, or .jpeg (got {out_path.name!r})")
    in_path = args.input.resolve()
    if in_path == out_path or (out_path.exists() and os.path.samefile(in_path, out_path)):
        raise ValueError(f"refusing to overwrite input {args.input} with onion output {args.out}")
    video = probe(args.input)
    n_frames = len(video.timestamps)
    if n_frames == 0:
        raise ValueError("video has no frames")
    start = args.from_frame
    end = n_frames - 1 if args.to_frame is None else args.to_frame
    if start < 0 or end < start or end >= n_frames:
        raise ValueError(f"frame range [{start}, {end}] outside 0..{n_frames - 1}")
    span = end - start + 1
    count_n = min(args.samples, span)
    if count_n == 1:
        indices = [start]
    else:
        indices = sorted({start + round(i * (end - start) / (count_n - 1)) for i in range(count_n)})
    w, h = args.width, args.height
    vf = [select_frames(indices), tile_filter(w, h)]
    with rgb_frames(video_input(args.input), w, h, filters=vf, count=len(indices)) as decoded:
        frames = list(decoded)
    if not frames:
        raise ValueError("no frames decoded for onion trajectory")
    blended = blend_onion_frames(frames)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    is_png = ext == ".png"
    enc_args = ("-c:v", "png", "-update", "1", "-f", "image2") if is_png else ("-q:v", "2", "-f", "mjpeg")
    subprocess.run(
        ffmpeg("-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size",
               f"{w}x{h}", "-i", "pipe:0", "-frames:v", "1", "-threads:v", "1", *enc_args, str(out_path)),
        input=blended,
        check=True,
    )
    if args.json:
        print(json.dumps({"input": str(args.input), "out": str(out_path), "width": w, "height": h, "frames": indices}, indent=2))
    return 0



def _parse_h264_vui(trace_text: str) -> dict[str, int] | None:
    """Extract first coded SPS/VUI color fields from ffmpeg trace_headers stderr."""
    fields = {}
    for key in ("video_full_range_flag", "colour_primaries", "transfer_characteristics", "matrix_coefficients"):
        m = re.search(rf"\b{key}\s+(?:[01]+\s*=\s*|=\s*)(\d+)", trace_text)
        if m is not None:
            fields[key] = int(m.group(1))
    return fields or None


def probe_color_headers(path: Path) -> dict:
    """Verify progressive Rec.709 limited-range tags, 1:1 SAR, and H.264 VUI consistency.

    Adapted from MIT-licensed Leonxlnx/cinetic (cinetic-studio review.py:color_headers).
    """
    resolved = str(path.resolve())
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "V:0",
        "-show_entries",
        "stream=codec_name,pix_fmt,color_range,color_primaries,color_space,color_transfer,sample_aspect_ratio",
        "-of", "json", resolved,
    ]))
    if not data.get("streams"):
        raise ValueError("input has no video stream")
    stream = data["streams"][0]
    codec = stream.get("codec_name", "")
    pix_fmt = stream.get("pix_fmt", "")
    color_range = stream.get("color_range") or "unspecified"
    color_primaries = stream.get("color_primaries") or "unspecified"
    color_space = stream.get("color_space") or "unspecified"
    color_transfer = stream.get("color_transfer") or "unspecified"
    sar = stream.get("sample_aspect_ratio") or "unspecified"

    errors: list[str] = []
    if pix_fmt != "yuv420p":
        errors.append(f"pixel format {pix_fmt!r} must be yuv420p")
    if color_range != "tv":
        errors.append(f"color_range is {color_range!r}, expected 'tv'")
    if color_primaries != "bt709":
        errors.append(f"color_primaries is {color_primaries!r}, expected 'bt709'")
    if color_space != "bt709":
        errors.append(f"color_space is {color_space!r}, expected 'bt709'")
    if color_transfer != "bt709":
        errors.append(f"color_transfer is {color_transfer!r}, expected 'bt709'")
    if sar != "1:1":
        errors.append(f"sample_aspect_ratio is {sar!r}, expected '1:1'")

    vui: dict[str, int] | None = None
    if codec == "h264":
        proc = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "info", "-i", resolved, "-map", "0:V:0",
             "-frames:v", "1", "-c:v", "copy", "-bsf:v", "trace_headers", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", check=False,
        )
        if proc.returncode != 0:
            raise ValueError(f"FFmpeg trace_headers failed: {proc.stderr.strip()}")
        vui = _parse_h264_vui(proc.stderr)
        expected_vui = {
            "video_full_range_flag": 0,
            "colour_primaries": 1,
            "transfer_characteristics": 1,
            "matrix_coefficients": 1,
        }
        if vui is None:
            errors.append("H.264 bitstream VUI color headers missing")
        else:
            for k, want in expected_vui.items():
                got = vui.get(k)
                if got != want:
                    errors.append(f"H.264 VUI {k} is {got!r}, expected {want}")

    return {
        "pass": not errors,
        "codec": codec,
        "pixel_format": pix_fmt,
        "stream": {
            "color_range": color_range,
            "color_primaries": color_primaries,
            "color_space": color_space,
            "color_transfer": color_transfer,
            "sample_aspect_ratio": sar,
        },
        "vui": vui,
        "errors": errors,
    }


def color(args) -> int:
    report = probe_color_headers(args.input)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "PASS" if report["pass"] else "FAIL"
        s = report["stream"]
        print(f"{status} {report['codec']} {report['pixel_format']} range={s['color_range']} bt709={s['color_primaries']}/{s['color_space']}/{s['color_transfer']} sar={s['sample_aspect_ratio']}")
        for err in report["errors"]:
            print(err)
    return 0 if report["pass"] else 1


def _validate_tempo_thresholds(args) -> None:
    for name, val, lo, hi, strict_lo in (
        ("--min-change", args.min_change, 0.0, 1.0, True),
        ("--tail", args.tail, 0.0, 3600.0, False),
        ("--max-lull-s", args.max_lull_s, 0.0, 3600.0, True),
        ("--pixel-threshold", float(args.pixel_threshold), 0.0, 254.0, False),
    ):
        if not math.isfinite(val):
            raise ValueError(f"{name} must be finite")
        if (val <= lo if strict_lo else val < lo) or val > hi:
            raise ValueError(f"{name} must be in {('(' if strict_lo else '[')}{lo:g}, {hi:g}]")


def _changed_area_200ms(a: bytes, b: bytes, w: int, h: int, thresh: int) -> tuple[float, float, float]:
    """Fraction of pixels differing by >thresh on any RGB channel (whole, center 50%, outer)."""
    y0, y1 = h // 4, h - h // 4
    x0, x1 = w // 4, w - w // 4
    total_changed = 0
    center_changed = 0
    center_pixels = (y1 - y0) * (x1 - x0)
    total_pixels = w * h
    row_stride = w * 3
    for y in range(h):
        in_y = y0 <= y < y1
        row_off = y * row_stride
        for x in range(w):
            p = row_off + x * 3
            if (
                abs(a[p] - b[p]) > thresh
                or abs(a[p + 1] - b[p + 1]) > thresh
                or abs(a[p + 2] - b[p + 2]) > thresh
            ):
                total_changed += 1
                if in_y and x0 <= x < x1:
                    center_changed += 1
    outer_pixels = max(1, total_pixels - center_pixels)
    outer_changed = total_changed - center_changed
    return (
        round(total_changed / total_pixels, 5),
        round(center_changed / max(1, center_pixels), 5),
        round(outer_changed / outer_pixels, 5),
    )


def tempo(args) -> int:
    """Detect sustained visual lulls via 200ms frame-delta sampling (10 Hz, tail-protected).

    Adapted from MIT-licensed Leonxlnx/cinetic (cinetic-studio tempo.py).
    """
    _validate_tempo_thresholds(args)
    video = probe(args.input)
    if video.fps <= 0 or not video.timestamps:
        raise ValueError("input must have positive frame rate and decoded frames")
    duration = video.timestamps[-1] + float(1 / video.fps)
    w, h = args.grid_w, args.grid_h
    frame_bytes = w * h * 3

    cmd = ffmpeg(
        "-xerror", "-filter_threads", "1", *video_input(args.input),
        "-map", "0:V:0", "-vf", f"fps=10,scale={w}:{h}:flags=area",
        "-c:v", "rawvideo", "-threads:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    )
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        raise ValueError(f"FFmpeg tempo decode failed: {proc.stderr.decode(errors='replace').strip()}")
    raw = proc.stdout
    n_samples = len(raw) // frame_bytes
    frames = [raw[i * frame_bytes:(i + 1) * frame_bytes] for i in range(n_samples)]

    insufficient = n_samples < 3
    body_end = max(0.0, duration - args.tail)
    samples: list[dict] = []
    for i in range(2, n_samples):
        t_s = round(i * 0.1, 2)
        if t_s > body_end + 1e-6:
            break
        area, center, outside = _changed_area_200ms(frames[i - 2], frames[i], w, h, args.pixel_threshold)
        samples.append({"t": t_s, "area": area, "center": center, "outside": outside})

    if not samples:
        insufficient = True

    quiet_runs: list[dict] = []
    run_start: int | None = None
    for idx, s in enumerate(samples):
        is_quiet = s["area"] < args.min_change
        if is_quiet and run_start is None:
            run_start = idx
        elif not is_quiet and run_start is not None:
            seg = samples[run_start:idx]
            dur_s = round(len(seg) * 0.1, 2)
            quiet_runs.append({
                "start_s": seg[0]["t"],
                "end_s": round(seg[-1]["t"] + 0.1, 2),
                "duration_s": dur_s,
                "mean_area": round(sum(x["area"] for x in seg) / len(seg), 5),
                "peak_area": max(x["area"] for x in seg),
            })
            run_start = None
    if run_start is not None:
        seg = samples[run_start:]
        dur_s = round(len(seg) * 0.1, 2)
        quiet_runs.append({
            "start_s": seg[0]["t"],
            "end_s": round(seg[-1]["t"] + 0.1, 2),
            "duration_s": dur_s,
            "mean_area": round(sum(x["area"] for x in seg) / len(seg), 5),
            "peak_area": max(x["area"] for x in seg),
        })

    longest_lull_s = max((r["duration_s"] for r in quiet_runs), default=0.0)
    areas = sorted(s["area"] for s in samples)
    median_area = areas[len(areas) // 2] if areas else 0.0
    quiet_fraction = round(sum(1 for s in samples if s["area"] < args.min_change) / len(samples), 4) if samples else 1.0
    clean = (not insufficient) and (longest_lull_s <= args.max_lull_s + 1e-9)

    report = {
        "pass": clean,
        "duration_s": round(duration, 3),
        "body_seconds": round(body_end, 3),
        "tail_ignored_s": args.tail,
        "samples_evaluated": len(samples),
        "insufficient_frames": insufficient,
        "median_area": median_area,
        "quiet_fraction": quiet_fraction,
        "longest_lull_s": longest_lull_s,
        "max_lull_s": args.max_lull_s,
        "min_change": args.min_change,
        "quiet_runs": quiet_runs,
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "PASS" if clean else "FAIL"
        print(f"{status} tempo body={body_end:.2f}s (tail={args.tail:.2f}s) median_area={median_area:.4f} quiet={quiet_fraction*100:.1f}% longest_lull={longest_lull_s:.2f}s/{args.max_lull_s:.2f}s")
        for r in quiet_runs:
            print(f"  lull {r['start_s']:.1f}s-{r['end_s']:.1f}s ({r['duration_s']:.1f}s) mean={r['mean_area']:.4f}")
    return 1 if (args.fail_on_lull and not clean) else 0


def positive_int(value: str) -> int:
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return result


def frame_indices(value: str) -> list[int]:
    if not re.fullmatch(r"[0-9]+(?:\s*,\s*[0-9]+)*", value.strip()):
        raise argparse.ArgumentTypeError("expected comma-separated non-negative frame indices")
    return [int(i) for i in value.split(",")]


def positive_fps(value: str) -> Fraction:
    try:
        fps = Fraction(value)
        if fps > 0:
            return fps
    except (ValueError, ZeroDivisionError):
        pass
    raise argparse.ArgumentTypeError("must be a positive frame rate")


def add_sheet_args(parser, *, cols: int, w: int, h: int):
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cols", type=positive_int, default=cols)
    parser.add_argument("--tile-w", type=positive_int, default=w)
    parser.add_argument("--tile-h", type=positive_int, default=h)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan_cli = sub.add_parser("scan", help="page through every frame of a video or directory")
    scan_cli.add_argument("input", type=Path)
    add_sheet_args(scan_cli, cols=18, w=160, h=90)
    scan_cli.add_argument("--rows", type=positive_int, default=12)
    scan_cli.add_argument("--fps", type=positive_fps, help="frames directory FPS (manifest FPS or 24 by default)")
    hero_cli = sub.add_parser("hero", help="make a high-resolution sheet of selected frames")
    hero_cli.add_argument("input", type=Path)
    hero_cli.add_argument("--frames", type=frame_indices, required=True)
    add_sheet_args(hero_cli, cols=4, w=480, h=270)
    grade_cli = sub.add_parser("grade", help="measure delivery format, endpoint luma and beat contrast")
    grade_cli.add_argument("input", type=Path)
    grade_cli.add_argument("--beats", type=frame_indices)
    grade_cli.add_argument("--min-first-luma", type=float, default=0.02)
    grade_cli.add_argument("--min-last-luma", type=float, default=0.02)
    grade_cli.add_argument("--max-dark-p5", type=float, default=38)
    grade_cli.add_argument("--min-sd-l", type=float, default=1, help="minimum per-beat lightness deviation")
    grade_cli.add_argument("--check-color", action="store_true", help="enforce Rec.709 tv tags, 1:1 SAR, and H.264 VUI match")
    grade_cli.add_argument("--json", action="store_true")
    color_cli = sub.add_parser("color", help="verify Rec.709 limited-range tags, 1:1 SAR, and H.264 bitstream VUI consistency")
    color_cli.add_argument("input", type=Path)
    color_cli.add_argument("--json", action="store_true")
    tempo_cli = sub.add_parser("tempo", help="detect sustained visual lulls via 200ms frame-delta sampling with tail protection")
    tempo_cli.add_argument("input", type=Path)
    tempo_cli.add_argument("--tail", type=float, default=1.2, help="closing seconds ignored for logo holds (default: 1.2)")
    tempo_cli.add_argument("--min-change", type=float, default=0.01, help="fraction of changed pixels below which a sample is quiet (default: 0.01)")
    tempo_cli.add_argument("--max-lull-s", type=float, default=3.0, help="maximum allowed sustained quiet run in seconds (default: 3.0)")
    tempo_cli.add_argument("--pixel-threshold", type=int, default=16, help="per-channel 8-bit RGB delta threshold (default: 16)")
    tempo_cli.add_argument("--grid-w", type=positive_int, default=192)
    tempo_cli.add_argument("--grid-h", type=positive_int, default=108)
    tempo_cli.add_argument("--fail-on-lull", action="store_true")
    tempo_cli.add_argument("--json", action="store_true")
    pops_cli = sub.add_parser("pops", help="detect single-frame visual Flash/Step discontinuities via 8x8 block diffs")
    pops_cli.add_argument("input", type=Path)
    pops_cli.add_argument("--grid-w", type=positive_int, default=320)
    pops_cli.add_argument("--grid-h", type=positive_int, default=180)
    pops_cli.add_argument("--block", type=positive_int, default=8)
    pops_cli.add_argument("--sudden", type=float, default=20.0)
    pops_cli.add_argument("--still", type=float, default=3.0)
    pops_cli.add_argument("--cut", type=float, default=0.30)
    pops_cli.add_argument("--min-flash-blocks", type=positive_int, default=2)
    pops_cli.add_argument("--min-step-blocks", type=positive_int, default=4)
    pops_cli.add_argument("--fail-on-pop", action="store_true")
    pops_cli.add_argument("--json", action="store_true")
    onion_cli = sub.add_parser("onion", help="blend sampled frames over a range into one motion trajectory image")
    onion_cli.add_argument("input", type=Path)
    onion_cli.add_argument("--from", dest="from_frame", type=int, default=0)
    onion_cli.add_argument("--to", dest="to_frame", type=int, default=None)
    onion_cli.add_argument("--samples", type=positive_int, default=8)
    onion_cli.add_argument("--width", type=positive_int, default=960)
    onion_cli.add_argument("--height", type=positive_int, default=540)
    onion_cli.add_argument("--out", required=True, type=Path)
    onion_cli.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "grade":
        for option, upper in (("min_first_luma", 1), ("min_last_luma", 1), ("max_dark_p5", 100), ("min_sd_l", 50)):
            if not 0 <= getattr(args, option) <= upper:
                parser.error(f"--{option.replace('_', '-')} must be between 0 and {upper}")
    try:
        for tool in ("ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                raise ValueError(f"{tool} is required on PATH")
        if args.command == "grade":
            return grade(args)
        if args.command == "color":
            return color(args)
        if args.command == "tempo":
            return tempo(args)
        if args.command == "pops":
            return pops(args)
        if args.command == "onion":
            return onion(args)
        if args.command == "scan":
            scan(args)
        else:
            hero(args)
        return 0
    except (ValueError, OSError, KeyError, ZeroDivisionError, subprocess.CalledProcessError) as exc:
        print(f"video_qa: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
