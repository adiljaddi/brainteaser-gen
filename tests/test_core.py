import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from brainteaser.history import is_duplicate, suggest_next_categories
from brainteaser.models import (
    BrainTeaserPayload,
    Category,
    Difficulty,
    EditorialBreakdown,
    NarrationSegments,
    ResolutionStep,
    VerificationSpec,
)
from brainteaser.scorer import evaluate_editorial
from brainteaser.verifier import verify_spec


def _sample_payload(sujet: str = "Test Avion", hook_title: str = "Un siège pris au hasard change tout") -> BrainTeaserPayload:
    return BrainTeaserPayload(
        sujet=sujet,
        categorie=Category.PROBABILITES,
        sous_theme="Symétrie",
        difficulte=Difficulty.MEDIUM,
        hook_type="paradoxe",
        hook_title=hook_title,
        enonce_court="Un avion a cent places numérotées et le premier passager s'assoit au hasard sans regarder son billet.",
        idee_centrale="Seuls les sièges 1 et 100 décident de l'issue finale par symétrie.",
        duree_estimee_sec=65,
        code_lines=["1. Piège -> 1/100", "2. Symétrie", "3. Calcul -> 1/2", "4. Cas n=2"],
        etapes_resolution=[
            ResolutionStep(type="piege", label="Le piège", texte="On croit que la chance tombe vers zéro."),
            ResolutionStep(type="idee", label="Idée clé", texte="Seuls deux sièges comptent vraiment."),
            ResolutionStep(type="calcul", label="Calcul", texte="La symétrie donne exactement un demi."),
        ],
        reponse_finale="1 / 2",
        punchline="La symétrie bat le chaos.",
        question_outro="Tu avais trouvé un demi avant la pause ?",
        verification_spec=VerificationSpec(kind="exact_fraction", expression="1/2", expected="1/2"),
        editorial_score=EditorialBreakdown(
            hook_strength=22, surprise=22, clarity=18, intellectual_interest=17, shareability=8
        ),
        narration_segments=NarrationSegments(
            hook="Ce problème de siège d'avion retourne le cerveau.",
            enonce="Cent passagers montent dans un avion de cent places. Le premier s'assoit au hasard et chacun prend sa place si elle est libre.",
            pause="Mets pause et réfléchis à la chance du dernier passager.",
            resolution="L'intuition dit un sur cent. Pourtant, à chaque étape, personne ne regarde les places du milieu tant que les sièges un et cent restent vides. Par symétrie parfaite entre ces deux sièges, le premier à être occupé décide de la fin. La probabilité vaut donc exactement un demi.",
            outro="La réponse est un demi. Dis en commentaire si tu l'avais trouvé.",
        ),
    )


def test_verifier_accepts_exact_fraction():
    res = verify_spec(VerificationSpec(kind="exact_fraction", expression="binomial(4,2)/12", expected="1/2"))
    assert res.valid is True


def test_verifier_rejects_wrong_answer():
    res = verify_spec(VerificationSpec(kind="exact_fraction", expression="1/3", expected="1/2"))
    assert res.valid is False


def test_verifier_blocks_unsafe_expression():
    res = verify_spec(VerificationSpec(kind="sympy_expr", expression="__import__('os').system('ls')", expected="1"))
    assert res.valid is False


def test_editorial_scoring():
    payload = _sample_payload()
    decision = evaluate_editorial(payload)
    assert decision.accepted is True
    assert decision.score == 87


def test_duplicate_detection_and_diversification():
    payload = _sample_payload()
    history = [{"sujet": "Test Avion", "categorie": "Probabilités", "enonce": payload.enonce_court, "idee_centrale": payload.idee_centrale}]
    dup, _ = is_duplicate(payload, history)
    assert dup is True
    cats = suggest_next_categories(history, limit=3)
    assert "Probabilités" not in cats