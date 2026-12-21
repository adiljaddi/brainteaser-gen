import json
import sys
from pathlib import Path

import pytest

HISTORY_PATH = Path(__file__).resolve().parent.parent / "history.json"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

def _load_real_history() -> list[dict]:
    if not HISTORY_PATH.exists():
        pytest.skip(f"Fichier introuvable : {HISTORY_PATH}")
    data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        entries = data.get("entries", [])
    else:
        entries = data
    # Ignore les entrées vides ({})
    return [e for e in entries if e]


def test_duplicate_detection_against_history_json():
    history = _load_real_history()
    if not history:
        # Cas normal tant qu'aucune vidéo n'a encore été ajoutée :
        # un nouveau sujet ne doit surtout pas être bloqué comme doublon.
        fresh = _sample_payload()
        dup, _ = is_duplicate(fresh, history)
        assert dup is False
        cats = suggest_next_categories(history, limit=3)
        assert isinstance(cats, list)
        assert len(cats) <= 3
        return

    last = history[-1]
    existing_payload = _sample_payload(
        sujet=last.get("sujet", "Test"),
        hook_title=last.get("hook_title", "Titre existant"),
    )
    existing_payload.enonce_court = last.get("enonce", existing_payload.enonce_court)
    existing_payload.idee_centrale = last.get("idee_centrale", existing_payload.idee_centrale)

    dup, _ = is_duplicate(existing_payload, history)
    assert dup is True

    fresh = _sample_payload(
        sujet="Théorème des quatre couleurs sur un tore",
        hook_title="Sur un donut, 4 couleurs ne suffisent plus",
    )
    fresh.enonce_court = (
        "Combien de couleurs faut-il au minimum pour colorier n'importe quelle carte dessinée sur un tore ?"
    )
    fresh.idee_centrale = (
        "La caractéristique d'Euler du tore vaut zéro, ce qui donne la borne de Heawood égale à sept."
    )
    dup_fresh, _ = is_duplicate(fresh, history)
    assert dup_fresh is False

    cats = suggest_next_categories(history, limit=3)
    assert isinstance(cats, list)
    assert len(cats) <= 3