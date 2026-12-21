"""Rendu vidéo via Playwright + FFmpeg et contrôle qualité automatique via FFprobe."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
from brainteaser.audio import generate_sfx_track
from brainteaser.config import (
    MAX_VIDEO_DURATION_SEC,
    MIN_VIDEO_DURATION_SEC,
    TARGET_FPS,
    TARGET_HEIGHT,
    TARGET_WIDTH,
    TEMPLATE_FILE,
)


def _run(cmd: list[str], timeout: int = 180) -> tuple[bool, str]:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return res.returncode == 0, f"{res.stderr}\n{res.stdout}"


def render_video(data: dict, durations: dict[str, float], audio_file: Path, output_dir: Path) -> Path:
    total_dur = sum(durations.values())
    if total_dur > MAX_VIDEO_DURATION_SEC + 15:
        raise RuntimeError(f"Durée audio excessive ({total_dur:.1f}s), rendu annulé.")

    frames_dir = output_dir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)

    sfx_file = output_dir / "sfx.wav"
    generate_sfx_track(durations, sfx_file)

    total_frames = int(total_dur * TARGET_FPS) + 1
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": TARGET_WIDTH, "height": TARGET_HEIGHT})
        page.goto(f"file://{TEMPLATE_FILE.resolve()}")
        page.evaluate("([d, dur]) => window.initVideo(d, dur)", [data, durations])
        for i in range(total_frames):
            page.evaluate("(t) => window.setTime(t)", i / TARGET_FPS)
            page.screenshot(path=str(frames_dir / f"frame_{i:05d}.png"))
        browser.close()

    out_video = output_dir / "final_short.mp4"
    ok, log = _run([
        "ffmpeg", "-y",
        "-framerate", str(TARGET_FPS),
        "-i", str(frames_dir / "frame_%05d.png"),
        "-i", str(audio_file),
        "-i", str(sfx_file),
        "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=0[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-shortest",
        str(out_video),
    ], timeout=180)
    if not ok:
        raise RuntimeError(f"FFmpeg échoué : {log}")

    shutil.rmtree(frames_dir, ignore_errors=True)
    return out_video


def verify_video_quality(video_path: Path) -> dict:
    """Vérifie résolution, format vertical, présence audio et durée via FFprobe."""
    if not video_path.exists() or video_path.stat().st_size < 10_000:
        raise RuntimeError("Fichier vidéo manquant ou trop petit.")

    ok, out = _run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(video_path),
    ], timeout=30)
    if not ok:
        raise RuntimeError(f"FFprobe a échoué : {out}")

    meta = json.loads(out)
    streams = meta.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream or not a_stream:
        raise RuntimeError("Flux vidéo ou audio manquant.")

    width = int(v_stream.get("width", 0))
    height = int(v_stream.get("height", 0))
    duration = float(meta.get("format", {}).get("duration", 0.0))

    if width != TARGET_WIDTH or height != TARGET_HEIGHT:
        raise RuntimeError(f"Résolution invalide : {width}x{height} (attendu {TARGET_WIDTH}x{TARGET_HEIGHT})")
    if not (MIN_VIDEO_DURATION_SEC <= duration <= MAX_VIDEO_DURATION_SEC):
        raise RuntimeError(f"Durée hors plage : {duration:.1f}s (attendu {MIN_VIDEO_DURATION_SEC}-{MAX_VIDEO_DURATION_SEC}s)")

    return {"width": width, "height": height, "duration": round(duration, 2)}