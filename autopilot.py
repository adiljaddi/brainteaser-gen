import asyncio
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path
import edge_tts
from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODELS_PRIORITY = ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
TTS_MODEL = "gemini-3.8-flash-tts"

HISTORY_FILE = Path("history.json")
README_FILE = Path("README.md")
TEMPLATE_FILE = Path("template.html").resolve()
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

SEGMENT_KEYS = ["hook", "enonce", "pause", "resolution", "outro"]
FPS = 24

SYSTEM_PROMPT = """Tu es un créateur de contenu scientifique expert en vidéos courtes TikTok/Reels/Shorts (> 1 minute pour la monétisation) et en entretiens Quant/Tech.
Ton rôle est de créer un brain teaser **vraiment intéressant et non trivial** (probabilités, combinatoire, logique, algorithmique) en **français irréprochable avec TOUS les accents français**.

RÈGLES DE DURÉE (CRITIQUE — OBJECTIF 62 à 75 SECONDES) :
- `hook` (4-6s) : Accroche choc, **sans répéter de mot** dans `hook_title`.
- `enonce` (14-18s) : Pose le problème clairement avec un exemple concret si utile.
- `pause` (5-6s) : Invite à mettre pause ("Mets pause et cherche par toi-même pendant quelques secondes.").
- `resolution` (32-40s) : Démarche complète d'un excellent candidat en entretien :
  1. Le piège intuitif (**DOIT donner une valeur ou conclusion DIFFÉRENTE** de `reponse_finale`).
  2. L'idée clé / simplification (invariant, symétrie, petit cas n=2).
  3. Le calcul / raisonnement pas à pas.
  4. Une vérification rapide sur un cas simple.
- `outro` (6-8s) : Résultat final + punchline mémorable + question courte pour les commentaires.

Réponds EXCLUSIVEMENT en JSON valide avec ces clés exactes :
{
  "sujet": "Nom court et clair du brain teaser (avec accents, jamais pompeux)",
  "hook_title": "Accroche ultra courte sans répétition de mot (max 7 mots)",
  "enonce_court": "Énoncé synthétique lisible à l'écran (2-3 phrases max, avec accents)",
  "code_lines": [
    "1. Piège intuitif -> ...",
    "2. Idée clé -> ...",
    "3. Calcul -> ...",
    "4. Vérification -> ..."
  ],
  "etapes_resolution": [
    {"type": "piege", "label": "Le piège intuitif", "texte": "1 phrase courte avec accents"},
    {"type": "idee", "label": "Idée clé d'entretien", "texte": "1 phrase courte avec accents"},
    {"type": "calcul", "label": "Calcul / Preuve", "texte": "1 phrase courte avec accents (utilise × et non x)"},
    {"type": "calcul", "label": "Vérification rapide", "texte": "1 phrase courte avec accents"}
  ],
  "reponse_finale": "Ex: 1 / 2 ou 10 portes",
  "punchline": "Phrase courte et mémorable (max 6 mots)",
  "question_outro": "Ex: Tu l'avais trouvé avant la pause ?",
  "verification_code": "Script Python autonome (SymPy et/ou Monte-Carlo >= 50 000 tirages) avec assert qui prouve la solution",
  "narration_segments": {
    "hook": "Texte oral naturel, dynamique, sans LaTeX ni emojis (~12-18 mots)",
    "enonce": "Texte oral clair (~35-45 mots)",
    "pause": "Texte oral (~12-16 mots)",
    "resolution": "Texte oral détaillé et pédagogique comme un vrai candidat (~95-115 mots)",
    "outro": "Texte oral percutant (~16-22 mots)"
  }
}
"""


def load_history() -> list[str]:
    if HISTORY_FILE.exists():
        content = HISTORY_FILE.read_text(encoding="utf-8").strip()
        if content:
            return json.loads(content)
    return []


def save_history(history: list[str]):
    HISTORY_FILE.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def update_readme(history: list[str]):
    if not README_FILE.exists():
        return
    content = README_FILE.read_text(encoding="utf-8")
    start_tag, end_tag = "<!-- VIDEOS_START -->", "<!-- VIDEOS_END -->"
    if start_tag not in content or end_tag not in content:
        return
    lines = "\n".join(f"- {s}" for s in reversed(history)) or "*Aucune vidéo générée pour l'instant.*"
    README_FILE.write_text(
        f"{content.split(start_tag)[0]}{start_tag}\n{lines}\n{end_tag}{content.split(end_tag)[1]}",
        encoding="utf-8",
    )


