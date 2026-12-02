"""Render, master, mux and gate the Wrapped reel through its sibling skills.

The chain is the one ``filmcraft route`` returns for a code-first motion film
with sound: motion-lab renders the page, the score is mastered to the
soundcraft delivery spec, and ``filmcraft verify`` runs both gates. Nothing here
re-implements those skills; it finds them and calls them.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

FPS = 30
TARGET_LUFS = -14.0


def _candidates(skills_root: Optional[Path]) -> List[Path]:
    here = Path(__file__).resolve().parents[3]  # .../year-in-ai
    roots = [skills_root] if skills_root else []
    roots += [here.parent, here.parent.parent / "video", here.parent.parent / "audio",
              Path.home() / ".agents" / "skills", Path.home() / ".claude" / "skills"]
    env = os.environ.get("FILMCRAFT_SKILLS_ROOT")
    if env:
        roots.insert(0, Path(env))
    return [r for r in roots if r]


def find_script(skill: str, rel: str, skills_root: Optional[Path] = None) -> Optional[Path]:
    for root in _candidates(skills_root):
        for base in (root / skill, *root.glob(f"*/{skill}")):
            path = base / rel
            if path.is_file():
                return path
    return None


def _run(cmd: List[str], cwd: Path, log: Path) -> int:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write("$ " + " ".join(map(str, cmd)) + "\n")
        fh.flush()
        return subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=fh, stderr=subprocess.STDOUT).returncode


def has_playwright(outdir: Path) -> bool:
    if not shutil.which("node"):
        return False
    probe = ["node", "-e", "require.resolve('playwright')"]
    return subprocess.run(probe, cwd=outdir, capture_output=True).returncode == 0


def install_playwright(outdir: Path, log: Path) -> int:
    if shutil.which("bun"):
        steps = [["bun", "add", "-d", "playwright"], ["bunx", "playwright", "install", "chromium-headless-shell"]]
    else:
        steps = [["npm", "i", "-D", "playwright"], ["npx", "playwright", "install", "chromium-headless-shell"]]
    if not (outdir / "package.json").exists():
        (outdir / "package.json").write_text('{"private": true}\n', encoding="utf-8")
    for step in steps:
        rc = _run(step, outdir, log)
        if rc:
            return rc
    return 0


def master(raw: Path, out: Path, log: Path) -> int:
    """Gain to -14 LUFS, then an oversampled limiter so true peak stays under -1 dBTP after AAC."""
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(raw), "-af", "ebur128", "-f", "null", "-"],
                           capture_output=True, text=True)
    found = re.findall(r"I:\s+(-?[0-9.]+) LUFS", probe.stderr)
    if probe.returncode or not found:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(probe.stderr[-2000:])
        return probe.returncode or 1
    gain = TARGET_LUFS - float(found[-1]) + 0.25
    chain = f"aresample=192000,volume={gain:.2f}dB,alimiter=limit=0.72:attack=2:release=60:level=disabled,aresample=48000"
    return _run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", chain, "-ar", "48000", "-c:a", "pcm_s16le", out],
                out.parent, log)


def verify_cmd(filmcraft: Path, final: Path, seconds: int, beats: str, skills_root: Optional[Path]) -> List[str]:
    """The delivery gate. An explicit root goes to filmcraft too, so it finds the siblings wrapped found."""
    cmd = [sys.executable, str(filmcraft), "verify", str(final), "--expected-dur", str(seconds), "--beats", beats,
           "--json"]
    if skills_root is not None:
        cmd += ["--skills-root", str(skills_root)]
    return cmd


def render(outdir: Path, seconds: int, drop: float, skills_root: Optional[Path] = None,
           workers: int = 4, install: bool = False) -> int:
    """Exit 0 when the reel rendered and every filmcraft gate passed; 2 when a tool is missing."""
    log = outdir / "render.log"
    log.write_text("", encoding="utf-8")
    need = {
        "motion-lab": find_script("motion-lab", "scripts/render.mjs", skills_root),
        "filmcraft": find_script("filmcraft", "scripts/filmcraft.py", skills_root),
        "soundcraft": find_script("soundcraft", "scripts/audio_qa.py", skills_root),
    }
    missing = [k for k, v in need.items() if v is None]
    for tool in ("node", "ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            missing.append(tool)
    if missing:
        print("wrapped: cannot render, missing: " + ", ".join(missing) + ". Install the skills with "
              "`npx skills add broomva/skills --skill filmcraft --skill motion-lab --skill soundcraft`, "
              "and node + ffmpeg.", file=sys.stderr)
        return 2
    if not has_playwright(outdir):
        if not install:
            print(f"wrapped: the renderer needs Playwright in {outdir}. Rerun with --install-playwright, or run "
                  "`bun add -d playwright && bunx playwright install chromium-headless-shell` there.",
                  file=sys.stderr)
            return 2
        if install_playwright(outdir, log):
            print(f"wrapped: installing Playwright failed; see {log}", file=sys.stderr)
            return 2
    steps = [
        ("render", ["node", need["motion-lab"], "index.html", "--seconds", seconds, "--fps", FPS, "--width", 1080,
                    "--height", 1920, "--serve", "--webgl", "--workers", workers, "--verify", "--out", "out", "--mp4"]),
    ]
    for name, cmd in steps:
        rc = _run(cmd, outdir, log)
        if rc:
            print(f"wrapped: {name} failed with exit {rc}; see {log}", file=sys.stderr)
            return rc
    if master(outdir / "score.wav", outdir / "master.wav", log):
        print(f"wrapped: mastering failed; see {log}", file=sys.stderr)
        return 1
    final = outdir / "wrapped.mp4"
    rc = _run(["ffmpeg", "-v", "error", "-y", "-i", outdir / "out" / "anim.mp4", "-i", outdir / "master.wav",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", final],
              outdir, log)
    if rc:
        print(f"wrapped: mux failed; see {log}", file=sys.stderr)
        return rc
    # Gate frames: the cold open, the drop, and the outro once its wipe has settled.
    beats = f"0,{int(drop * FPS)},{int((seconds - 4) * FPS + 60)}"
    receipt = outdir / "verify.json"
    with open(receipt, "w", encoding="utf-8") as fh:
        rc = subprocess.run(verify_cmd(need["filmcraft"], final, seconds, beats, skills_root),
                            cwd=outdir, stdout=fh).returncode
    print(f"wrapped: {'PASS' if rc == 0 else 'FAIL'} filmcraft verify (exit {rc}) → {receipt}")
    if rc == 0:
        print(f"wrapped: {final}")
    return rc
