"""Orchestration complète et atomique du pipeline BrainTeaser Gen."""

from __future__ import annotations

import logging
from pathlib import Path
import uuid

from brainteaser.audio import build_voiceover, estimate_video_duration
from brainteaser.config import (
    ANALYTICS_FILE,
    MAX_VIDEO_DURATION_SEC,
    MIN_VIDEO_DURATION_SEC,
    OUTPUT_DIR,
    PROMPT_VERSION,
    README_FILE,
    TEMPLATE_VERSION,
)
from brainteaser.generator import generate_brainteaser
from brainteaser.history import is_duplicate, load_history, save_history, suggest_next_categories
from brainteaser.models import VideoAnalyticsRecord
from brainteaser.renderer import render_video, verify_video_quality
from brainteaser.scorer import evaluate_editorial
from brainteaser.verifier import verify_spec

logger = logging.getLogger("brainteaser")


def update_readme(history: list[dict], readme_path: Path = README_FILE) -> None:
    if not readme_path.exists():
        return
    content = readme_path.read_text(encoding="utf-8")
    start_tag, end_tag = "<!-- VIDEOS_START -->", "<!-- VIDEOS_END -->"
    if start_tag not in content or end_tag not in content:
        return
    lines = "\n".join(f"- {e.get('sujet', '')} ({e.get('categorie', 'N/A')})" for e in reversed(history))
    readme_path.write_text(
        f"{content.split(start_tag)[0]}{start_tag}\n{lines}\n{end_tag}{content.split(end_tag)[1]}",
        encoding="utf-8",
    )


def run_pipeline() -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    OUTPUT_DIR.mkdir(exist_ok=True)

    history = load_history()
    preferred_cats = suggest_next_categories(history)
    past_titles = [e.get("sujet", "") for e in history[-30:]]

    base_prompt = (
        f"Crée un brain teaser inédit en priorisant l'une de ces catégories : {preferred_cats}. "
        f"Sujets déjà traités à éviter absolument : {past_titles}."
    )

    feedback = ""
    active_model: str | None = None
    for attempt in range(1, 4):
        logger.info("Tentative %d/3 de génération...", attempt)
        prompt = base_prompt + (f"\nCorrection demandée : {feedback}" if feedback else "")
        payload, active_model = generate_brainteaser(prompt, active_model)

        dup, dup_reason = is_duplicate(payload, history)
        if dup:
            feedback = f"Doublon détecté ({dup_reason}). Choisis un sujet fondamentalement différent."
            logger.warning(feedback)
            continue

        verif = verify_spec(payload.verification_spec)
        if not verif.valid:
            feedback = f"Vérification mathématique échouée ({verif.reason}). Calculé={verif.computed}, Attendu={verif.expected}."
            logger.warning(feedback)
            continue

        decision = evaluate_editorial(payload)
        if not decision.accepted:
            feedback = f"Score éditorial insuffisant ({decision.score}/100 : {decision.message}). {', '.join(decision.reasons)}"
            logger.warning(feedback)
            continue

        segments = payload.narration_segments.model_dump()
        est_dur = estimate_video_duration(segments)
        if not (MIN_VIDEO_DURATION_SEC <= est_dur <= MAX_VIDEO_DURATION_SEC):
            feedback = (
                f"Durée orale estimée hors plage ({est_dur:.1f}s au lieu de "
                f"{MIN_VIDEO_DURATION_SEC:.0f}-{MAX_VIDEO_DURATION_SEC:.0f}s). "
                "Ajuste la longueur de `narration_segments` (145 à 220 mots hors `pause`)."
            )
            logger.warning("Rejet avant TTS : %s", feedback)
            continue

        logger.info(
            "Énigme validée : '%s' | Score=%d/100 | Math=%s | Durée estimée=%.1fs",
            payload.sujet, decision.score, verif.computed, est_dur,
        )
        audio_file, durations = build_voiceover(segments, OUTPUT_DIR)
        video_path = render_video(payload.model_dump(mode="json"), durations, audio_file, OUTPUT_DIR)
        qa = verify_video_quality(video_path)
        logger.info("QA vidéo validée : %s", qa)

        # Mise à jour de l'historique et des analytics UNIQUEMENT après succès complet
        history.append({
            "sujet": payload.sujet,
            "categorie": payload.categorie.value,
            "sous_theme": payload.sous_theme,
            "idee_centrale": payload.idee_centrale,
            "enonce": payload.enonce_court,
            "reponse_finale": payload.reponse_finale,
        })
        save_history(history)
        update_readme(history)

        record = VideoAnalyticsRecord(
            video_id=uuid.uuid4().hex[:12],
            sujet=payload.sujet,
            categorie=payload.categorie.value,
            sous_theme=payload.sous_theme,
            difficulte=payload.difficulte.value,
            score_editorial=decision.score,
            hook_type=payload.hook_type,
            duree_sec=qa["duration"],
            template_version=TEMPLATE_VERSION,
            prompt_version=PROMPT_VERSION,
        )
        with ANALYTICS_FILE.open("a", encoding="utf-8") as fh:
            fh.write(record.model_dump_json() + "\n")

        return video_path

    raise RuntimeError("Échec du pipeline après 3 tentatives.")