def parse_json_response(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


async def _ping_model(model_name: str) -> str | None:
    """Envoie un micro-ping non bloquant pour tester si le modèle est dispo."""
    def _call():
        client.models.generate_content(
            model=model_name,
            contents="ok",
            config={"max_output_tokens": 1},
        )
    try:
        await asyncio.to_thread(_call)
        return model_name
    except Exception as e:
        print(f"[BUSY] {model_name} : {e}")
        return None


async def wait_for_available_model(max_wait_sec: int = 300, check_interval: int = 30) -> str:
    """Teste les modèles en parallèle et attend qu'au moins un soit libre."""
    start = time.time()
    while time.time() - start < max_wait_sec:
        results = await asyncio.gather(*(_ping_model(m) for m in MODELS_PRIORITY))
        for m in MODELS_PRIORITY:
            if m in results:
                print(f"[OK] Modèle disponible : {m}")
                return m
        print(f"Tous les modèles sont occupés. Nouvelle tentative dans {check_interval}s...")
        await asyncio.sleep(check_interval)
    raise RuntimeError(f"Aucun modèle disponible après {max_wait_sec}s.")


def call_gemini(prompt: str, model_name: str) -> dict:
    candidates = [model_name] + [m for m in MODELS_PRIORITY if m != model_name]
    last_err = None
    for m in candidates:
        try:
            print(f"Appel Gemini avec : {m}")
            response = client.models.generate_content(
                model=m,
                contents=prompt,
                config={"system_instruction": SYSTEM_PROMPT, "response_mime_type": "application/json"},
            )
            return parse_json_response(response.text)
        except Exception as e:
            print(f"[WARN] {m} indisponible : {e}")
            last_err = e
    raise RuntimeError(f"Tous les modèles ont échoué. Dernière erreur : {last_err}")


def run_cmd(cmd: list[str], timeout: int = 120) -> tuple[bool, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode == 0, f"{res.stderr}\n{res.stdout}"
    except subprocess.TimeoutExpired:
        return False, f"TIMEOUT ({timeout}s)"


def get_duration(file_path: str) -> float:
    ok, out = run_cmd([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", file_path,
    ], timeout=30)
    if ok:
        try:
            return float(out.strip().splitlines()[-1])
        except ValueError:
            pass
    return 0.0


def generate_sfx_track(durations: dict[str, float], out_wav: Path):
    sr = 44100
    total_dur = sum(durations.values())
    n_samples = int(total_dur * sr)
    buf = [0.0] * n_samples

    def add_tone(start_s: float, dur_s: float, freq: float, vol: float = 0.16):
        start_i = int(start_s * sr)
        count = int(dur_s * sr)
        for i in range(count):
            idx = start_i + i
            if 0 <= idx < n_samples:
                env = math.exp(-5.0 * i / max(1, count))
                buf[idx] += vol * env * math.sin(2.0 * math.pi * freq * (i / sr))

    pause_start = durations.get("hook", 0.0) + durations.get("enonce", 0.0)
    pause_dur = durations.get("pause", 0.0)
    for k in range(3):
        add_tone(pause_start + (k / 3.0) * pause_dur, 0.14, 680.0, vol=0.12)

    outro_start = pause_start + pause_dur + durations.get("resolution", 0.0)
    add_tone(outro_start, 0.55, 880.0, vol=0.18)
    add_tone(outro_start + 0.08, 0.55, 1320.0, vol=0.14)

    with wave.open(str(out_wav), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for s in buf:
            clamped = max(-1.0, min(1.0, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))


def build_voice_gemini_tts(text: str, out_mp3: Path) -> bool:
    """Tente de générer une voix naturelle avec Gemini 3.8 Flash TTS."""
    try:
        response = client.models.generate_content(
            model=TTS_MODEL,
            contents=f"Lis ce texte en français avec un ton naturel, dynamique et captivant comme un créateur TikTok : {text}",
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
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
        ok, _ = run_cmd(["ffmpeg", "-y", "-i", str(raw_wav), "-c:a", "libmp3lame", "-q:a", "2", str(out_mp3)], timeout=30)
        return ok and out_mp3.exists() and out_mp3.stat().st_size > 100
    except Exception as e:
        print(f"[INFO] Fallback edge-tts (Gemini TTS indisponible : {e})")
        return False


async def build_voice_edge_fallback(text: str, out_path: Path, retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            communicate = edge_tts.Communicate(text, "fr-FR-HenriNeural", rate="+6%")
            await communicate.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 100:
                return
        except Exception as e:
            print(f"[WARN edge-tts] {attempt}/{retries}: {e}")
            await asyncio.sleep(1.5)
    raise RuntimeError(f"Échec TTS pour {out_path}")


def build_all_voices(segments: dict[str, str]) -> tuple[Path, dict[str, float]]:
    durations: dict[str, float] = {}
    seg_files: list[Path] = []
    for key in SEGMENT_KEYS:
        text = segments.get(key, "").strip()
        if not text:
            durations[key] = 0.0
            continue
        seg_path = OUTPUT_DIR / f"seg_{key}.mp3"
        if not build_voice_gemini_tts(text, seg_path):
            asyncio.run(build_voice_edge_fallback(text, seg_path))
        durations[key] = round(get_duration(str(seg_path)), 2)
        seg_files.append(seg_path)

    concat_list = OUTPUT_DIR / "concat_list.txt"
    concat_list.write_text("\n".join(f"file '{p.name}'" for p in seg_files), encoding="utf-8")
    merged = OUTPUT_DIR / "voiceover.mp3"
    ok, log = run_cmd([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_list), "-c", "copy", str(merged),
    ], timeout=60)
    if not ok:
        raise RuntimeError(f"Concat audio échouée:\n{log}")
    return merged, durations


def render_html_video(data: dict, durations: dict[str, float], audio_file: Path, out_video: Path):
    frames_dir = OUTPUT_DIR / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)

    sfx_file = OUTPUT_DIR / "sfx.wav"
    generate_sfx_track(durations, sfx_file)

    total_dur = sum(durations.values())
    total_frames = int(total_dur * FPS) + 1
    print(f"Rendu Playwright : {total_frames} frames ({total_dur:.1f}s à {FPS} fps)...")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1920})
        page.goto(f"file://{TEMPLATE_FILE}")
        page.evaluate("([d, dur]) => window.initVideo(d, dur)", [data, durations])
        for i in range(total_frames):
            page.evaluate("(t) => window.setTime(t)", i / FPS)
            page.screenshot(path=str(frames_dir / f"frame_{i:05d}.png"))
        browser.close()

    ok, log = run_cmd([
        "ffmpeg", "-y",
        "-framerate", str(FPS),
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
        raise RuntimeError(f"FFmpeg échoué:\n{log}")


def main():
    history = load_history()
    user_prompt = (
        "Choisis un nouveau brain teaser Quant/Tech inédit. "
        f"Sujets DÉJÀ traités à éviter absolument : {history}."
    )

    print("Vérification de disponibilité des modèles Gemini...")
    active_model = asyncio.run(wait_for_available_model())

    data = call_gemini(user_prompt, active_model)

    for attempt in range(1, 4):
        print(f"--- Tentative {attempt}/3 : {data.get('sujet', 'Inconnu')} ---")
        verify_file = OUTPUT_DIR / "verify.py"
        verify_file.write_text(data["verification_code"], encoding="utf-8")
        ok, log = run_cmd([sys.executable, str(verify_file)], timeout=60)
        if not ok:
            print(f"[ERREUR verify.py]\n{log}")
            if attempt < 3:
                data = call_gemini(
                    f"Corrige le JSON suivant. verify.py a échoué avec :\n{log}\n\nJSON actuel :\n{json.dumps(data, ensure_ascii=False)}",
                    active_model,
                )
            continue
        print("[OK] Vérification mathématique réussie.")

        audio_file, durations = build_all_voices(data["narration_segments"])
        print(f"[OK] Voix off générée. Durées : {durations} (Total: {sum(durations.values()):.1f}s)")

        final_video = OUTPUT_DIR / "final_short.mp4"
        render_html_video(data, durations, audio_file, final_video)

        label = data["sujet"]
        history.append(label)
        save_history(history)
        update_readme(history)
        print(f"SUCCÈS : {final_video} généré pour '{label}'")
        return

    raise RuntimeError("Échec après 3 tentatives.")


if __name__ == "__main__":
    main()