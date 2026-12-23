"""Score de conformité, selon la formule de la grille.

score = 100 × (1 − somme des poids des écarts / somme des poids des contrôles applicables)

- non_applicable : exclu du calcul ;
- information_manquante : compte pour la moitié du poids d'un écart ;
- a_verifier_humain : exclu tant que l'humain n'a pas tranché ;
- un seul écart critique classe le traitement « non conforme », quel que soit le score ;
- un dossier hors champ (aucun traitement de données personnelles décrit) n'a pas de score.

Après la revue humaine, c'est le verdict final qui compte ; un constat rejeté
(faux positif) compte comme conforme.

Pièces à fournir : un constat « information manquante » d'un contrôle qui a besoin d'un
document non fourni (registre, formulaire, politique) est regroupé avec les autres sous
« pièces à fournir ». Le score compte ces constats comme avant ; on affiche à part les
points qu'ils retirent, pour distinguer « non conforme » de « dossier incomplet ».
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


def _poids_et_perte(grille: Grille, c) -> tuple[float, float] | None:
    """Poids du constat dans le score et poids perdu ; None s'il n'entre pas dans le calcul."""
    v = verdict_effectif(c.statut, c.verdict, c.verdict_final)
    if v in ("non_applicable", "a_verifier_humain"):
        return None
    poids = grille.poids(gravite_effective(c.statut, c.gravite, c.gravite_finale))
    return poids, {"ecart": poids, "information_manquante": poids / 2}.get(v, 0.0)


def calculer(grille: Grille, constats, hors_champ: bool = False) -> Score:
    if hors_champ:
        return Score(None, "hors_champ", 0, 0)
    total = perte = 0.0
    critiques = attente = 0
    for c in constats:
        v = verdict_effectif(c.statut, c.verdict, c.verdict_final)
        if v == "a_verifier_humain":
            attente += 1
        compte = _poids_et_perte(grille, c)
        if compte is None:
            continue
        total += compte[0]
        perte += compte[1]
        if v == "ecart" and gravite_effective(c.statut, c.gravite, c.gravite_finale) == "critique":
            critiques += 1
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


# --- Pièces à fournir ------------------------------------------------------------------------

# Indicateur de l'analyse qui dit si chaque type de document a été fourni (instantané pris
# au moment de l'analyse : un document ajouté au dossier ensuite ne change pas cette analyse).
DOCUMENTS_ATTENDUS = {"registre": "registre_fourni", "formulaire": "formulaire_fourni", "politique": "politique_fourni"}


def documents_non_fournis(indicateurs: dict | None) -> list[str]:
    indicateurs = indicateurs or {}
    return [d for d, cle in DOCUMENTS_ATTENDUS.items() if indicateurs.get(cle) is False]


def pieces_du_constat(grille: Grille, c, non_fournis: list[str]) -> list[str]:
    """Documents non fournis dont dépend ce constat, s'il est une information manquante."""
    if not non_fournis or verdict_effectif(c.statut, c.verdict, c.verdict_final) != "information_manquante":
        return []
    return [d for d in grille.controle(c.controle_id).documents if d in non_fournis]


@dataclass
class PiecesAFournir:
    documents: list[str]  # pièces non fournies dont dépend au moins un constat
    constats: list  # (constat, pièces attendues), dans l'ordre de la file de revue
    points: float  # points de score perdus à cause de ces constats

    @property
    def ids(self) -> set[int]:
        return {c.id for c, _ in self.constats}

    @property
    def en_attente(self) -> list:
        return [c for c, _ in self.constats if c.statut == "en_attente"]

    def __bool__(self) -> bool:
        return bool(self.constats)


def pieces_a_fournir(grille: Grille, analyse) -> PiecesAFournir:
    non_fournis = documents_non_fournis(analyse.indicateurs)
    constats, documents, total, perte = [], [], 0.0, 0.0
    for c in sorted(analyse.constats, key=lambda x: (x.priorite, x.controle_id)):
        compte = _poids_et_perte(grille, c)
        if compte is not None:
            total += compte[0]
        pieces = pieces_du_constat(grille, c, non_fournis)
        if pieces:
            constats.append((c, pieces))
            perte += compte[1] if compte else 0.0
            documents += [d for d in pieces if d not in documents]
    documents.sort(key=list(DOCUMENTS_ATTENDUS).index)
    points = round(100 * perte / total, 1) if total else 0.0
    return PiecesAFournir(documents, constats, points)


LIBELLES_CLASSEMENT = {
    "non_conforme": "Non conforme",
    "partiellement_conforme": "Partiellement conforme",
    "globalement_conforme": "Globalement conforme",
    "indetermine": "Indéterminé",
    "hors_champ": "Hors champ",
}
