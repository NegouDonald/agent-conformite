"""Étape 5a : sélection des contrôles applicables.

Chaque contrôle de la grille qui porte une « condition » est relié ici à un test
sur les indicateurs calculés pendant l'extraction. Un contrôle écarté est enregistré
« non_applicable » avec sa raison, pour que l'humain voie pourquoi.
"""

from __future__ import annotations

from typing import Any, Callable

from ..referentiel import Controle, Grille

Test = Callable[[dict[str, Any]], tuple[bool, str]]


def _si(cle: str, raison_absence: str) -> Test:
    return lambda ind: (bool(ind.get(cle)), raison_absence)


CONDITIONS: dict[str, Test] = {
    "FRM-02": _si("risque_eleve", "Aucun indicateur de risque élevé détecté."),
    "FIN-03": lambda ind: (ind.get("nb_documents", 0) >= 2, "Un seul document fourni : rien à comparer."),
    "BAS-03": _si("exception_invoquee", "Aucune exception au consentement n'est invoquée."),
    "BAS-04": _si("consentement_base", "Le consentement n'est pas la base légale déclarée."),
    "BAS-05": _si("consentement_base", "Le consentement n'est pas la base légale déclarée."),
    "BAS-06": _si("mineurs", "Aucune personne mineure concernée selon les documents."),
    "BAS-07": lambda ind: (bool(ind.get("prospection") or ind.get("tiers_prospection")), "Aucune prospection ni cession à des tiers."),
    "MIN-02": _si("mineurs", "Aucune offre de services visant des mineurs."),
    "SEN-02": _si("bancaire", "Aucune donnée de transactions bancaires."),
    "CON-02": _si("duree_chiffree", "Aucune durée chiffrée à évaluer (voir CON-01)."),
    "CON-03": _si("autorisation_fournie", "L'autorisation de l'Autorité n'est pas jointe."),
    "CON-04": _si("archivage", "Aucun archivage ni conservation prolongée mentionnés."),
    "CON-05": _si("duree_indiquee", "Aucune durée indiquée (voir CON-01)."),
    "INF-07": _si("transfert", "Aucun transfert hors du Cameroun détecté."),
    "INF-08": lambda ind: (bool(ind.get("profilage") or ind.get("decision_auto")), "Ni profilage ni décision automatisée."),
    "DRT-03": _si("prospection", "Aucune prospection directe."),
    "DRT-06": _si("decision_auto", "Aucune décision automatisée."),
    "PRF-02": _si("decision_auto", "Aucune décision automatisée."),
    "DST-01": _si("sous_traitant", "Aucun sous-traitant identifié."),
    "DST-02": _si("sous_traitant", "Aucun sous-traitant identifié."),
    "DST-03": _si("conjoint", "Aucun responsable conjoint."),
    "TRF-02": _si("transfert", "Aucun transfert hors du Cameroun détecté."),
    "TRF-03": _si("transfert", "Aucun transfert hors du Cameroun détecté."),
    "SEC-03": _si("informatise", "Traitement sur papier uniquement."),
    "INT-01": _si("interconnexion", "Aucune interconnexion de fichiers."),
    "INT-02": _si("interconnexion", "Aucune interconnexion de fichiers."),
    "INT-03": lambda ind: (
        bool(ind.get("interconnexion") and ind.get("sensibles") and ind.get("mineurs")),
        "Pas d'interconnexion de données sensibles relatives à des mineurs.",
    ),
    "REG-02": _si("registre_fourni", "Aucune fiche de registre fournie (voir REG-01)."),
    "REG-03": _si("registre_fourni", "Aucune fiche de registre fournie (voir REG-01)."),
}


RAISON_HORS_CHAMP = (
    "Hors champ : les documents fournis ne décrivent pas un traitement de données personnelles "
    "(ni vocabulaire de la protection des données, ni formulaire qui en collecte)."
)


def selectionner(grille: Grille, indicateurs: dict[str, Any]) -> tuple[list[Controle], dict[str, str]]:
    if indicateurs.get("hors_champ"):  # rien à auditer : voir extraction.evaluer_pertinence
        return [], {c.id: RAISON_HORS_CHAMP for c in grille.controles}
    applicables: list[Controle] = []
    ecartes: dict[str, str] = {}
    for c in grille.controles:
        if c.condition is None:
            applicables.append(c)
            continue
        test = CONDITIONS.get(c.id)
        if test is None:  # condition non traduite : on applique par prudence
            applicables.append(c)
            continue
        ok, raison = test(indicateurs)
        if ok:
            applicables.append(c)
        else:
            ecartes[c.id] = raison
    return applicables, ecartes
