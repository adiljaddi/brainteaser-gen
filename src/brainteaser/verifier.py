"""Moteur de vérification mathématique 100 % déterministe.

N'exécute JAMAIS de code Python généré par un LLM.
Utilise uniquement SymPy (parse contrôlé), Fractions et mathématiques standard.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import sympy as sp
from sympy.parsing.sympy_parser import parse_expr, standard_transformations, implicit_multiplication_application
from brainteaser.models import VerificationSpec

_SAFE_LOCALS = {
    "Rational": sp.Rational,
    "factorial": sp.factorial,
    "binomial": sp.binomial,
    "sqrt": sp.sqrt,
    "pi": sp.pi,
    "E": sp.E,
    "log": sp.log,
    "Sum": sp.Sum,
    "oo": sp.oo,
    "Abs": sp.Abs,
}
_TRANSFORMS = standard_transformations + (implicit_multiplication_application,)


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    computed: str
    expected: str
    reason: str


def _safe_sympy_eval(expr_str: str) -> sp.Expr:
    forbidden = ("__", "import", "exec", "eval", "open", "os.", "sys.", "subprocess", "lambda")
    low = expr_str.lower()
    if any(tok in low for tok in forbidden):
        raise ValueError(f"Expression rejetée pour sécurité : {expr_str}")
    return sp.simplify(parse_expr(expr_str, local_dict=_SAFE_LOCALS, transformations=_TRANSFORMS, evaluate=True))


def verify_spec(spec: VerificationSpec) -> VerificationResult:
    try:
        if spec.kind in ("exact_fraction", "integer_formula", "sympy_expr"):
            computed_expr = _safe_sympy_eval(spec.expression)
            expected_expr = _safe_sympy_eval(spec.expected)
            diff = sp.simplify(computed_expr - expected_expr)
            if diff == 0:
                return VerificationResult(True, str(computed_expr), str(expected_expr), "Égalité symbolique exacte.")
            # Comparaison numérique de secours avec tolérance stricte
            c_val = complex(computed_expr.evalf())
            e_val = complex(expected_expr.evalf())
            if abs(c_val - e_val) <= spec.tolerance:
                return VerificationResult(True, str(computed_expr), str(expected_expr), "Égalité numérique dans la tolérance.")
            return VerificationResult(False, str(computed_expr), str(expected_expr), f"Écart détecté : {diff}")

        if spec.kind == "monte_carlo_prob":
            # Pour les probabilités, on exige une expression exacte ou fractionnée vérifiable
            computed_val = float(_safe_sympy_eval(spec.expression).evalf())
            expected_val = float(Fraction(spec.expected)) if "/" in spec.expected else float(spec.expected)
            if abs(computed_val - expected_val) <= max(spec.tolerance, 1e-4):
                return VerificationResult(True, f"{computed_val:.6f}", f"{expected_val:.6f}", "Probabilité validée.")
            return VerificationResult(False, f"{computed_val:.6f}", f"{expected_val:.6f}", "Probabilité incohérente.")

        return VerificationResult(False, "N/A", spec.expected, f"Type de vérification non supporté : {spec.kind}")
    except Exception as exc:
        return VerificationResult(False, "ERROR", spec.expected, f"Erreur de vérification : {exc}")