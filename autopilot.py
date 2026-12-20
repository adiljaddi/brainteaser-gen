import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
import edge_tts
from google import genai

# Clé API lue depuis les GitHub Secrets (GEMINI_API_KEY)
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL = "gemini-3.5-flash-lite"

HISTORY_FILE = Path("history.json")
README_FILE = Path("README.md")
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

SEGMENT_KEYS = ["hook", "enonce", "pause", "resolution", "outro"]

SYSTEM_PROMPT = """Tu es un créateur de contenu scientifique expert en vidéos courtes TikTok/Reels/Shorts, en entretiens Quant/Tech, et en animation mathématique avec Python, SymPy et Manim Community Edition (`manim`).

Ton objectif est de transformer un brain teaser d'entretien Quant/Tech (probabilités, combinatoire, logique, algorithmique) en une vidéo verticale 9:16 (1080x1920) de **45 à 65 secondes**, dynamique, ultra-lisible sur téléphone, et fidèle à l'esthétique 3Blue1Brown.

### 1. STRUCTURE OBLIGATOIRE EN 5 SEGMENTS (narration) :
Tu dois fournir un objet `narration_segments` avec EXACTEMENT ces 5 clés :
- `hook` (3-6s) : Accroche percutante posant l'enjeu.
- `enonce` (10-18s) : Énoncé simple et clair du problème.
- `pause` (4-7s) : Invite explicitement à mettre pause (ex: "Mets pause et cherche par toi-même pendant quelques secondes.").
- `resolution` (20-30s) : Démarche d'entretien Quant/Tech (piège intuitif à éviter, simplification/symétrie, preuve logique claire).
- `outro` (4-7s) : Résultat final + question ouverte pour les commentaires.

Rédige ces textes en français naturel, sans aucun LaTeX brut, sans astérisques, sans emojis.

### 2. SYNCHRONISATION MANIM (CRITIQUE) :
Dans `manim_code`, un dictionnaire Python `DURATIONS` sera injecté **tout en haut du fichier** avant l'exécution, contenant la durée exacte en secondes (float) de chaque segment audio :
`DURATIONS = {"hook": ..., "enonce": ..., "pause": ..., "resolution": ..., "outro": ...}`

Dans `VideoScene.construct(self)`, structure ton animation en 5 blocs correspondant à ces 5 clés. À la fin de chaque bloc, utilise un `self.wait(...)` calculé ou adapté pour que la durée de chaque bloc corresponde **au plus près** à `DURATIONS[cle]` (et affiche un compte à rebours ou une barre de progression pendant la phase `pause`).

### 3. RÈGLES TECHNIQUES STRICTES :
1. **Oracle de vérification** : dans `verification_code`, écris un script Python autonome (SymPy et/ou simulation Monte-Carlo avec `random` >= 50 000 tirages) contenant un `assert` qui prouve la solution.
2. **Format vertical 9:16** : configure en haut de `manim_code` :
   config.frame_width = 9
   config.frame_height = 16
   config.pixel_width = 1080
   config.pixel_height = 1920
   config.background_color = "#0b0e14"
3. **Zone de sécurité TikTok** : x dans [-3.6, 3.6], y dans [-5.8, 6.2].
4. **Anti-débordement de texte** :
   - Aucune ligne de `Text(...)` ne doit dépasser **28 caractères** (coupe avec `\\n`).
   - Applique `.scale_to_fit_width(min(obj.width, 7.0))` si un texte risque d'être large.
5. **Anti-crash LaTeX** :
   - N'utilise JAMAIS d'accents français (`é, è, à, ç, ê`) à l'intérieur de `MathTex(...)` ou `Tex(...)`. Utilise `Text(...)` pour tout ce qui contient du français.
6. **Anti-superposition visuelle** :
   - Ne superpose JAMAIS deux formes colorées transparentes au même endroit.
   - Utilise `VGroup(...).arrange(DOWN, buff=0.45)` ou `.arrange(RIGHT, buff=0.45)` et efface proprement avec `FadeOut(...)` entre les scènes.
7. **Palette 3Blue1Brown** : `BLUE_C` (énoncé), `RED_C` (piège), `GREEN_C` (bonne méthode), `YELLOW` (pause / résultat final), `GREY_B` (repères).

Réponds EXCLUSIVEMENT en JSON valide avec les clés exactes :
{
  "sujet": "Nom court du brain teaser",
  "mots_cles": "3 mots-clés séparés par des virgules",
  "verification_code": "Code Python autonome avec assert",
  "narration_segments": {
    "hook": "...",
    "enonce": "...",
    "pause": "...",
    "resolution": "...",
    "outro": "..."
  },
  "manim_code": "Code Python complet définissant la classe VideoScene(Scene)"
}
"""


