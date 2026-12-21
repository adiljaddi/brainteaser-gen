"""Génération audio (Gemini TTS -> edge-tts -> fallback local/silence) et synthèse SFX."""

from __future__ import annotations

import asyncio
import logging
import math
import shutil
import struct
import subprocess
import time
import wave
from pathlib import Path
from typing import Literal

import edge_tts
from google import genai
from google.genai import types

from brainteaser.config import TTS_MODEL, get_api_key

logger = logging.getLogger(__name__)

SEGMENT_KEYS = ["hook", "enonce", "pause", "resolution", "outro"]
SEC_PER_WORD = 0.38
PAUSE_DURATION_SEC = 5.0

TTSStatus = Literal["ok", "quota", "error"]


def _run(cmd: list[str], timeout: int = 60) -> tuple[bool, str]:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return res.returncode == 0, f"{res.stderr}\n{res.stdout}"


def get_duration(file_path: Path) -> float:
    ok, out = _run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(file_path),
    ], timeout=30)
    if ok:
        try:
            return float(out.strip().splitlines()[-1])
        except ValueError:
            pass
    return 0.0


def estimate_video_duration(segments: dict[str, str]) -> float:
    """Estime la durée totale (en secondes) à partir du texte brut avant d'appeler le TTS."""
    total = 0.0
    for key in SEGMENT_KEYS:
        text = segments.get(key, "").strip()
        if not text:
            continue
        if key == "pause":
            total += PAUSE_DURATION_SEC
        else:
            words = max(1, len(text.split()))
            total += words * SEC_PER_WORD
    return round(total, 1)


def _is_quota_exhausted(exc: Exception) -> bool:
    msg = str(exc)
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg


def _try_gemini_tts(client: genai.Client, text: str, out_mp3: Path, retries: int = 2) -> TTSStatus:
    prompt = f"Lis ce texte en français avec un ton naturel, dynamique et captivant : {text}"

    for attempt in range(1, retries + 1):
        try:
            response = client.models.generate_content(
                model=TTS_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name="Puck"
                            )
                        )
                    ),
                ),
            )
            audio_bytes = response.candidates[0].content.parts[0].inline_data.data
            raw_wav = out_mp3.with_suffix(".wav")
            with wave.open(str(raw_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(audio_bytes)
            ok, log = _run(
                [
                    "ffmpeg", "-y", "-i", str(raw_wav),
                    "-ar", "24000", "-ac", "1",
                    "-c:a", "libmp3lame", "-q:a", "2", str(out_mp3),
                ],
                timeout=30,
            )
            raw_wav.unlink(missing_ok=True)
            if ok and out_mp3.exists() and out_mp3.stat().st_size > 100:
                return "ok"
            logger.warning("ffmpeg conversion TTS échouée pour %s : %s", out_mp3.name, log)
        except Exception as exc:
            logger.warning(
                "Gemini TTS tentative %d/%d échouée (%s) pour %s : %s",
                attempt, retries, TTS_MODEL, out_mp3.name, exc,
            )
            if _is_quota_exhausted(exc):
                return "quota"
            if attempt < retries:
                time.sleep(2.0 * attempt)
    return "error"


async def _edge_tts(text: str, out_mp3: Path, retries: int = 2) -> bool:
    for attempt in range(1, retries + 1):
        try:
            comm = edge_tts.Communicate(text, "fr-FR-HenriNeural", rate="+6%")
            await comm.save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 100:
                return True
        except Exception as exc:
            logger.warning(
                "Edge TTS tentative %d/%d échouée pour %s : %s",
                attempt, retries, out_mp3.name, exc,
            )
            if "403" in str(exc):
                return False
            if attempt < retries:
                await asyncio.sleep(1.5 * attempt)
    return False


def _fallback_local_or_silence(text: str, seg_key: str, out_mp3: Path) -> None:
    """Dernier recours offline : silence calibré (pause) ou TTS local / silence proportionnel."""
    if seg_key == "pause":
        duration_s = PAUSE_DURATION_SEC
    else:
        for binary, cmd_builder in (
            ("espeak-ng", lambda wav: ["espeak-ng", "-v", "fr", "-w", str(wav), text]),
            ("flite", lambda wav: ["flite", "-t", text, "-o", str(wav)]),
        ):
            if shutil.which(binary):
                raw_wav = out_mp3.with_suffix(".local.wav")
                ok, _ = _run(cmd_builder(raw_wav), timeout=30)
                if ok and raw_wav.exists():
                    ok_mp3, _ = _run(
                        [
                            "ffmpeg", "-y", "-i", str(raw_wav),
                            "-ar", "24000", "-ac", "1",
                            "-c:a", "libmp3lame", "-q:a", "2", str(out_mp3),
                        ],
                        timeout=30,
                    )
                    raw_wav.unlink(missing_ok=True)
                    if ok_mp3 and out_mp3.exists() and out_mp3.stat().st_size > 100:
                        logger.warning("Fallback TTS local (%s) utilisé pour %s", binary, out_mp3.name)
                        return

        word_count = max(1, len(text.split()))
        duration_s = min(28.0, max(4.0, word_count * SEC_PER_WORD))

    ok, log = _run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-t", f"{duration_s:.2f}",
            "-c:a", "libmp3lame", "-q:a", "2",
            str(out_mp3),
        ],
        timeout=30,
    )
    if not ok or not out_mp3.exists():
        raise RuntimeError(f"Échec fallback silence pour {out_mp3.name} : {log}")
    logger.warning("Fallback silence (%.2fs) utilisé pour %s", duration_s, out_mp3.name)


