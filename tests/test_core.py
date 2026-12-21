import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HISTORY_PATH = Path(__file__).resolve().parent.parent / "history.json"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import is_duplicate, suggest_next_categories  # Adapte 'core' si besoin


def _load_real_history() -> list[dict]:
    if not HISTORY_PATH.exists():
        pytest.skip(f"Fichier introuvable : {HISTORY_PATH}")
    data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    entries = data.get("entries", []) if isinstance(data, dict) else data
    # Ignore les entrées vides ({})
    return [e for e in entries if e]


def test_duplicate_detection_against_history_json():
    history = _load_real_history()
    if not history:
        pytest.skip("history.json est vide")

    last = history[-1]
    existing_payload = SimpleNamespace(
        sujet=last.get("sujet", "Test"),
        hook_title=last.get("hook_title", "Titre existant"),
        enonce_court=last.get("enonce", ""),
        idee_centrale=last.get("idee_centrale", ""),
    )
    dup, _ = is_duplicate(existing_payload, history)
    assert dup is True

    fresh = SimpleNamespace(
        sujet="Théorème des quatre couleurs sur un tore",
        hook_title="Sur un donut, 4 couleurs ne suffisent plus",
        enonce_court=(
            "Combien de couleurs faut-il au minimum pour colorier n'importe quelle carte dessinée sur un tore ?"
        ),
        idee_centrale=(
            "La caractéristique d'Euler du tore vaut zéro, ce qui donne la borne de Heawood égale à sept."
        ),
    )
    dup_fresh, _ = is_duplicate(fresh, history)
    assert dup_fresh is False

    cats = suggest_next_categories(history, limit=3)
    assert isinstance(cats, list)
    assert len(cats) <= 3