def load_history() -> list[str]:
    if HISTORY_FILE.exists():
        content = HISTORY_FILE.read_text(encoding="utf-8").strip()
        if content:
            return json.loads(content)
    return []


def save_history(history: list[str]):
    HISTORY_FILE.write_text(
        json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def update_readme(history: list[str]):
    if not README_FILE.exists():
        return
    content = README_FILE.read_text(encoding="utf-8")
    start_tag = "<!-- VIDEOS_START -->"
    end_tag = "<!-- VIDEOS_END -->"
    if start_tag not in content or end_tag not in content:
        return

    lines = (
        "\n".join(f"- {sujet}" for sujet in reversed(history))
        or "*Aucune vidéo générée pour l'instant.*"
    )
    before = content.split(start_tag)[0]
    after = content.split(end_tag)[1]
    README_FILE.write_text(
        f"{before}{start_tag}\n{lines}\n{end_tag}{after}",
        encoding="utf-8",
    )


def parse_json_response(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def call_gemini(prompt: str) -> dict:
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config={
            "system_instruction": SYSTEM_PROMPT,
            "response_mime_type": "application/json",
        },
    )
    return parse_json_response(response.text)


def run_cmd(cmd: list[str], timeout: int = 120) -> tuple[bool, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode == 0, f"{res.stderr}\n{res.stdout}"
    except subprocess.TimeoutExpired:
        return False, f"TIMEOUT dépassé ({timeout}s) pour la commande : {' '.join(cmd)}"


def get_duration(file_path: str) -> float:
    ok, out = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            file_path,
        ],
        timeout=30,
    )
    if ok:
        try:
            return float(out.strip().splitlines()[-1])
        except ValueError:
            pass
    return 0.0


async def build_voice_segment(text: str, out_path: Path, retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            communicate = edge_tts.Communicate(text, "fr-FR-HenriNeural", rate="+6%")
            await communicate.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 100:
                return
        except Exception as e:
            print(f"[WARN edge-tts] Tentative {attempt}/{retries} échouée : {e}")
            await asyncio.sleep(1.5)
    raise RuntimeError(f"Échec définitif de edge-tts pour : {out_path}")


def build_all_voices(segments: dict[str, str]) -> tuple[Path, dict[str, float]]:
    durations: dict[str, float] = {}
    seg_files: list[Path] = []

    for key in SEGMENT_KEYS:
        text = segments.get(key, "").strip()
        if not text:
            durations[key] = 0.0
            continue
        seg_path = OUTPUT_DIR / f"seg_{key}.mp3"
        asyncio.run(build_voice_segment(text, seg_path))
        durations[key] = round(get_duration(str(seg_path)), 2)
        seg_files.append(seg_path)

    concat_list = OUTPUT_DIR / "concat_list.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.name}'" for p in seg_files), encoding="utf-8"
    )
    merged_audio = OUTPUT_DIR / "voiceover.mp3"
    ok, log = run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(merged_audio),
        ],
        timeout=60,
    )
    if not ok:
        raise RuntimeError(f"Concaténation audio échouée :\n{log}")
    return merged_audio, durations


