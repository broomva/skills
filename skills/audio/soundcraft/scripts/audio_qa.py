#!/usr/bin/env python3
"""Measure a rendered mix, make a visual audio sheet, or pad a sidechain bed."""

from __future__ import annotations

import argparse
from array import array
from dataclasses import dataclass
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile


PCM_FULL_SCALE = 32768
CLIP_LEVEL = 32735
MAX_DC_OFFSET = 0.01
MIN_RMS_DBFS = -60.0
MIN_MEDIAN_SNR_DB = 4.2
MIN_P15_SNR_DB = 1.2
MAX_STEM_SHORTFALL_S = 0.25
MAX_PEAK_TIME_FRAC = 0.88
DEFAULT_MAX_MONO_FOLD_DB = 6.0
DEFAULT_MAX_SMALL_SPEAKER_DROP_LU = 8.0
MONO_FOLD_MIN_POWER = 10 ** (-42.0 / 10.0)
SMALL_SPEAKER_FILTER_STEREO = "pan=mono|c0=0.5*c0+0.5*c1,highpass=f=280,lowpass=f=6400"
SMALL_SPEAKER_FILTER_MULTI = "aresample=ochl=mono:rematrix_maxval=1,highpass=f=280,lowpass=f=6400"
SMALL_SPEAKER_FILTER_MONO = "highpass=f=280,lowpass=f=6400"
SNR_RATE = 48000
DBFS_FLOOR = -120.0


class UsageError(Exception):
    """An input or a required tool cannot be used."""


def run(*command: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, LC_ALL="C", AV_LOG_FORCE_NOCOLOR="1")
    result = subprocess.run(command, capture_output=True, env=env)
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise UsageError(f"{command[0]} failed: {detail[-2000:]}")
    return result


def ffmpeg(*args: str, loglevel: str = "error") -> subprocess.CompletedProcess:
    return run("ffmpeg", "-nostdin", "-hide_banner", "-loglevel", loglevel, *args)


@dataclass(frozen=True)
class Audio:
    index: int
    rate: int
    channels: int
    start: float


@dataclass(frozen=True)
class Video:
    index: int
    duration: float
    start: float


def optional_number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def packet_bounds(path: Path, index: int) -> tuple[float, float]:
    # Some containers (e.g. Matroska) omit stream duration in their headers.
    result = run(
        "ffprobe", "-v", "error", "-select_streams", str(index),
        "-show_entries", "packet=pts_time,duration_time", "-of", "json", str(path),
    )
    starts, ends = [], []
    for packet in json.loads(result.stdout).get("packets", []):
        start = optional_number(packet.get("pts_time"))
        duration = optional_number(packet.get("duration_time"))
        if start is not None:
            starts.append(start)
            ends.append(start + (duration or 0.0))
    if not starts:
        raise UsageError(f"cannot measure video timestamps in {path}")
    # When packets omit their duration, infer the last frame interval from
    # adjacent presentation timestamps. Packet order need not be display order.
    last = max(starts)
    end = max(ends)
    if end == last:
        previous = max((start for start in starts if start < last), default=last)
        end += last - previous
    return min(starts), end


