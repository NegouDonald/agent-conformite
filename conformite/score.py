"""Score de conformité, selon la formule de la grille.

score = 100 × (1 − somme des poids des écarts / somme des poids des contrôles applicables)

- non_applicable : exclu du calcul ;
- information_manquante : compte pour la moitié du poids d'un écart ;
- a_verifier_humain : exclu tant que l'humain n'a pas tranché ;
- un seul écart critique classe le traitement « non conforme », quel que soit le score ;
- un dossier hors champ (aucun traitement de données personnelles décrit) n'a pas de score.

Après la revue humaine, c'est le verdict final qui compte ; un constat rejeté
(faux positif) compte comme conforme.
"""

from __future__ import annotations

from dataclasses import dataclass

from .referentiel import Grille

# Convention du MVP pour nommer le résultat (ajustable) : au-delà de 90 et sans écart critique,
# le traitement est « globalement conforme » ; entre 70 et 90, « partiellement conforme ».
SEUIL_GLOBALEMENT_CONFORME = 90.0
SEUIL_PARTIELLEMENT_CONFORME = 70.0


def verdict_effectif(statut: str, verdict: str, verdict_final: str | None) -> str:
    if statut == "rejete":
        return "conforme"
    if statut in ("valide", "modifie") and verdict_final:
        return verdict_final
    return verdict


def gravite_effective(statut: str, gravite: str, gravite_finale: str | None) -> str:
    if statut in ("valide", "modifie") and gravite_finale:
        return gravite_finale
    return gravite


@dataclass
class Score:
    valeur: float | None
    classement: str
    ecarts_critiques: int
    en_attente_humain: int


def calculer(grille: Grille, constats, hors_champ: bool = False) -> Score:
    if hors_champ:
        return Score(None, "hors_champ", 0, 0)
    total = perte = 0.0
    critiques = attente = 0
    for c in constats:
        v = verdict_effectif(c.statut, c.verdict, c.verdict_final)
        g = gravite_effective(c.statut, c.gravite, c.gravite_finale)
        if v == "non_applicable":
            continue
        if v == "a_verifier_humain":
            attente += 1
            continue
        poids = grille.poids(g)
        total += poids
        if v == "ecart":
            perte += poids
            if g == "critique":
                critiques += 1
        elif v == "information_manquante":
            perte += poids / 2
    valeur = round(100 * (1 - perte / total), 1) if total else None
    if critiques:
        classement = "non_conforme"
    elif valeur is None:
        classement = "indetermine"
    elif valeur >= SEUIL_GLOBALEMENT_CONFORME:
        classement = "globalement_conforme"
    elif valeur >= SEUIL_PARTIELLEMENT_CONFORME:
        classement = "partiellement_conforme"
    else:
        classement = "non_conforme"
    return Score(valeur, classement, critiques, attente)


def score_analyse(grille: Grille, analyse) -> Score:
    """Score d'une analyse enregistrée (tient compte d'un dossier jugé hors champ)."""
    return calculer(grille, analyse.constats, hors_champ=bool((analyse.indicateurs or {}).get("hors_champ")))


LIBELLES_CLASSEMENT = {
    "non_conforme": "Non conforme",
    "partiellement_conforme": "Partiellement conforme",
    "globalement_conforme": "Globalement conforme",
    "indetermine": "Indéterminé",
    "hors_champ": "Hors champ",
}