def generate_sfx_track(durations: dict[str, float], out_wav: Path) -> None:
    sr = 44100
    n_samples = int(sum(durations.values()) * sr)
    buf = [0.0] * n_samples

    def add_tone(start_s: float, dur_s: float, freq: float, vol: float) -> None:
        s_idx = int(start_s * sr)
        count = int(dur_s * sr)
        for i in range(count):
            idx = s_idx + i
            if 0 <= idx < n_samples:
                env = math.exp(-5.0 * i / max(1, count))
                buf[idx] += vol * env * math.sin(2.0 * math.pi * freq * (i / sr))

    pause_start = durations.get("hook", 0.0) + durations.get("enonce", 0.0)
    pause_dur = durations.get("pause", 0.0)
    for k in range(3):
        add_tone(pause_start + (k / 3.0) * pause_dur, 0.14, 680.0, 0.12)

    outro_start = pause_start + pause_dur + durations.get("resolution", 0.0)
    add_tone(outro_start, 0.55, 880.0, 0.18)
    add_tone(outro_start + 0.08, 0.55, 1320.0, 0.14)

    with wave.open(str(out_wav), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for sample in buf:
            clamped = max(-1.0, min(1.0, sample))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))


def build_voiceover(segments: dict[str, str], output_dir: Path) -> tuple[Path, dict[str, float]]:
    # Nettoyage des anciens segments pour éviter toute pollution entre tentatives
    for old_seg in output_dir.glob("seg_*.mp3"):
        old_seg.unlink(missing_ok=True)

    durations: dict[str, float] = {}
    seg_files: list[Path] = []
    gemini_quota_exhausted = False
    client = genai.Client(api_key=get_api_key())

    for key in SEGMENT_KEYS:
        text = segments.get(key, "").strip()
        if not text:
            durations[key] = 0.0
            continue
        seg_path = output_dir / f"seg_{key}.mp3"

        # Économie de quota : le segment pause est un silence calibré + SFX
        if key == "pause":
            _fallback_local_or_silence(text, key, seg_path)
            durations[key] = round(get_duration(seg_path), 2)
            seg_files.append(seg_path)
            continue

        used_gemini = False
        if not gemini_quota_exhausted:
            status = _try_gemini_tts(client, text, seg_path)
            if status == "ok":
                used_gemini = True
            elif status == "quota":
                gemini_quota_exhausted = True

        if not used_gemini:
            edge_ok = asyncio.run(_edge_tts(text, seg_path))
            if not edge_ok:
                _fallback_local_or_silence(text, key, seg_path)

        durations[key] = round(get_duration(seg_path), 2)
        seg_files.append(seg_path)

    concat_file = output_dir / "concat_list.txt"
    concat_file.write_text("\n".join(f"file '{p.name}'" for p in seg_files), encoding="utf-8")
    merged = output_dir / "voiceover.mp3"
    # Ré-encodage léger pour uniformiser sample rate et canaux en cas de mix de sources TTS
    ok, log = _run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_file),
        "-ar", "24000", "-ac", "1",
        "-c:a", "libmp3lame", "-q:a", "2",
        str(merged),
    ], timeout=60)
    if not ok:
        raise RuntimeError(f"Concat audio échouée : {log}")
    return merged, durations