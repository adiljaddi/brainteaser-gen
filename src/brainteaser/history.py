"""Gestion de l'historique des énigmes, migration et détection de doublons."""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from typing import Any

from brainteaser.config import HISTORY_FILE, SIMILARITY_THRESHOLD
from brainteaser.models import BrainTeaserPayload, Category

SCHEMA_VERSION = "2.0"


def normalize_text(text: str) -> str:
    """Normalise une chaîne (minuscules, sans accents ni ponctuation)."""
    no_accents = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-z0-9\s]", " ", no_accents.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _migrate_entry(raw: Any) -> dict[str, Any]:
    """Convertit une ancienne entrée (chaîne) en objet structuré sans perte."""
    if isinstance(raw, str):
        return {
            "sujet": raw.strip(),
            "categorie": "Inconnu",
            "sous_theme": "",
            "idee_centrale": "",
            "enonce": "",
            "reponse_finale": "",
        }
    if isinstance(raw, dict):
        return {
            "sujet": str(raw.get("sujet", "")).strip(),
            "categorie": str(raw.get("categorie", "Inconnu")).strip(),
            "sous_theme": str(raw.get("sous_theme", "")).strip(),
            "idee_centrale": str(raw.get("idee_centrale", "")).strip(),
            "enonce": str(raw.get("enonce", "")).strip(),
            "reponse_finale": str(raw.get("reponse_finale", "")).strip(),
        }
    return {"sujet": str(raw).strip(), "categorie": "Inconnu", "sous_theme": "", "idee_centrale": "", "enonce": "", "reponse_finale": ""}


def load_history(path: Path = HISTORY_FILE) -> list[dict[str, Any]]:
    """Charge l'historique avec gestion des fichiers absents, corrompus et migration."""
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        # Sauvegarde du fichier corrompu sans l'écraser silencieusement
        backup_path = path.with_suffix(".corrupt.bak")
        try:
            if not backup_path.exists():
                backup_path.write_bytes(path.read_bytes())
        except OSError:
            pass
        return []

    if isinstance(data, dict) and "entries" in data and isinstance(data["entries"], list):
        return [_migrate_entry(item) for item in data["entries"]]
    if isinstance(data, list):
        return [_migrate_entry(item) for item in data]
    return []


def save_history(entries: list[dict[str, Any]], path: Path = HISTORY_FILE) -> None:
    """Écriture atomique pour éviter toute corruption en cas d'interruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "entries": [_migrate_entry(e) for e in entries],
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)

    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".history_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(serialized)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, normalize_text(a), normalize_text(b)).ratio()


def is_duplicate(payload: BrainTeaserPayload, history: list[dict[str, Any]]) -> tuple[bool, str]:
    """Détecte les doublons exacts et sémantiques (titre, énoncé, idée centrale)."""
    norm_title = normalize_text(payload.sujet)
    for entry in history:
        prev_title = entry.get("sujet", "")
        if norm_title and norm_title == normalize_text(prev_title):
            return True, f"Doublon exact de titre : '{prev_title}'"
        if _similarity(payload.sujet, prev_title) >= SIMILARITY_THRESHOLD:
            return True, f"Titre trop proche de '{prev_title}'"
        if _similarity(payload.enonce_court, entry.get("enonce", "")) >= SIMILARITY_THRESHOLD:
            return True, f"Énoncé trop proche de '{prev_title}'"
        if _similarity(payload.idee_centrale, entry.get("idee_centrale", "")) >= 0.78:
            return True, f"Idée centrale déjà traitée dans '{prev_title}'"
    return False, "Unique"


def suggest_next_categories(history: list[dict[str, Any]], limit: int = 3) -> list[str]:
    """Retourne les catégories les moins représentées pour diversifier le catalogue."""
    counts = Counter(e.get("categorie", "") for e in history if e.get("categorie") and e.get("categorie") != "Inconnu")
    all_cats = [c.value for c in Category]
    ordered = sorted(all_cats, key=lambda c: counts.get(c, 0))
    return ordered[:limit]