def probe(path: Path, *, include_video: bool = False) -> tuple[Audio, Video | None]:
    result = run("ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path))
    streams = json.loads(result.stdout).get("streams", [])
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    if audio is None:
        raise UsageError(f"{path} has no audio stream")
    rate = int(audio.get("sample_rate") or 0)
    channels = int(audio.get("channels") or 0)
    if rate <= 0 or channels <= 0:
        raise UsageError(f"cannot read audio rate and channels in {path}")
    sound = Audio(audio["index"], rate, channels, optional_number(audio.get("start_time")) or 0.0)
    if not include_video:
        return sound, None

    video = next(
        (s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")),
        None,
    )
    if video is None:
        return sound, None
    index = video["index"]
    start = optional_number(video.get("start_time"))
    duration = optional_number(video.get("duration"))
    if duration is None or duration <= 0:
        start, end = packet_bounds(path, index)
        duration = end - start
    if duration <= 0:
        raise UsageError(f"cannot measure video duration in {path}")
    return sound, Video(index, duration, start or 0.0)


def decode(path: Path, audio: Audio, *, floating: bool = False, rate: int | None = None) -> array:
    encoding, kind = ("f32", "f") if floating else ("s16", "h")
    args = ["-ar", str(rate)] if rate is not None else []
    result = ffmpeg(
        "-i", str(path), "-map", f"0:{audio.index}", *args,
        "-c:a", f"pcm_{encoding}le", "-f", f"{encoding}le", "-",
    )
    pcm = array(kind)
    pcm.frombytes(result.stdout)
    if sys.byteorder != "little":
        pcm.byteswap()
    if not pcm or len(pcm) % audio.channels:
        raise UsageError(f"{path} did not decode to complete audio frames")
    return pcm


def loudness(path: Path, audio: Audio) -> dict[str, float]:
    result = ffmpeg(
        "-nostats", "-i", str(path), "-map", f"0:{audio.index}",
        "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-",
        loglevel="info",
    )
    report = result.stderr.decode(errors="replace").rsplit("Summary:", 1)[-1]
    values = {}
    for key, label, unit in (
        ("integrated_lufs", "I", "LUFS"),
        ("true_peak_dbtp", "Peak", "dBFS"),
        ("lra_lu", "LRA", "LU"),
    ):
        match = re.search(rf"^\s*{label}:\s+(\S+)\s+{unit}\b", report, re.MULTILINE)
        if match is None:
            raise UsageError(f"cannot read {label} from the FFmpeg ebur128 summary")
        values[key] = float(match[1])
    return values


def square_sum(samples: array) -> float:
    return sum(sample * sample for sample in samples)


def dbfs(mean_square: float) -> float:
    if mean_square <= 10 ** (DBFS_FLOOR / 10):
        return DBFS_FLOOR
    return 10 * math.log10(mean_square)


def peak_time(pcm: array, audio: Audio) -> float:
    """Center of the loudest one-second RMS window, searched every 20 ms."""
    window = min(len(pcm), audio.rate * audio.channels)
    hop = max(1, round(audio.rate * 0.02)) * audio.channels
    last = len(pcm) - window
    start = best_start = 0
    energy = best_energy = square_sum(pcm[:window])
    while start < last:
        following = min(start + hop, last)
        energy += square_sum(pcm[start + window:following + window])
        energy -= square_sum(pcm[start:following])
        if energy > best_energy:
            best_start, best_energy = following, energy
        start = following
    return (best_start + window / 2) / len(pcm)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower, upper = math.floor(index), math.ceil(index)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def frame_levels(path: Path) -> list[float]:
    audio, _ = probe(path)
    pcm = decode(path, audio, floating=True, rate=SNR_RATE)
    frame = SNR_RATE // 50 * audio.channels
    levels = [dbfs(square_sum(pcm[start:start + frame]) / frame)
              for start in range(0, len(pcm) - frame + 1, frame)]
    if any(not math.isfinite(level) for level in levels):
        raise UsageError(f"{path} contains nonfinite audio samples")
    return levels


def speech_snr(voice: Path, bed: Path) -> dict:
    voice_levels = frame_levels(voice)
    bed_levels = frame_levels(bed)
    noise_floor = percentile(voice_levels, 0.20) if voice_levels else None
    active = []
    if noise_floor is not None:
        active = [
            index for index, voice_db in enumerate(voice_levels)
            if voice_db > noise_floor + 12 and voice_db > -42
        ]
    differences = [voice_levels[index] - bed_levels[index] for index in active if index < len(bed_levels)]
    return {
        "voice_noise_floor_dbfs": noise_floor,
        "active_speech_frames": len(active),
        "covered_speech_frames": len(differences),
        "median_snr_db": statistics.median(differences) if differences else None,
        "p15_snr_db": percentile(differences, 0.15) if differences else None,
    }



def mono_fold_loss(pcm: array, audio: Audio) -> tuple[float, float | None]:
    """Worst multi-channel-to-mono fold-down power cancellation (dB) across 100 ms blocks.

    Adapted from MIT-licensed Leonxlnx/cinetic (cinetic-studio listen.py).
    Skips quiet blocks below -42 dBFS average per-channel power; returns (0.0, None) for mono.
    """
    ch = audio.channels
    if ch == 1:
        return 0.0, None
    if ch < 1:
        raise UsageError(f"unsupported channel count {ch}")
    inv_ch = 1.0 / ch
    block_frames = max(1, round(audio.rate * 0.1))
    total_frames = len(pcm) // ch
    worst_db = 0.0
    worst_at: float | None = None
    for start in range(0, total_frames, block_frames):
        end = min(total_frames, start + block_frames)
        n = end - start
        if n <= 0:
            continue
        chan_sq = 0.0
        mono_sq = 0.0
        if ch == 2:
            for i in range(start * 2, end * 2, 2):
                l = pcm[i]
                r = pcm[i + 1]
                chan_sq += 0.5 * (l * l + r * r)
                m = 0.5 * (l + r)
                mono_sq += m * m
        else:
            for f in range(start, end):
                base = f * ch
                s_sum = 0.0
                for c in range(ch):
                    v = pcm[base + c]
                    chan_sq += inv_ch * (v * v)
                    s_sum += v
                m = inv_ch * s_sum
                mono_sq += m * m
        avg_p = chan_sq / n
        if avg_p <= MONO_FOLD_MIN_POWER:
            continue
        mono_p = mono_sq / n
        loss_db = max(0.0, 10.0 * math.log10(avg_p / max(mono_p, 1e-12)))
        if loss_db > worst_db:
            worst_db = loss_db
            worst_at = round(start / audio.rate, 2)
    return round(worst_db, 2), worst_at


def small_speaker_loudness(path: Path, audio: Audio) -> dict[str, float]:
    """Measure integrated LUFS and true peak through a 280-6400 Hz mono small-speaker monitor."""
    filt = SMALL_SPEAKER_FILTER_STEREO if audio.channels == 2 else (SMALL_SPEAKER_FILTER_MULTI if audio.channels > 2 else SMALL_SPEAKER_FILTER_MONO)
    result = ffmpeg(
        "-nostats", "-i", str(path), "-map", f"0:{audio.index}",
        "-af", f"{filt},ebur128=peak=true:framelog=verbose", "-f", "null", "-",
        loglevel="info",
    )
    report = result.stderr.decode(errors="replace").rsplit("Summary:", 1)[-1]
    values = {}
    for key, label_name, unit in (
        ("small_speaker_lufs", "I", "LUFS"),
        ("small_speaker_true_peak_dbtp", "Peak", "dBFS"),
    ):
        match = re.search(rf"^\s*{label_name}:\s+(\S+)\s+{unit}\b", report, re.MULTILINE)
        if match is None:
            raise UsageError(f"cannot read small-speaker {label_name} from FFmpeg ebur128 summary")
        values[key] = float(match[1])
    return values


def check_stem(path: Path, expected_dur: float | None) -> dict:
    audio, _ = probe(path)
    pcm = decode(path, audio, floating=True)
    peak = max(abs(sample) if math.isfinite(sample) else math.inf for sample in pcm)
    duration = len(pcm) / (audio.channels * audio.rate)
    result = {
        "path": str(path),
        "duration_s": duration,
        "peak_amplitude": peak if math.isfinite(peak) else None,
        "peak_passed": peak < 0.999,
    }
    if expected_dur is not None:
        result["shortfall_s"] = max(0.0, expected_dur - duration)
        result["duration_passed"] = duration >= expected_dur - MAX_STEM_SHORTFALL_S
    return result


def check(args: argparse.Namespace) -> int:
    audio, video = probe(args.media_path, include_video=True)
    pcm = decode(args.media_path, audio)
    duration = len(pcm) / (audio.channels * audio.rate)
    clipped = sum(abs(sample) >= CLIP_LEVEL for sample in pcm)
    dc = [sum(pcm[channel::audio.channels]) / (len(pcm) // audio.channels * PCM_FULL_SCALE)
          for channel in range(audio.channels)]
    rms = dbfs(square_sum(pcm) / (len(pcm) * PCM_FULL_SCALE ** 2))
    peak_frac = peak_time(pcm, audio)
    fold_db, fold_at = mono_fold_loss(pcm, audio)
    levels = loudness(args.media_path, audio)
    integrated, true_peak, lra = levels.values()
    gates = {
        "integrated_loudness": math.isfinite(integrated)
        and abs(integrated - args.target_lufs) <= args.lufs_tol + 1e-9,
        "true_peak": true_peak <= args.max_tp,
        "loudness_range": lra >= args.min_lra,
        "clipping": clipped <= args.max_clipped,
        "dc_offset": max(map(abs, dc)) <= MAX_DC_OFFSET,
        "dead_silence": rms > MIN_RMS_DBFS,
    }
    metrics = {
        "audio_duration_s": duration,
        "video_duration_s": None,
        "av_delta_ms": None,
        "av_start_delta_ms": None,
        "expected_delta_ms": None,
        **{key: value if math.isfinite(value) else None for key, value in levels.items()},
        "clipped_samples": clipped,
        "dc_offset_by_channel": dc,
        "rms_dbfs": rms,
        "peak_time_frac": peak_frac,
        "mono_fold_max_loss_db": fold_db,
        "mono_fold_worst_at_s": fold_at,
    }
    if video is not None:
        metrics["video_duration_s"] = video.duration
        metrics["av_delta_ms"] = abs(duration - video.duration) * 1000
        metrics["av_start_delta_ms"] = abs(audio.start - video.start) * 1000
        gates["av_duration"] = metrics["av_delta_ms"] <= args.max_av_delta_ms + 1e-9
        gates["av_start"] = metrics["av_start_delta_ms"] <= args.max_av_delta_ms + 1e-9
    if args.expected_dur is not None:
        metrics["expected_delta_ms"] = abs(duration - args.expected_dur) * 1000
        gates["expected_duration"] = metrics["expected_delta_ms"] <= args.max_av_delta_ms + 1e-9
    if args.check_peak_window:
        gates["peak_window"] = peak_frac <= MAX_PEAK_TIME_FRAC
    if args.check_mono_fold or args.max_mono_fold_db is not None:
        fold_limit = DEFAULT_MAX_MONO_FOLD_DB if args.max_mono_fold_db is None else args.max_mono_fold_db
        gates["mono_fold"] = fold_db <= fold_limit + 1e-9
    if args.check_small_speaker or args.max_small_speaker_drop_lu is not None:
        sp = small_speaker_loudness(args.media_path, audio)
        sp_lufs = sp["small_speaker_lufs"]
        drop_lu = round(integrated - sp_lufs, 2) if (math.isfinite(integrated) and math.isfinite(sp_lufs)) else None
        metrics["small_speaker_lufs"] = sp_lufs if math.isfinite(sp_lufs) else None
        metrics["small_speaker_true_peak_dbtp"] = (
            sp["small_speaker_true_peak_dbtp"] if math.isfinite(sp["small_speaker_true_peak_dbtp"]) else None
        )
        metrics["small_speaker_drop_lu"] = drop_lu
        sp_limit = (
            DEFAULT_MAX_SMALL_SPEAKER_DROP_LU
            if args.max_small_speaker_drop_lu is None
            else args.max_small_speaker_drop_lu
        )
        gates["small_speaker"] = drop_lu is not None and drop_lu <= sp_limit + 1e-9

    if args.voice is not None:
        snr = speech_snr(args.voice, args.bed)
        metrics.update(snr)
        gates["speech_coverage"] = snr["covered_speech_frames"] == snr["active_speech_frames"] > 0
        median, p15 = snr["median_snr_db"], snr["p15_snr_db"]
        gates["median_snr"] = median is not None and median >= MIN_MEDIAN_SNR_DB
        gates["p15_snr"] = p15 is not None and p15 >= MIN_P15_SNR_DB

    stems = [check_stem(path, args.expected_dur) for path in args.stem]
    if stems:
        gates["stem_peak"] = all(stem["peak_passed"] for stem in stems)
        if args.expected_dur is not None:
            gates["stem_duration"] = all(stem["duration_passed"] for stem in stems)

    failed = [gate for gate, passed in gates.items() if not passed]
    if args.json:
        print(json.dumps({
            "passed": not failed, **metrics, "gates": gates, "failed_gates": failed, "stems": stems,
        }, indent=2, allow_nan=False))
    else:
        print(f"{'FAIL' if failed else 'PASS'} {args.media_path}")
        for name, passed in gates.items():
            print(f"  {'PASS' if passed else 'FAIL'} {name}")
        for name, value in metrics.items():
            if value is not None:
                print(f"  {name} = {value}")
        for stem in stems:
            print(f"  stem {stem['path']} = {json.dumps(stem)}")
    return int(bool(failed))


def label(text: str, x: str = "12", y: int = 8, size: int = 16) -> str:
    return f"drawtext=text='{text}':fontsize={size}:fontcolor=white:x={x}:y={y}"


def write_output(source: Path, target: Path, *ffmpeg_args: str) -> None:
    if source.resolve() == target.resolve():
        raise UsageError("input and output must be different paths")
    with tempfile.TemporaryDirectory(prefix=".soundcraft-", dir=target.parent) as work:
        output = Path(work) / target.name
        ffmpeg(*ffmpeg_args, str(output))
        if not output.is_file() or not output.stat().st_size:
            raise UsageError("FFmpeg did not produce an output file")
        output.replace(target)


def sheet(args: argparse.Namespace) -> int:
    audio, video = probe(args.media_path, include_video=True)
    pcm = decode(args.media_path, audio)
    frames = len(pcm) // audio.channels
    duration = frames / audio.rate
    del pcm

    width = 1200
    wave_width = min(width, frames)
    bg = "0x121824"
    wave_title = f"Waveform   {duration:.3f} s decoded audio"
    if video is not None:
        offset_ms = (audio.start - video.start) * 1000
        wave_title += f"   |   {video.duration:.3f} s video   |   audio start offset {offset_ms:+.1f} ms"

    graphs = [
        f"[0:{audio.index}]asetpts=N/SR/TB,asplit=2[wave_audio][spectrum_audio]",
        f"[wave_audio]showwavespic=s={wave_width}x154:colors=0x83deee:filter=peak,format=rgb24,"
        f"scale={width}:154:flags=neighbor,"
        f"pad={width}:ih+57:0:32:color={bg},{label(wave_title)},"
        f"{label('0 s', y=189, size=13)},"
        f"{label(f'{duration / 2:.3f} s', x='(w-tw)/2', y=189, size=13)},"
        f"{label(f'{duration:.3f} s', x='w-tw-12', y=189, size=13)},setsar=1[wave]",
        "[spectrum_audio]showspectrumpic=s=1120x256:fscale=log:legend=1:color=intensity:"
        "scale=log:drange=90,format=rgb24,"
        f"scale={width}:-1,pad={width}:ih+32:0:32:color={bg},"
        f"{label('Spectrogram   |   frequency vs decoded audio time')},setsar=1[spectrum]",
    ]
    panels = ["[wave]", "[spectrum]"]
    if video is not None:
        # Sample the center of each of eight equally spaced timeline bins.
        # Clone a trailing frame when sparse or very short footage needs filling.
        graphs.append(
            f"[0:{video.index}]setpts=PTS-STARTPTS-{video.duration / 16:.9f}/TB,"
            f"fps=fps=8/{video.duration:.9f}:start_time=0:round=up,"
            "tpad=stop=8:stop_mode=clone,scale=148:82:force_original_aspect_ratio=decrease,"
            f"setsar=1,pad=150:84:(ow-iw)/2:(oh-ih)/2:color={bg},"
            f"tile=8x1,format=rgb24,pad={width}:ih+58:0:32:color={bg},"
            f"{label('Filmstrip   |   elapsed video time')},"
            + ",".join(label(f"{(index + 0.5) * video.duration / 8:.2f} s", x=str(index * 150 + 12),
                             y=121, size=13) for index in range(8))
            + "[film]"
        )
        panels.insert(0, "[film]")
    graphs.append(f"{''.join(panels)}vstack=inputs={len(panels)}[sheet]")
    write_output(
        args.media_path, args.out, "-filter_complex_threads", "1", "-i", str(args.media_path),
        "-filter_complex", ";".join(graphs), "-map", "[sheet]", "-frames:v", "1",
        "-c:v", "png", "-threads", "1", "-f", "image2", "-update", "1",
    )
    print(args.out)
    return 0


def pad_sidechain(args: argparse.Namespace) -> int:
    audio, _ = probe(args.bed_in)
    encoding = ["-c:a", "pcm_f32le"] if args.bed_out.suffix.lower() == ".wav" else []
    write_output(
        args.bed_in, args.bed_out, "-i", str(args.bed_in), "-map", f"0:{audio.index}",
        "-af", f"apad=pad_dur={args.pad_s:.9f}", *encoding,
    )
    print(args.bed_out)
    return 0




def _render_listening_room_html(title: str, target_lufs: float, tracks: list[dict]) -> str:
    safe_title = html.escape(title)
    payload = json.dumps({"title": title, "target_lufs": target_lufs, "tracks": tracks}).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src 'self'">
<title>{safe_title} · Soundcraft Listening Room</title>
<style>
:root{{color-scheme:dark;--bg:#0f1116;--card:#171b24;--ink:#f3f5f9;--mute:#96a0b5;--rule:#272f40;--accent:#5aa9ff;--warn:#f5b74f;--bad:#f87171}}
*{{box-sizing:border-box}}body{{margin:0;padding:24px;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}}
main{{max-width:960px;margin:0 auto}}h1{{margin:0 0 4px;font-size:18px}}p.sub{{margin:0 0 16px;color:var(--mute)}}
.bar{{display:flex;gap:10px;align-items:center;margin-bottom:16px;flex-wrap:wrap}}
button{{background:var(--card);color:var(--ink);border:1px solid var(--rule);border-radius:8px;padding:7px 14px;cursor:pointer;font:inherit}}
.grid{{display:grid;gap:10px}}.card{{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:12px 14px;display:flex;justify-content:space-between;align-items:center;gap:12px}}
.card.active{{border-color:var(--accent)}}.meta{{font:12px/1.4 ui-monospace,monospace;color:var(--mute)}}
.warn{{color:var(--warn)}}.bad{{color:var(--bad)}}input[type=range]{{flex:1;min-width:180px}}
</style></head><body><main>
<h1>{safe_title}</h1>
<p class="sub">Equal-loudness A/B audition ({target_lufs:.1f} LUFS matched). Keys: Space play/pause · 1-9 switch take.</p>
<div class="bar"><button id="play">Play</button><input id="seek" type="range" min="0" max="100" step="0.05" value="0"><span id="clock" class="meta">0.00 s</span></div>
<div id="list" class="grid"></div>
</main><script>
const DATA={payload};
const els=DATA.tracks.map((t)=>{{const a=new Audio(t.file);a.preload="auto";return a;}});
let cur=0,playing=false;
const list=document.getElementById("list"),playBtn=document.getElementById("play"),seek=document.getElementById("seek"),clock=document.getElementById("clock");
function render(){{
  list.innerHTML="";
  DATA.tracks.forEach((t,i)=>{{
    const div=document.createElement("div");
    div.className="card"+(i===cur?" active":"");
    const foldCls=t.mono_fold_max_loss_db>6?"bad":(t.mono_fold_max_loss_db>3?"warn":"");
    const info=document.createElement("div");
    const strong=document.createElement("strong");
    strong.textContent=`[${{i+1}}] ${{t.label}}`;
    const meta=document.createElement("div");
    meta.className="meta";
    meta.textContent=`orig ${{t.original_lufs}} LUFS · matched ${{t.matched_lufs}} LUFS · peak ${{t.matched_true_peak_dbtp}} dBTP · `;
    const foldSpan=document.createElement("span");
    foldSpan.className=foldCls;
    foldSpan.textContent=`mono fold -${{t.mono_fold_max_loss_db}} dB`;
    meta.appendChild(foldSpan);
    info.appendChild(strong);info.appendChild(meta);
    const btn=document.createElement("button");
    btn.textContent=i===cur?"Active":"Switch";
    btn.onclick=()=>select(i);
    div.appendChild(info);div.appendChild(btn);
    list.appendChild(div);
  }});
}}
function select(i){{
  const t=els[cur].currentTime||0;
  els[cur].pause();cur=i;els[cur].currentTime=Math.min(t,els[cur].duration||t);
  if(playing)els[cur].play();
  render();
}}
playBtn.onclick=()=>{{if(playing){{els[cur].pause();playing=false;playBtn.textContent="Play";}}else{{els[cur].play();playing=true;playBtn.textContent="Pause";}}}};
seek.oninput=()=>{{const d=els[cur].duration||1;els[cur].currentTime=(parseFloat(seek.value)/100)*d;}};
setInterval(()=>{{const a=els[cur];if(!a)return;clock.textContent=(a.currentTime||0).toFixed(2)+" s";if(a.duration)seek.value=String((a.currentTime/a.duration)*100);}},100);
window.addEventListener("keydown",(e)=>{{if(e.code==="Space"){{e.preventDefault();playBtn.click();}}const n=parseInt(e.key,10);if(n>=1&&n<=els.length)select(n-1);}});
render();
</script></body></html>
"""


def listen(args: argparse.Namespace) -> int:
    """Build a loudness-matched local A/B listening room (+ optional 280-6400 Hz mono speaker monitors).

    Adapted from MIT-licensed Leonxlnx/cinetic (cinetic-studio listen.py).
    """
    if not (-40.0 <= args.lufs <= -6.0):
        raise UsageError("--lufs must be between -40 and -6 LUFS")
    out_dir: Path = args.out
    if out_dir.is_symlink():
        raise UsageError(f"refusing to write listening room into symlink directory {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.html"
    if index_path.is_symlink():
        raise UsageError(f"refusing to overwrite symlink {index_path}")
    tracks: list[dict] = []
    for idx, src in enumerate(args.inputs, start=1):
        audio, _ = probe(src)
        orig = loudness(src, audio)
        orig_lufs = orig["integrated_lufs"]
        if not math.isfinite(orig_lufs):
            raise UsageError(f"cannot measure finite loudness for {src}")
        gain_db = args.lufs - orig_lufs
        pcm = decode(src, audio, floating=True)
        fold_db, fold_at = mono_fold_loss(pcm, audio)

        wav_name = f"take-{idx}.wav"
        wav_path = out_dir / wav_name
        write_output(
            src, wav_path, "-i", str(src), "-map", f"0:{audio.index}",
            "-af", f"volume={gain_db:+.3f}dB,alimiter=limit=0.891:attack=5:release=50",
            "-ar", "48000", "-ac", str(audio.channels), "-c:a", "pcm_s16le",
        )
        matched_audio, _ = probe(wav_path)
        matched = loudness(wav_path, matched_audio)
        label_name = src.stem
        def _opt(val: float) -> float | None:
            return round(val, 2) if math.isfinite(val) else None

        tracks.append({
            "id": f"take-{idx}",
            "label": label_name,
            "file": wav_name,
            "speaker": False,
            "original_lufs": _opt(orig_lufs),
            "matched_lufs": _opt(matched["integrated_lufs"]),
            "matched_true_peak_dbtp": _opt(matched["true_peak_dbtp"]),
            "mono_fold_max_loss_db": fold_db,
            "mono_fold_worst_at_s": fold_at,
        })

        if args.speaker:
            sp_orig = small_speaker_loudness(src, audio)
            sp_lufs = sp_orig["small_speaker_lufs"]
            # Do not apply massive gain if mono fold-down collapsed the signal to silence.
            sp_gain_db = (args.lufs - sp_lufs) if (math.isfinite(sp_lufs) and sp_lufs > -60.0) else 0.0
            filt = SMALL_SPEAKER_FILTER_STEREO if audio.channels == 2 else (SMALL_SPEAKER_FILTER_MULTI if audio.channels > 2 else SMALL_SPEAKER_FILTER_MONO)
            sp_name = f"take-{idx}-speaker.wav"
            sp_path = out_dir / sp_name
            write_output(
                src, sp_path, "-i", str(src), "-map", f"0:{audio.index}",
                "-af", f"{filt},volume={sp_gain_db:+.3f}dB,alimiter=limit=0.891:attack=5:release=50",
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
            )
            sp_m_audio, _ = probe(sp_path)
            sp_matched = loudness(sp_path, sp_m_audio)
            tracks.append({
                "id": f"take-{idx}-speaker",
                "label": f"{label_name} · Small speaker",
                "file": sp_name,
                "speaker": True,
                "original_lufs": _opt(sp_lufs),
                "matched_lufs": _opt(sp_matched["integrated_lufs"]),
                "matched_true_peak_dbtp": _opt(sp_matched["true_peak_dbtp"]),
                "mono_fold_max_loss_db": 0.0,
                "mono_fold_worst_at_s": None,
            })

    html_text = _render_listening_room_html(args.title, args.lufs, tracks)
    fd, tmp_name = tempfile.mkstemp(dir=out_dir, prefix=".index-", suffix=".html.tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(html_text)
        os.replace(tmp_path, index_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    manifest = {"index": str(index_path), "target_lufs": args.lufs, "tracks": tracks}
    if args.json:
        print(json.dumps(manifest, indent=2, allow_nan=False))
    else:
        print(index_path)
    return 0


def finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("must be finite")
    return number


def nonnegative(value: str) -> float:
    number = finite(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return number


def positive(value: str) -> float:
    number = nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    qa = sub.add_parser("check", help="measure a rendered audio mix and apply QA gates")
    qa.add_argument("media_path", type=Path)
    qa.add_argument("--target-lufs", type=finite, default=-14.0)
    qa.add_argument("--lufs-tol", type=nonnegative, default=0.8)
    qa.add_argument("--max-tp", type=finite, default=-0.9)
    qa.add_argument("--min-lra", type=nonnegative, default=3.5)
    qa.add_argument("--max-av-delta-ms", type=nonnegative, default=50.0)
    qa.add_argument("--expected-dur", type=positive)
    qa.add_argument("--max-clipped", type=int, default=3)
    qa.add_argument("--voice", type=Path)
    qa.add_argument("--bed", type=Path)
    qa.add_argument("--stem", type=Path, action="append", default=[])
    qa.add_argument("--check-peak-window", action="store_true")
    qa.add_argument("--check-mono-fold", action="store_true")
    qa.add_argument("--max-mono-fold-db", type=nonnegative)
    qa.add_argument("--check-small-speaker", action="store_true")
    qa.add_argument("--max-small-speaker-drop-lu", type=nonnegative)
    qa.add_argument("--json", action="store_true")
    qa.set_defaults(handler=check)

    visual = sub.add_parser("sheet", help="make an annotated waveform and spectrogram PNG")
    visual.add_argument("media_path", type=Path)
    visual.add_argument("--out", type=Path, required=True)
    visual.set_defaults(handler=sheet)

    pad = sub.add_parser("pad-sidechain", help="add a fixed silence tail before sidechain compression")
    pad.add_argument("bed_in", type=Path)
    pad.add_argument("bed_out", type=Path)
    pad.add_argument("--pad-s", type=nonnegative, default=1.0)
    pad.set_defaults(handler=pad_sidechain)

    lis = sub.add_parser("listen", help="build a loudness-matched local A/B listening room (+ small-speaker monitor)")
    lis.add_argument("inputs", nargs="+", type=Path)
    lis.add_argument("--out", type=Path, required=True)
    lis.add_argument("--lufs", type=finite, default=-16.0)
    lis.add_argument("--speaker", action="store_true", help="also render 280-6400 Hz mono small-speaker monitor WAVs")
    lis.add_argument("--title", default="A/B Audition")
    lis.add_argument("--json", action="store_true")
    lis.set_defaults(handler=listen)

    args = parser.parse_args(argv)
    if args.command == "check":
        if (args.voice is None) != (args.bed is None):
            qa.error("--voice and --bed must be supplied together")
        if args.max_clipped < 0:
            qa.error("--max-clipped must be nonnegative")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        for command in ("ffmpeg", "ffprobe"):
            if shutil.which(command) is None:
                raise UsageError(f"{command} was not found on PATH")
        # FFmpeg treats names such as "-" as protocols even when they came
        # from valid CLI path arguments. Feed only absolute local paths.
        for name in ("media_path", "voice", "bed", "bed_in"):
            path = getattr(args, name, None)
            if path is not None:
                setattr(args, name, path.absolute())
        if args.command == "check":
            args.stem = [path.absolute() for path in args.stem]
        if args.command == "listen":
            args.inputs = [path.absolute() for path in args.inputs]
        return args.handler(args)
    except (UsageError, OSError) as exc:
        print(f"audio_qa: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
