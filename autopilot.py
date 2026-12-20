import asyncio
import json
import os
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

SYSTEM_PROMPT = """Tu es un créateur de contenu scientifique expert en vidéos courtes TikTok/Reels/Shorts, en entretiens Quant/Tech, et en animation mathématique avec Python, SymPy et Manim Community Edition (`manim`).

Ton objectif est de transformer un brain teaser d'entretien Quant/Tech (probabilités, combinatoire, logique, algorithmique) en une vidéo verticale 9:16 (1080x1920) de **45 à 65 secondes**, dynamique, ultra-lisible sur téléphone, et fidèle à l'esthétique 3Blue1Brown.

### STRUCTURE OBLIGATOIRE DE LA VIDÉO (narration ET animation) :
1. **Hook (0-5s)** : Une phrase d'accroche percutante qui pose l'enjeu (ex: "Cette question d'entretien Quant piège 90% des candidats.").
2. **Énoncé clair (5-18s)** : Pose le problème simplement avec un visuel épuré.
3. **Pause interactive (18-24s)** : Obligatoire ! La voix off dit explicitement quelque chose comme : "Mets pause et cherche par toi-même pendant quelques secondes." à l'écran, affiche un texte clair "Mets pause !" avec une petite barre de progression ou un compte à rebours visuel de 3 secondes (`self.wait` inclus).
4. **Démarche d'entretien (24-50s)** : Ne donne PAS juste la formule finale ! Explique **comment un bon candidat raisonne en entretien** :
   - Quel est le piège intuitif à éviter ?
   - Comment simplifier le problème (ex: petit cas n=2, symétrie, événement complémentaire, invariant) ?
   - Étape de calcul/logique visuelle claire.
5. **Résultat final & Outro (50-60s)** : Réponse finale bien mise en valeur en `YELLOW` + une question courte pour engager les commentaires ("Tu l'avais trouvé avant la pause ?").

### RÈGLES TECHNIQUES STRICTES :
1. **Oracle de vérification** : dans `verification_code`, écris un script Python autonome (SymPy et/ou simulation Monte-Carlo avec `random` d'au moins 50 000 tirages) contenant un `assert` qui prouve la solution.
2. **Format vertical 9:16** : configure toujours en haut de `manim_code` :
   config.frame_width = 9
   config.frame_height = 16
   config.pixel_width = 1080
   config.pixel_height = 1920
   config.background_color = "#0b0e14"
3. **Zone de sécurité TikTok** : x dans [-3.6, 3.6], y dans [-5.8, 6.2] (évite le bas de l'écran où se trouvent la description et les boutons TikTok).
4. **Anti-débordement de texte (CRITIQUE)** :
   - Aucune ligne de `Text(...)` ne doit dépasser **28 caractères**. Coupe toujours les phrases avec `\\n`.
   - Pour chaque titre ou bloc de texte, vérifie la largeur : si besoin ajoute `.scale_to_fit_width(min(obj.width, 7.0))`.
5. **Anti-superposition visuelle (CRITIQUE)** :
   - Ne superpose JAMAIS deux formes colorées transparentes (`Arc`, `Sector`, `Polygon`, `Rectangle`) au même endroit.
   - Utilise systématiquement `VGroup(...).arrange(DOWN, buff=0.45)` ou `.arrange(RIGHT, buff=0.45)` pour espacer proprement les éléments.
6. **Synchronisation et rythme** :
   - La vidéo Manim DOIT durer **entre 45 et 65 secondes** au total. Utilise des `self.wait(2)` à `self.wait(4)` entre les étapes pour laisser le temps de lire et de suivre la voix off.
   - Efface proprement les anciens éléments avec `FadeOut(...)` avant d'afficher la scène suivante.
7. **Palette 3Blue1Brown** : `BLUE_C` (énoncé/structure), `RED_C` (piège intuitif), `GREEN_C` (raisonnement valide), `YELLOW` (résultat final et pause), `GREY_B` (repères secondaires).
8. **Narration orale naturelle** : dans `narration`, écris tout le texte lu par la voix off en français naturel, sans aucun LaTeX brut, ni astérisques, ni emojis. Phrases courtes et rythmées.

Réponds EXCLUSIVEMENT en JSON valide avec les clés exactes :
{
  "sujet": "Nom court du brain teaser",
  "mots_cles": "3 mots-clés séparés par des virgules",
  "verification_code": "Code Python autonome avec assert",
  "narration": "Texte complet lu par la voix off, sans LaTeX",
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

    lines = "\n".join(f"- {sujet}" for sujet in reversed(history)) or "*Aucune vidéo générée pour l'instant.*"
    before = content.split(start_tag)[0]
    after = content.split(end_tag)[1]
    README_FILE.write_text(
        f"{before}{start_tag}\n{lines}\n{end_tag}{after}",
        encoding="utf-8",
    )


def call_gemini(prompt: str) -> dict:
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config={
            "system_instruction": SYSTEM_PROMPT,
            "response_mime_type": "application/json",
        },
    )
    return json.loads(response.text)


def run_cmd(cmd: list[str]) -> tuple[bool, str]:
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0, f"{res.stderr}\n{res.stdout}"


def get_duration(file_path: str) -> float:
    ok, out = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path,
    ])
    if ok:
        try:
            return float(out.strip().splitlines()[-1])
        except ValueError:
            pass
    return 0.0


async def build_voice(text: str, out_path: Path):
    communicate = edge_tts.Communicate(text, "fr-FR-HenriNeural", rate="+6%")
    await communicate.save(str(out_path))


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

        # 1. Vérification mathématique / Monte-Carlo
        verify_file = OUTPUT_DIR / "verify.py"
        verify_file.write_text(data["verification_code"], encoding="utf-8")
        ok, log = run_cmd([sys.executable, str(verify_file)])
        if not ok:
            print(f"[ERREUR verify.py]\n{log}")
            if attempt < 3:
                data = call_gemini(
                    f"Corrige le JSON suivant. verify.py a échoué avec :\n{log}\n\nJSON actuel :\n{json.dumps(data, ensure_ascii=False)}"
                )
            continue
        print("[OK] Vérification mathématique réussie.")

        # 2. Compilation Manim
        scene_file = OUTPUT_DIR / "scene.py"
        scene_file.write_text(data["manim_code"], encoding="utf-8")
        ok, log = run_cmd(
            ["manim", "-qh", "--fps", "30", "-o", "raw_video.mp4", str(scene_file), "VideoScene"]
        )
        if not ok:
            print(f"[ERREUR Manim]\n{log}")
            if attempt < 3:
                data = call_gemini(
                    f"Corrige uniquement manim_code dans le JSON suivant. Manim a échoué avec :\n{log}\n\nJSON actuel :\n{json.dumps(data, ensure_ascii=False)}"
                )
            continue
        print("[OK] Rendu Manim réussi.")

        # 3. Génération de la voix off
        audio_file = OUTPUT_DIR / "voiceover.mp3"
        asyncio.run(build_voice(data["narration"], audio_file))
        print("[OK] Voix off générée.")

        # 4. Recherche dynamique de la vidéo générée par Manim
        video_matches = list(Path("media/videos").rglob("raw_video.mp4"))
        if not video_matches:
            raise FileNotFoundError("Impossible de trouver raw_video.mp4 dans media/videos.")
        raw_video = str(video_matches[0])

        # 5. Ajustement de la durée pour ne JAMAIS couper la voix off
        video_dur = get_duration(raw_video)
        audio_dur = get_duration(str(audio_file))
        print(f"Durées -> Vidéo: {video_dur:.1f}s | Audio: {audio_dur:.1f}s")

        final_video = OUTPUT_DIR / "final_short.mp4"
        if audio_dur > video_dur:
            pad_sec = audio_dur - video_dur + 1.0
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

        ok, log = run_cmd(ffmpeg_cmd)
        if not ok:
            raise RuntimeError(f"FFmpeg a échoué :\n{log}")

        # 6. Mise à jour de l'historique et du README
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