def main():
    history = load_history()
    user_prompt = (
        "Choisis un nouveau brain teaser Quant/Tech inédit. "
        f"Sujets DÉJÀ traités à éviter absolument : {history}."
    )

    print("Appel initial à Gemini...")
    data = call_gemini(user_prompt)

    for attempt in range(1, 4):
        print(f"--- Tentative {attempt}/3 : {data.get('sujet', 'Inconnu')} ---")

        # 1. Vérification mathématique / Monte-Carlo (avec timeout 60s)
        verify_file = OUTPUT_DIR / "verify.py"
        verify_file.write_text(data["verification_code"], encoding="utf-8")
        ok, log = run_cmd([sys.executable, str(verify_file)], timeout=60)
        if not ok:
            print(f"[ERREUR verify.py]\n{log}")
            if attempt < 3:
                data = call_gemini(
                    f"Corrige le JSON suivant. verify.py a échoué avec :\n{log}\n\nJSON actuel :\n{json.dumps(data, ensure_ascii=False)}"
                )
            continue
        print("[OK] Vérification mathématique réussie.")

        # 2. Génération des 5 segments audio + mesure exacte des durées
        audio_file, durations = build_all_voices(data["narration_segments"])
        print(f"[OK] Voix off générée. Durées par segment : {durations}")

        # 3. Nettoyage du cache Manim + injection du dictionnaire DURATIONS
        media_dir = Path("media/videos")
        if media_dir.exists():
            shutil.rmtree(media_dir)

        scene_file = OUTPUT_DIR / "scene.py"
        injected_code = f"DURATIONS = {json.dumps(durations)}\n\n" + data["manim_code"]
        scene_file.write_text(injected_code, encoding="utf-8")

        # 4. Compilation Manim (avec timeout 300s)
        ok, log = run_cmd(
            ["manim", "-qh", "--fps", "30", "-o", "raw_video.mp4", str(scene_file), "VideoScene"],
            timeout=300,
        )
        if not ok:
            print(f"[ERREUR Manim]\n{log}")
            if attempt < 3:
                data = call_gemini(
                    f"Corrige uniquement manim_code dans le JSON suivant. Manim a échoué avec :\n{log}\n\nJSON actuel :\n{json.dumps(data, ensure_ascii=False)}"
                )
            continue
        print("[OK] Rendu Manim réussi.")

        # 5. Recherche de la vidéo générée
        video_matches = list(media_dir.rglob("raw_video.mp4"))
        if not video_matches:
            raise FileNotFoundError("Impossible de trouver raw_video.mp4 dans media/videos.")
        raw_video = str(video_matches[0])

        # 6. Assemblage final FFmpeg (sans jamais couper la voix off)
        video_dur = get_duration(raw_video)
        audio_dur = get_duration(str(audio_file))
        print(f"Durées totales -> Vidéo: {video_dur:.1f}s | Audio: {audio_dur:.1f}s")

        final_video = OUTPUT_DIR / "final_short.mp4"
        if audio_dur > video_dur:
            pad_sec = audio_dur - video_dur + 0.5
            ffmpeg_cmd = [
                "ffmpeg", "-y",
                "-i", raw_video,
                "-i", str(audio_file),
                "-vf", f"tpad=stop_mode=clone:stop_duration={pad_sec:.2f}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                str(final_video),
            ]
        else:
            ffmpeg_cmd = [
                "ffmpeg", "-y",
                "-i", raw_video,
                "-i", str(audio_file),
                "-c:v", "copy",
                "-c:a", "aac",
                str(final_video),
            ]

        ok, log = run_cmd(ffmpeg_cmd, timeout=180)
        if not ok:
            raise RuntimeError(f"FFmpeg a échoué :\n{log}")

        # 7. Mise à jour de l'historique et du README
        label = data["sujet"]
        if data.get("mots_cles"):
            label = f"{label} — {data['mots_cles']}"
        history.append(label)
        save_history(history)
        update_readme(history)
        print(f"SUCCÈS : {final_video} généré pour '{label}'")
        return

    raise RuntimeError("Échec après 3 tentatives d'auto-correction.")


if __name__ == "__main__":
    main()