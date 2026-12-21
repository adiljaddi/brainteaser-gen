from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


class Category(str, Enum):
    PROBABILITES = "Probabilités"
    LOGIQUE = "Logique"
    COMBINATOIRE = "Combinatoire"
    MATHEMATIQUES = "Mathématiques"
    ALGORITHMIQUE = "Algorithmique"
    INFORMATIQUE = "Informatique"
    QUANT_FINANCE = "Quant Finance"
    DATA_SCIENCE = "Data Science"
    STATISTIQUES = "Statistiques"
    CONTRE_INTUITIF = "Raisonnement contre-intuitif"


class Difficulty(str, Enum):
    EASY = "Easy"
    MEDIUM = "Medium"
    HARD = "Hard"


class VerificationSpec(BaseModel):
    """Spécification déclarative vérifiée par notre moteur déterministe (zéro code IA exécuté)."""
    kind: Literal["exact_fraction", "sympy_expr", "integer_formula", "monte_carlo_prob"]
    expression: str = Field(..., min_length=1, max_length=300)
    expected: str = Field(..., min_length=1, max_length=100)
    tolerance: float = Field(default=1e-6, ge=0.0, le=0.05)
    parameters: dict[str, Any] = Field(default_factory=dict)


class ResolutionStep(BaseModel):
    type: Literal["piege", "idee", "calcul", "verification"]
    label: str = Field(..., min_length=3, max_length=48)
    texte: str = Field(..., min_length=10, max_length=350)


class NarrationSegments(BaseModel):
    hook: str = Field(..., min_length=20, max_length=300)
    enonce: str = Field(..., min_length=60, max_length=700)
    pause: str = Field(..., min_length=20, max_length=250)
    resolution: str = Field(..., min_length=180, max_length=1500)
    outro: str = Field(..., min_length=30, max_length=400)


class EditorialBreakdown(BaseModel):
    hook_strength: int = Field(..., ge=0, le=25)
    surprise: int = Field(..., ge=0, le=25)
    clarity: int = Field(..., ge=0, le=20)
    intellectual_interest: int = Field(..., ge=0, le=20)
    shareability: int = Field(..., ge=0, le=10)

    @property
    def total(self) -> int:
        return (
            self.hook_strength
            + self.surprise
            + self.clarity
            + self.intellectual_interest
            + self.shareability
        )


class BrainTeaserPayload(BaseModel):
    sujet: str = Field(..., min_length=5, max_length=80)
    categorie: Category
    sous_theme: str = Field(..., min_length=3, max_length=60)
    difficulte: Difficulty
    hook_type: str = Field(..., min_length=3, max_length=50)
    hook_title: str = Field(..., min_length=8, max_length=70)
    enonce_court: str = Field(..., min_length=30, max_length=400)
    idee_centrale: str = Field(..., min_length=10, max_length=300)
    duree_estimee_sec: int = Field(..., ge=60, le=90)
    code_lines: list[str] = Field(..., min_length=3, max_length=5)
    etapes_resolution: list[ResolutionStep] = Field(..., min_length=3, max_length=5)
    reponse_finale: str = Field(..., min_length=1, max_length=150)
    punchline: str = Field(..., min_length=5, max_length=180)
    question_outro: str = Field(..., min_length=10, max_length=160)
    verification_spec: VerificationSpec
    editorial_score: EditorialBreakdown
    narration_segments: NarrationSegments

    @field_validator("hook_title")
    @classmethod
    def no_fake_stats_in_hook(cls, v: str) -> str:
        low = v.lower()
        if "90%" in low or "99%" in low or "95%" in low:
            raise ValueError("Ne pas inventer de statistiques non sourcées dans hook_title.")
        return v


class VideoAnalyticsRecord(BaseModel):
    video_id: str
    sujet: str
    categorie: str
    sous_theme: str
    difficulte: str
    score_editorial: int
    hook_type: str
    duree_sec: float
    date_generation: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    date_publication: str | None = None
    template_version: str
    prompt_version: str
    # Métriques à alimenter ultérieurement (aucune collecte fictive)
    views: int | None = None
    avg_watch_time_sec: float | None = None
    retention_rate: float | None = None
    completion_rate: float | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    followers_gained: int | None = None