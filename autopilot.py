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
MODEL = "gemini-2.5-flash"  # Modèle Flash rapide (Free Tier)

HISTORY_FILE = Path("history.json")
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

SYSTEM_PROMPT = """Tu es un créateur de contenu scientifique et ingénieur en animation mathématique expert en Python, SymPy et Manim Community Edition (`manim`).
Ton objectif est de transformer un brain teaser d'entretien Quant/Tech (probabilités, combinatoire, logique, algorithmique) en une vidéo verticale courte (45 à 60 secondes, format 9:16, 1080x1920) fidèle à l'esthétique de 3Blue1Brown.

Règles strictes :
1. Oracle de vérification obligatoire : dans `verification_code`, écris un script Python autonome (SymPy et/ou simulation Monte-Carlo avec `random` d'au moins 50 000 tirages) contenant un `assert` qui prouve la solution.
2. Format vertical 9:16 : configure toujours :
   config.frame_width = 9
   config.frame_height = 16
   config.pixel_width = 1080
   config.pixel_height = 1920
   config.background_color = "#0b0e14"
3. Zone de sécurité stricte : x dans [-3.8, 3.8], y dans [-6.5, 6.5].
4. Palette 3Blue1Brown : BLUE_C (structure/énoncé), RED_C (piège/erreur intuitive), GREEN_C (solution valide), YELLOW (résultat final et mise en emphase), GREY_B (repères secondaires).
5. Animations fluides : privilégie ReplacementTransform, TransformMatchingTex, LaggedStart, Circumscribe et ValueTracker + always_redraw. Ne superpose jamais les flèches et les labels.
6. Narration orale naturelle : dans `narration`, écris tout le texte lu par la voix off en français naturel, sans aucun LaTeX brut, avec des phrases courtes et rythmées (Hook -> Piège intuitif -> Résolution visuelle -> Conclusion + question ouverte).
7. Cohérence logique absolue : l'animation visuelle doit illustrer le cas où la bonne stratégie réussit (ex: montrer le gain réel quand on applique la bonne méthode).

Réponds EXCLUSIVEMENT en JSON valide avec les clés exactes :
{
  "sujet": "Nom du brain teaser",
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

README_FILE = Path("README.md")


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

def save_history(history: list[str]):
    HISTORY_FILE.write_text(
        json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8"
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


async def build_voice(text: str, out_path: Path):
    communicate = edge_tts.Communicate(text, "fr-FR-HenriNeural", rate="+8%")
    await communicate.save(str(out_path))


def main():
    history = load_history()
    user_prompt = (
        "Choisis un nouveau brain teaser Quant/Tech inédit. "
        f"Sujets DÉJÀ traités à éviter absolument : {history}."
    )

    print("Appel initial à Gemini...")
    data = call_gemini(user_prompt)

    # Boucle d'auto-correction (3 essais max)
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

        # 4. Recherche dynamique de la vidéo générée par Manim (1080p30 ou 1920p30)
        video_matches = list(Path("media/videos").rglob("raw_video.mp4"))
        if not video_matches:
            raise FileNotFoundError("Impossible de trouver raw_video.mp4 dans media/videos.")
        raw_video = str(video_matches[0])

        # 5. Assemblage final avec FFmpeg
        final_video = OUTPUT_DIR / "final_short.mp4"
        ok, log = run_cmd([
            "ffmpeg", "-y",
            "-i", raw_video,
            "-i", str(audio_file),
            "-c:v", "copy",
            "-c:a", "aac",
            "-shortest",
            str(final_video),
        ])
        if not ok:
            raise RuntimeError(f"FFmpeg a échoué :\n{log}")

        # 6. Mise à jour de l'historique
        history.append(data["sujet"])
        save_history(history)
        history.append(data["sujet"])
        save_history(history)
        update_readme(history)
        print(f"SUCCÈS : {final_video} généré pour '{data['sujet']}'")
        return

    raise RuntimeError("Échec après 3 tentatives d'auto-correction.")


if __name__ == "__main__":
    main()