"""Évaluation éditoriale hybride sur 100 points (mesures déterministes + bornage)."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from brainteaser.config import MIN_EDITORIAL_SCORE, PRIORITY_EDITORIAL_SCORE
from brainteaser.models import BrainTeaserPayload

_BANNED_OPENERS = (
    "aujourd'hui nous allons",
    "voici une énigme incroyable",
    "tu ne vas pas croire",
    "bienvenue dans cette vidéo",
)


@dataclass(frozen=True)
class ScoreDecision:
    score: int
    tier: str
    accepted: bool
    message: str
    reasons: list[str] = field(default_factory=list)


def _auto_score_breakdown(payload: BrainTeaserPayload) -> tuple[int, list[str]]:
    """Calcule un score déterministe indépendant du score auto-déclaré par Gemini."""
    reasons: list[str] = []

    # 1. Hook et accroche (/25)
    hook_pts = 20
    hook_low = payload.hook_title.lower()
    if any(b in hook_low for b in _BANNED_OPENERS):
        hook_pts -= 10
        reasons.append("Hook artificiel détecté (-10)")
    if len(payload.hook_title.split()) > 10:
        hook_pts -= 5
        reasons.append("Hook trop long pour 3 secondes (-5)")
    if "?" in payload.hook_title or any(w in hook_low for w in ("paradoxe", "piège", "impossible", "pourquoi")):
        hook_pts += 5
    hook_pts = max(0, min(25, hook_pts))

    # 2. Surprise et originalité (/25)
    declared_surprise = payload.editorial_score.surprise
    surprise_pts = min(22, max(0, declared_surprise))
    if payload.idee_centrale and payload.reponse_finale:
        if payload.idee_centrale.strip().lower() == payload.reponse_finale.strip().lower():
            surprise_pts -= 10
            reasons.append("Idée centrale identique à la réponse finale (-10)")
    surprise_pts = max(0, min(25, surprise_pts))

    # 3. Compréhension immédiate (/20)
    clarity_pts = 20
    enonce_len = len(payload.enonce_court.split())
    if enonce_len > 55:
        clarity_pts -= 6
        reasons.append("Énoncé trop long à l'écran (-6)")
    elif enonce_len < 10:
        clarity_pts -= 8
        reasons.append("Énoncé trop court ou potentiellement ambigu (-8)")
    clarity_pts = max(0, min(20, clarity_pts))

    # 4. Intérêt intellectuel (/20)
    interest_pts = 12
    if len(payload.etapes_resolution) >= 4:
        interest_pts += 4
    if len(payload.narration_segments.resolution.split()) >= 70:
        interest_pts += 4
    interest_pts = max(0, min(20, interest_pts))

    # 5. Potentiel de partage (/10)
    share_pts = 6
    if "?" in payload.question_outro:
        share_pts += 2
    if 3 <= len(payload.punchline.split()) <= 10:
        share_pts += 2
    share_pts = max(0, min(10, share_pts))

    return hook_pts + surprise_pts + clarity_pts + interest_pts + share_pts, reasons


def evaluate_editorial(payload: BrainTeaserPayload) -> ScoreDecision:
    """Évalue un brain teaser en combinant règles déterministes et plafonnement strict."""
    auto_score, reasons = _auto_score_breakdown(payload)
    # On ne laisse jamais le score auto-déclaré par Gemini gonfler artificiellement la note
    final_score = min(auto_score, payload.editorial_score.total) if payload.editorial_score.total > 0 else auto_score

    if final_score >= PRIORITY_EDITORIAL_SCORE:
        return ScoreDecision(final_score, "excellent", True, "Priorité à la production.", reasons)
    if final_score >= MIN_EDITORIAL_SCORE:
        return ScoreDecision(final_score, "acceptable", True, "Production autorisée.", reasons)
    if final_score >= 50:
        return ScoreDecision(final_score, "amelioration", False, "Score insuffisant : amélioration nécessaire.", reasons)
    return ScoreDecision(final_score, "rejet", False, "Score trop faible : rejet.", reasons)