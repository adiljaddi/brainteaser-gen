"""Génération d'énigmes structurées via Gemini avec disponibilité asynchrone et validation Pydantic."""

from __future__ import annotations

import asyncio
import json
import re
import time
from google import genai
from brainteaser.config import (
    MAX_WAIT_MODEL_SEC,
    MODEL_CHECK_INTERVAL_SEC,
    MODELS_PRIORITY,
    get_api_key,
)
from brainteaser.models import BrainTeaserPayload

SYSTEM_PROMPT = """Tu es un créateur de contenu scientifique expert en vidéos courtes verticales (60 à 75 secondes) et en entretiens Quant/Tech.
Génère un brain teaser original, rigoureux et non trivial en français irréprochable (tous les accents français).

RÈGLES STRICTES :
1. Aucune statistique inventée dans hook_title (interdit : "90% échouent").
2. Aucune exécution de code Python : fournis une `verification_spec` mathématique déclarative (`exact_fraction`, `integer_formula` ou `sympy_expr`) avec `expression` et `expected` évaluables par SymPy.
3. Le piège intuitif doit donner une conclusion DIFFÉRENTE de `reponse_finale`.
4. Durée orale visée : 62 à 75 secondes au total.
5. Note honnêtement `editorial_score` sur 100 selon les pondérations (25/25/20/20/10).

Réponds EXCLUSIVEMENT en JSON valide respectant strictement ce schéma :
{
  "sujet": "...",
  "categorie": "Probabilités | Logique | Combinatoire | Mathématiques | Algorithmique | Informatique | Quant Finance | Data Science | Statistiques | Raisonnement contre-intuitif",
  "sous_theme": "...",
  "difficulte": "Easy | Medium | Hard",
  "hook_type": "...",
  "hook_title": "...",
  "enonce_court": "...",
  "idee_centrale": "...",
  "duree_estimee_sec": 68,
  "code_lines": ["1. Piège -> ...", "2. Idée clé -> ...", "3. Calcul -> ...", "4. Vérification -> ..."],
  "etapes_resolution": [
    {"type": "piege", "label": "Le piège intuitif", "texte": "..."},
    {"type": "idee", "label": "Idée clé", "texte": "..."},
    {"type": "calcul", "label": "Calcul exact", "texte": "..."},
    {"type": "verification", "label": "Vérification", "texte": "..."}
  ],
  "reponse_finale": "...",
  "punchline": "...",
  "question_outro": "...",
  "verification_spec": {
    "kind": "exact_fraction",
    "expression": "1/2",
    "expected": "1/2",
    "tolerance": 0.000001,
    "parameters": {}
  },
  "editorial_score": {
    "hook_strength": 21,
    "surprise": 22,
    "clarity": 18,
    "intellectual_interest": 17,
    "shareability": 8
  },
  "narration_segments": {
    "hook": "...",
    "enonce": "...",
    "pause": "...",
    "resolution": "...",
    "outro": "..."
  }
}
"""


def _parse_json(raw: str) -> dict:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


async def _ping(client: genai.Client, model: str) -> str | None:
    def _call():
        client.models.generate_content(model=model, contents="ok", config={"max_output_tokens": 1})
    try:
        await asyncio.to_thread(_call)
        return model
    except Exception:
        return None


async def find_available_model(client: genai.Client) -> str:
    start = time.time()
    while time.time() - start < MAX_WAIT_MODEL_SEC:
        results = await asyncio.gather(*(_ping(client, m) for m in MODELS_PRIORITY))
        for m in MODELS_PRIORITY:
            if m in results:
                return m
        await asyncio.sleep(MODEL_CHECK_INTERVAL_SEC)
    raise RuntimeError(f"Aucun modèle Gemini disponible après {MAX_WAIT_MODEL_SEC}s.")


def generate_brainteaser(prompt: str, model_name: str | None = None) -> tuple[BrainTeaserPayload, str]:
    client = genai.Client(api_key=get_api_key())
    active = model_name or asyncio.run(find_available_model(client))
    candidates = [active] + [m for m in MODELS_PRIORITY if m != active]

    last_err: Exception | None = None
    for m in candidates:
        try:
            response = client.models.generate_content(
                model=m,
                contents=prompt,
                config={"system_instruction": SYSTEM_PROMPT, "response_mime_type": "application/json"},
            )
            raw_data = _parse_json(response.text)
            payload = BrainTeaserPayload.model_validate(raw_data)
            return payload, m
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Échec de génération Gemini sur tous les modèles : {last_err}")